// Package webassets serves an immutable snapshot of the public UI. The build
// copies only browser dependencies into the embedded filesystem.
package webassets

import (
	"bytes"
	"compress/gzip"
	"crypto/sha256"
	"fmt"
	"io/fs"
	"net/http"
	"path"
	"regexp"
	"strings"
	"sync"
	"time"
)

var dependencies = map[string][]string{
	"portico.webmanifest": {"portico-192.png", "portico-512.png"},
	"app.bundle.js":       {"ghostty-engine.js", "ghostty.wasm", "xterm-engine.js", "xterm.css", "editor.bundle.js"},
	"ghostty-engine.js":   {"ghostty-web.js"},
	"xterm-engine.js":     {"paint.js", "xterm.mjs", "addon-fit.mjs", "addon-search.mjs", "addon-webgl.mjs"},
	"style.css":           {"mono.woff2", "bold.woff2", "symbols.woff2", "nerd.woff2"},
}
var (
	groups     = regexp.MustCompile(`(?s)<!-- bundle -->(.*?)<!-- /bundle -->`)
	references = regexp.MustCompile(`(?:src|href)="/([a-z0-9.-]+\.(?:js|css|woff2|svg|png|webmanifest))"`)
)

type file struct {
	data, brotli []byte
	version      string
	compressed   func() []byte
}

func asset(data []byte) *file {
	return &file{data: data, version: fmt.Sprintf("%x", sha256.Sum256(data))[:24], compressed: sync.OnceValue(func() []byte {
		var out bytes.Buffer
		w := gzip.NewWriter(&out)
		_, _ = w.Write(data)
		_ = w.Close()
		return out.Bytes()
	})}
}

type assets struct {
	files, bundles map[string]*file
}

// With a development directory only existing public names can be overridden.
// Always source vendor modules and fonts from the matching executable.
func New(root fs.FS, dev fs.FS) (http.Handler, error) {
	base := map[string]*file{}
	entries, err := fs.ReadDir(root, ".")
	if err != nil {
		return nil, err
	}
	for _, entry := range entries {
		name := entry.Name()
		data, err := fs.ReadFile(root, name)
		if err != nil {
			return nil, err
		}
		if original, ok := strings.CutSuffix(name, ".br"); ok {
			// fs.ReadDir is sorted. A sidecar follows its uncompressed file.
			if base[original] == nil {
				return nil, fmt.Errorf("missing source for %s", name)
			}
			base[original].brotli = data
			continue
		}
		base[name] = asset(data)
	}
	if base["index.html"] == nil {
		return nil, fmt.Errorf("missing UI, run mise run web-build")
	}
	if dev == nil {
		return build(base), nil
	}
	var mu sync.Mutex
	current := build(base)
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		mu.Lock()
		if r.URL.Path == "/" || r.URL.Path == "/index.html" {
			changed := false
			for name, f := range base {
				if data, err := fs.ReadFile(dev, name); err == nil && !bytes.Equal(data, f.data) {
					base[name] = asset(data)
					changed = true
				}
			}
			if changed {
				current = build(base)
			}
		}
		a := current
		mu.Unlock()
		a.ServeHTTP(w, r)
	}), nil
}

func build(base map[string]*file) *assets {
	a := &assets{map[string]*file{}, map[string]*file{}}
	var revision func(string) *file
	revision = func(name string) *file {
		if f := a.files[name]; f != nil {
			return f
		}
		f := base[name]
		if f == nil {
			return nil
		}
		for _, child := range dependencies[name] {
			if dep := revision(child); dep != nil {
				ref := "/" + child
				f = asset(bytes.ReplaceAll(f.data, []byte(ref), []byte(ref+"?v="+dep.version)))
			}
		}
		a.files[name] = f
		return f
	}
	for name := range base {
		revision(name)
	}
	html := groups.ReplaceAllFunc(base["index.html"].data, func(group []byte) []byte {
		refs := references.FindAllSubmatch(group, -1)
		if len(refs) == 0 {
			return group
		}
		first := string(refs[0][1])
		var buf bytes.Buffer
		for _, ref := range refs {
			name := string(ref[1])
			f := a.files[name]
			if f == nil || !strings.HasSuffix(name, ".css") {
				return group
			}
			fmt.Fprintf(&buf, "\n/* %s */\n", name)
			buf.Write(f.data)
		}
		b := asset(buf.Bytes())
		a.bundles[first] = b
		url := "/" + first + "?bundle=" + b.version
		return []byte(`<link rel="stylesheet" href="` + url + `" />`)
	})
	html = references.ReplaceAllFunc(html, func(ref []byte) []byte {
		name := string(references.FindSubmatch(ref)[1])
		if f := a.files[name]; f != nil {
			return []byte(string(ref[:len(ref)-1]) + "?v=" + f.version + `"`)
		}
		return ref
	})
	a.files["index.html"] = asset(html)
	return a
}

func (a *assets) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	name := strings.TrimPrefix(r.URL.Path, "/")
	if name == "" {
		name = "index.html"
	}
	q := r.URL.Query()
	f, expected := a.files[name], q.Get("v")
	if q.Has("bundle") {
		f, expected = a.bundles[name], q.Get("bundle")
	}
	if f == nil {
		http.NotFound(w, r)
		return
	}
	h := w.Header()
	h.Set("Cache-Control", "no-cache")
	if name != "index.html" && expected == f.version {
		h.Set("Cache-Control", "public, max-age=31536000, immutable")
	}
	data := f.data
	ext := path.Ext(name)
	switch ext {
	case ".js", ".mjs":
		h.Set("Content-Type", "text/javascript")
	case ".wasm":
		h.Set("Content-Type", "application/wasm")
	case ".html":
		h.Set("Content-Type", "text/html; charset=utf-8")
	case ".css":
		h.Set("Content-Type", "text/css; charset=utf-8")
	case ".webmanifest":
		h.Set("Content-Type", "application/manifest+json")
	case ".png":
		h.Set("Content-Type", "image/png")
	case ".svg":
		h.Set("Content-Type", "image/svg+xml")
	case ".woff2":
		h.Set("Content-Type", "font/woff2")
	case ".LICENSE":
		h.Set("Content-Type", "text/plain; charset=utf-8")
	}
	if ext == ".html" || ext == ".js" || ext == ".mjs" || ext == ".css" || ext == ".wasm" {
		h.Set("Vary", "Accept-Encoding")
		if r.Header.Get("Range") == "" {
			header := r.Header.Get("Accept-Encoding")
			switch {
			case f.brotli != nil && accepts(header, "br"):
				h.Set("Content-Encoding", "br")
				data = f.brotli
			case accepts(header, "gzip"):
				h.Set("Content-Encoding", "gzip")
				data = f.compressed()
			}
		}
	}
	h.Set("ETag", `W/"`+f.version+`"`)
	http.ServeContent(w, r, name, time.Time{}, bytes.NewReader(data))
}

func accepts(header, encoding string) bool {
	for s := range strings.SplitSeq(header, ",") {
		if strings.EqualFold(strings.TrimSpace(s), encoding) {
			return true
		}
	}
	return false
}
