package host

import (
	"context"
	"encoding/json"
	"net"
	"net/http"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func TestListener(t *testing.T) {
	dir := t.TempDir()
	c := Config{State: filepath.Join(dir, "private"), Socket: "unused"}
	var before Info
	for run := range 2 {
		ctx, cancel := context.WithCancel(t.Context())
		done := make(chan error, 1)
		start := make(chan struct{})
		go func() {
			done <- Run(ctx, c, true, func(m *http.ServeMux, c Config) (func(), error) { close(start); return func() {}, nil })
		}()
		select {
		case <-start:
		case e := <-done:
			t.Fatal(e)
		case <-time.After(time.Second):
			t.Fatal("startup")
		}
		for _, name := range []string{"host", "remote"} {
			path := c.SocketPath(name)
			client := &http.Client{Timeout: time.Second, Transport: &http.Transport{DialContext: func(ctx context.Context, _, _ string) (net.Conn, error) { return net.Dial("unix", path) }}}
			resp, err := client.Get("http://localhost/v1/info")
			if err != nil {
				t.Fatal(err)
			}
			if name == "host" {
				var info Info
				if err = json.NewDecoder(resp.Body).Decode(&info); err != nil || info.Protocol != Protocol || info.HostID == "" || info.Instance == before.Instance || run > 0 && before.HostID != info.HostID {
					t.Fatal("identity", err)
				}
				before = info
			} else if resp.StatusCode != 401 {
				t.Fatal(resp.StatusCode)
			}
			resp.Body.Close()
			client.CloseIdleConnections()
		}
		if Run(ctx, c, true, nil) == nil {
			t.Fatal("conflicting listener")
		}
		cancel()
		if e := <-done; e != nil {
			t.Fatal(e)
		}
	}
}
func TestConfig(t *testing.T) {
	dir := t.TempDir()
	path := filepath.Join(dir, "config")
	for _, test := range []string{`{"unknown":true}`, `{"git_bin":"relative"}`, `{"state_dir":""}`, `{}{}`} {
		os.WriteFile(path, []byte(test), 0600)
		if _, err := Load(path); err == nil {
			t.Fatal(test)
		}
	}
	t.Setenv("HC_SESSION", "unsafe")
	c := Config{State: dir}
	for _, env := range c.CoreEnv() {
		if strings.HasPrefix(env, "HC_SESSION=") && len(env) != 31 {
			t.Fatal("core environment")
		}
	}
}
