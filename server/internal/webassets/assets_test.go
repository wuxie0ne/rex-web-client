package webassets

import (
	"compress/gzip"
	"io"
	"net/http/httptest"
	"regexp"
	"strings"
	"testing"
	"testing/fstest"
)

func TestBundleAndCache(t *testing.T) {
	base := fstest.MapFS{
		"index.html": {Data: []byte(`<!-- bundle --><link rel="stylesheet" href="/a.css"><link rel="stylesheet" href="/b.css"><!-- /bundle -->`)},
		"a.css":      {Data: []byte("p{color:red}")},
		"b.css":      {Data: []byte("p{color:blue}")},
	}
	dev := fstest.MapFS{"config.json": {Data: []byte("private")}}
	h, err := New(base, dev)
	if err != nil {
		t.Fatal(err)
	}
	get := func(url, key, value string) *httptest.ResponseRecorder {
		w := httptest.NewRecorder()
		r := httptest.NewRequest("GET", url, nil)
		if key != "" {
			r.Header.Set(key, value)
		}
		h.ServeHTTP(w, r)
		return w
	}
	bundle := func() string {
		ref := regexp.MustCompile(`/a.css\?bundle=[a-f0-9]{24}`).FindString(get("/", "", "").Body.String())
		if ref == "" {
			t.Fatal("no bundle")
		}
		return ref
	}
	url := bundle()
	w := get(url, "Accept-Encoding", "gzip")
	z, err := gzip.NewReader(w.Body)
	if err != nil {
		t.Fatal(err)
	}
	defer z.Close()
	b, err := io.ReadAll(z)
	if err != nil || !strings.Contains(string(b), "p{color:red}") || !strings.Contains(string(b), "p{color:blue}") || !strings.Contains(w.Header().Get("Cache-Control"), "immutable") {
		t.Fatal("bad bundle")
	}
	if get(url, "If-None-Match", w.Header().Get("ETag")).Code != 304 || get(url, "Range", "bytes=0-1").Code != 206 {
		t.Fatal("conditional transfer failed")
	}
	dev["b.css"] = &fstest.MapFile{Data: []byte("p{color:green}")}
	if bundle() == url || get(url, "", "").Header().Get("Cache-Control") != "no-cache" {
		t.Fatal("stale version cached")
	}
	if get("/config.json", "", "").Code != 404 {
		t.Fatal("exposed non-public file")
	}
}

func TestPrecompressedRuntime(t *testing.T) {
	h, err := New(fstest.MapFS{"index.html": {}, "ghostty.wasm": {Data: []byte("raw")}, "ghostty.wasm.br": {Data: []byte("encoded")}}, nil)
	if err != nil {
		t.Fatal(err)
	}
	for header, want := range map[string]string{"gzip, br": "encoded", "br;q=0": "raw", "": "raw"} {
		r := httptest.NewRequest("GET", "/ghostty.wasm", nil)
		r.Header.Set("Accept-Encoding", header)
		w := httptest.NewRecorder()
		h.ServeHTTP(w, r)
		if w.Body.String() != want || (w.Header().Get("Content-Encoding") == "br") != (want == "encoded") {
			t.Fatal(header)
		}
	}
	w := httptest.NewRecorder()
	h.ServeHTTP(w, httptest.NewRequest("GET", "/ghostty.wasm.br", nil))
	if w.Code != 404 {
		t.Fatal("sidecar exposed")
	}
}
