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
		"index.html":        {Data: []byte(`<script src="/engines.js"></script><script src="/other.js"></script>`)},
		"engines.js":        {Data: []byte(`import("./ghostty-engine.js")`)},
		"ghostty-engine.js": {Data: []byte(`import "./ghostty-web.js"`)},
		"ghostty-web.js":    {Data: []byte("first")},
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
		page := ref.FindAllString(get("/").Body.String(), -1)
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
}
