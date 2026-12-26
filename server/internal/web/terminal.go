package web

import (
	"bytes"
	"context"
	"errors"
	"net/http"
	"net/url"
	"path"
	"strings"
	"unicode"

	"github.com/coder/websocket"
)

func (h *browserHost) capture(ctx context.Context, id string) (object, error) {
	data, err := h.Request(ctx, "terminals/"+id+"/snapshot", nil, nil)
	if err != nil {
		return nil, err
	}
	if _, ok := data["text"].(string); !ok || (data["scope"] != "screen" && data["scope"] != "history") {
		return nil, errHostResponse
	}
	return data, nil
}

func (h *browserHost) terminalTool(w http.ResponseWriter, r *http.Request) {
	if r.Method == "HEAD" {
		w.WriteHeader(405)
		return
	}
	q := r.URL.Query()
	sid, bid := q.Get("session_id"), q.Get("block_id")
	id, ok := terminalID(sid, bid)
	if !ok {
		w.WriteHeader(400)
		return
	}
	select {
	case h.tools <- struct{}{}:
		defer func() { <-h.tools }()
	default:
		w.WriteHeader(429)
		return
	}
	action := path.Base(r.Pattern)
	if action == "capture" {
		if q.Has("format") && q.Get("format") != "text" {
			w.WriteHeader(400)
			return
		}
		data, err := h.capture(r.Context(), id)
		if !h.check(w, r) {
			return
		}
		if err != nil {
			w.WriteHeader(502)
			return
		}
		w.Header().Set("Content-Type", "application/octet-stream")
		w.Header().Set("Content-Disposition", `attachment; filename="terminal.txt"`)
		w.Header().Set("X-Content-Type-Options", "nosniff")
		w.Header().Set("X-Capture-Scope", str(data["scope"]))
		complete := "0"
		if data["complete"] == true {
			complete = "1"
		}
		w.Header().Set("X-Capture-Complete", complete)
		_, _ = w.Write([]byte(str(data["text"])))
		return
	}
	name := q.Get("path")
	if !resourcePath(name) {
		w.WriteHeader(400)
		return
	}
	row, err := describeTerminal(r.Context(), h.Endpoint, sid, bid)
	if err != nil {
		terminalError(w, err, 502)
		return
	}
	if !strings.HasPrefix(name, "/") && name != "~" && !strings.HasPrefix(name, "~/") {
		cwd := str(row["cwd"])
		if !path.IsAbs(cwd) {
			w.WriteHeader(404)
			return
		}
		name = path.Join(cwd, name)
	}
	params := url.Values{"path": {name}}
	if action == "tree" {
		params.Set("prefix", q.Get("prefix"))
	}
	h.forwardFile(w, r, "files/"+action, params)
}

func (h *browserHost) terminal(w http.ResponseWriter, r *http.Request) {
	q := r.URL.Query()
	sid := q.Get("session_id")
	id, ok := terminalID(sid, q.Get("block_id"))
	if !ok {
		w.WriteHeader(400)
		return
	}
	browser := h.socket(w, r, 12<<20, true)
	if browser == nil {
		return
	}
	defer browser.CloseNow()
	ctx, cancel := context.WithCancel(r.Context())
	defer cancel()
	go heartbeat(ctx, browser)
	// The host accepts local page input only for this exact terminal. Never
	// pass arbitrary browser selectors or retry an attachment's input.
	upstream, err := h.Stream(ctx, "terminals/"+id+"/stream?local_input="+id, true)
	if err != nil {
		var fault *HostError
		if errors.As(err, &fault) && (fault.Status == 404 || fault.Status == 410) {
			err = h.finishedTerminal(ctx, browser, id)
		}
		_ = browser.Close(h.socketStatus(err), "")
		return
	}
	defer upstream.CloseNow()
	go heartbeat(ctx, upstream)
	copyFrames := func(from, to *websocket.Conn) pump {
		return func(ctx context.Context) error {
			// Keep one complete frame per direction. Drop oversized buffers
			// after large pastes or snapshots so idle panes stay cheap.
			var frame bytes.Buffer
			for {
				kind, reader, err := from.Reader(ctx)
				if err != nil {
					return err
				}
				_, err = frame.ReadFrom(reader)
				if err != nil {
					return err
				}
				if !h.current() || !authorized(r) {
					return context.Canceled
				}
				if err := to.Write(ctx, kind, frame.Bytes()); err != nil {
					return err
				}
				if frame.Cap() > 64<<10 {
					frame = bytes.Buffer{}
				} else {
					frame.Reset()
				}
			}
		}
	}
	h.relay(ctx, browser, upstream, copyFrames(browser, upstream), copyFrames(upstream, browser))
}

func literalCapture(text string) []byte {
	var result strings.Builder
	result.WriteByte('V')
	for _, ch := range text {
		if ch == '\n' {
			result.WriteString("\r\n")
		} else if ch == '\t' || unicode.IsPrint(ch) {
			result.WriteRune(ch)
		}
	}
	return []byte(result.String())
}

func (h *browserHost) finishedTerminal(ctx context.Context, browser *websocket.Conn, id string) error {
	// A proxy's stream 404 is inconclusive. Confirm absence in a successful
	// list before announcing an exit; otherwise the browser can reconnect.
	payload, err := h.Request(ctx, "terminals", nil, nil)
	if err != nil {
		return err
	}
	rows, ok := terminalRows(payload)
	if !ok || !h.current() {
		return errHostResponse
	}
	for _, row := range rows {
		if row["id"] != id {
			continue
		}
		if row["live"] != false {
			return nil
		}
		snap, err := h.capture(ctx, id)
		if err != nil {
			return err
		}
		if !h.current() {
			return context.Canceled
		}
		if err = socketJSON(ctx, browser, object{"type": "resize", "cols": row["cols"], "rows": row["rows"]}); err != nil {
			return err
		}
		// A captured check is plain text. Never reinterpret its escape bytes.
		if err = browser.Write(ctx, websocket.MessageBinary, literalCapture(str(snap["text"]))); err != nil {
			return err
		}
		return socketJSON(ctx, browser, object{"type": "exit", "code": row["exit_code"]})
	}
	return socketJSON(ctx, browser, object{"type": "exit", "missing": true})
}
