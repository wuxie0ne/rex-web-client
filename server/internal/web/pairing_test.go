package web

import (
	"encoding/json"
	"errors"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"sync/atomic"
	"testing"

	"github.com/coder/websocket"
	"github.com/google/uuid"
)

func TestPairPolicy(t *testing.T) {
	for _, bad := range []string{"*", "https://*", "*.test", "http://*.lab.test", "*.lab.test/", "*.lab.test:*", "https://a.*.example.test", "https://*.*.test", "https://user@*.example.test", "*.example.test:65536", "https://127.0.0.1", "https://[node.test]", "https://node.test/path"} {
		if _, err := parseTargets([]string{bad}); err == nil {
			t.Errorf("accepted %s", bad)
		}
	}
	targets, err := parseTargets([]string{"*.example.test:443", "https://dev-*.other.test:8443", "https://exact.test"})
	if err != nil {
		t.Fatal(err)
	}
	for origin, want := range map[string]bool{
		"https://a.example.test": true, "https://dev-1.other.test:8443": true, "https://exact.test": true,
		"https://example.test": false, "https://a.b.example.test": false, "https://a.example.test:8443": false,
		"https://dev-.other.test:8443": false, "https://dev-1.other.test": false,
	} {
		if targets.accepts(origin) != want {
			t.Errorf("incorrect rule for %s", origin)
		}
	}
	// No real tailnet is consulted.
	dir := t.TempDir()
	t.Setenv("PATH", dir)
	if err := os.WriteFile(filepath.Join(dir, "tailscale"), []byte("#!/bin/sh\nprintf '%s' \"$PEERS\"\n"), 0700); err != nil {
		t.Fatal(err)
	}
	t.Setenv("PEERS", `{"BackendState":"Running","Peer":{"id":{"DNSName":"build.lab.ts.net."}}}`)
	ctx := t.Context()
	origin, err := resolveTarget(ctx, "BUILD", nil)
	if err != nil || origin != "https://build.lab.ts.net:8443" {
		t.Fatal("short name resolution")
	}
	for _, value := range []string{"build", "https://build.lab.ts.net:443", "https://other.lab.ts.net:8443"} {
		if ok, err := isTailPeer(ctx, value); ok || err != nil {
			t.Fatal("accepted a non-peer or wrong port")
		}
	}
	if ok, err := isTailPeer(ctx, origin); !ok || err != nil {
		t.Fatal("missing exact match")
	}
	t.Setenv("PEERS", `{"BackendState":"Running","Peer":{"a":{"DNSName":"build.lab.ts.net."},"b":{"DNSName":"build.other.ts.net."}}}`)
	if _, err = resolveTarget(ctx, "build", nil); err == nil {
		t.Fatal("accepted ambiguous short name")
	}
}

func TestPairCommitAndRollback(t *testing.T) {
	var mu sync.Mutex
	grants := map[string]bool{}
	id := uuid.NewString()
	var broken atomic.Bool
	// Exercise the exchange and rollback locally after origin admission.
	backend := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		token := strings.TrimPrefix(r.Header.Get("Authorization"), "Bearer ")
		mu.Lock()
		enabled := grants[token]
		mu.Unlock()
		if r.URL.Path != "/v1/pair" && !enabled {
			w.WriteHeader(401)
			return
		}
		switch r.URL.Path {
		case "/v1/pair":
			if r.Method == "GET" {
				writeJSON(w, 200, object{"service": "ade", "ticket": "ABCD", "origin": "http://" + r.Host})
				return
			}
			var data object
			if json.NewDecoder(r.Body).Decode(&data) != nil || len(str(data["token"])) != 43 {
				w.WriteHeader(400)
				return
			}
			mu.Lock()
			grants[str(data["token"])] = true
			mu.Unlock()
			writeJSON(w, 200, object{"paired": true})
		case "/v1/unpair":
			mu.Lock()
			delete(grants, token)
			mu.Unlock()
			writeJSON(w, 200, object{"revoked": true})
		case "/v1/info":
			writeJSON(w, 200, hostFixtureInfo(id))
		case "/v1/terminals/events":
			if broken.Load() {
				w.WriteHeader(404)
				return
			}
			ws, err := websocket.Accept(w, r, nil)
			if err != nil {
				return
			}
			defer ws.CloseNow()
			ws.Write(r.Context(), websocket.MessageText, []byte(`{"terminals":[],"version":"test"}`))
		default:
			w.WriteHeader(404)
		}
	}))
	defer backend.Close()
	dir := t.TempDir()
	m, err := NewRegistry(dir, nil, nil)
	if err != nil {
		t.Fatal(err)
	}
	defer m.Close()
	pair := func(replace string, valid func() bool) (object, error) {
		t.Helper()
		data := object{"label": "Build", "revision": m.revision}
		if replace != "" {
			data["id"] = replace
		}
		row, old, err := m.preparePair(data, backend.URL)
		if err != nil {
			return nil, err
		}
		if old != nil {
			defer old.Close()
		}
		return m.registerPair(t.Context(), row, old, "ABCD23456789JKLM", m.revision, valid)
	}
	check := func(n int) {
		t.Helper()
		mu.Lock()
		defer mu.Unlock()
		files, _ := filepath.Glob(filepath.Join(dir, "paired", "*.key"))
		if len(files) != n || len(grants) != n || len(m.rows) != n+1 {
			t.Fatal("inconsistent pairing state")
		}
	}
	valid := func() bool { return true }
	broken.Store(true)
	if _, err = pair("", valid); err == nil {
		t.Fatal("published broken stream")
	}
	check(0)
	broken.Store(false)
	calls := 0
	if _, err = pair("", func() bool { calls++; return calls == 1 }); !errors.Is(err, noLogin) {
		t.Fatal("published after logout", err)
	}
	check(0)
	if _, err = pair("", valid); err != nil {
		t.Fatal(err)
	}
	check(1)
	h := m.rows[1].id
	old := m.Endpoint(h)
	if info, err := os.Stat(old.TokenFile); err != nil || info.Mode().Perm() != 0600 {
		t.Fatal("token permissions")
	}
	data, err := pair(h, valid)
	if err != nil || data["revoked"] != true {
		t.Fatal("rotation failed", err)
	}
	check(1)
	if _, err = os.Stat(old.TokenFile); !errors.Is(err, os.ErrNotExist) {
		t.Fatal("old key remains")
	}
	if err = os.WriteFile(old.identity, []byte(uuid.NewString()), 0600); err != nil {
		t.Fatal(err)
	}
	if _, err = pair(h, valid); err == nil {
		t.Fatal("rotated onto wrong host")
	}
	check(1)
}

func TestPairPeerFallback(t *testing.T) {
	peers := map[string]tailPeer{
		"first":  {"build.lab.ts.net.", []string{"127.0.0.1", "100.63.255.255", "100.64.0.1", "fd7a:115c:a1e0::1", "::1", "::ffff:127.0.0.1"}},
		"second": {"build.other.ts.net.", []string{"100.64.0.2"}},
	}
	ips := peerIPs(peers, "build.lab.ts.net")
	if len(ips) != 2 || ips[0].String() != "100.64.0.1" || ips[1].String() != "fd7a:115c:a1e0::1" {
		t.Fatal("incorrect peer fallback")
	}
	peers["extra"] = peers["first"]
	if len(peerIPs(peers, "build.lab.ts.net")) > 0 {
		t.Fatal("ambiguous peer fallback")
	}
}
