package host

import (
	"compress/gzip"
	"net/http"
	"strings"
)

// The API completes JSON responses in a single write. Don't buffer file streams
// or wrap a WebSocket writer, which needs to support connection hijacking.
type jsonResponse struct {
	http.ResponseWriter
	status int
	sent   bool
}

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
			z, _ := gzip.NewWriterLevel(w.ResponseWriter, gzip.BestSpeed)
			n, err := z.Write(p)
			if e := z.Close(); err == nil {
				err = e
			}
			return n, err
		}
		w.ResponseWriter.WriteHeader(w.status)
	}
	return w.ResponseWriter.Write(p)
}
func compress(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Method == "GET" && r.Header.Get("Upgrade") == "" {
			for _, enc := range strings.Split(r.Header.Get("Accept-Encoding"), ",") {
				if strings.EqualFold(strings.TrimSpace(enc), "gzip") {
					w = &jsonResponse{ResponseWriter: w}
					break
				}
			}
		}
		next.ServeHTTP(w, r)
	})
}
