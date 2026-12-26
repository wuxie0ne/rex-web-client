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

func TestDefaultState(t *testing.T) {
	home := t.TempDir()
	t.Setenv("HOME", home)
	c, err := Load("")
	if err != nil {
		t.Fatal(err)
	}
	if c.State != filepath.Join(home, ".local/state/portico/host") {
		t.Fatalf("unexpected default state path %q", c.State)
	}
}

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

func TestLegacyCoreNamespaceAndRelativePaths(t *testing.T) {
	env := Config{State: "/tmp/example"}.CoreEnv()
	if env[len(env)-2] != "HC_SESSION=ade-f33aa9244af53b88" {
		t.Fatal("changed legacy core name")
	}
	base := t.TempDir()
	file := filepath.Join(base, "host.json")
	if err := os.WriteFile(file, []byte(`{"state_dir":"data","hc_socket":"core.sock","agent_profiles":{"sample":["./tool"]}}`), 0600); err != nil {
		t.Fatal(err)
	}
	c, err := Load(file)
	if err != nil || c.State != filepath.Join(base, "data") || c.Socket != filepath.Join(base, "core.sock") || c.Profiles["sample"][0] != filepath.Join(base, "tool") {
		t.Fatalf("expected config-relative paths: %v", err)
	}
}
