package web

import (
	"compress/gzip"
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"reflect"
	"strconv"
	"strings"
	"testing"

	"github.com/coder/websocket"
	"github.com/google/uuid"
)

func TestRelayStatusProjection(t *testing.T) {
	root := object{"state": "working", "app": "demo", "progress": json.Number("0")}
	row := object{"status": root}
	want := []object{{"id": "", "state": "working", "app": "demo", "effective_app": "demo", "progress": 0}}
	if got := programRecords(row); !reflect.DeepEqual(got, want) {
		t.Fatalf("unexpected root record %v", got)
	}
	row["status"] = nil
	if len(programRecords(row)) != 0 {
		t.Fatal("clearing status retained a root record")
	}

	raw := object{"state": "blocked", "id": "spoof", "app": "invalid name", "effective_app": "fake",
		"kind": "permission", "title": "<b>Build</b>\u202e", "msg": "hidden\x00", "progress": true,
		"permissions": []object{{"id": "approve"}}, "argv": []string{"private"}}
	row["records"] = object{"valid": raw, "bad//key": raw, strings.Repeat("a", 33): raw, strings.Repeat("a/", 8) + "a": raw,
		"broken": []any{}, "other": object{"state": "review"}}
	want = []object{{"id": "valid", "state": "blocked", "kind": "permission", "title": "<b>Build</b>"}}
	if got := programRecords(row); !reflect.DeepEqual(got, want) {
		t.Fatalf("unsafe terminal records %v", got)
	}

	children := object{}
	for i := range 300 {
		children[strconv.Itoa(i)] = object{"state": "done", "msg": strings.Repeat("审", 683), "title": strings.Repeat("检", 65), "kind": "permission", "progress": 100.0}
	}
	got := programRecords(object{"status": object{"state": "idle"}, "records": children})
	if len(got) != 256 || !reflect.DeepEqual(got[1], object{"id": "0", "state": "done"}) {
		t.Fatal("missing record or field limits")
	}
}

func TestRelayEventsMatchIndependentViews(t *testing.T) {
	routes := http.NewServeMux()
	rows := []object{
		{"id": uuid.NewString(), "label": "A", "program": "shell"},
		{"id": uuid.NewString(), "label": "B", "program": "vim", "title": "editor", "status": object{"state": "working", "msg": "details"}},
	}
	snapshot := object{"terminals": rows, "version": "test"}
	routes.HandleFunc("GET /v1/terminals", func(w http.ResponseWriter, r *http.Request) { writeJSON(w, 200, snapshot) })
	routes.HandleFunc("GET /v1/terminals/events", func(w http.ResponseWriter, r *http.Request) {
		c, err := websocket.Accept(w, r, nil)
		if err != nil {
			return
		}
		defer c.CloseNow()
		_ = socketJSON(r.Context(), c, object{"terminals": []object{}, "version": "old"})
		_ = socketJSON(r.Context(), c, snapshot)
		_, _, _ = c.Read(r.Context())
	})
	f, cookie := relayFixture(t, routes)
	ctx, dial := relayDial(t, f, cookie)
	first := dial("events")
	read := func(c *websocket.Conn) object {
		t.Helper()
		_, b, err := c.Read(ctx)
		var data object
		if err != nil || json.Unmarshal(b, &data) != nil {
			t.Fatalf("invalid event %v", err)
		}
		return data
	}
	latest := read(first)
	if latest["version"] == "old" {
		latest = read(first)
	}
	if latest["version"] != "test" || !reflect.DeepEqual(read(dial("events")), latest) {
		t.Fatal("late listener did not start at latest state")
	}
	tree := f.call(t, "GET", localTestOrigin+"/api/studio/sessions", "", cookie, "", 200)
	overview := f.call(t, "GET", localTestOrigin+"/api/studio/overview", "", cookie, "", 200)
	var sidebar []any
	var combined object
	if json.Unmarshal(tree.Body.Bytes(), &sidebar) != nil || json.Unmarshal(overview.Body.Bytes(), &combined) != nil {
		t.Fatal("invalid views")
	}
	if strings.Contains(tree.Body.String(), "details") || !strings.Contains(overview.Body.String(), "details") {
		t.Fatal("status data must be exclusive to overview")
	}
	delete(combined, "label")
	if _, exists := combined["tree"]; exists {
		t.Fatal("overview included tree")
	}
	combined["tree"] = sidebar
	if !reflect.DeepEqual(combined, latest) {
		t.Fatal("HTTP views and live feed disagree")
	}
}

func TestRelayEventCredentials(t *testing.T) {
	routes := http.NewServeMux()
	routes.HandleFunc("GET /v1/terminals/events", func(w http.ResponseWriter, r *http.Request) { w.WriteHeader(401) })
	f, cookie := relayFixture(t, routes)
	ctx, dial := relayDial(t, f, cookie)
	if _, _, err := dial("events").Read(ctx); websocket.CloseStatus(err) != 4403 {
		t.Fatalf("missing credentials close code: %v", err)
	}
}

// A session mutation must retain its original host registration while the
// client is still sending the request body.
func TestRelayReplacementDuringOperation(t *testing.T) {
	f := testAuth(t)
	cookie := f.signIn(t, localTestOrigin, f.code())
	old := newEndpoint("http://localhost", t.TempDir()+"/unused", "", "")
	defer old.Close()
	next := newEndpoint("http://localhost", t.TempDir()+"/new", "", "")
	defer next.Close()
	registry := &Registry{endpoints: map[string]*Endpoint{"studio": old}}
	registerRelay(f.mux, registry, nil)
	request := httptest.NewRequest("POST", localTestOrigin+"/api/studio/sessions", nil)
	request.Header.Set("Cookie", cookie)
	request.Header.Set("Origin", localTestOrigin)
	request.Body = io.NopCloser(io.MultiReader(strings.NewReader(`{"action":"create"}`), replaceOnRead(func() {
		registry.endpoints["studio"] = next
		old.Close()
	})))
	w := httptest.NewRecorder()
	f.guard(f.mux).ServeHTTP(w, request)
	if w.Code != 410 || w.Body.String() != "portico.config_changed" {
		t.Fatalf("host changed during body read: %d", w.Code)
	}
}

type replaceOnRead func()

func (replace replaceOnRead) Read([]byte) (int, error) { replace(); return 0, io.EOF }

func TestRelayMetadataLimits(t *testing.T) {
	routes := http.NewServeMux()
	routes.HandleFunc("POST /v1/files/git-diff", func(w http.ResponseWriter, r *http.Request) {
		raw, err := io.ReadAll(r.Body)
		if err != nil || string(raw) != "你好, Git" || r.Header.Get("Content-Type") != "application/octet-stream" {
			t.Error("rewrote literal diff input")
		}
		w.Header().Set("Content-Type", "application/json")
		w.Header().Set("Content-Encoding", "gzip")
		z, _ := gzip.NewWriterLevel(w, gzip.BestSpeed)
		defer z.Close()
		_, _ = io.WriteString(z, `{"diff":"`)
		if r.URL.Query().Has("large") {
			chunk := []byte(strings.Repeat("a", 64<<10))
			for range 256 {
				if _, err := z.Write(chunk); err != nil {
					return
				}
			}
		}
		_, _ = io.WriteString(z, `"}`)
	})
	f, cookie := relayFixture(t, routes)
	const diff = localTestOrigin + "/api/studio/files/git-diff"
	response := f.call(t, "POST", diff, localTestOrigin, cookie, "你好, Git", 200)
	if response.Body.String() != `{"diff":""}` {
		t.Fatal("compressed metadata not decoded")
	}
	f.call(t, "POST", diff+"?large=1", localTestOrigin, cookie, "你好, Git", 502)
}

func TestRelayNoLegacyFileFallback(t *testing.T) {
	routes := http.NewServeMux()
	calls := make(chan string, 4)
	routes.HandleFunc("GET /v1/files/", func(w http.ResponseWriter, r *http.Request) {
		calls <- r.URL.Path
		if r.URL.Query().Get("path") != "/repo + 子" {
			t.Error("query path altered")
		}
		w.WriteHeader(404)
	})
	f, cookie := relayFixture(t, routes)
	for action, hostPath := range map[string]string{
		"git-files":  "git-files",
		"git-status": "commits/git-status",
		"git-diff":   "commits/git-diff",
	} {
		query := "?path=/repo+%2B+%E5%AD%90"
		if action != "git-files" {
			query += "&head=" + strings.Repeat("a", 40) + "&base=" + strings.Repeat("b", 40)
		}
		if action == "git-diff" {
			query += "&file=app.py"
		}
		f.call(t, "GET", localTestOrigin+"/api/studio/files/"+action+query, "", cookie, "", 404)
		if len(calls) != 1 || <-calls != "/v1/files/"+hostPath {
			t.Fatalf("unsafe fallback for %s", action)
		}
	}
}

func TestRelayDiscardPendingPreview(t *testing.T) {
	for _, reason := range []string{"logout", "disable"} {
		t.Run(reason, func(t *testing.T) {
			f := testAuth(t)
			cookie := f.signIn(t, localTestOrigin, f.code())
			dir := t.TempDir()
			sock := dir + "/host.sock"
			ep := newEndpoint("http://localhost", sock, "", dir+"/identity")
			defer ep.Close()
			registry := &Registry{endpoints: map[string]*Endpoint{"studio": ep}}
			registerRelay(f.mux, registry, nil)
			routes := http.NewServeMux()
			info := hostFixtureInfo(uuid.NewString())
			routes.HandleFunc("GET /v1/info", func(w http.ResponseWriter, r *http.Request) { writeJSON(w, 200, info) })
			routes.HandleFunc("GET /v1/files/preview", func(w http.ResponseWriter, r *http.Request) {
				w.Header().Set("Content-Type", "application/json")
				_, _ = io.WriteString(w, `{"text":"first`)
				_ = http.NewResponseController(w).Flush()
				if reason == "logout" {
					r := httptest.NewRequest("POST", localTestOrigin+"/api/logout", nil)
					r.Header.Set("Cookie", cookie)
					r.Header.Set("Origin", localTestOrigin)
					f.guard(f.mux).ServeHTTP(httptest.NewRecorder(), r)
				} else {
					registry.mu.Lock()
					delete(registry.endpoints, "studio")
					registry.mu.Unlock()
					ep.Close()
				}
				_, _ = io.WriteString(w, `second"}`)
			})
			listenFixture(t, sock, routes)
			expected := map[string]int{"logout": 401, "disable": 410}[reason]
			w := f.call(t, "GET", localTestOrigin+"/api/studio/files/preview", "", cookie, "", expected)
			if strings.Contains(w.Body.String(), "first") || strings.Contains(w.Body.String(), "second") {
				t.Fatal("leaked preview after revocation")
			}
		})
	}
}
