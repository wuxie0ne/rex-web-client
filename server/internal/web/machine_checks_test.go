package web

import (
	"net/http"
	"sync/atomic"
	"testing"

	"github.com/google/uuid"
)

// Interrupt a check at the host boundary. Both a skipped request and a
// potentially executed request must remain reserved against a browser retry.
func TestMachineCheckInterrupted(t *testing.T) {
	for _, tc := range []struct {
		name, source, state string
		status              int
	}{
		{"pause before dispatch", "agent", "skipped", 200},
		{"pause during dispatch", "term", "unknown", 200},
		{"logout during dispatch", "term", "running", 401},
	} {
		t.Run(tc.name, func(t *testing.T) {
			id := uuid.NewString()
			source := taskTarget(tc.source)
			var calls atomic.Int32
			var fixture *taskFixture
			fixture = taskSetup(t, func(w http.ResponseWriter, r *http.Request) {
				if calls.Add(1) != 1 {
					t.Error("unexpected follow-up request")
					w.WriteHeader(500)
					return
				}
				if fixture.store.snapshot().Checks[id]["state"] != "starting" {
					t.Error("host contacted before reservation")
				}
				if tc.status == 401 {
					fixture.authFixture.call(t, "POST", localTestOrigin+"/api/logout", localTestOrigin, fixture.cookie, "", 204)
				} else {
					registry := fixture.store.hosts
					registry.mu.Lock()
					old := registry.endpoints["studio"]
					next := newEndpoint(old.Origin, "", "", "")
					registry.endpoints["studio"] = next
					registry.mu.Unlock()
					t.Cleanup(next.Close)
					// Allow the in-flight reply to arrive after replacement.
				}
				if tc.source == "agent" {
					if r.Method != "GET" || r.URL.Path != "/v1/agents" {
						t.Error("expected source lookup")
					}
					writeJSON(w, 200, object{"agents": []object{{"id": source["block_id"]}}})
					return
				}
				if r.Method != "POST" || r.URL.Path != "/v1/terminals" {
					t.Error("expected terminal creation")
				}
				writeJSON(w, 200, object{"id": uuid.NewString(), "label": "check-" + id[:8]})
			})
			entry := taskInput()
			entry["targets"] = []any{source}
			fixture.post(t, "", entry, 200)
			path := "/" + str(entry["id"]) + "/checks"
			run := object{"action": "run", "id": id, "version": 1, "name": "Test", "command": "true", "cwd": "/work", "source": source, "remember": false}
			fixture.post(t, path, run, tc.status)
			saved := fixture.store.snapshot().Checks[id]
			if saved["state"] != tc.state || (saved["target"] != nil) != (tc.state == "running") {
				t.Fatalf("unexpected receipt state %v", saved["state"])
			}
			if tc.status == 200 {
				fixture.post(t, path, run, 409)
			}
			if calls.Load() != 1 {
				t.Fatal("unexpected number of host operations")
			}
		})
	}
}
