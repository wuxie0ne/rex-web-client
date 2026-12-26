package disk

import (
	"bytes"
	"context"
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"net/url"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/coder/websocket"
	"github.com/coder/websocket/wsjson"
	"golang.org/x/sys/unix"
)

func must(t *testing.T, err error) {
	t.Helper()
	if err != nil {
		t.Fatal(err)
	}
}
func put(t *testing.T, path, data string) {
	t.Helper()
	must(t, os.WriteFile(path, []byte(data), 0700))
}
func get(t *testing.T, path string) string {
	t.Helper()
	b, err := os.ReadFile(path)
	must(t, err)
	return string(b)
}
func fixture(t *testing.T) (*http.ServeMux, string) {
	t.Helper()
	dir := t.TempDir()
	t.Setenv("HOME", dir)
	mux := http.NewServeMux()
	Register(mux, "git", nil, nil)
	return mux, dir
}

func request(t *testing.T, mux http.Handler, route string, body any, status int) *httptest.ResponseRecorder {
	t.Helper()
	method := "GET"
	var input io.Reader
	if body != nil {
		method = "POST"
		if raw, ok := body.(string); ok {
			input = strings.NewReader(raw)
		} else {
			b, err := json.Marshal(body)
			must(t, err)
			input = bytes.NewReader(b)
		}
	}
	w := httptest.NewRecorder()
	mux.ServeHTTP(w, httptest.NewRequest(method, "/v1/"+route, input))
	if w.Code != status {
		t.Fatalf("%s %s got %d, want %d: %.300s", method, route, w.Code, status, w.Body.String())
	}
	return w
}

func call(t *testing.T, mux http.Handler, route string, body any, status int) object {
	t.Helper()
	w := request(t, mux, route, body, status)
	var obj object
	must(t, json.Unmarshal(w.Body.Bytes(), &obj))
	return obj
}

func TestTreeAndBoundaries(t *testing.T) {
	mux, dir := fixture(t)
	must(t, os.Mkdir(dir+"/folder", 0700))
	put(t, dir+"/folder/data", "ok")
	put(t, dir+"/a", "text")
	must(t, os.Symlink(dir+"/folder", dir+"/link"))
	must(t, unix.Mkfifo(dir+"/pipe", 0600))
	for _, p := range []string{"../escape", "a/../link", "a//x", "a\x00", "a\\b"} {
		call(t, mux, "files/download?path="+url.QueryEscape(p), nil, 400)
	}
	for _, p := range []string{"link", "link/data", "pipe", "folder", "/sys", "/proc", "/dev"} {
		call(t, mux, "files/download?path="+p, nil, 403)
	}
	call(t, mux, "files/preview?path=missing", nil, 404)
	tree := call(t, mux, "files/tree?path=~", nil, 200)
	rows := tree["items"].([]any)
	if tree["path"] != dir || tree["home"] != dir || len(rows) != 4 || rows[0].(object)["name"] != "folder" ||
		rows[2].(object)["kind"] != "blocked" || rows[3].(object)["kind"] != "blocked" {
		t.Fatal(tree)
	}
	matches := call(t, mux, "files/tree?path=~&prefix=OLD", nil, 200)
	if items := matches["items"].([]any); len(items) != 1 || items[0].(object)["name"] != "folder" || matches["truncated"] != false {
		t.Fatal(matches)
	}
	if call(t, mux, "files/tree?path=~/link", nil, 200)["path"] != dir+"/folder" {
		t.Fatal("tree alias")
	}
	if call(t, mux, "files/tree?path=a", nil, 200)["kind"] != "file" {
		t.Fatal("file tree")
	}
}

func TestPreviewAndSave(t *testing.T) {
	mux, dir := fixture(t)
	name := "中文 #& 'foo'.txt"
	path := dir + "/" + name
	query := "?path=" + url.QueryEscape(name)
	preview := func() object { return call(t, mux, "files/preview"+query, nil, 200) }
	save := func(base any, status int) object {
		return call(t, mux, "files/save"+query, object{"base": base, "text": "保存"}, status)
	}
	for data, mime := range map[string]string{"\xff\xd8\xff": "image/jpeg", "GIF89a": "image/gif", "RIFF1234WEBP": "image/webp", "\x89PNG\r\n\x1a\n": "image/png"} {
		put(t, path, data)
		if p := preview(); p["image"] != mime || p["text"] != nil || p["version"] != nil {
			t.Fatal(p)
		}
	}
	for _, data := range []string{"", "\xff", "\x00", strings.Repeat("a", previewLimit-1) + "汉字"} {
		put(t, path, data)
		p := preview()
		if len(data) > previewLimit {
			if p["truncated"] != true || p["text"] != data[:previewLimit-1] || p["version"] != nil {
				t.Fatal("UTF-8 boundary")
			}
		} else if (p["text"] == "") != (data == "") {
			t.Fatal(p)
		}
		w := request(t, mux, "files/download"+query, nil, 200)
		if w.Body.String() != data || !strings.HasPrefix(w.Header().Get("Content-Disposition"), "attachment;") {
			t.Fatal("download mismatch")
		}
	}
	put(t, path, "initial")
	base := preview()["version"]
	put(t, path, "external")
	save(base, 409)
	if get(t, path) != "external" {
		t.Fatal("overwrote external edit")
	}
	old, err := os.Open(path)
	must(t, err)
	defer old.Close()
	base = preview()["version"]
	result := save(base, 200)
	data, err := io.ReadAll(old)
	must(t, err)
	st, err := os.Stat(path)
	must(t, err)
	if get(t, path) != "保存" || string(data) != "external" || st.Mode().Perm() != 0700 || result["version"] != preview()["version"] {
		t.Fatal(result)
	}
	save(base, 409)
	must(t, os.Remove(path))
	save(base, 409)
	must(t, os.Symlink(dir+"/unrelated", path))
	save(base, 403)
}

func TestDeleteAndRename(t *testing.T) {
	mux, dir := fixture(t)
	path := dir + "/task"
	must(t, os.Mkdir(path, 0700))
	put(t, dir+"/untouched", "kept")
	must(t, os.Symlink(dir+"/untouched", path+"/link"))
	rows := call(t, mux, "files/tree", nil, 200)["items"].([]any)
	id := rows[0].(object)["identity"]
	call(t, mux, "files/delete?path="+path, object{"identity": id, "confirm": path}, 400)
	call(t, mux, "files/rename?path="+path, object{"identity": id, "name": "untouched"}, 409)
	call(t, mux, "files/rename?path="+path, object{"identity": id, "name": "../bad"}, 400)
	call(t, mux, "files/rename?path="+path, object{"identity": id, "name": "new"}, 200)
	p := dir + "/new"
	route := "files/delete?path=" + p
	body := object{"identity": "stale", "confirm": p, "permanent": true}
	if request(t, mux, route, body, 412).Header().Get("X-Delete-State") != "unstarted" {
		t.Fatal("delete state")
	}
	body["identity"] = id
	call(t, mux, route, body, 200)
	if _, err := os.Lstat(p); !os.IsNotExist(err) || get(t, dir+"/untouched") != "kept" {
		t.Fatal("recursive delete")
	}
}

func TestUpload(t *testing.T) {
	mux, dir := fixture(t)
	server := httptest.NewServer(mux)
	defer server.Close()
	ctx, cancel := context.WithTimeout(t.Context(), 10*time.Second)
	defer cancel()
	start := func(action, path string, size int) *websocket.Conn {
		t.Helper()
		conn, _, err := websocket.Dial(ctx, "ws"+strings.TrimPrefix(server.URL, "http")+"/v1/files/write", nil)
		must(t, err)
		t.Cleanup(func() { _ = conn.CloseNow() })
		must(t, wsjson.Write(ctx, conn, object{"action": action, "path": path, "size": size}))
		return conn
	}
	expect := func(c *websocket.Conn, key string, value any) {
		t.Helper()
		var obj object
		must(t, wsjson.Read(ctx, c, &obj))
		if obj[key] != value {
			t.Fatalf("expected %s=%v, got %v", key, value, obj)
		}
	}
	expect(start("mkdir", "目录", 0), "done", true)
	for _, name := range []string{"cancel", "conflict", "ok"} {
		path := "目录/" + name
		conn := start("upload", path, chunkSize+1)
		expect(conn, "received", float64(0))
		must(t, conn.Write(ctx, websocket.MessageBinary, make([]byte, chunkSize)))
		expect(conn, "received", float64(chunkSize))
		must(t, conn.Write(ctx, websocket.MessageBinary, []byte("!")))
		expect(conn, "received", float64(chunkSize+1))
		if _, err := os.Stat(filepath.Join(dir, path)); !os.IsNotExist(err) {
			t.Fatal("published before commit")
		}
		if name == "cancel" {
			_ = conn.CloseNow()
			continue
		}
		if name == "conflict" {
			put(t, filepath.Join(dir, path), "external")
		}
		must(t, conn.Write(ctx, websocket.MessageText, []byte("commit")))
		if name == "conflict" {
			expect(conn, "error", float64(409))
			if get(t, filepath.Join(dir, path)) != "external" {
				t.Fatal("late conflict")
			}
		} else {
			expect(conn, "done", true)
			if get(t, filepath.Join(dir, path)) != strings.Repeat("\x00", chunkSize)+"!" {
				t.Fatal("upload")
			}
		}
	}
	rows, err := os.ReadDir(dir + "/目录")
	must(t, err)
	if len(rows) != 2 {
		t.Fatal(rows)
	}
}

// The grant can be withdrawn while a separate writer holds the directory lock.
func TestSaveRevokedBeforeCommit(t *testing.T) {
	_, dir := fixture(t)
	path := dir + "/draft"
	put(t, path, "original")
	f, err := os.Open(path)
	must(t, err)
	defer f.Close()
	st, err := info(f)
	must(t, err)
	base := version(st, []byte("original"))
	parent, err := os.Open(dir)
	must(t, err)
	defer parent.Close()
	must(t, unix.Flock(fileno(parent), unix.LOCK_EX))
	ctx, cancel := context.WithCancel(t.Context())
	defer cancel()
	outcome := make(chan error, 1)
	go func() {
		_, err := save(ctx, path, base, []byte("revoked"))
		outcome <- err
	}()
	cancel()
	select {
	case err := <-outcome:
		if err != context.Canceled {
			t.Fatal(err)
		}
	case <-time.After(time.Second):
		t.Fatal("revoked save still waiting for the directory")
	}
	must(t, unix.Flock(fileno(parent), unix.LOCK_UN))
	if get(t, path) != "original" {
		t.Fatal("revoked write reached disk")
	}
}
