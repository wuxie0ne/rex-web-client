package web

import (
	"bytes"
	"encoding/json"
	"io"
	"maps"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"reflect"
	"slices"
	"strings"
	"sync/atomic"
	"testing"
	"time"

	"ade/server/internal/host"
	"github.com/google/uuid"
)

type taskFixture struct {
	authFixture
	cookie string
	store  *Tasks
}

func taskSetup(t *testing.T, handle http.HandlerFunc) *taskFixture {
	t.Helper()
	upstream := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path == "/v1/info" {
			writeJSON(w, 200, host.Info{HostID: uuid.NewString(), Instance: uuid.NewString(), Protocol: host.Protocol, Version: "fixture", Arch: "test", Capabilities: []string{"local_input", "files", "snapshot", "git", "acp", "review_checks"}})
			return
		}
		if handle == nil {
			t.Error("unexpected host request")
			w.WriteHeader(500)
			return
		}
		handle(w, r)
	}))
	t.Cleanup(upstream.Close)
	ep := newEndpoint(upstream.URL, "", "", "")
	t.Cleanup(ep.Close)
	store, err := newTasks(filepath.Join(t.TempDir(), "tasks.json"), &Registry{endpoints: map[string]*Endpoint{"studio": ep}})
	if err != nil {
		t.Fatal(err)
	}
	auth := testAuth(t)
	store.register(auth.mux)
	return &taskFixture{auth, auth.signIn(t, localTestOrigin, auth.code()), store}
}

func (f *taskFixture) send(path string, body object) *httptest.ResponseRecorder {
	raw, _ := json.Marshal(body)
	return f.sendBody(path, bytes.NewReader(raw))
}

func (f *taskFixture) sendBody(path string, body io.Reader) *httptest.ResponseRecorder {
	r := httptest.NewRequest("POST", localTestOrigin+"/api/tasks"+path, body)
	r.Header.Set("Origin", localTestOrigin)
	r.Header.Set("Cookie", f.cookie)
	w := httptest.NewRecorder()
	f.guard(f.mux).ServeHTTP(w, r)
	return w
}

func (f *taskFixture) post(t *testing.T, path string, data object, status int) object {
	t.Helper()
	w := f.send(path, data)
	return taskResponse(t, w, status)
}

func taskResponse(t *testing.T, w *httptest.ResponseRecorder, status int) object {
	t.Helper()
	if w.Code != status {
		t.Fatalf("got HTTP %d, want %d", w.Code, status)
	}
	var result object
	if status == 200 && decodeJSON(w.Body.Bytes(), &result) != nil {
		t.Fatal("invalid response")
	}
	return result
}

func taskInput() object {
	return object{"id": uuid.NewString(), "title": "Test", "version": 0, "goal": "Read output", "targets": []any{}, "stage": "active", "archived": false}
}

func taskTarget(prefix string) object {
	id := uuid.NewString()
	return object{"host": "studio", "session_id": prefix + ":" + id, "block_id": id, "label": "Test"}
}

func TestTaskVersionsAndReferences(t *testing.T) {
	f := taskSetup(t, nil)
	entry := taskInput()
	id := str(entry["id"])
	ref := taskTarget("term")
	entry["targets"] = []any{ref}
	for _, bad := range []object{{"version": false}, {"version": json.Number("0.0")}, {"title": " "}, {"title": "a\nb"}, {"goal": strings.Repeat("x", 8001)}, {"extra": 1}, {"targets": []any{ref, ref}}, {"stage": "unknown"}} {
		data := maps.Clone(entry)
		maps.Copy(data, bad)
		f.post(t, "", data, 400)
	}
	got := make(chan int, 2)
	for range 2 {
		go func() { got <- f.send("", entry).Code }()
	}
	codes := []int{<-got, <-got}
	slices.Sort(codes)
	if !slices.Equal(codes, []int{200, 409}) {
		t.Fatalf("concurrent saves: %v", codes)
	}
	other := taskInput()
	other["targets"] = []any{ref}
	f.post(t, "", other, 409)
	path := "/" + id + "/references"
	src := object{"kind": "diff", "path": "/work", "file": "src/app.go", "host": "studio", "base": strings.Repeat("a", 40), "head": strings.Repeat("b", 40)}
	add := object{"id": uuid.NewString(), "version": 1, "action": "add", "format": "diff", "digest": strings.Repeat("a", 64), "source": src, "partial": false}
	for _, bad := range []string{"../file", "/tmp/file", ".git/config", "file//name"} {
		changed := maps.Clone(src)
		changed["file"] = bad
		body := maps.Clone(add)
		body["source"] = changed
		f.post(t, path, body, 400)
	}
	saved := f.post(t, path, add, 200)
	refs := taskList(saved["references"])
	if len(refs) != 1 || !reflect.DeepEqual(taskObject(refs[0])["source"], src) {
		t.Fatal("response lost commit comparison")
	}
	add["version"] = 2
	f.post(t, path, add, 409)
	entry["archived"], entry["version"] = true, 2
	f.post(t, "", entry, 200)
	f.post(t, "", other, 200)
	doc := f.store.snapshot()
	if len(taskList(doc.Tasks[id]["references"])) != 1 || doc.Revision != 4 {
		t.Fatal("metadata lost")
	}
	f.post(t, path, object{"action": "remove", "id": add["id"], "version": 3}, 200)
	if info, err := os.Stat(f.store.path); err != nil || info.Mode().Perm()&0077 != 0 {
		t.Fatal("state file permissions")
	}
	if rev, _ := f.store.changes.watch(); rev != 5 {
		t.Fatal("wrong final revision")
	}
}

func TestTaskLaunchArgs(t *testing.T) {
	for _, input := range []string{"", "''", "-flag", "echo\nhello", "x 'oops", "x \\", "x " + strings.Repeat("a ", 128)} {
		if _, err := launchArgs(input); err == nil {
			t.Fatalf("accepted invalid argv %q", input)
		}
	}
	args, err := launchArgs(`run --flag 'two words' one\ two "" '$(pwd)' "a\b" "a\"b" abc'de'`)
	expected := []string{"run", "--flag", "two words", "one two", "", "$(pwd)", `a\b`, `a"b`, "abcde"}
	if err != nil || !slices.Equal(args, expected) {
		t.Fatalf("arguments: %q", args)
	}
}

func TestTaskLaunchReservationSurvivesLostReply(t *testing.T) {
	seen, release := make(chan struct{}), make(chan struct{})
	var calls atomic.Int32
	f := taskSetup(t, func(w http.ResponseWriter, r *http.Request) {
		var data object
		if r.URL.Path != "/v1/terminals" || readJSON(r, 65536, &data) != nil ||
			!reflect.DeepEqual(data["argv"], []any{"tool", "private argument"}) {
			t.Error("wrong terminal request")
		}
		if calls.Add(1) == 1 {
			close(seen)
			<-release
		}
		w.WriteHeader(502)
	})
	defer close(release)
	entry := taskInput()
	entry["launch"] = object{"program": "custom", "command": "tool 'private argument'", "host": "studio", "cwd": "/work"}
	result := make(chan *httptest.ResponseRecorder, 1)
	go func() { result <- f.send("", entry) }()
	select {
	case <-seen:
	case <-time.After(3 * time.Second):
		t.Fatal("missing request")
	}
	f.post(t, "", entry, 409)
	// The upstream is still blocked. A separate task can commit immediately.
	f.post(t, "", taskInput(), 200)
	reopened, err := newTasks(f.store.path, f.store.hosts)
	if err != nil {
		t.Fatal(err)
	}
	before := taskObject(taskList(reopened.doc.Tasks[str(entry["id"])]["launches"])[0])
	if before["state"] != "unknown" {
		t.Fatal("restart must not retry")
	}
	release <- struct{}{}
	saved := taskResponse(t, <-result, 200)
	if !reflect.DeepEqual(taskList(saved["launches"])[0], before) || taskInt(saved["version"]) != 2 {
		t.Fatal("missing launch receipt")
	}
	f.post(t, "", entry, 409)
	raw, _ := os.ReadFile(f.store.path)
	if calls.Load() != 1 || bytes.Contains(raw, []byte("private argument")) {
		t.Fatal("repeated launch or saved private arguments")
	}
}

func TestTaskLostAgentReplyLookupOnly(t *testing.T) {
	agent := uuid.NewString()
	var starts atomic.Int32
	f := taskSetup(t, func(w http.ResponseWriter, r *http.Request) {
		if r.Method == "GET" {
			writeJSON(w, 200, object{"profiles": []string{"test"}})
			return
		}
		var data object
		if readJSON(r, 65536, &data) != nil {
			t.Error("bad request")
		}
		switch data["action"] {
		case "create":
			starts.Add(1)
			w.WriteHeader(503)
		case "lookup_start":
			writeJSON(w, 200, object{"id": agent, "name": "Test"})
		default:
			t.Error("unexpected action")
		}
	})
	entry := taskInput()
	entry["launch"] = object{"program": "acp", "profile": "test", "host": "studio", "cwd": "/work"}
	first := f.post(t, "", entry, 200)
	id := str(first["id"])
	launch := taskObject(taskList(first["launches"])[0])
	if launch["state"] != "unknown" || launch["key"] != id+"-1" {
		t.Fatal("lost receipt")
	}
	body := object{"key": launch["key"], "version": 2}
	path := "/" + id + "/recover"
	recovered := f.post(t, path, body, 200)
	f.post(t, path, body, 409)
	if starts.Load() != 1 || taskObject(taskList(recovered["targets"])[0])["block_id"] != agent {
		t.Fatal("incorrect recovery")
	}
}

func TestTaskCheckReceiptAndObservation(t *testing.T) {
	source := taskTarget("term")
	id := uuid.NewString()
	target := uuid.NewString()
	cwd := "/work/$dir's space"
	name := "check-" + id[:8]
	command := "echo private"
	var launches atomic.Int32
	f := taskSetup(t, func(w http.ResponseWriter, r *http.Request) {
		row := object{"id": target, "label": name, "exit_code": nil, "live": true}
		if r.Method == "GET" {
			writeJSON(w, 200, object{"terminals": []object{row}})
			return
		}
		launches.Add(1)
		var data object
		if readJSON(r, 65536, &data) != nil || data["source"] != source["block_id"] {
			t.Error("wrong source")
		}
		args := taskList(data["argv"])
		if len(args) != 6 || args[4] != cwd || args[5] != command || strings.Contains(str(args[2]), cwd) {
			t.Error("cwd or command not passed literally")
		}
		writeJSON(w, 200, row)
	})
	entry := taskInput()
	entry["targets"] = []any{source}
	f.post(t, "", entry, 200)
	path := "/" + str(entry["id"]) + "/checks"
	run := object{"action": "run", "id": id, "version": 1, "name": "Test", "command": command, "cwd": cwd, "source": source, "remember": false}
	before := f.store.tracked("studio")
	saved := f.post(t, path, run, 200)
	if saved["state"] != "running" {
		t.Fatal("check not running")
	}
	run["id"] = uuid.NewString()
	f.post(t, path, run, 409)
	// A slow overview and a queued event can both predate the new terminal.
	if err := f.store.observe(before, nil, true); err != nil {
		t.Fatal(err)
	}
	hosts := f.store.hosts
	h := browserHost{&relayRoutes{hosts: hosts, tasks: f.store}, hosts.Endpoint("studio"), "studio"}
	stale := object{"terminals": []any{}}
	snapshot, err := h.snapshot(t.Context(), stale, false)
	if err != nil || len(snapshot["blocks"].([]object)) != 1 || f.store.snapshot().Checks[id]["state"] != "running" {
		t.Fatal("lost active check after stale snapshot", err)
	}
	tracked := f.store.tracked("studio")
	if len(tracked) != 1 || len(f.store.tracked("other")) != 0 {
		t.Fatal("tracked wrong host")
	}
	if err := f.store.observe(tracked, nil, false); err != nil {
		t.Fatal(err)
	}
	block := taskObject(saved["target"])
	for _, code := range []int{17, 0} {
		block["exit_code"] = code
		if err := f.store.observe(tracked, []object{block}, true); err != nil {
			t.Fatal(err)
		}
	}
	final := f.store.snapshot().Checks[id]
	if final["state"] != "failed" || final["exit_code"] != 17 || launches.Load() != 1 {
		t.Fatal("stale observation or duplicate launch")
	}
	raw, _ := os.ReadFile(f.store.path)
	if bytes.Contains(raw, []byte(command)) {
		t.Fatal("saved private command")
	}
}

func TestTaskReviewedCheckIsBoundToLead(t *testing.T) {
	source := taskTarget("agent")
	runID, terminalID := uuid.NewString(), uuid.NewString()
	base, head := strings.Repeat("a", 40), strings.Repeat("b", 40)
	var launches atomic.Int32
	f := taskSetup(t, func(w http.ResponseWriter, r *http.Request) {
		var data object
		if r.URL.Path != "/v1/review-checks" || readJSON(r, 65536, &data) != nil || data["agent"] != source["block_id"] {
			t.Error("wrong review request")
		}
		switch data["action"] {
		case "run":
			launches.Add(1)
			w.WriteHeader(502)
		case "lookup":
			if data["argv"] != nil {
				t.Error("replayed command")
			}
			writeJSON(w, 200, object{"run": runID, "terminal": object{"id": terminalID, "label": "check-" + runID[:8], "exit_code": 0}})
		case "inspect_record":
			writeJSON(w, 200, object{"run": runID, "source": "ready", "checkout": "ready", "head": base})
		default:
			t.Error("unexpected action")
		}
	})
	entry := taskInput()
	entry["targets"] = []any{source}
	f.post(t, "", entry, 200)
	path := "/" + str(entry["id"]) + "/checks"
	review := object{"source": "/work", "base": base, "head": head, "turn": 1, "reports": []string{strings.Repeat("c", 32)}, "create": false}
	run := object{"id": runID, "action": "run_review", "source": source, "version": 1, "name": "Test", "command": "true", "remember": true, "cwd": "/work", "review": review}
	if f.post(t, path, run, 200)["state"] != "unknown" {
		t.Fatal("lost receipt must remain unknown")
	}
	request := object{"action": "recover", "id": runID}
	if f.post(t, path, request, 200)["state"] != "passed" || launches.Load() != 1 {
		t.Fatal("bad review recovery")
	}
	request["action"] = "inspect_record"
	if f.post(t, path, request, 200)["reason"] != "review_unavailable" {
		t.Fatal("unexpected replacement revision")
	}
	if _, status := f.store.evidence("studio", uuid.NewString(), runID); status != 409 {
		t.Fatal("accepted wrong lead")
	}
	proof, status := f.store.evidence("studio", str(source["block_id"]), runID)
	if status != 200 || proof["head"] != head || proof["command"] != nil {
		t.Fatal("bad evidence")
	}
	entry["version"], entry["archived"] = 1, true
	f.post(t, "", entry, 200)
	if _, status := f.store.evidence("studio", str(source["block_id"]), runID); status != 409 {
		t.Fatal("accepted archived task")
	}
}

func TestTaskHostChangeBeforeReservation(t *testing.T) {
	var f *taskFixture
	f = taskSetup(t, func(w http.ResponseWriter, r *http.Request) {
		if r.Method != "GET" || r.URL.Path != "/v1/agents" {
			t.Error("operation reached replaced host")
			return
		}
		registry := f.store.hosts
		registry.mu.Lock()
		delete(registry.endpoints, "studio")
		registry.mu.Unlock()
		writeJSON(w, 200, object{"profiles": []string{"demo"}})
	})
	entry := taskInput()
	entry["launch"] = object{"program": "acp", "profile": "demo", "host": "studio", "cwd": "/work", "branch": "new-work", "base": strings.Repeat("a", 40)}
	f.post(t, "", entry, 409)
	if f.store.snapshot().Revision != 0 {
		t.Fatal("host changed during preflight")
	}
}

type taskBody struct {
	io.Reader
	beforeRead func()
}

func (b *taskBody) Read(p []byte) (int, error) {
	if b.beforeRead != nil {
		b.beforeRead()
		b.beforeRead = nil
	}
	return b.Reader.Read(p)
}

func TestTaskHostChangeDuringAgentLaunchAndRecovery(t *testing.T) {
	// A new registration may use the same URL. Replies belong to the exact
	// registration that handled the request, even when it replies successfully.
	var f *taskFixture
	replace := func() {
		hosts := f.store.hosts
		hosts.mu.Lock()
		defer hosts.mu.Unlock()
		next := newEndpoint(hosts.endpoints["studio"].Origin, "", "", "")
		t.Cleanup(next.Close)
		hosts.endpoints["studio"] = next
	}
	var writes atomic.Int32
	agent := uuid.NewString()
	f = taskSetup(t, func(w http.ResponseWriter, r *http.Request) {
		if r.Method == "GET" {
			writeJSON(w, 200, object{"profiles": []string{"test"}})
			return
		}
		writes.Add(1)
		replace()
		writeJSON(w, 200, object{"id": agent, "name": "Test"})
	})
	entry := taskInput()
	entry["launch"] = object{"program": "acp", "profile": "test", "host": "studio", "cwd": "/work"}
	saved := f.post(t, "", entry, 200)
	launch := taskObject(taskList(saved["launches"])[0])
	if launch["state"] != "unknown" || len(taskList(saved["targets"])) != 0 {
		t.Fatal("creation reply linked a replaced host")
	}
	id := str(entry["id"])
	path := "/" + id + "/recover"
	lookup := object{"version": saved["version"], "key": launch["key"]}
	raw, _ := json.Marshal(lookup)
	taskResponse(t, f.sendBody(path, &taskBody{bytes.NewReader(raw), replace}), 409)
	if writes.Load() != 1 {
		t.Fatal("lookup sent after host changed while reading the body")
	}
	before := f.store.snapshot().Revision
	f.post(t, path, lookup, 409)
	if writes.Load() != 2 || f.store.snapshot().Revision != before {
		t.Fatal("late lookup modified task after host change")
	}
}

func TestTaskLogoutAfterCheckoutStopsLaunch(t *testing.T) {
	var f *taskFixture
	f = taskSetup(t, func(w http.ResponseWriter, r *http.Request) {
		var data object
		if r.URL.Path != "/v1/worktree" || readJSON(r, 65536, &data) != nil {
			t.Error("unexpected request")
			return
		}
		if data["create"] == false {
			writeJSON(w, 200, object{"cwd": "/test/checkout"})
			return
		}
		f.authFixture.call(t, "POST", localTestOrigin+"/api/logout", localTestOrigin, f.cookie, "", 204)
		writeJSON(w, 200, object{"created": true})
	})
	entry := taskInput()
	entry["launch"] = object{"program": "shell", "host": "studio", "cwd": "/work", "branch": "new-work", "base": strings.Repeat("a", 40)}
	f.post(t, "", entry, 401)
	row := f.store.snapshot().Tasks[str(entry["id"])]
	launches := taskList(row["launches"])
	if len(launches) != 1 || taskObject(launches[0])["state"] != "stopped" || taskObject(launches[0])["cwd"] != "/test/checkout" {
		t.Fatal("lost checkout after logout")
	}
}

func TestTaskConcurrentClosePreservesRemoval(t *testing.T) {
	source := taskTarget("term")
	entry := taskInput()
	entry["targets"] = []any{source}
	id := uuid.NewString()
	path := "/" + str(entry["id"]) + "/checks"
	row := object{"id": uuid.NewString(), "label": "check-" + id[:8], "exit_code": 0, "live": false}
	var f *taskFixture
	f = taskSetup(t, func(w http.ResponseWriter, r *http.Request) {
		if r.Method == "GET" {
			writeJSON(w, 200, object{"terminals": []object{row}})
			return
		}
		var data object
		if readJSON(r, 65536, &data) != nil {
			t.Error("bad request")
			return
		}
		if data["action"] == "create" {
			writeJSON(w, 200, row)
			return
		}
		if data["action"] != "destroy" || data["id"] != row["id"] || data["expected"] != row["label"] || data["confirm"] != row["label"] {
			t.Error("wrong stop target")
		}
		if f.send(path, object{"action": "forget", "id": id}).Code != 200 {
			t.Error("failed to forget command")
		}
		writeJSON(w, 200, object{})
	})
	f.post(t, "", entry, 200)
	run := object{"action": "run", "id": id, "version": 1, "name": "Test", "command": "true", "cwd": "/work", "source": source, "remember": true}
	saved := f.post(t, path, run, 200)
	if saved["command"] != "true" || saved["state"] != "passed" {
		t.Fatal("missing exit outcome")
	}
	closeBody := object{"action": "close", "id": id}
	closed := f.post(t, path, closeBody, 200)
	if closed["command"] != nil || closed["closed"] != true {
		t.Fatal("close overwrote concurrent edit")
	}
	f.post(t, path, closeBody, 409)
}

func TestTaskLoadLegacyAndWriteFailure(t *testing.T) {
	path := filepath.Join(t.TempDir(), "tasks.json")
	row := taskInput()
	id := str(row["id"])
	target := taskTarget("term")
	target["label"] = "ade-" + id[:8]
	row["targets"] = []any{target}
	row["launch"] = object{"program": "shell", "cwd": "/work", "host": "studio", "state": "ready"}
	if err := writeState(path, object{"revision": 1, "tasks": object{id: row}}); err != nil {
		t.Fatal(err)
	}
	s, err := newTasks(path, nil)
	if err != nil {
		t.Fatal(err)
	}
	saved := s.snapshot().Tasks[id]
	if saved["launch"] != nil || !reflect.DeepEqual(taskObject(taskList(saved["launches"])[0])["target"], target) {
		t.Fatal("legacy launch did not migrate")
	}
	s.path = filepath.Join(path, "unwritable")
	s.mu.Lock()
	_, failure := s.saveLocked(saved)
	s.mu.Unlock()
	if rev, _ := s.changes.watch(); failure == nil || s.snapshot().Revision != 1 || rev != 1 {
		t.Fatal("failed save published a revision")
	}
}
