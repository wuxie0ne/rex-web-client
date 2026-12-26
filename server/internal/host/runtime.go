package host

import (
	"context"
	"errors"
	"net"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"syscall"
	"time"

	"ade/server/internal/access"
	"ade/server/internal/api"
	"ade/server/internal/state"
	"github.com/google/uuid"
)

var Version = "dev"

const Protocol = 2

type Info struct {
	HostID       string   `json:"host_id"`
	Instance     string   `json:"instance_id"`
	Version      string   `json:"server_version"`
	Protocol     int      `json:"protocol_version"`
	Arch         string   `json:"arch"`
	Hostname     string   `json:"hostname"`
	Capabilities []string `json:"capabilities"`
}

func identity(dir string) (Info, error) {
	file := filepath.Join(dir, "host.id")
	data, err := os.ReadFile(file)
	if errors.Is(err, os.ErrNotExist) {
		data = []byte(uuid.NewString())
		err = state.Write(file, data, 0600)
	}
	if err != nil {
		return Info{}, err
	}
	if uuid.Validate(string(data)) != nil {
		return Info{}, errors.New("invalid host identity")
	}
	name, _ := os.Hostname()
	return Info{string(data), uuid.NewString(), Version, Protocol, runtime.GOARCH, name, []string{"local_input", "snapshot", "files", "git", "acp", "review_checks", "diagnostics"}}, nil
}

func listen(path string) (net.Listener, error) {
	if f, err := os.Lstat(path); err == nil {
		if f.Mode()&os.ModeSocket == 0 {
			return nil, errors.New("socket path already occupied")
		}
		conn, err := net.DialTimeout("unix", path, time.Second)
		if err == nil {
			conn.Close()
			return nil, errors.New("host already running")
		}
		if !errors.Is(err, syscall.ECONNREFUSED) {
			return nil, err
		}
		if err = os.Remove(path); err != nil {
			return nil, err
		}
	}
	l, err := net.Listen("unix", path)
	if err != nil {
		return nil, err
	}
	if err = os.Chmod(path, 0600); err != nil {
		l.Close()
		return nil, err
	}
	return l, nil
}

type Services func(*http.ServeMux, Config) (func(), error)

// The installer holds this lock exclusively across the final agent list
// check, service restart and recovery. In-flight ACP requests keep it shared.
func MaintenanceLock(dir string, exclusive bool) (*os.File, error) {
	f, err := os.OpenFile(filepath.Join(dir, "maintenance.lock"), os.O_CREATE|os.O_RDWR|syscall.O_NOFOLLOW, 0600)
	if err != nil {
		return nil, err
	}
	mode := syscall.LOCK_SH
	if exclusive {
		mode = syscall.LOCK_EX
	}
	if err = syscall.Flock(int(f.Fd()), mode|syscall.LOCK_NB); err != nil {
		f.Close()
		return nil, errors.New("agent operation or server maintenance in progress")
	}
	return f, nil
}

func Run(ctx context.Context, c Config, remote bool, register Services) error {
	if err := os.MkdirAll(c.State, 0700); err != nil {
		return err
	}
	if err := Private(c.State, true); err != nil {
		return err
	}
	lock, err := os.OpenFile(filepath.Join(c.State, "host.lock"), os.O_CREATE|os.O_RDWR, 0600)
	if err != nil {
		return err
	}
	defer lock.Close()
	if err = syscall.Flock(int(lock.Fd()), syscall.LOCK_EX|syscall.LOCK_NB); err != nil {
		return errors.New("host already running")
	}
	local, err := listen(c.SocketPath("host"))
	if err != nil {
		return err
	}
	defer local.Close()
	var external net.Listener
	if remote {
		external, err = listen(c.SocketPath("remote"))
		if err != nil {
			return err
		}
		defer external.Close()
	}
	acl, err := access.New(c.State, c.Token)
	if err != nil {
		return err
	}
	info, err := identity(c.State)
	if err != nil {
		return err
	}
	if c.Socket == "" {
		if c.Core == "" {
			return errors.New("no bundled core: set hc_bin or hc_socket")
		}
		run, cancel := context.WithTimeout(ctx, 20*time.Second)
		defer cancel()
		cmd := exec.CommandContext(run, c.Core, "server", "start")
		cmd.Dir = os.Getenv("HOME")
		cmd.Env = c.CoreEnv()
		if err = cmd.Run(); err != nil {
			return errors.New("failed to start the dedicated terminal core")
		}
		c.Socket = c.SocketPath("hc")
	}
	mux := http.NewServeMux()
	mux.HandleFunc("GET /v1/info", func(w http.ResponseWriter, r *http.Request) { api.JSON(w, 200, info) })
	c.Instance = info.Instance
	acl.HostID = info.HostID
	mux.HandleFunc("GET /v1/diagnostics", diagnostics(c))
	checked := http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Method == "POST" && (r.URL.Path == "/v1/agents" || r.URL.Path == "/v1/review-summary") {
			f, err := MaintenanceLock(c.State, false)
			if err != nil {
				api.Error(w, 503, "maintenance")
				return
			}
			defer f.Close()
		}
		mux.ServeHTTP(w, r)
	})
	closeServices, err := register(mux, c)
	if err != nil {
		return err
	}
	defer closeServices()
	defer acl.Close()
	done := make(chan error, 2)
	start := func(l net.Listener, external bool) *http.Server {
		server := &http.Server{Handler: acl.Handler(external, api.CompressJSON(checked)), ConnContext: access.WithConn, ReadHeaderTimeout: 10 * time.Second, ReadTimeout: 30 * time.Second, IdleTimeout: 90 * time.Second, MaxHeaderBytes: 32 << 10}
		go func() { done <- server.Serve(l) }()
		return server
	}
	localServer := start(local, false)
	defer localServer.Close()
	if remote {
		remoteServer := start(external, true)
		defer remoteServer.Close()
	}
	select {
	case <-ctx.Done():
		return nil
	case err := <-done:
		return err
	}
}
