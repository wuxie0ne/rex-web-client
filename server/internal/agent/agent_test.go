package agent

import (
	"bufio"
	"bytes"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"os"
	"strings"
	"testing"
	"time"
)

// TestMain gives the real process supervisor an offline, account-free ACP peer.
func TestMain(m *testing.M) {
	if len(os.Args) > 1 && os.Args[1] == "fake-adapter" {
		fake()
		return
	}
	os.Exit(m.Run())
}
func fake() {
	in := bufio.NewScanner(os.Stdin)
	out := json.NewEncoder(os.Stdout)
	for in.Scan() {
		var req object
		if json.Unmarshal(in.Bytes(), &req) != nil {
			return
		}
		result := object{}
		switch req["method"] {
		case "initialize":
			result["protocolVersion"] = 1
		case "session/new":
			result["sessionId"] = "s"
		case "session/prompt":
			out.Encode(object{"jsonrpc": "2.0", "method": "session/update", "params": object{"sessionId": "s", "update": object{"sessionUpdate": "agent_message_chunk", "content": object{"type": "text", "text": "ok"}}}})
			result["stopReason"] = "end_turn"
		default:
			return
		}
		out.Encode(object{"jsonrpc": "2.0", "id": req["id"], "result": result})
	}
}
func TestService(t *testing.T) {
	root := t.TempDir()
	exe, err := os.Executable()
	if err != nil {
		t.Fatal(err)
	}
	s, err := New(root, map[string][]string{"Echo": {exe, "fake-adapter"}}, "git")
	if err != nil {
		t.Fatal(err)
	}
	defer s.Close()
	mux := http.NewServeMux()
	s.Register(mux)
	request := func(body object, id string, want int) object {
		req := httptest.NewRequest("GET", "/v1/agents?id="+id, nil)
		if body != nil {
			req = httptest.NewRequest("POST", "/v1/agents", bytes.NewReader(encoded(body)))
		}
		rr := httptest.NewRecorder()
		mux.ServeHTTP(rr, req)
		var response object
		if rr.Code != want || json.Unmarshal(rr.Body.Bytes(), &response) != nil {
			t.Fatalf("unexpected response %d %s", rr.Code, rr.Body)
		}
		return response
	}
	id := str(request(object{"action": "create", "profile": "Echo", "cwd": root, "key": token(16)}, "", 200)["id"])
	await := func(turn int) object {
		until := time.Now().Add(5 * time.Second)
		for time.Now().Before(until) {
			res := request(nil, id, 200)
			row := obj(res["agents"].([]any)[0])
			if row["state"] == "idle" && row["turn"] == float64(turn) {
				return obj(res["detail"])
			}
			if row["state"] == "failed" {
				t.Fatal(row["error"])
			}
			time.Sleep(5 * time.Millisecond)
		}
		t.Fatal("adapter timeout")
		return nil
	}
	await(0)
	d := object{"action": "prompt", "id": id, "turn": 0, "text": "example", "key": token(16)}
	request(d, "", 200)
	request(d, "", 200)
	d["action"] = "lookup_prompt"
	request(d, "", 200)
	d["text"] = "different"
	request(d, "", 409)
	detail := await(1)
	if len(detail["messages"].([]any)) != 2 {
		t.Fatalf("prompt count: %v", detail)
	}
}
func TestServedDeltaAndTrim(t *testing.T) {
	a := &conversation{s: &Service{changed: make(chan struct{})}}
	chunk := func(s string) { a.changed(a.history.chunk("agent", s, child{})) }
	chunk("汉字")
	a.detail(0)
	base := a.revision
	chunk("🏔")
	if a.detail(base)["append"] != "🏔" {
		t.Fatal("incorrect UTF-8 delta")
	}
	chunk(strings.Repeat("x", 130<<10))
	if a.detail(base)["messages"] == nil || !a.history.truncated {
		t.Fatal("stale delta after trim")
	}
}
func TestProjection(t *testing.T) {
	var h history
	childMarker := object{"opencode/child-session": object{"id": "private", "title": "Reviewer"}}
	c := childOf(object{"_meta": childMarker})
	tool := object{"toolCallId": "x", "title": "Write", "rawInput": object{"path": "here"}}
	h.tool(tool, child{})
	p := object{"toolCall": object{"toolCallId": "x", "_meta": childMarker}, "options": []any{object{"kind": "allow_once", "optionId": "yes", "name": "Yes"}, object{"kind": "reject_once", "optionId": "no", "name": "No"}}}
	if len(h.permission(p)["options"].([]object)) != 1 {
		t.Fatal("a child inherited a root proposal")
	}
	h.tool(tool, c)
	if len(h.permission(p)["options"].([]object)) != 2 {
		t.Fatal("missing reviewable permission")
	}
	// Whitespace alone must not push a complete permission over the limit.
	tool["rawInput"] = object{"value": strings.Repeat("x", 8160)}
	h.tool(tool, c)
	if len(h.permission(p)["options"].([]object)) != 2 {
		t.Fatal("formatting hid a complete proposal")
	}
	tool["rawInput"] = object{"value": strings.Repeat("x", 9000)}
	h.tool(tool, c)
	if len(h.permission(p)["options"].([]object)) != 1 {
		t.Fatal("allowed truncated proposal")
	}
	plan := object{"sessionUpdate": "plan", "entries": []any{object{"status": "completed", "content": "First"}}}
	if !h.plan(plan, child{}, true) || h.plan(plan, child{}, true) {
		t.Fatal("plan deduplication")
	}
	h.plan(plan, c, true)
	summary := object{}
	h.progress(summary)
	if summary["plan_total"] != 1 || summary["plan_done"] != 1 {
		t.Fatal("child affected root progress")
	}
	h.finish("interrupted", "")
	summary = object{}
	h.progress(summary)
	if len(summary) != 0 {
		t.Fatal("inactive plan counted")
	}
}
func TestPinnedReports(t *testing.T) {
	var h history
	for i := 0; i < 6; i++ {
		h.add("report", "review", object{"status": "received", "index": i})
	}
	for i := 0; i < 300; i++ {
		h.add("agent", "other", nil)
	}
	if len(h.messages) != 256 || !h.truncated {
		t.Fatal("history exceeded budget")
	}
	for i := 0; i < 6; i++ {
		if h.messages[i]["index"] != i {
			t.Fatal("lost report")
		}
	}
}
