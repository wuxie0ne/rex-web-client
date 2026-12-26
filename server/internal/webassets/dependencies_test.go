package webassets

import (
	"net/http/httptest"
	"regexp"
	"strings"
	"testing"
	"testing/fstest"
)

func TestDynamicImportInvalidation(t *testing.T) {
	base := fstest.MapFS{
		"index.html":        {Data: []byte(`<script type="module" src="/app.bundle.js"></script><script src="/other.js"></script>`)},
		"app.bundle.js":     {Data: []byte(`import("/ghostty-engine.js");import("/editor.bundle.js")`)},
		"ghostty-engine.js": {Data: []byte(`import "./ghostty-web.js"`)},
		"ghostty-web.js":    {Data: []byte("first")},
		"editor.bundle.js":  {Data: []byte("editor")},
		"other.js":          {Data: []byte("unrelated")},
	}
	dev := fstest.MapFS{}
	h, err := New(base, dev)
	if err != nil {
		t.Fatal(err)
	}
	get := func(url string) *httptest.ResponseRecorder {
		t.Helper()
		w := httptest.NewRecorder()
		h.ServeHTTP(w, httptest.NewRequest("GET", url, nil))
		if w.Code != 200 {
			t.Fatalf("%s returned %d", url, w.Code)
		}
		return w
	}
	ref := regexp.MustCompile(`/[a-z.-]+\.js\?v=[0-9a-f]{24}`)
	chain := func() ([]string, string) {
		t.Helper()
		html := get("/").Body.String()
		if !strings.Contains(html, `<script type="module" src="/app.bundle.js?v=`) {
			t.Fatal("missing module URL")
		}
		page := ref.FindAllString(html, -1)
		if len(page) != 2 {
			t.Fatal("missing script versions")
		}
		paths := []string{page[0]}
		for range 2 {
			next := ref.FindString(get(paths[len(paths)-1]).Body.String())
			if next == "" {
				t.Fatal("missing version on import")
			}
			paths = append(paths, next)
		}
		return paths, page[1]
	}
	before, other := chain()
	if !strings.Contains(get(before[0]).Body.String(), "/editor.bundle.js?v=") {
		t.Fatal("editor URL missing version")
	}
	dev["ghostty-web.js"] = &fstest.MapFile{Data: []byte("second")}
	after, unchanged := chain()
	if other != unchanged || get(after[2]).Body.String() != "second" {
		t.Fatal("wrong revision after edit")
	}
	for i, old := range before {
		if old == after[i] || get(old).Header().Get("Cache-Control") != "no-cache" ||
			!strings.Contains(get(after[i]).Header().Get("Cache-Control"), "immutable") {
			t.Fatalf("stale dependency at %s", old)
		}
	}
	dev["app.bundle.js"] = &fstest.MapFile{Data: []byte("export const probe = true")}
	probe := ref.FindString(get("/").Body.String())
	if get(probe).Body.String() != "export const probe = true" {
		t.Fatal("development override did not replace the app module")
	}
}
