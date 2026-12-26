package terminal

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"slices"
	"sync"
	"sync/atomic"
	"time"
	"unicode/utf8"

	"github.com/coder/websocket"
	"github.com/coder/websocket/wsjson"
)

// All viewers have an independent read-only core attachment. The single
// lazy writer serializes keystrokes at the chosen grid size. Web input and
// grid ownership are separate, so a phone reply cannot resize a desktop.
type hub struct {
	svc      *Service
	id, addr string

	// refs and expiry are protected by Service.mu.
	refs   int
	expiry *time.Timer

	mu         sync.Mutex
	viewers    []*viewer
	owner      *viewer
	writer     *stream
	writerSize grid
}
type viewer struct {
	h       *hub
	ctx     context.Context
	ws      *websocket.Conn
	ready   atomic.Bool
	visible bool // protected by hub.mu
	changed chan struct{}
	clip    clipboard
}

func (s *Service) acquire(r record) *hub {
	s.mu.Lock()
	defer s.mu.Unlock()
	if s.lifetime.Err() != nil {
		return nil
	}
	h := s.hubs[r.id()]
	if h == nil {
		h = &hub{svc: s, id: r.id(), addr: r.Address}
		s.hubs[h.id] = h
	} else if h.addr != r.Address {
		return nil
	}
	if h.expiry != nil {
		h.expiry.Stop()
		h.expiry = nil
	}
	h.refs++
	return h
}
func (h *hub) stop() {
	if h.expiry != nil {
		h.expiry.Stop()
		h.expiry = nil
	}
	h.mu.Lock()
	defer h.mu.Unlock()
	if h.writer != nil {
		h.writer.Close()
		h.writer = nil
	}
	delete(h.svc.hubs, h.id)
}
func (h *hub) drop(v *viewer, ordered bool) {
	h.mu.Lock()
	h.release(v)
	h.viewers = slices.DeleteFunc(h.viewers, func(x *viewer) bool { return x == v })
	keep := h.writer != nil && !ordered
	h.mu.Unlock()
	s := h.svc
	s.mu.Lock()
	defer s.mu.Unlock()
	h.refs--
	if h.refs != 0 || s.hubs[h.id] != h {
		return
	}
	if !keep {
		h.stop()
		return
	}
	// hc 0.1.23 reverts to a headless grid on last-writer detach. Keep the
	// writer briefly over a browser reconnect, never retain an owner or input.
	var timer *time.Timer
	timer = time.AfterFunc(6*time.Second, func() {
		s.mu.Lock()
		defer s.mu.Unlock()
		if h.expiry == timer && h.refs == 0 {
			h.stop()
		}
	})
	h.expiry = timer
}

func (h *hub) setOwner(owner *viewer) {
	if h.owner == owner {
		return
	}
	h.owner = owner
	for _, v := range h.viewers {
		select {
		case v.changed <- struct{}{}:
		default:
		}
	}
}
func (h *hub) release(v *viewer) {
	if h.owner == v {
		h.setOwner(nil)
	}
}
func (v *viewer) ownership() string {
	h := v.h
	h.mu.Lock()
	defer h.mu.Unlock()
	if h.owner == v {
		return "self"
	}
	if h.owner == nil {
		return "free"
	}
	return "other"
}
func (h *hub) automaticViewer() *viewer {
	if h.owner != nil {
		return h.owner
	}
	for _, v := range h.viewers {
		if v.ready.Load() && v.visible && v.ctx.Err() == nil {
			return v
		}
	}
	return nil
}
func (h *hub) size(ctx context.Context) (grid, error) {
	c, err := dial(ctx, h.svc.socket)
	if err != nil {
		return grid{}, err
	}
	defer c.Close()
	var r record
	if err = c.call("terminal.get", object{"terminal": h.addr}, &r); err != nil {
		return grid{}, err
	}
	if r.Address != h.addr || r.id() != h.id {
		return grid{}, missing
	}
	return r.grid, nil
}
func (h *hub) connect(ctx context.Context, automatic bool) error {
	if h.writer != nil {
		if !automatic && h.writerSize == (grid{}) {
			size, err := h.size(ctx)
			if err != nil {
				return err
			}
			if err = h.writer.write(resizeFrame, size.bytes()); err != nil {
				return err
			}
			h.writerSize = size
		}
		return nil
	}
	c, err := dial(h.svc.lifetime, h.svc.socket)
	if err != nil {
		return err
	}
	if automatic && !slices.Contains(c.Features, "automatic_input") {
		c.Close()
		return nil
	}
	size, err := h.size(ctx)
	if err != nil {
		c.Close()
		return err
	}
	writer, err := c.attach(h.addr, h.id, size, false, 0)
	if err != nil {
		c.Close()
		return err
	}
	h.writer = writer
	h.writerSize = size
	go h.drain(writer)
	return nil
}
func (h *hub) drain(w *stream) {
	// The write attachment also receives its own credit-limited output.
	for {
		f, err := w.next()
		if err != nil || f.kind == closeFrame {
			break
		}
	}
	w.Close()
	h.mu.Lock()
	if h.writer == w {
		h.writer = nil
	}
	h.mu.Unlock()
}
func (v *viewer) write(data []byte, automatic bool, target *recipient) (bool, error) {
	h := v.h
	h.mu.Lock()
	defer h.mu.Unlock()
	if !v.visible || v.ctx.Err() != nil || (automatic && h.automaticViewer() != v) {
		return false, nil
	}
	if err := h.connect(v.ctx, automatic); err != nil {
		return false, err
	}
	kind := dataFrame
	if automatic {
		if h.writer == nil || !h.writer.Automatic {
			return false, nil
		}
		kind = automaticFrame
	}
	if target != nil {
		current, ok := h.recipient(v.ctx)
		if !ok || current != *target {
			return false, nil
		}
	}
	if err := v.ctx.Err(); err != nil {
		return false, err
	}
	err := h.writer.write(kind, data)
	return err == nil, err
}
func (v *viewer) resize(size grid, take bool) error {
	if size.Cols < 10 || size.Cols > 600 || size.Rows < 3 || size.Rows > 240 {
		return invalid
	}
	h := v.h
	h.mu.Lock()
	if h.owner != nil && h.owner != v && !take {
		h.mu.Unlock()
		return v.message(object{"type": "occupied"})
	}
	defer h.mu.Unlock()
	if err := h.connect(v.ctx, false); err != nil {
		return err
	}
	if err := v.ctx.Err(); err != nil {
		return err
	}
	if err := h.writer.write(resizeFrame, size.bytes()); err != nil {
		return err
	}
	h.writerSize = size
	h.setOwner(v)
	return nil
}
func (v *viewer) message(msg object) error { return wsjson.Write(v.ctx, v.ws, msg) }

func (v *viewer) output(s *stream) error {
	sized, first := false, true
	var tail []byte
	for {
		f, err := s.next()
		if err != nil {
			return err
		}
		switch f.kind {
		case closeFrame:
			var reason struct {
				Reason   string
				ExitCode *int `json:"exit_code"`
			}
			if json.Unmarshal(f.data, &reason) == nil && (reason.Reason == "exited" || reason.Reason == "killed") {
				return v.message(object{"type": "exit", "code": reason.ExitCode})
			}
			return nil
		case resizeFrame, sizeFrame:
			size := grid{int(le.Uint16(f.data)), int(le.Uint16(f.data[2:]))}
			h := v.h
			h.mu.Lock()
			// An external viewer can resize independently. Before typing, confirm
			// the current size rather than trusting a delayed observer notice.
			if size != h.writerSize {
				h.writerSize = grid{}
			}
			h.mu.Unlock()
			if err = v.message(object{"type": "resize", "cols": size.Cols, "rows": size.Rows}); err != nil {
				return err
			}
			sized = true
		case dataFrame:
			if !sized {
				return errProtocol
			}
			kind := byte('D')
			if first {
				kind = 'V'
				first = false
			}
			if err = v.ws.Write(v.ctx, websocket.MessageBinary, append([]byte{kind}, f.data...)); err != nil {
				return err
			}
			if v.ready.Load() {
				continue
			}
			paint := append(tail, f.data...)
			if !paintEnd.Match(paint) {
				tail = bytes.Clone(paint[max(0, len(paint)-7):])
				continue
			}
			s.batch = true
			v.ready.Store(true)
			if err = v.message(object{"type": "ready", "host_instance": v.h.svc.instance, "writable": true, "local_input": true, "resizable": false, "owner": v.ownership()}); err != nil {
				return err
			}
		}
	}
}
func (v *viewer) inputs() error {
	for {
		kind, b, err := v.ws.Read(v.ctx)
		if err != nil {
			return err
		}
		if !v.ready.Load() {
			return invalid
		}
		if kind == websocket.MessageBinary {
			if v.visible {
				if err = v.clip.stage(v, b); err != nil {
					return err
				}
			}
			continue
		}
		var m struct {
			Type    string
			Visible *bool
			Seq     *int
			Data    *string
			grid
		}
		if json.Unmarshal(b, &m) != nil {
			return invalid
		}
		switch {
		case m.Type == "ping":
			if m.Seq != nil && *m.Seq >= 0 && *m.Seq < 1<<31 {
				err = v.message(object{"type": "pong", "seq": *m.Seq})
			}
		case m.Type == "visibility":
			if m.Visible == nil {
				return invalid
			}
			v.h.mu.Lock()
			v.visible = *m.Visible
			if !v.visible {
				v.h.release(v)
			}
			v.h.mu.Unlock()
			if !v.visible {
				v.clip.cancel()
			}
		case !v.visible || m.Type == "ports" || m.Type == "theme":
			continue
		case m.Type == "release":
			v.h.mu.Lock()
			v.h.release(v)
			v.h.mu.Unlock()
		case m.Type == "fit" || m.Type == "take":
			err = v.resize(m.grid, m.Type == "take")
		case m.Type == "input" || m.Type == "automatic":
			if m.Data == nil || utf8.RuneCountInString(*m.Data) > 16384 {
				return invalid
			}
			if *m.Data != "" {
				_, err = v.write([]byte(*m.Data), m.Type == "automatic", nil)
			}
		case m.Type == "paste":
			err = v.clip.paste(v)
		case m.Type == "cancelPaste":
			v.clip.cancel()
		default:
			return invalid
		}
		if err != nil {
			return err
		}
	}
}

func accept(w http.ResponseWriter, r *http.Request) (*websocket.Conn, error) {
	return websocket.Accept(w, r, &websocket.AcceptOptions{CompressionMode: websocket.CompressionNoContextTakeover})
}
func (s *Service) serveStream(w http.ResponseWriter, r *http.Request, row record) {
	ctx, cancel := context.WithCancel(r.Context())
	defer cancel()
	stop := context.AfterFunc(s.lifetime, cancel)
	defer stop()
	h := s.acquire(row)
	if h == nil {
		respond(w, nil, errProtocol)
		return
	}
	v := &viewer{h: h, ctx: ctx, visible: true, changed: make(chan struct{}, 1)}
	ordered := false
	defer func() { h.drop(v, ordered) }()
	c, err := dial(ctx, s.socket)
	if err != nil {
		respond(w, nil, err)
		return
	}
	defer c.Close()
	obs, err := c.attach(h.addr, h.id, grid{80, 24}, true, 1000)
	if err != nil {
		respond(w, nil, err)
		return
	}
	ordered = obs.SizeControl
	v.ws, err = accept(w, r)
	if err != nil {
		return
	}
	v.ws.SetReadLimit(imageLimit + 1)
	h.mu.Lock()
	h.viewers = append(h.viewers, v)
	h.mu.Unlock()
	done := make(chan error, 2)
	go func() { done <- v.inputs() }()
	go func() { done <- v.output(obs) }()
	ticker := time.NewTicker(20 * time.Second)
	defer ticker.Stop()
loop:
	for {
		select {
		case err = <-done:
			break loop
		case <-ctx.Done():
			err = ctx.Err()
			break loop
		case <-v.changed:
			if v.ready.Load() {
				err = v.message(object{"type": "owner", "value": v.ownership()})
			}
		case <-ticker.C:
			err = ping(ctx, v.ws)
		}
		if err != nil {
			break
		}
	}
	v.ready.Store(false)
	code := websocket.StatusNormalClosure
	if errors.Is(err, invalid) {
		code = websocket.StatusPolicyViolation
	} else if err != nil {
		code = websocket.StatusInternalError
	}
	if ctx.Err() == nil {
		v.ws.Close(code, "")
	} else {
		v.ws.CloseNow()
	}
	cancel()
	c.Close()
	v.clip.cancel()
}
func ping(ctx context.Context, ws *websocket.Conn) error {
	t, stop := context.WithTimeout(ctx, 10*time.Second)
	defer stop()
	return ws.Ping(t)
}

// Notifications invalidate a registry snapshot. They never carry raw hc
// metadata to browsers and multiple changes collapse into one refresh.
func (s *Service) events(w http.ResponseWriter, r *http.Request) {
	ctx, cancel := context.WithCancel(r.Context())
	defer cancel()
	stop := context.AfterFunc(s.lifetime, cancel)
	defer stop()
	c, err := dial(ctx, s.socket)
	if err != nil {
		respond(w, nil, err)
		return
	}
	defer c.Close()
	sub, err := c.open("events.subscribe", object{})
	if err != nil {
		respond(w, nil, err)
		return
	}
	ws, err := accept(w, r)
	if err != nil {
		return
	}
	defer ws.CloseNow()
	ws.SetReadLimit(128)
	ctx = ws.CloseRead(ctx)
	dirty := make(chan struct{}, 1)
	dirty <- struct{}{}
	go func() {
		defer cancel()
		for {
			f, err := sub.next()
			if err != nil || f.kind == closeFrame {
				return
			}
			if bytes.IndexByte(f.data, '\n') >= 0 {
				select {
				case dirty <- struct{}{}:
				default:
				}
			}
		}
	}()
	tick := time.NewTicker(20 * time.Second)
	defer tick.Stop()
	var last []byte
	for {
		select {
		case <-ctx.Done():
			return
		case <-tick.C:
			if ping(ctx, ws) != nil {
				return
			}
		case <-dirty:
		}
		snapshot, err := s.snapshot(ctx)
		if err != nil {
			return
		}
		if !bytes.Equal(last, snapshot) {
			if ws.Write(ctx, websocket.MessageText, snapshot) != nil {
				return
			}
			last = snapshot
		}
		select {
		case <-time.After(120 * time.Millisecond):
		case <-ctx.Done():
			return
		}
	}
}
func (s *Service) snapshot(ctx context.Context) ([]byte, error) {
	c, err := dial(ctx, s.socket)
	if err != nil {
		return nil, err
	}
	defer c.Close()
	l, err := s.list(ctx, c)
	if err != nil {
		return nil, err
	}
	return json.Marshal(l.snapshot(c.Version))
}
