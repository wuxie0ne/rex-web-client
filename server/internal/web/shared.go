// Package web is the browser gateway. Only the selected execution host
// may interpret paths, own PTYs, or launch processes.
package web

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"os"
	"path/filepath"
	"strconv"
	"sync"
	"time"
	"unicode/utf8"

	"ade/server/internal/state"
	"github.com/coder/websocket"
)

type object = map[string]any

func str(v any) string { s, _ := v.(string); return s }

func decodeJSON(data []byte, dst any) error {
	if !utf8.Valid(data) {
		return errors.New("invalid UTF-8")
	}
	d := json.NewDecoder(bytes.NewReader(data))
	d.UseNumber()
	if err := d.Decode(dst); err != nil {
		return err
	}
	if d.Decode(new(any)) != io.EOF {
		return errors.New("trailing JSON")
	}
	return nil
}

func readJSON(r *http.Request, limit int64, dst any) error {
	data, err := io.ReadAll(http.MaxBytesReader(nil, r.Body, limit))
	if err != nil {
		return err
	}
	return decodeJSON(data, dst)
}

func writeJSON(w http.ResponseWriter, status int, v any) {
	data, err := json.Marshal(v)
	if err != nil {
		http.Error(w, "invalid response", 500)
		return
	}
	w.Header().Set("Content-Type", "application/json")
	w.Header().Set("Cache-Control", "no-store")
	w.WriteHeader(status)
	_, _ = w.Write(data)
}

func writeState(path string, v any) error {
	if err := os.MkdirAll(filepath.Dir(path), 0700); err != nil {
		return err
	}
	return state.JSON(path, v)
}

// Revisions invalidate a browser's snapshot. A single shared channel
// wakes readers without blocking a writer or queueing outdated revisions.
type revisions struct {
	mu      sync.Mutex
	current int
	changed chan struct{}
}

func (v *revisions) publish(revision int) {
	v.mu.Lock()
	defer v.mu.Unlock()
	v.current = revision
	if v.changed != nil {
		close(v.changed)
		v.changed = nil
	}
}

func (v *revisions) watch() (int, <-chan struct{}) {
	v.mu.Lock()
	defer v.mu.Unlock()
	if v.changed == nil {
		v.changed = make(chan struct{})
	}
	return v.current, v.changed
}

func (v *revisions) events(w http.ResponseWriter, r *http.Request) {
	ws, err := websocket.Accept(w, r, nil)
	if err != nil {
		return
	}
	defer ws.CloseNow()
	ctx := ws.CloseRead(r.Context())
	go heartbeat(ctx, ws)
	for {
		revision, next := v.watch()
		send, cancel := context.WithTimeout(ctx, 10*time.Second)
		err = ws.Write(send, websocket.MessageText, []byte(strconv.Itoa(revision)))
		cancel()
		if err != nil {
			return
		}
		select {
		case <-ctx.Done():
			return
		case <-next:
		}
	}
}
