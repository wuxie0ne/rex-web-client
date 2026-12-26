package web

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net"
	"net/http"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"time"

	"ade/server/internal/access"
	"ade/server/internal/api"
	"golang.org/x/sys/unix"
)

type Config struct {
	Port    int         `json:"ade_web_port"`
	Origin  string      `json:"ade_web_origin"`
	Hosts   HostConfigs `json:"ade_hosts"`
	Targets []string    `json:"ade_pair_targets"`
}

func ReadConfig(path string) (Config, error) {
	cfg := Config{Port: 17835}
	data, err := os.ReadFile(path)
	if err != nil {
		return cfg, err
	}
	// A null list must never implicitly enable default tailnet admission.
	var keys map[string]json.RawMessage
	if json.Unmarshal(data, &keys) != nil || keys == nil {
		return cfg, errors.New("invalid gateway configuration")
	}
	for name, value := range keys {
		if strings.HasPrefix(name, "ade_") && string(value) == "null" {
			return cfg, fmt.Errorf("invalid value for %s", name)
		}
	}
	if err = json.Unmarshal(data, &cfg); err != nil {
		return cfg, errors.New("invalid gateway configuration fields")
	}
	if cfg.Port < 1 || cfg.Port > 65535 {
		return cfg, errors.New("invalid ade_web_port")
	}
	if _, present := keys["ade_web_origin"]; present || cfg.Origin != "" {
		cfg.Origin, err = access.Origin(cfg.Origin)
		if err != nil {
			return cfg, errors.New("invalid ade_web_origin")
		}
	}
	return cfg, nil
}

func (c Config) Doctor(ctx context.Context, dir string, out io.Writer) error {
	hosts, err := NewRegistry(dir, c.Hosts, c.Targets)
	if err != nil {
		return err
	}
	defer hosts.Close()
	var group sync.WaitGroup
	var mu sync.Mutex
	var failed bool
	for id := range hosts.Snapshot() {
		group.Go(func() {
			ctx, cancel := context.WithTimeout(ctx, 15*time.Second)
			defer cancel()
			result, err := hosts.Check(ctx, id)
			mu.Lock()
			defer mu.Unlock()
			if err != nil {
				fmt.Fprintln(out, id, "unavailable")
				failed = true
				return
			}
			fmt.Fprintln(out, id, "ADE Server", result["server_version"], result["arch"], "protocol", result["revision"], "herdr-core", result["version"], "OK")
		})
	}
	group.Wait()
	if failed {
		return errors.New("check the private host connections and terminal cores")
	}
	return nil
}

func (c Config) Serve(ctx context.Context, dir, socket string, ui http.Handler, ready io.Writer) error {
	if err := os.MkdirAll(dir, 0700); err != nil {
		return err
	}
	// Even a different port or a custom login socket must not allow two
	// gateway processes to commit revisions against the same snapshot.
	lock, err := os.Open(dir)
	if err != nil {
		return err
	}
	defer lock.Close()
	if err = unix.Flock(int(lock.Fd()), unix.LOCK_EX|unix.LOCK_NB); err != nil {
		return errors.New("gateway state is already in use")
	}
	ln, err := net.Listen("tcp4", fmt.Sprintf("127.0.0.1:%d", c.Port))
	if err != nil {
		return err
	}
	defer ln.Close()
	origin := "http://" + strings.TrimSuffix(ln.Addr().String(), ":80")
	a := newAuth(dir, origin, c.Origin)
	defer a.close()
	broker, err := a.listen(socket)
	if err != nil {
		return err
	}
	defer broker.Close()
	hosts, err := NewRegistry(dir, c.Hosts, c.Targets)
	if err != nil {
		return err
	}
	defer hosts.Close()
	layouts, err := newLayouts(filepath.Join(dir, "workspaces.json"))
	if err != nil {
		return err
	}
	tasks, err := newTasks(filepath.Join(dir, "tasks.json"), hosts)
	if err != nil {
		return err
	}
	mux := http.NewServeMux()
	a.register(mux)
	layouts.register(mux, hosts)
	tasks.register(mux)
	mux.Handle("GET /api/machines", hosts)
	mux.Handle("POST /api/machines", hosts)
	registerRelay(mux, hosts, tasks)
	mux.Handle("GET /", ui)
	handler := a.guard(api.CompressJSON(mux))
	srv := &http.Server{Handler: handler, ReadHeaderTimeout: 10 * time.Second, IdleTimeout: 90 * time.Second, MaxHeaderBytes: 32 << 10}
	result := make(chan error, 1)
	go func() { result <- srv.Serve(ln) }()
	fmt.Fprintln(ready, origin)
	select {
	case err := <-result:
		return err
	case <-ctx.Done():
		a.close()
		shutdown, cancel := context.WithTimeout(context.Background(), 4*time.Second)
		defer cancel()
		if err := srv.Shutdown(shutdown); err != nil {
			return srv.Close()
		}
		return nil
	}
}
