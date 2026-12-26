package web

import (
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestLayoutConcurrentImport(t *testing.T) {
	path := filepath.Join(t.TempDir(), "workspaces.json")
	l, err := newLayouts(path)
	if err != nil {
		t.Fatal(err)
	}
	f := testAuth(t)
	l.register(f.mux, nil)
	cookie := f.signIn(t, localTestOrigin, f.code())
	url := localTestOrigin + "/api/workspaces"
	const body = `{"revision":0,"workspaces":[{"id":"unassigned","members":[],"tabs":[{"id":"a","layout":{}}]}]}`
	_, changed := l.watch()
	result := make(chan int, 2)
	for range 2 {
		go func() {
			r := httptest.NewRequest("POST", url, strings.NewReader(body))
			r.Header.Set("Cookie", cookie)
			r.Header.Set("Origin", localTestOrigin)
			w := httptest.NewRecorder()
			f.guard(f.mux).ServeHTTP(w, r)
			result <- w.Code
		}()
	}
	if a, b := <-result, <-result; !(a == 200 && b == 409 || a == 409 && b == 200) {
		t.Fatalf("import results %d, %d", a, b)
	}
	select {
	case <-changed:
	default:
		t.Fatal("missing invalidation")
	}
	info, err := os.Stat(path)
	if err != nil || info.Mode().Perm() != 0600 {
		t.Fatal("workspace must be private")
	}
	restored, err := newLayouts(path)
	if err != nil || restored.current.Revision != 1 {
		t.Fatal("lost revision", err)
	}
	f.call(t, "POST", url, localTestOrigin, cookie, strings.Replace(body, `"revision":0`, `"revision":1`, 1)+"{}", 400)
}

func TestLayoutFixedComparison(t *testing.T) {
	path := filepath.Join(t.TempDir(), "workspaces.json")
	data := `{"revision":2,"workspaces":[{"id":"unassigned","members":[],"tabs":[{"id":"t","layout":{"target":{"host":"studio","session_id":"view:a","block_id":"a","view":{"kind":"changes","path":"/","base":"` + strings.Repeat("a", 40) + `","head":"` + strings.Repeat("b", 40) + `"}}}}]}]}`
	for _, bad := range []string{"{}", "null", strings.Replace(data, `"/"`, `"/../"`, 1)} {
		if err := os.WriteFile(path, []byte(bad), 0600); err != nil {
			t.Fatal(err)
		}
		if _, err := newLayouts(path); err == nil {
			t.Fatal("accepted damaged state")
		}
	}
	if err := os.WriteFile(path, []byte(data), 0600); err != nil {
		t.Fatal(err)
	}
	l, err := newLayouts(path)
	if err != nil {
		t.Fatal(err)
	}
	f := testAuth(t)
	l.register(f.mux, nil)
	cookie := f.signIn(t, localTestOrigin, f.code())
	for _, method := range []string{"GET", "POST"} {
		f.call(t, method, localTestOrigin+"/api/workspaces", localTestOrigin, cookie, data, 412)
	}
}

func TestWebConfig(t *testing.T) {
	path := filepath.Join(t.TempDir(), "config.json")
	for _, s := range []string{"null", `{"ade_web_port":0}`, `{"ade_web_port":65536}`, `{"ade_pair_targets":null}`, `{"ade_web_origin":"http://example.org"}`, `{"ade_web_origin":""}`} {
		if err := os.WriteFile(path, []byte(s), 0600); err != nil {
			t.Fatal(err)
		}
		if _, err := ReadConfig(path); err == nil {
			t.Fatalf("accepted %s", s)
		}
	}
}

// A suspended browser can miss intermediate snapshots. Its first invalidation
// must stay visible while a faster browser observes each individual revision.
func TestSlowRevisionSubscriber(t *testing.T) {
	var stream revisions
	_, slow := stream.watch()
	for revision := 1; revision <= 3; revision++ {
		prior, fast := stream.watch()
		if prior != revision-1 {
			t.Fatalf("fast subscriber saw revision %d", prior)
		}
		stream.publish(revision)
		select {
		case <-fast:
		default:
			t.Fatal("fast subscriber missed update")
		}
	}
	select {
	case <-slow:
	default:
		t.Fatal("slow subscriber missed invalidation")
	}
	latest, next := stream.watch()
	if latest != 3 {
		t.Fatalf("caught up to %d", latest)
	}
	select {
	case <-next:
		t.Fatal("obsolete revision queued")
	default:
	}
}

func TestResourceViewValidation(t *testing.T) {
	sha1 := strings.Repeat("a", 40)
	sha256 := strings.Repeat("f", 64)
	for _, bad := range []any{
		nil,
		object{"kind": "preview", "path": "https://example.invalid"},
		object{"kind": "preview", "path": "/work/../private"},
		object{"kind": "files", "path": "/", "body": "private"},
		object{"kind": "files", "path": "/", "base": sha1},
		object{"kind": "terminal", "path": "/"},
		object{"kind": "changes", "path": "/", "base": nil},
		object{"kind": "changes", "path": "/", "base": "HEAD"},
		object{"kind": "changes", "path": "/", "base": sha1 + "a"},
		object{"kind": "changes", "path": "/", "head": sha1},
		object{"kind": "changes", "path": "/", "base": sha1, "head": nil},
		object{"kind": "changes", "path": "/", "base": sha1, "head": "HEAD"},
		object{"kind": "changes", "path": "/", "base": sha1, "head": sha256},
	} {
		if new(layoutSnapshot).validView(bad) {
			t.Errorf("accepted invalid view %v", bad)
		}
	}
	for _, hash := range []string{sha1, sha256} {
		view := object{"kind": "changes", "path": "/work", "base": hash}
		var snapshot layoutSnapshot
		if !snapshot.validView(view) || snapshot.pinned {
			t.Fatal("working diff classified incorrectly")
		}
		view["head"] = hash
		if !snapshot.validView(view) || !snapshot.pinned {
			t.Fatal("commit comparison classified incorrectly")
		}
	}
}
