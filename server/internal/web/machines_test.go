package web

import (
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"sync"
	"testing"
)

func TestRegistryState(t *testing.T) {
	dir := t.TempDir()
	path := filepath.Join(dir, "machines.json")
	if err := os.WriteFile(path, []byte(`{
 "Y":{"runtime":"ade","address":"https://paired.test:443","color":"slate","label":"Paired","enabled":true,"key_id":"abc123abc123abc123abc123"},
 "E":{"runtime":"ade","address":"https://disabled.test","label":"Paused","enabled":false},
 "backup":{"runtime":"archived","enabled":"legacy","url":"https://retired.test","legacy":true}
 }`), 0600); err != nil {
		t.Fatal(err)
	}
	var config HostConfigs
	if err := json.Unmarshal([]byte(`{"Z":{"socket":"/tmp/nonexistent","label":"Studio"},"A":{"url":"https://fixed.test","token_file":"~/secret.key"}}`), &config); err != nil {
		t.Fatal(err)
	}
	load := func() *Registry {
		t.Helper()
		reg, err := NewRegistry(dir, config, []string{})
		if err != nil {
			t.Fatal(err)
		}
		t.Cleanup(reg.Close)
		return reg
	}
	reg := load()
	if reg.View()["adePairing"] != false || reg.Endpoint("E") != nil || reg.Endpoint("backup") != nil {
		t.Fatal("disabled registrations exposed")
	}
	for i, name := range []string{"Z", "A", "Y", "E"} {
		if reg.rows[i].id != name {
			t.Fatal("lost sidebar order")
		}
	}
	initial := reg.Snapshot()
	if initial["Y"].Origin != "https://paired.test" || reg.rows[0].Color != "violet" {
		t.Fatal("incorrect default port or color reservation")
	}
	public, err := json.Marshal(reg.View())
	if err != nil {
		t.Fatal(err)
	}
	for _, private := range []string{"fixed.test", "secret.key", "nonexistent", "key_id", "retired.test"} {
		if strings.Contains(string(public), private) {
			t.Fatal("private data in machine view")
		}
	}
	update := func(id, action string, status int) {
		t.Helper()
		_, err := reg.update(object{"action": action, "revision": reg.revision, "id": id, "color": "rose", "icon": "chip"}, func() bool { return true })
		if status == 0 && err != nil || status != 0 && (err == nil || err.(*machineError).status != status) {
			t.Fatalf("%s: %v", action, err)
		}
	}
	update("Z", "disable", 403)
	update("Y", "appearance", 0)
	if reg.Endpoint("Y") != initial["Y"] {
		t.Fatal("appearance broke connection")
	}
	update("Y", "disable", 0)
	select {
	case <-initial["Y"].Done():
	default:
		t.Fatal("old endpoint still open")
	}
	update("Y", "enable", 0)
	if reg.Endpoint("Y") == initial["Y"] || reg.Endpoint("Y") == nil {
		t.Fatal("reused invalid lease")
	}
	if !slices.Equal(reg.rows, load().rows) {
		t.Fatal("registry failed to round trip")
	}
	raw, err := os.ReadFile(path)
	if err != nil || !strings.Contains(string(raw), `"legacy":true`) || strings.Contains(string(raw), "secret.key") {
		t.Fatal("inactive record changed or token path persisted")
	}
}

func TestRegistryConcurrentUpdate(t *testing.T) {
	reg, err := NewRegistry(t.TempDir(), nil, nil)
	if err != nil {
		t.Fatal(err)
	}
	defer reg.Close()
	initial := reg.revision
	var wg sync.WaitGroup
	out := make(chan error, 2)
	for _, label := range []string{"Server", "Other"} {
		wg.Go(func() {
			_, err := reg.update(object{"action": "rename", "id": "studio", "label": label, "revision": initial}, func() bool { return true })
			out <- err
		})
	}
	wg.Wait()
	first, second := <-out, <-out
	if !(first == nil && errors.Is(second, configChanged) || second == nil && errors.Is(first, configChanged)) {
		t.Fatal("expected one stale update")
	}
	revision := reg.revision
	change := object{"action": "rename", "id": "studio", "label": "Bad", "revision": revision}
	if _, err = reg.update(change, func() bool { return false }); err != noLogin {
		t.Fatal("expired login")
	}
	path := filepath.Join(reg.dir, "machines.json")
	if err = os.Remove(path); err != nil {
		t.Fatal(err)
	}
	if err = os.Mkdir(path, 0700); err != nil {
		t.Fatal(err)
	}
	if _, err = reg.update(change, func() bool { return true }); err == nil || revision != reg.revision || reg.Label("studio") == "Bad" {
		t.Fatal("failed write changed the in-memory registry")
	}
}

func TestRegistryInvalidSettings(t *testing.T) {
	for _, settings := range []HostConfig{
		{Socket: "relative"}, {Socket: "/absolute", URL: "https://remote.test"},
		{URL: "https://remote.test"}, {URL: "http://remote.test", TokenFile: "secret"},
		{URL: "https://remote.test/path", TokenFile: "secret"}, {Socket: "/absolute", Label: "\x01"},
	} {
		if _, err := NewRegistry(t.TempDir(), HostConfigs{"A": settings}, nil); err == nil {
			t.Fatal("invalid connection was accepted")
		}
	}
	var cfg HostConfigs
	for _, bad := range []string{`{"A":{"socket":"/ok","unknown":"bad"}}`, `{"A":{"socket":"/ok"},"A":{"socket":"/ok"}}`, `{"B":{"socket":"/ok","url":null}}`, `{"A":{"socket":"/ok","socket":"/other"}}`} {
		if json.Unmarshal([]byte(bad), &cfg) == nil {
			t.Fatal("accepted invalid settings")
		}
	}
}
