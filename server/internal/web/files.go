package web

import (
	"bytes"
	"compress/gzip"
	"compress/zlib"
	"context"
	"errors"
	"io"
	"mime"
	"net/http"
	"net/url"
	"path"
	"strconv"
	"strings"
	"time"
)

func fileRoute(method, action string, query url.Values) (string, bool) {
	fixed := (action == "git-diff" || action == "git-status") && query.Has("head")
	if action != "git-files" && !fixed {
		return "files/" + action, true
	}
	root := query.Get("path")
	if method != "GET" || !strings.HasPrefix(root, "/") || !resourcePath(root) {
		return "", false
	}
	for _, values := range query {
		if len(values) != 1 {
			return "", false
		}
	}
	if !fixed {
		return "files/git-files", len(query) == 1
	}
	if !commitPattern.MatchString(query.Get("head")) || !commitPattern.MatchString(query.Get("base")) {
		return "", false
	}
	expected := 3
	if action == "git-diff" {
		expected++
		rel := query.Get("file")
		if rel == "" || strings.HasPrefix(rel, "/") || strings.SplitN(rel, "/", 2)[0] == ".git" || !resourcePath(rel) {
			return "", false
		}
	}
	// Older hosts cannot distinguish an immutable comparison from a live
	// working tree request. Send commit pairs only to the dedicated route.
	return "files/commits/" + action, len(query) == expected
}

func (h *browserHost) files(w http.ResponseWriter, r *http.Request) {
	if r.Method == "HEAD" {
		w.WriteHeader(405)
		return
	}
	action := path.Base(r.Pattern)
	query, err := url.ParseQuery(r.URL.RawQuery)
	route, ok := fileRoute(r.Method, action, query)
	if err != nil || !ok {
		w.WriteHeader(400)
		return
	}
	h.forwardFile(w, r, route, query)
}

func (h *browserHost) forwardFile(w http.ResponseWriter, r *http.Request, route string, query url.Values) {
	action := path.Base(route)
	headers := make(http.Header)
	var body io.Reader
	if r.Method == "POST" {
		raw, err := io.ReadAll(http.MaxBytesReader(w, r.Body, 1<<20))
		if err != nil {
			w.WriteHeader(413)
			return
		}
		body = bytes.NewReader(raw)
		headers.Set("Content-Type", "application/json")
		if action == "git-diff" {
			headers.Set("Content-Type", "application/octet-stream")
		}
	}
	if action == "download" {
		headers.Set("Accept-Encoding", "identity")
	}
	if !h.check(w, r) {
		return
	}
	// Bound inactivity, not the total duration of a progressing download.
	ctx, cancel := context.WithCancel(r.Context())
	defer cancel()
	timeout := 35 * time.Second
	if action == "delete" {
		timeout = 130 * time.Second
	}
	timer := time.AfterFunc(timeout, cancel)
	defer timer.Stop()
	resp, err := h.Do(ctx, r.Method, route, query, body, headers)
	if err != nil {
		if h.check(w, r) {
			w.WriteHeader(502)
		}
		return
	}
	defer resp.Body.Close()
	if !h.check(w, r) {
		return
	}
	if resp.StatusCode != 200 {
		switch resp.StatusCode {
		case 400, 403, 404, 409, 412, 413, 422, 429, 507, 503:
			if state := resp.Header.Get("X-Delete-State"); state == "partial" || state == "unstarted" {
				w.Header().Set("X-Delete-State", state)
			}
			w.WriteHeader(resp.StatusCode)
		case 501:
			if strings.HasPrefix(route, "files/commits/") {
				w.WriteHeader(501)
			} else {
				w.WriteHeader(502)
			}
		default:
			w.WriteHeader(502)
		}
		return
	}
	mimeType, _, _ := mime.ParseMediaType(resp.Header.Get("Content-Type"))
	if action == "download" && mimeType != "application/octet-stream" || action != "download" && mimeType != "application/json" {
		w.WriteHeader(502)
		return
	}
	// A reverse proxy may compress even when identity was requested.
	source, err := fileReader(resp)
	if err != nil {
		w.WriteHeader(502)
		return
	}
	defer source.Close()
	if action != "download" {
		const maxMetadata = 16 << 20
		payload, err := io.ReadAll(io.LimitReader(source, maxMetadata+1))
		if !h.check(w, r) {
			return
		}
		if err != nil || len(payload) > maxMetadata {
			w.WriteHeader(502)
			return
		}
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write(payload)
		return
	}
	name := path.Base(r.URL.Query().Get("path"))
	w.Header().Set("Content-Disposition", "attachment; filename*=UTF-8''"+strings.ReplaceAll(url.QueryEscape(name), "+", "%20"))
	w.Header().Set("Content-Type", mimeType)
	w.Header().Set("X-Content-Type-Options", "nosniff")
	w.Header().Set("Cache-Control", "private, no-store")
	encoding := resp.Header.Get("Content-Encoding")
	if !resp.Uncompressed && (encoding == "" || strings.EqualFold(encoding, "identity")) && resp.ContentLength >= 0 {
		w.Header().Set("Content-Length", strconv.FormatInt(resp.ContentLength, 10))
	}
	w.WriteHeader(200)
	control := http.NewResponseController(w)
	_ = control.Flush()
	buf := make([]byte, 64<<10)
	for {
		timer.Reset(timeout)
		n, err := source.Read(buf)
		if !authorized(r) || !h.current() {
			panic(http.ErrAbortHandler)
		}
		if n > 0 {
			if _, e := w.Write(buf[:n]); e != nil {
				return
			}
			if e := control.Flush(); e != nil {
				return
			}
		}
		if err == io.EOF {
			return
		}
		// A short response must not look like a completed chunked download.
		if err != nil {
			panic(http.ErrAbortHandler)
		}
	}
}
func fileReader(resp *http.Response) (io.ReadCloser, error) {
	switch strings.ToLower(resp.Header.Get("Content-Encoding")) {
	case "", "identity":
		return io.NopCloser(resp.Body), nil
	case "gzip":
		return gzip.NewReader(resp.Body)
	case "deflate":
		return zlib.NewReader(resp.Body)
	default:
		return nil, errors.New("unsupported content encoding")
	}
}
