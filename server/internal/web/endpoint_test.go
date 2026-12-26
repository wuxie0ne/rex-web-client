package web

import (
	"context"
	"encoding/json"
	"errors"
	"net"
	"net/http"
	"os"
	"path/filepath"
	"strings"
	"sync/atomic"
	"testing"
	"time"

	"ade/server/internal/host"
	"github.com/coder/websocket"
	"github.com/google/uuid"
)

func hostFixtureInfo(id string) host.Info {
	return host.Info{Protocol: host.Protocol, HostID: id, Instance: uuid.NewString(), Arch: "test", Version: "1", Capabilities: []string{"files", "snapshot", "git", "local_input", "acp", "review_checks", "diagnostics"}}
}

func listenFixture(t *testing.T, path string, handler http.Handler) *atomic.Int32 {
	t.Helper()
	ln, err := net.Listen("unix", path)
	if err != nil {
		t.Fatal(err)
	}
	ln.(*net.UnixListener).SetUnlinkOnClose(false)
	var connections atomic.Int32
	srv := &http.Server{Handler: handler, ConnState: func(_ net.Conn, state http.ConnState) {
		if state == http.StateNew {
			connections.Add(1)
		}
	}}
	go srv.Serve(ln)
	t.Cleanup(func() { srv.Close(); ln.Close() })
	return &connections
}

func TestEndpointLease(t *testing.T) {
	dir := t.TempDir()
	sock := filepath.Join(dir, "host.sock")
	key := filepath.Join(dir, "key")
	writeKey := func(raw string) {
		t.Helper()
		if err := os.WriteFile(key, []byte(raw), 0600); err != nil {
			t.Fatal(err)
		}
	}
	writeKey(strings.Repeat("a", 32))
	reg, err := NewRegistry(dir, HostConfigs{"H": {Socket: sock, TokenFile: key}}, nil)
	if err != nil {
		t.Fatal(err)
	}
	defer reg.Close()
	ep := reg.Endpoint("H")
	id := uuid.NewString()
	var checks, calls atomic.Int32
	var incompatible atomic.Bool
	handler := func(identity string) http.HandlerFunc {
		return func(w http.ResponseWriter, r *http.Request) {
			if r.Header.Get("Authorization") != "Bearer "+strings.Repeat("a", 32) {
				w.WriteHeader(401)
				return
			}
			if r.Header.Get("Accept-Encoding") != "identity" {
				t.Error("Unix request asked for compression")
			}
			if r.URL.Path == "/v1/info" {
				checks.Add(1)
				info := hostFixtureInfo(identity)
				if incompatible.Load() {
					info.Protocol++
				}
				writeJSON(w, 200, info)
				return
			}
			if r.Header.Get("X-ADE-Host") != identity {
				t.Error("operation missing its identity")
			}
			calls.Add(1)
			switch r.URL.Path {
			case "/v1/terminals":
				writeJSON(w, 200, object{"version": "test", "terminals": []any{}})
			case "/v1/terminals/events":
				ws, err := websocket.Accept(w, r, nil)
				if err == nil {
					defer ws.CloseNow()
					ws.Read(r.Context())
				}
			case "/v1/redirect":
				http.Redirect(w, r, "/v1/terminals", 302)
			case "/v1/diagnostics":
				writeJSON(w, 200, object{"memory": int64(1<<54 + 1)})
			default:
				writeJSON(w, 410, object{"error": "gone"})
			}
		}
	}
	listenFixture(t, sock, handler(id))
	ctx := t.Context()
	result, err := reg.Check(ctx, "H")
	if err != nil || result["count"] != 0 || checks.Load() != 1 || calls.Load() != 2 {
		t.Fatal("failed shared handshake", err)
	}
	if result["metrics"].(object)["memory"] != json.Number("18014398509481985") {
		t.Fatal("lost integer precision")
	}
	writeKey(strings.Repeat("b", 32))
	if _, err := ep.Request(ctx, "terminals", nil, nil); !errors.Is(err, ErrCredentials) {
		t.Fatal("stale token")
	}
	if _, err := ep.Stream(ctx, "events", false); !errors.Is(err, ErrCredentials) {
		t.Fatal("missing credential status")
	}
	writeKey(strings.Repeat("a", 32))
	if err := os.Chmod(key, 0644); err != nil {
		t.Fatal(err)
	}
	if _, err := ep.Request(ctx, "terminals", nil, nil); err == nil {
		t.Fatal("accepted public credential")
	}
	if err := os.Chmod(key, 0600); err != nil {
		t.Fatal(err)
	}
	if _, err := ep.Request(ctx, "redirect", nil, nil); err == nil || calls.Load() != 3 {
		t.Fatal("followed redirect")
	}
	var fault *HostError
	if _, err := ep.Request(ctx, "missing", nil, nil); !errors.As(err, &fault) || fault.Status != 410 || fault.Code != "gone" {
		t.Fatal("lost host status")
	}
	if _, err := ep.Stream(ctx, "missing", false); !errors.As(err, &fault) || fault.Status != 410 {
		t.Fatal("lost handshake status")
	}
	incompatible.Store(true)
	if _, err := reg.Check(ctx, "H"); !errors.Is(err, ErrIncompatible) {
		t.Fatal("accepted bad refresh")
	}
	if _, err := ep.Request(ctx, "terminals", object{}, nil); !errors.Is(err, ErrIncompatible) {
		t.Fatal("used stale identity after bad refresh")
	}
	incompatible.Store(false)
	ws, err := ep.Stream(ctx, "terminals/events", false)
	if err != nil {
		t.Fatal(err)
	}
	defer ws.CloseNow()
	// Replace a live listener, leaving the old server's pooled connections open.
	before := calls.Load()
	if err = os.Remove(sock); err != nil {
		t.Fatal(err)
	}
	listenFixture(t, sock, handler(uuid.NewString()))
	if _, err := ep.Request(ctx, "terminals", object{}, nil); !errors.Is(err, ErrIncompatible) || calls.Load() != before {
		t.Fatal("operation reached a different identity")
	}
	wait, cancel := context.WithTimeout(ctx, 2*time.Second)
	defer cancel()
	if _, _, err := ws.Read(wait); err == nil || wait.Err() != nil {
		t.Fatal("old WebSocket survived listener replacement")
	}
	if idOnDisk, err := os.ReadFile(ep.identity); err != nil || string(idOnDisk) != id {
		t.Fatal("changed saved identity")
	}
}

func TestEndpointWaitingRequestCancellation(t *testing.T) {
	sock := filepath.Join(t.TempDir(), "host.sock")
	entered := make(chan struct{})
	listenFixture(t, sock, http.HandlerFunc(func(_ http.ResponseWriter, r *http.Request) {
		close(entered)
		<-r.Context().Done()
	}))
	ep := newEndpoint("http://localhost", sock, "", "")
	defer ep.Close()
	first := make(chan error, 1)
	go func() {
		_, err := ep.Request(t.Context(), "terminals", nil, nil)
		first <- err
	}()
	select {
	case <-entered:
	case err := <-first:
		t.Fatal("handshake stopped early", err)
	case <-time.After(time.Second):
		t.Fatal("handshake never started")
	}
	ctx, cancel := context.WithTimeout(t.Context(), 10*time.Millisecond)
	defer cancel()
	waiting := make(chan error, 1)
	go func() {
		_, err := ep.Request(ctx, "terminals", nil, nil)
		waiting <- err
	}()
	select {
	case err := <-waiting:
		if !errors.Is(err, context.DeadlineExceeded) {
			t.Fatal("unexpected waiting request error", err)
		}
	case <-time.After(time.Second):
		t.Fatal("waiting request stuck behind blocked handshake")
	}
	ep.Close()
	select {
	case err := <-first:
		if err == nil {
			t.Fatal("successful handshake after closing endpoint")
		}
	case <-time.After(time.Second):
		t.Fatal("closing endpoint failed to retire handshake")
	}
}

func TestEndpointRebindAndLostReply(t *testing.T) {
	sock := filepath.Join(t.TempDir(), "host.sock")
	id := uuid.NewString()
	ep := newEndpoint("http://localhost", sock, "", "")
	defer ep.Close()
	var commands atomic.Int32
	listen := func(instance string) *atomic.Int32 {
		info := hostFixtureInfo(id)
		return listenFixture(t, sock, http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			switch {
			case r.URL.Path == "/v1/info":
				writeJSON(w, 200, info)
			case r.Method == "POST":
				commands.Add(1)
				panic(http.ErrAbortHandler) // Commit without sending a reply.
			default:
				writeJSON(w, 200, object{"instance": instance})
			}
		}))
	}
	for _, instance := range []string{"first", "replacement"} {
		connections := listen(instance)
		for range 2 {
			data, err := ep.Request(t.Context(), "agents", nil, nil)
			if err != nil || data["instance"] != instance {
				t.Fatal("stale listener", err)
			}
		}
		if connections.Load() != 1 {
			t.Fatal("no connection reuse")
		}
		if instance == "first" {
			if err := os.Remove(sock); err != nil {
				t.Fatal(err)
			}
		}
	}
	_, err := ep.Request(t.Context(), "terminals", object{"action": "create"}, nil)
	if err == nil || commands.Load() != 1 {
		t.Fatal("expected a single unacknowledged command")
	}
}
