package web

import (
	"context"
	"encoding/json"
	"io"
	"mime"
	"net/http"
	"net/url"
	"path"
	"strings"
	"sync/atomic"
	"time"

	"github.com/coder/websocket"
)

type copyRequest struct {
	Source struct{ Host, Path string }
	Path   string
	Size   *int64
}

func (c copyRequest) valid(destination string) bool {
	return c.Source.Host != "" && c.Source.Host != destination &&
		c.Size != nil && *c.Size >= 0 && *c.Size < 1<<53 &&
		strings.HasPrefix(c.Source.Path, "/") && resourcePath(c.Source.Path) &&
		strings.HasPrefix(c.Path, "/") && resourcePath(c.Path) &&
		c.Path != "/" && path.Base(c.Source.Path) == path.Base(c.Path)
}

// The browser authorizes publication after the last progress report. Only
// metadata crosses this socket. File bytes stay on the two host connections.
func (h *browserHost) copyFile(w http.ResponseWriter, r *http.Request) {
	select {
	case h.uploads <- struct{}{}:
		defer func() { <-h.uploads }()
	default:
		w.WriteHeader(429)
		return
	}
	browser := h.socket(w, r, 32<<10, false)
	if browser == nil {
		return
	}
	defer browser.CloseNow()
	ctx, cancel := context.WithCancel(r.Context())
	defer cancel()
	timer := time.AfterFunc(30*time.Second, cancel)
	defer timer.Stop()
	var req copyRequest
	kind, header, err := browser.Read(ctx)
	if err != nil || kind != websocket.MessageText || json.Unmarshal(header, &req) != nil || !req.valid(h.host) {
		_ = socketJSON(ctx, browser, object{"error": 400})
		return
	}
	source := h.hosts.Endpoint(req.Source.Host)
	allowed := func() bool {
		return source != nil && h.hosts.Endpoint(req.Source.Host) == source && h.current() && authorized(r)
	}
	if !allowed() {
		_ = socketJSON(ctx, browser, object{"error": 403})
		return
	}
	var ready atomic.Bool
	commit := make(chan struct{})
	go func() {
		k, b, err := browser.Read(ctx)
		if err != nil || !ready.Load() || k != websocket.MessageText || string(b) != "commit" {
			cancel()
			return
		}
		close(commit)
	}()
	status := h.relayCopy(ctx, source, req, allowed, func(offset int64) error {
		timer.Reset(30 * time.Second)
		ready.Store(offset == *req.Size)
		if err := socketJSON(ctx, browser, object{"received": offset}); err != nil {
			return err
		}
		if offset == *req.Size {
			select {
			case <-commit:
			case <-ctx.Done():
				return ctx.Err()
			}
		}
		return nil
	})
	if status == 200 {
		_ = socketJSON(ctx, browser, object{"done": true})
	} else if status != 0 {
		_ = socketJSON(ctx, browser, object{"error": status})
	}
}

// Use the execution server's ordinary no-overwrite upload protocol. An
// ambiguous response after commit closes the socket without a success or
// failure message so the caller knows to inspect the destination.
func (h *browserHost) relayCopy(ctx context.Context, source *Endpoint, req copyRequest, allowed func() bool, progress func(int64) error) int {
	res, err := source.Do(ctx, "GET", "files/download", url.Values{"path": {req.Source.Path}}, nil, http.Header{"Accept-Encoding": {"identity"}})
	if err != nil {
		return 502
	}
	defer res.Body.Close()
	switch res.StatusCode {
	case 403, 404, 413:
		return res.StatusCode
	case 200:
	default:
		return 502
	}
	content, _, _ := mime.ParseMediaType(res.Header.Get("Content-Type"))
	if content != "application/octet-stream" {
		return 502
	}
	reader, err := fileReader(res)
	if err != nil {
		return 502
	}
	defer reader.Close()
	size := *req.Size
	encoding := res.Header.Get("Content-Encoding")
	if !res.Uncompressed && (encoding == "" || strings.EqualFold(encoding, "identity")) &&
		res.ContentLength >= 0 && res.ContentLength != size {
		return 412
	}
	if !allowed() {
		return 403
	}
	dest, err := h.Stream(ctx, "files/write", false)
	if err != nil {
		return 502
	}
	defer dest.CloseNow()
	dest.SetReadLimit(4096)
	if socketJSON(ctx, dest, object{"action": "upload", "path": req.Path, "size": size}) != nil {
		return 502
	}
	buf := make([]byte, 256<<10)
	for sent := int64(0); ; {
		offset, done, status := copyAck(ctx, dest)
		if status != 0 {
			return status
		}
		if done || offset != sent {
			return 502
		}
		if !allowed() {
			return 403
		}
		if sent == size {
			if n, err := io.ReadFull(reader, buf[:1]); n != 0 {
				return 412
			} else if err != io.EOF {
				return 502
			}
		}
		if progress(sent) != nil {
			return 502
		}
		if sent == size {
			break
		}
		packet := buf[:min(int64(len(buf)), size-sent)]
		if _, err := io.ReadFull(reader, packet); err != nil {
			if err == io.EOF || err == io.ErrUnexpectedEOF {
				return 412
			}
			return 502
		}
		if !allowed() {
			return 403
		}
		if dest.Write(ctx, websocket.MessageBinary, packet) != nil {
			return 502
		}
		sent += int64(len(packet))
	}
	if !allowed() {
		return 403
	}
	if dest.Write(ctx, websocket.MessageText, []byte("commit")) != nil {
		return 0
	}
	_, done, status := copyAck(ctx, dest)
	if done {
		return 200
	}
	if status == 502 {
		return 0
	}
	return status
}

func copyAck(ctx context.Context, conn *websocket.Conn) (int64, bool, int) {
	var ack struct {
		Received *int64
		Done     bool
		Error    int
	}
	kind, data, err := conn.Read(ctx)
	if err == nil && kind == websocket.MessageText && json.Unmarshal(data, &ack) == nil {
		switch ack.Error {
		case 400, 403, 404, 409, 413, 507:
			return 0, false, ack.Error
		case 0:
			if ack.Done && ack.Received == nil {
				return 0, true, 0
			}
			if !ack.Done && ack.Received != nil {
				return *ack.Received, false, 0
			}
		}
	}
	return 0, false, 502
}
