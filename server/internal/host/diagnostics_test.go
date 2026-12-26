package host

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestDiagnosticCPU(t *testing.T) {
	a := readTicks(strings.NewReader("cpu 10 2 3 60 4 2 3 1 5 1\ncpu0 1 2 3"))
	b := readTicks(strings.NewReader("cpu 10 2 5 65 5 2 4 2 6 2"))
	if p := cpuPercent(a, b); p == nil || *p != 40 {
		t.Fatal("expected 40% CPU excluding iowait and guest duplicates", a, b)
	}
	for _, bad := range []ticks{a, {}, {a.total + 1, a.idle - 1}, {a.total + 1, a.idle + 2}, readTicks(strings.NewReader("cpu0 10 2 5 65 5 2 4 2"))} {
		if cpuPercent(a, bad) != nil {
			t.Fatalf("invalid sample accepted: %+v", bad)
		}
	}
}

func TestDiagnosticMemory(t *testing.T) {
	var m measurements
	m.memory(strings.NewReader("MemTotal: 123 kB\nMemFree: 3 kB\nMemAvailable: 23 kB\n"))
	if m.MemoryTotal == nil || m.MemoryUsed == nil || *m.MemoryTotal != 123*1024 || *m.MemoryUsed != 100*1024 {
		t.Fatal("expected memory based on MemAvailable")
	}
	for _, line := range []string{"MemFree: 2 kB", "MemAvailable: 7 kB", "MemAvailable: 2 MB", "MemAvailable: -1 kB"} {
		m = measurements{}
		m.memory(strings.NewReader("MemTotal: 5 kB\n" + line))
		if m.MemoryUsed != nil || m.MemoryTotal != nil {
			t.Fatal("invalid memory sample accepted", line)
		}
	}
}

func TestDiagnostics(t *testing.T) {
	root := t.TempDir()
	bin := filepath.Join(root, "git")
	err := os.WriteFile(bin, []byte(`#!/bin/sh
[ "$#" = 1 ] && [ "$1" = "--version" ] || exit 1
echo "git version 2.49.1 ($0)"
echo "$0" >&2
`), 0700)
	if err != nil {
		t.Fatal(err)
	}
	cfg := Config{State: root, Git: bin}
	rec := httptest.NewRecorder()
	diagnostics(cfg)(rec, httptest.NewRequest("GET", "/v1/diagnostics?git_bin=/bad&path=/bad", nil))
	if rec.Code != 200 || rec.Header().Get("Cache-Control") != "no-store" || strings.Contains(rec.Body.String(), root) {
		t.Fatal("unexpected diagnostics response")
	}
	var data map[string]any
	if err := json.Unmarshal(rec.Body.Bytes(), &data); err != nil {
		t.Fatal(err)
	}
	if len(data) != 6 || data["git_version"] != "2.49.1" {
		t.Fatal("unexpected fields or Git version")
	}
	for _, name := range []string{"memory", "disk"} {
		used, u := data[name+"_used_bytes"].(float64)
		total, v := data[name+"_total_bytes"].(float64)
		if !u || !v || total <= 0 || used < 0 || used > total {
			t.Fatalf("invalid %s measurement", name)
		}
	}
	if p, ok := data["cpu_percent"].(float64); !ok || p < 0 || p > 100 {
		t.Fatal("invalid cpu percentage")
	}

	rec = httptest.NewRecorder()
	diagnostics(Config{State: filepath.Join(root, "missing"), Git: filepath.Join(root, "missing")})(rec, httptest.NewRequest("GET", "/v1/diagnostics", nil))
	if err := json.Unmarshal(rec.Body.Bytes(), &data); err != nil {
		t.Fatal(err)
	}
	if rec.Code != 200 || data["git_version"] != "" || data["disk_total_bytes"] != nil || data["disk_used_bytes"] != nil || data["memory_total_bytes"] == nil || strings.Contains(rec.Body.String(), root) {
		t.Fatal("unavailable probes should be isolated")
	}

	rec = httptest.NewRecorder()
	diagnostics(cfg)(rec, httptest.NewRequest("HEAD", "/v1/diagnostics", nil))
	if rec.Code != http.StatusMethodNotAllowed {
		t.Fatal("HEAD should not trigger diagnostics")
	}
}

func TestDiagnosticsCancelled(t *testing.T) {
	ctx, cancel := context.WithCancel(t.Context())
	cancel()
	rec := httptest.NewRecorder()
	diagnostics(Config{State: t.TempDir(), Git: "git"})(rec, httptest.NewRequestWithContext(ctx, "GET", "/v1/diagnostics", nil))
	if rec.Body.Len() > 0 {
		t.Fatal("request cancelled")
	}
}
