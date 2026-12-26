package web

import (
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"time"

	"github.com/coder/websocket"
)

// A browser connection ends with its login, its host registration or the
// first failing direction. No message is buffered for a later connection.
func (h *browserHost) socket(w http.ResponseWriter, r *http.Request, limit int64, compress bool) *websocket.Conn {
	opts := &websocket.AcceptOptions{}
	if compress {
		opts.CompressionMode = websocket.CompressionNoContextTakeover
	}
	conn, err := websocket.Accept(w, r, opts)
	if err != nil {
		return nil
	}
	if !h.current() {
		_ = conn.Close(4004, "")
		return nil
	}
	conn.SetReadLimit(limit)
	return conn
}

func heartbeat(ctx context.Context, conn *websocket.Conn) {
	ticker := time.NewTicker(20 * time.Second)
	defer ticker.Stop()
	for {
		select {
		case <-ctx.Done():
			return
		case <-ticker.C:
			ping, stop := context.WithTimeout(ctx, 10*time.Second)
			err := conn.Ping(ping)
			stop()
			if err != nil {
				_ = conn.CloseNow()
				return
			}
		}
	}
}

func socketJSON(ctx context.Context, conn *websocket.Conn, data any) error {
	raw, err := json.Marshal(data)
	if err != nil {
		return err
	}
	return conn.Write(ctx, websocket.MessageText, raw)
}

func (h *browserHost) socketStatus(err error) websocket.StatusCode {
	switch {
	case !h.current():
		return 4004
	case errors.Is(err, ErrCredentials):
		return 4403
	case websocket.CloseStatus(err) == websocket.StatusPolicyViolation:
		return websocket.StatusPolicyViolation
	default:
		return websocket.StatusNormalClosure
	}
}

type pump func(context.Context) error

func (h *browserHost) relay(parent context.Context, browser, upstream *websocket.Conn, send, receive pump) {
	ctx, stop := context.WithCancel(parent)
	defer stop()
	done := make(chan error, 2)
	go func() { done <- send(ctx) }()
	go func() { done <- receive(ctx) }()
	err := <-done
	// Send the close reason before canceling a pending browser read.
	_ = upstream.CloseNow()
	_ = browser.Close(h.socketStatus(err), "")
	stop()
	<-done
}

func (h *browserHost) upload(w http.ResponseWriter, r *http.Request) {
	select {
	case h.uploads <- struct{}{}:
		defer func() { <-h.uploads }()
	default:
		w.WriteHeader(429)
		return
	}
	browser := h.socket(w, r, 256<<10, false)
	if browser == nil {
		return
	}
	defer browser.CloseNow()
	ctx := r.Context()
	upstream, err := h.Stream(ctx, "files/write", false)
	if err != nil {
		if h.current() && authorized(r) {
			_ = socketJSON(ctx, browser, object{"error": 502})
		}
		_ = browser.Close(h.socketStatus(err), "")
		return
	}
	defer upstream.CloseNow()
	upstream.SetReadLimit(64 << 10)
	authorizedNow := func() bool { return h.current() && authorized(r) }
	send, receive := uploadPumps(browser, upstream, authorizedNow)
	h.relay(ctx, browser, upstream, send, receive)
}

func uploadPumps(browser, upstream *websocket.Conn, allowed func() bool) (pump, pump) {
	// Each text boundary (in particular "commit") drains the window first.
	// Re-check the grant after the final ACK, even for a pipelined commit.
	acks := make(chan struct{}, 4)
	send := func(ctx context.Context) error {
		pending := 0
		for {
			kind, payload, err := browser.Read(ctx)
			if err != nil {
				return err
			}
			for pending == cap(acks) || (kind == websocket.MessageText && pending > 0) {
				select {
				case <-ctx.Done():
					return ctx.Err()
				case <-acks:
					pending--
				}
			}
			if !allowed() {
				return context.Canceled
			}
			if err := upstream.Write(ctx, kind, payload); err != nil {
				return err
			}
			pending++
		}
	}
	receive := func(ctx context.Context) error {
		for {
			read, stop := context.WithTimeout(ctx, 35*time.Second)
			kind, payload, err := upstream.Read(read)
			stop()
			if err != nil {
				return err
			}
			var reply object
			if kind != websocket.MessageText || decodeJSON(payload, &reply) != nil || reply == nil {
				return errHostResponse
			}
			if !allowed() {
				return context.Canceled
			}
			send, done := context.WithTimeout(ctx, 35*time.Second)
			err = browser.Write(send, kind, payload)
			done()
			if err != nil {
				return err
			}
			if _, ok := reply["received"]; !ok {
				return nil
			}
			select {
			case <-ctx.Done():
				return ctx.Err()
			case acks <- struct{}{}:
			default:
				return errHostResponse
			}
		}
	}
	return send, receive
}
