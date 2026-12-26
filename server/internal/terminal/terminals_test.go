package terminal

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"image"
	"image/png"
	"net/http"
	"net/http/httptest"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/coder/websocket"
	"github.com/coder/websocket/wsjson"
	"github.com/google/uuid"
)

type fixture struct {
	t           *testing.T
	ctx         context.Context
	dir, socket string
	s           *Service
	web         *httptest.Server
}

func start(t *testing.T) *fixture {
	t.Helper()
	binary := os.Getenv("HC_TEST_BIN")
	if binary == "" {
		binary = "../../../.venv/bin/ade-hc"
	}
	if _, err := os.Stat(binary); err != nil {
		if os.Getenv("HC_TEST_BIN") != "" {
			t.Fatal(err)
		}
		t.Skip("set HC_TEST_BIN to the pinned core to run PTY integration checks")
	}
	binary, err := filepath.Abs(binary)
	if err != nil {
		t.Fatal(err)
	}
	dir, err := os.MkdirTemp("/tmp", "ade-test-")
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { os.RemoveAll(dir) })
	socket := filepath.Join(dir, "hc.sock")
	cmd := exec.Command(binary, "serve")
	cmd.Dir = dir
	cmd.Env = []string{"HOME=" + dir, "XDG_RUNTIME_DIR=" + dir, "XDG_STATE_HOME=" + dir, "XDG_CONFIG_HOME=" + dir, "XDG_CACHE_HOME=" + dir, "HC_SESSION=test-" + uuid.NewString(), "HC_SOCKET=" + socket, "SHELL=/bin/sh", "PATH=/usr/bin:/bin", "LANG=C.UTF-8"}
	if err = cmd.Start(); err != nil {
		t.Fatal(err)
	}
	exited := make(chan struct{})
	go func() { cmd.Wait(); close(exited) }()
	t.Cleanup(func() {
		ctx, cancel := context.WithTimeout(context.Background(), 3*time.Second)
		defer cancel()
		if c, err := dial(ctx, socket); err == nil {
			c.call("server.stop", object{}, nil)
			c.Close()
		}
		select {
		case <-exited:
		case <-ctx.Done():
			cmd.Process.Kill()
			<-exited
		}
	})
	ctx, cancel := context.WithTimeout(t.Context(), 15*time.Second)
	t.Cleanup(cancel)
	for {
		if info, err := os.Stat(socket); err == nil && info.Mode()&os.ModeSocket != 0 {
			break
		}
		select {
		case <-exited:
			t.Fatal("isolated core exited")
		case <-ctx.Done():
			t.Fatal(ctx.Err())
		case <-time.After(10 * time.Millisecond):
		}
	}
	f := &fixture{t: t, ctx: ctx, dir: dir, socket: socket}
	f.restart()
	return f
}
func (f *fixture) restart() {
	if f.web != nil {
		f.s.Close()
		f.web.Close()
	}
	s, err := New(f.dir, f.socket, uuid.NewString())
	if err != nil {
		f.t.Fatal(err)
	}
	mux := http.NewServeMux()
	s.Register(mux)
	f.s = s
	f.web = httptest.NewServer(mux)
	f.t.Cleanup(f.web.Close)
	f.t.Cleanup(s.Close)
}
func (f *fixture) request(path string, body object, code int) object {
	f.t.Helper()
	method := "GET"
	if body != nil {
		method = "POST"
	}
	b, _ := json.Marshal(body)
	req, err := http.NewRequestWithContext(f.ctx, method, f.web.URL+"/v1/terminals"+path, bytes.NewReader(b))
	if err != nil {
		f.t.Fatal(err)
	}
	resp, err := f.web.Client().Do(req)
	if err != nil {
		f.t.Fatal(err)
	}
	defer resp.Body.Close()
	var v object
	if err = json.NewDecoder(resp.Body).Decode(&v); err != nil || code != resp.StatusCode {
		f.t.Fatalf("%s: status %d, error %v, %v", path, resp.StatusCode, v["error"], err)
	}
	return v
}
func (f *fixture) open(path string) *websocket.Conn {
	f.t.Helper()
	ws, _, err := websocket.Dial(f.ctx, "ws"+strings.TrimPrefix(f.web.URL, "http")+"/v1/terminals/"+path, nil)
	if err != nil {
		f.t.Fatal(err)
	}
	ws.SetReadLimit(4 << 20)
	f.t.Cleanup(func() { ws.CloseNow() })
	return ws
}
func (f *fixture) send(ws *websocket.Conn, v object) {
	f.t.Helper()
	if err := wsjson.Write(f.ctx, ws, v); err != nil {
		f.t.Fatal(err)
	}
}
func (f *fixture) receive(ws *websocket.Conn, event string) object {
	f.t.Helper()
	for {
		kind, b, err := ws.Read(f.ctx)
		if err != nil {
			f.t.Fatalf("waiting for %s: %v", event, err)
		}
		if kind == websocket.MessageBinary {
			if len(b) < 1 || b[0] != 'D' {
				f.t.Fatal("unexpected output frame")
			}
			continue
		}
		var msg object
		if json.Unmarshal(b, &msg) != nil {
			f.t.Fatal("invalid JSON")
		}
		if msg["type"] == event || event == "" {
			return msg
		}
	}
}
func (f *fixture) stream(id, owner string) *websocket.Conn {
	f.t.Helper()
	ws := f.open(id + "/stream?local_input=" + id)
	f.receive(ws, "resize")
	kind, b, err := ws.Read(f.ctx)
	if err != nil || kind != websocket.MessageBinary || len(b) == 0 || b[0] != 'V' {
		f.t.Fatalf("initial paint: %v", err)
	}
	ready := f.receive(ws, "ready")
	if ready["owner"] != owner || ready["local_input"] != true || ready["writable"] != true {
		f.t.Fatal("invalid initial permissions")
	}
	return ws
}

func TestLifecycle(t *testing.T) {
	f := start(t)
	ws := f.open("events")
	if len(f.receive(ws, "")["terminals"].([]any)) != 0 {
		t.Fatal("expected empty registry")
	}
	command := object{"action": "create", "key": uuid.NewString(), "argv": []string{"/bin/cat"}, "label": "第一台"}
	id := str(f.request("", command, 200)["id"])
	if id == "" {
		t.Fatal("missing terminal id")
	}
	rows := f.receive(ws, "")["terminals"].([]any)
	if len(rows) != 1 || rows[0].(object)["id"] != id {
		t.Fatal("missing list event")
	}
	ws.CloseNow()
	f.restart()
	if f.request("", command, 200)["id"] != id {
		t.Fatal("restarted launch")
	}
	receipt, err := f.s.Receipt(f.ctx, str(command["key"]))
	if err != nil || receipt["id"] != id {
		t.Fatalf("receipt: %v", err)
	}
	command["argv"] = []string{"/bin/false"}
	f.request("", command, 409)
	other := f.request("", object{"action": "create", "key": uuid.NewString(), "argv": []string{"/bin/cat"}}, 200)["id"]
	f.request("", object{"action": "move", "id": other, "before": id}, 200)
	if f.request("", nil, 200)["terminals"].([]any)[0].(object)["id"] != other {
		t.Fatal("reorder failed")
	}
	f.request("", object{"action": "rename", "id": id, "expected": "stale", "label": "X"}, 409)
	f.request("", object{"action": "rename", "id": id, "expected": "第一台", "label": "X"}, 200)
	if f.request("/"+id+"/snapshot", nil, 200)["scope"] != "screen" {
		t.Fatal("live snapshot read scrollback")
	}
	f.request("/"+id+"/stream?local_input="+str(other), nil, 400)
	f.request("", object{"action": "destroy", "id": id, "expected": "X", "confirm": "X"}, 200)
	f.request("/"+id+"/snapshot", nil, 404)
	f.request("", command, 409)
	denied := errors.New("revoked")
	data := object{"key": "review-check-" + uuid.NewString(), "argv": []string{"/bin/true"}}
	if _, err = f.s.CreateChecked(f.ctx, data, func() error { return denied }); !errors.Is(err, denied) {
		t.Fatal("revoked launch accepted")
	}
	if _, err = f.s.Receipt(f.ctx, str(data["key"])); !errors.Is(err, problem{404, "missing_receipt"}) {
		t.Error("denied launch must not reserve key")
	}
}

func TestSharedInputAndSize(t *testing.T) {
	f := start(t)
	id := str(f.request("", object{"action": "create", "key": uuid.NewString(), "argv": []string{"/bin/sh", "-c", "read x; test \"$x\" = ab && exit 17; exit 1"}}, 200)["id"])
	a := f.stream(id, "free")
	b := f.stream(id, "free")
	f.send(a, object{"type": "fit", "cols": 89, "rows": 29})
	if f.receive(a, "owner")["value"] != "self" || f.receive(b, "owner")["value"] != "other" {
		t.Fatal("wrong grid owner")
	}
	f.send(b, object{"type": "fit", "cols": 70, "rows": 30})
	f.receive(b, "occupied")
	f.send(a, object{"type": "input", "data": "a"})
	f.send(a, object{"type": "visibility", "visible": false})
	f.send(a, object{"type": "input", "data": "ignored"})
	f.send(a, object{"type": "ping", "seq": 3})
	f.receive(a, "pong")
	if f.receive(b, "owner")["value"] != "free" {
		t.Fatal("parked owner kept grid")
	}
	f.send(b, object{"type": "input", "data": "b\r"})
	if f.receive(b, "exit")["code"] != float64(17) {
		t.Fatal("parked input or missing keystrokes")
	}
	if f.request("/"+id+"/snapshot", nil, 200)["scope"] != "history" {
		t.Fatal("missing final history")
	}
}

func TestStatusAndImageValidation(t *testing.T) {
	r := record{Argv: []string{"/usr/bin/ssh", "secret"}, Labels: map[string]string{"ade.id": "term"}, Records: map[string]object{"ok/task": {"state": "working", "title": "a\u202eb", "progress": float64(90)}, "x?": {"state": "blocked"}}, Status: object{"state": "blocked", "msg": "malicious\nlabel", "kind": "permission"}}
	out := r.project()
	b, _ := json.Marshal(out)
	if bytes.Contains(b, []byte("secret")) || bytes.Contains(b, []byte("malicious")) {
		t.Fatal("leaked private or unsafe data")
	}
	children := out["records"].(object)
	if len(children) != 1 || children["ok/task"].(object)["title"] != "ab" {
		t.Fatal("invalid status projection")
	}
	var buf bytes.Buffer
	png.Encode(&buf, image.NewRGBA(image.Rect(0, 0, 2, 2)))
	root := filepath.Join(t.TempDir(), "attachments")
	path, err := storeImage(root, buf.Bytes())
	if err != nil {
		t.Fatal(err)
	}
	if info, err := os.Stat(path); err != nil || info.Mode().Perm() != 0600 {
		t.Fatal("insecure attachment")
	}
	b = buf.Bytes()
	b[len(b)-1] ^= 1
	if validPNG(b) {
		t.Fatal("accepted invalid PNG")
	}
}

// Use a copy of cat with a supported comm, never a user's installed agent.
func TestImageStaging(t *testing.T) {
	f := start(t)
	cat, err := os.ReadFile("/bin/cat")
	if err != nil {
		t.Fatal(err)
	}
	if err = os.WriteFile(filepath.Join(f.dir, "codex"), cat, 0700); err != nil {
		t.Fatal(err)
	}
	id := str(f.request("", object{"action": "create", "key": uuid.NewString(), "cwd": f.dir, "argv": []string{"/bin/sh", "-c", `stty raw -echo; printf '\033[?2004hREADY'; exec ./codex >keys`}}, 200)["id"])
	for {
		row := f.request("", nil, 200)["terminals"].([]any)[0].(object)
		if row["program"] == "codex" {
			break
		}
		time.Sleep(25 * time.Millisecond)
	}
	ws := f.stream(id, "free")
	var buf bytes.Buffer
	if err = png.Encode(&buf, image.NewRGBA(image.Rect(0, 0, 2, 2))); err != nil {
		t.Fatal(err)
	}
	stage := func() {
		t.Helper()
		if err = ws.Write(f.ctx, websocket.MessageBinary, buf.Bytes()); err != nil {
			t.Fatal(err)
		}
		if f.receive(ws, "")["type"] != "staged" {
			t.Fatal("image not staged")
		}
	}
	stage()
	f.send(ws, object{"type": "visibility", "visible": false})
	f.send(ws, object{"type": "visibility", "visible": true})
	f.send(ws, object{"type": "paste"})
	f.receive(ws, "imageError")
	if files, _ := os.ReadDir(f.s.images); len(files) != 0 {
		t.Fatal("parked attachment retained")
	}
	stage()
	f.send(ws, object{"type": "paste"})
	f.receive(ws, "pasted")
	entries, err := os.ReadDir(f.s.images)
	if err != nil || len(entries) != 1 {
		t.Fatal("missing attachment")
	}
	want := "\x1b[200~" + filepath.Join(f.s.images, entries[0].Name()) + "\x1b[201~"
	for {
		data, _ := os.ReadFile(filepath.Join(f.dir, "keys"))
		if string(data) == want {
			return
		}
		select {
		case <-f.ctx.Done():
			t.Fatal("expected only a bracketed path in the PTY")
		case <-time.After(10 * time.Millisecond):
		}
	}
}
