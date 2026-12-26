package api

import (
	"bytes"
	"compress/gzip"
	"io"
	"net/http"
	"net/http/httptest"
	"strconv"
	"testing"
)

func TestIndependentCompressedResponses(t *testing.T) {
	h := CompressJSON(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		w.Write([]byte(r.Header.Get("X-Test-Payload")))
	}))
	for i, n := range []int{128 << 10, 1024, 1023, 4096, 8192} {
		payload := bytes.Repeat([]byte{byte('a' + i)}, n)
		rr := httptest.NewRecorder()
		req := httptest.NewRequest("GET", "/v1/agents", nil)
		req.Header.Set("X-Test-Payload", string(payload))
		if i != 3 {
			req.Header.Set("Accept-Encoding", "br, gzip")
		}
		h.ServeHTTP(rr, req)
		if n < 1024 || i == 3 {
			if rr.Header().Get("Content-Encoding") != "" || !bytes.Equal(rr.Body.Bytes(), payload) {
				t.Fatal("unexpected compression")
			}
			continue
		}
		if rr.Header().Get("Content-Encoding") != "gzip" {
			t.Fatal("missing gzip header")
		}
		z, err := gzip.NewReader(rr.Body)
		if err != nil {
			t.Fatal(err)
		}
		got, err := io.ReadAll(z)
		if err != nil || z.Close() != nil || !bytes.Equal(got, payload) {
			t.Fatal("invalid or shared gzip stream")
		}
	}
}

func BenchmarkCompressedJSON(b *testing.B) {
	for _, count := range []int{16, 128, 2048} {
		data := bytes.Repeat([]byte(`{"name":"Example","state":"running","profile":"Example","turn":1},`), count)
		data = append([]byte{'['}, data...)
		data[len(data)-1] = ']'
		b.Run(strconv.Itoa(len(data)), func(b *testing.B) {
			h := CompressJSON(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
				w.Header().Set("Content-Type", "application/json")
				w.Write(data)
			}))
			req := httptest.NewRequest("GET", "/v1/agents", nil)
			req.Header.Set("Accept-Encoding", "gzip")
			b.ReportAllocs()
			b.SetBytes(int64(len(data)))
			for b.Loop() {
				out := httptest.NewRecorder()
				h.ServeHTTP(out, req)
				if out.Header().Get("Content-Encoding") != "gzip" {
					b.Fatal("uncompressed")
				}
			}
		})
	}
}
