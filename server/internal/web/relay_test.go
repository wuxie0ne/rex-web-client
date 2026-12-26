package web

import (
	"compress/gzip"
	"context"
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"path/filepath"
	"strings"
	"sync/atomic"
	"testing"
	"time"

	"github.com/coder/websocket"
	"github.com/google/uuid"
)

func relayFixture(t *testing.T, routes *http.ServeMux) (authFixture, string) {
	t.Helper()
	dir := t.TempDir()
	sock := filepath.Join(dir, "core.sock")
	info := hostFixtureInfo(uuid.NewString())
	routes.HandleFunc("GET /v1/info", func(w http.ResponseWriter, r *http.Request) { writeJSON(w, 200, info) })
	listenFixture(t, sock, routes)
	ep := newEndpoint("http://localhost", sock, "", filepath.Join(dir, "id"))
	t.Cleanup(ep.Close)
	hosts := &Registry{rows: []machineRow{{id: "studio", Label: "工作 🧭"}}, endpoints: map[string]*Endpoint{"studio": ep}}
	tasks, err := newTasks(filepath.Join(dir, "tasks.json"), hosts)
	if err != nil {
		t.Fatal(err)
	}
	f := testAuth(t)
	registerRelay(f.mux, hosts, tasks)
	return f, f.signIn(t, localTestOrigin, f.code())
}

func TestRelayFileBoundaries(t *testing.T) {
	routes := http.NewServeMux()
	routes.HandleFunc("GET /v1/files/download", func(w http.ResponseWriter, r *http.Request) {
		if r.Header.Get("Accept-Encoding") != "identity" {
			t.Error("requested compression")
		}
		w.Header().Set("Content-Type", "application/octet-stream")
		w.Header().Set("Content-Encoding", "gzip")
		z := gzip.NewWriter(w)
		_, _ = z.Write([]byte("decoded"))
		_ = z.Close()
	})
	routes.HandleFunc("GET /v1/files/tree", func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "text/html")
		_, _ = w.Write([]byte("proxy login"))
	})
	routes.HandleFunc("POST /v1/files/delete", func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("X-Delete-State", "partial")
		w.WriteHeader(409)
	})
	routes.HandleFunc("GET /v1/files/commits/git-diff", func(w http.ResponseWriter, r *http.Request) { w.WriteHeader(501) })
	f, cookie := relayFixture(t, routes)
	const base = localTestOrigin + "/api/studio/files/"
	got := f.call(t, "GET", base+"download?path=/a+b", "", cookie, "", 200)
	if got.Body.String() != "decoded" || got.Header().Get("Content-Encoding") != "" || got.Header().Get("Content-Length") != "" || !strings.HasSuffix(got.Header().Get("Content-Disposition"), "a%20b") {
		t.Fatal("incorrect download framing")
	}
	f.call(t, "GET", base+"tree", "", cookie, "", 502)
	result := f.call(t, "POST", base+"delete", localTestOrigin, cookie, "{}", 409)
	if result.Header().Get("X-Delete-State") != "partial" {
		t.Fatal("lost delete state")
	}
	query := base + "git-diff?path=/repo&head=" + strings.Repeat("a", 40) + "&base=" + strings.Repeat("b", 40) + "&file=file"
	f.call(t, "GET", query, "", cookie, "", 501)
	f.call(t, "GET", query+"&path=/other", "", cookie, "", 400)
	f.call(t, "POST", query, localTestOrigin, cookie, "", 400)
	f.call(t, "GET", base+"review-checks", "", cookie, "", 404)
}

func TestRelayTerminalProjection(t *testing.T) {
	id := uuid.NewString()
	body, err := terminalCommand(object{"action": "create", "argv": []any{"untrusted"}}, nil)
	if err != nil || body["argv"] != nil {
		t.Fatal("client supplied terminal command")
	}
	move := object{"action": "move", "session_id": "term:" + id}
	if _, err := terminalCommand(move, nil); err == nil {
		t.Fatal("missing move target")
	}
	move["before_session_id"] = nil
	body, err = terminalCommand(move, nil)
	if before, present := body["before"]; err != nil || !present || before != nil || body["id"] != id {
		t.Fatal("explicit move to end lost")
	}
	var label string
	if json.Unmarshal([]byte(labelHeader("工作 🧭")), &label) != nil || label != "工作 🧭" {
		t.Fatal("non-ASCII label lost")
	}
	records := programRecords(object{"status": object{"state": "working", "app": "app"}, "records": object{
		"a":       object{"app": "worker", "state": "working", "progress": json.Number("42")},
		"a/b/c":   object{"state": "blocked", "kind": "permission", "action": "allow", "title": "bad\rtitle"},
		"bad key": object{"state": "done"},
	}})
	if len(records) != 3 || records[1]["progress"] != 42 || records[2]["effective_app"] != "worker" || records[2]["action"] != nil || records[2]["title"] != nil {
		t.Fatal("unsafe or incorrectly inherited status")
	}
}

func relayDial(t *testing.T, f authFixture, cookie string) (context.Context, func(string) *websocket.Conn) {
	t.Helper()
	s := httptest.NewServer(f.guard(f.mux))
	t.Cleanup(s.Close)
	ctx, cancel := context.WithTimeout(t.Context(), 5*time.Second)
	t.Cleanup(cancel)
	return ctx, func(path string) *websocket.Conn {
		t.Helper()
		c, _, err := websocket.Dial(ctx, s.URL+"/api/studio/"+path, &websocket.DialOptions{Host: strings.TrimPrefix(localTestOrigin, "http://"), HTTPHeader: http.Header{"Origin": {localTestOrigin}, "Cookie": {cookie}}})
		if err != nil {
			t.Fatal(err)
		}
		t.Cleanup(func() { c.CloseNow() })
		return c
	}
}

func TestRelayEventsAndTerminal(t *testing.T) {
	routes := http.NewServeMux()
	var feeds atomic.Int32
	id, unavailable := uuid.NewString(), uuid.NewString()
	routes.HandleFunc("GET /v1/terminals/events", func(w http.ResponseWriter, r *http.Request) {
		c, err := websocket.Accept(w, r, nil)
		if err != nil {
			return
		}
		defer c.CloseNow()
		feeds.Add(1)
		_ = socketJSON(r.Context(), c, object{"terminals": []object{}, "version": 42})
		_, _, _ = c.Read(r.Context())
	})
	routes.HandleFunc("GET /v1/terminals/"+id+"/stream", func(w http.ResponseWriter, r *http.Request) {
		if r.URL.RawQuery != "local_input="+id {
			t.Error("client overrode local input")
		}
		c, err := websocket.Accept(w, r, nil)
		if err != nil {
			return
		}
		defer c.CloseNow()
		kind, b, err := c.Read(r.Context())
		if err == nil {
			_ = c.Write(r.Context(), kind, b)
		}
		_, _, _ = c.Read(r.Context())
	})
	routes.HandleFunc("GET /v1/terminals", func(w http.ResponseWriter, r *http.Request) {
		writeJSON(w, 200, object{"terminals": []object{{"id": id, "live": true}, {"id": unavailable, "live": true}}})
	})
	f, cookie := relayFixture(t, routes)
	ctx, dial := relayDial(t, f, cookie)
	for range 2 {
		_, b, err := dial("events").Read(ctx)
		if err != nil || !strings.Contains(string(b), `"version":42`) || !strings.Contains(string(b), `"tree":[]`) {
			t.Fatalf("event snapshot %q %v", b, err)
		}
	}
	if feeds.Load() != 1 {
		t.Fatal("duplicate upstream feeds")
	}
	terminal := func(target string) *websocket.Conn {
		return dial("terminal?session_id=term:" + target + "&block_id=" + target + "&local_input=other")
	}
	// An absent stream route does not imply exit if the terminal is still listed.
	if _, _, err := terminal(unavailable).Read(ctx); err == nil || ctx.Err() != nil {
		t.Fatal("expected a retryable close without a terminal exit")
	}
	missing := terminal(uuid.NewString())
	_, b, err := missing.Read(ctx)
	if err != nil || !strings.Contains(string(b), `"missing":true`) {
		t.Fatalf("missing terminal response %q %v", b, err)
	}
	c := terminal(id)
	if err := c.Write(ctx, websocket.MessageBinary, []byte("input")); err != nil {
		t.Fatal(err)
	}
	kind, b, err := c.Read(ctx)
	if err != nil || kind != websocket.MessageBinary || string(b) != "input" {
		t.Fatalf("terminal frame %q %v", b, err)
	}
	f.call(t, "POST", localTestOrigin+"/api/logout", localTestOrigin, cookie, "", 204)
	if _, _, err := c.Read(ctx); err == nil || ctx.Err() != nil {
		t.Fatal("terminal remained open after logout")
	}
}

// The client can queue a commit early. The gateway must keep it behind
// all four acknowledgements and drop it if the grant has since expired.
func TestRelayUploadWindow(t *testing.T) {
	for _, revoke := range []bool{false, true} {
		t.Run(map[bool]string{false: "commit", true: "logout"}[revoke], func(t *testing.T) {
			routes := http.NewServeMux()
			window := make(chan struct{})
			release := make(chan struct{})
			result := make(chan bool, 1)
			routes.HandleFunc("GET /v1/files/write", func(w http.ResponseWriter, r *http.Request) {
				c, err := websocket.Accept(w, r, nil)
				if err != nil {
					return
				}
				defer c.CloseNow()
				c.SetReadLimit(256 << 10)
				ctx, stop := context.WithTimeout(r.Context(), 5*time.Second)
				defer stop()
				if _, _, err := c.Read(ctx); err != nil {
					return
				}
				_ = socketJSON(ctx, c, object{"received": 0})
				for range 4 {
					kind, data, err := c.Read(ctx)
					if err != nil || kind != websocket.MessageBinary || len(data) != 256<<10 {
						return
					}
				}
				close(window)
				select {
				case <-release:
				case <-ctx.Done():
					return
				}
				for i := 1; i <= 4; i++ {
					_ = socketJSON(ctx, c, object{"received": i << 18})
				}
				_, data, err := c.Read(ctx)
				result <- err == nil && string(data) == "commit"
				_ = socketJSON(ctx, c, object{"done": true})
			})
			f, cookie := relayFixture(t, routes)
			ctx, dial := relayDial(t, f, cookie)
			c := dial("files/write")
			if err := socketJSON(ctx, c, object{"action": "upload", "size": 1 << 20}); err != nil {
				t.Fatal(err)
			}
			if _, _, err := c.Read(ctx); err != nil {
				t.Fatal(err)
			}
			chunk := make([]byte, 256<<10)
			for range 4 {
				if err := c.Write(ctx, websocket.MessageBinary, chunk); err != nil {
					t.Fatal(err)
				}
			}
			if err := c.Write(ctx, websocket.MessageText, []byte("commit")); err != nil {
				t.Fatal(err)
			}
			select {
			case <-window:
			case <-ctx.Done():
				t.Fatal("four chunks did not reach host")
			}
			if revoke {
				f.call(t, "POST", localTestOrigin+"/api/logout", localTestOrigin, cookie, "", 204)
			}
			close(release)
			select {
			case committed := <-result:
				if committed == revoke {
					t.Fatalf("commit = %v, revoked = %v", committed, revoke)
				}
			case <-ctx.Done():
				t.Fatal("host did not receive commit or EOF")
			}
			if !revoke {
				for i := 0; i < 5; i++ {
					_, data, err := c.Read(ctx)
					if err != nil || i == 4 && string(data) != `{"done":true}` {
						t.Fatalf("reply %q %v", data, err)
					}
				}
			}
		})
	}
}

// Without a known Content-Length, returning from the handler on a failed
// upstream read would make the client accept a truncated file as complete.
func TestRelayInterruptedDownload(t *testing.T) {
	for _, revoke := range []bool{false, true} {
		t.Run(map[bool]string{false: "upstream", true: "logout"}[revoke], func(t *testing.T) {
			routes := http.NewServeMux()
			release := make(chan struct{})
			routes.HandleFunc("GET /v1/files/download", func(w http.ResponseWriter, r *http.Request) {
				w.Header().Set("Content-Type", "application/octet-stream")
				_, _ = w.Write([]byte("first"))
				_ = http.NewResponseController(w).Flush()
				select {
				case <-r.Context().Done():
					return
				case <-release:
					if !revoke {
						panic(http.ErrAbortHandler)
					}
					_, _ = w.Write([]byte("second"))
				}
			})
			f, cookie := relayFixture(t, routes)
			s := httptest.NewServer(f.guard(f.mux))
			defer s.Close()
			ctx, cancel := context.WithTimeout(t.Context(), 5*time.Second)
			defer cancel()
			req, err := http.NewRequestWithContext(ctx, "GET", s.URL+"/api/studio/files/download?path=/file", nil)
			if err != nil {
				t.Fatal(err)
			}
			req.Host = strings.TrimPrefix(localTestOrigin, "http://")
			req.Header.Set("Cookie", cookie)
			resp, err := s.Client().Do(req)
			if err != nil {
				t.Fatal(err)
			}
			defer resp.Body.Close()
			first := make([]byte, 5)
			if _, err := io.ReadFull(resp.Body, first); err != nil || string(first) != "first" {
				t.Fatalf("initial download %q %v", first, err)
			}
			if revoke {
				f.call(t, "POST", localTestOrigin+"/api/logout", localTestOrigin, cookie, "", 204)
			}
			close(release)
			if rest, err := io.ReadAll(resp.Body); len(rest) != 0 || err == nil || ctx.Err() != nil {
				t.Fatalf("interrupted download %q %v", rest, err)
			}
		})
	}
}

func TestOverviewRevokedBeforeReply(t *testing.T) {
	routes := http.NewServeMux()
	f, cookie := relayFixture(t, routes)
	routes.HandleFunc("GET /v1/terminals", func(w http.ResponseWriter, r *http.Request) {
		f.mu.Lock()
		for _, login := range f.sessions {
			login.removeLocked()
		}
		f.mu.Unlock()
		writeJSON(w, 200, object{"terminals": []object{}})
	})
	f.call(t, "GET", localTestOrigin+"/api/studio/overview", "", cookie, "", 401)
}
