package api

import (
	"compress/gzip"
	"io"
	"net/http"
	"strings"
	"sync"
)

// The API completes JSON responses in a single write. Don't buffer file streams
// or wrap a WebSocket writer, which needs to support connection hijacking.
type jsonResponse struct {
	http.ResponseWriter
	pool   *sync.Pool
	status int
	sent   bool
}

func (w *jsonResponse) Unwrap() http.ResponseWriter { return w.ResponseWriter }
func (w *jsonResponse) WriteHeader(status int) {
	if w.sent || w.status != 0 {
		return
	}
	w.status = status
	if status != 200 || w.Header().Get("Content-Type") != "application/json" {
		w.sent = true
		w.ResponseWriter.WriteHeader(status)
	}
}
func (w *jsonResponse) Write(p []byte) (int, error) {
	if w.status == 0 {
		w.WriteHeader(200)
	}
	if !w.sent {
		w.sent = true
		if len(p) >= 1024 {
			w.Header().Del("Content-Length")
			w.Header().Add("Vary", "Accept-Encoding")
			w.Header().Set("Content-Encoding", "gzip")
			w.ResponseWriter.WriteHeader(200)
			z := w.pool.Get().(*gzip.Writer)
			z.Reset(w.ResponseWriter)
			n, err := z.Write(p)
			if e := z.Close(); err == nil {
				err = e
			}
			// Drop the request and response writer before another caller
			// can borrow the compressor. Reset starts a separate gzip member.
			z.Reset(io.Discard)
			w.pool.Put(z)
			return n, err
		}
		w.ResponseWriter.WriteHeader(w.status)
	}
	return w.ResponseWriter.Write(p)
}
func CompressJSON(next http.Handler) http.Handler {
	pool := &sync.Pool{New: func() any {
		z, _ := gzip.NewWriterLevel(io.Discard, gzip.BestSpeed)
		return z
	}}
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Method == "GET" && r.Header.Get("Upgrade") == "" {
			for _, enc := range strings.Split(r.Header.Get("Accept-Encoding"), ",") {
				if strings.EqualFold(strings.TrimSpace(enc), "gzip") {
					w = &jsonResponse{ResponseWriter: w, pool: pool}
					break
				}
			}
		}
		next.ServeHTTP(w, r)
	})
}
