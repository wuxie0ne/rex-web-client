package web

import (
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"time"

	"github.com/coder/websocket"
)

func (h *browserHost) overview(w http.ResponseWriter, r *http.Request) {
	label := h.hosts.Label(h.host)
	data, err := h.snapshot(r.Context(), nil, false)
	if !h.check(w, r) {
		return
	}
	switch {
	case errors.Is(err, ErrCredentials):
		writeJSON(w, 502, object{"label": label, "error": "credentials"})
	case err != nil:
		writeJSON(w, 503, object{"label": label, "error": "unavailable"})
	default:
		data["label"] = label
		writeJSON(w, 200, data)
	}
}

func (h *browserHost) snapshot(ctx context.Context, data object, tree bool) (object, error) {
	tracked := h.tasks.tracked(h.host)
	rows, ok := terminalRows(data)
	if data != nil && !ok {
		return nil, errHostResponse
	}
	// An event may have been queued before a check was launched. Only a
	// fresh read begun after tracking that check can prove it disappeared.
	if data != nil && len(tracked) > 0 {
		present := make(map[string]bool, len(rows))
		for _, row := range rows {
			present[str(row["id"])] = true
		}
		for _, run := range tracked {
			if !present[str(taskObject(run["target"])["block_id"])] {
				data = nil
				break
			}
		}
	}
	if data == nil {
		var err error
		data, err = h.Request(ctx, "terminals", nil, nil)
		if err != nil {
			return nil, err
		}
		rows, ok = terminalRows(data)
		if !ok {
			return nil, errHostResponse
		}
	}
	if !h.current() {
		return nil, context.Canceled
	}
	blocks := terminalBlocks(rows)
	if err := h.tasks.observe(tracked, blocks, true); err != nil {
		return nil, err
	}
	result := object{"blocks": blocks, "version": data["version"]}
	if tree {
		result["tree"] = terminalTree(rows)
	}
	return result, nil
}

// All tabs watching the same registration share a single event feed.
// A slow browser reads the latest complete snapshot without queueing prior
// output. The feed has no PTY attachment of its own.
type activityWatch struct {
	*browserHost
	listeners int
	stop      context.CancelFunc
	latest    []byte
	next      chan struct{}
	ended     websocket.StatusCode
}

func (h *browserHost) watch() *activityWatch {
	routes := h.relayRoutes
	routes.mu.Lock()
	defer routes.mu.Unlock()
	feed := routes.watches[h.Endpoint]
	if feed == nil {
		ctx, stop := context.WithCancel(h.lifetime)
		feed = &activityWatch{browserHost: h, stop: stop, next: make(chan struct{})}
		routes.watches[h.Endpoint] = feed
		go feed.run(ctx)
	}
	feed.listeners++
	return feed
}
func (feed *activityWatch) leave() {
	routes := feed.relayRoutes
	routes.mu.Lock()
	defer routes.mu.Unlock()
	feed.listeners--
	if feed.listeners == 0 {
		if routes.watches[feed.Endpoint] == feed {
			delete(routes.watches, feed.Endpoint)
		}
		feed.stop()
	}
}

func (feed *activityWatch) run(ctx context.Context) {
	defer feed.stop()
	err := feed.follow(ctx)
	status := feed.socketStatus(err)
	routes := feed.relayRoutes
	routes.mu.Lock()
	defer routes.mu.Unlock()
	if routes.watches[feed.Endpoint] == feed {
		delete(routes.watches, feed.Endpoint)
	}
	feed.ended = status
	feed.latest = nil
	close(feed.next)
}
func (feed *activityWatch) follow(ctx context.Context) error {
	upstream, err := feed.Stream(ctx, "terminals/events", true)
	if err != nil {
		return err
	}
	defer upstream.CloseNow()
	go heartbeat(ctx, upstream)
	for {
		kind, b, err := upstream.Read(ctx)
		if err != nil {
			return err
		}
		var raw object
		if kind != websocket.MessageText || decodeJSON(b, &raw) != nil || raw == nil {
			return errHostResponse
		}
		snapshot, err := feed.snapshot(ctx, raw, true)
		if err != nil {
			return err
		}
		data, err := json.Marshal(snapshot)
		if err != nil {
			return err
		}
		routes := feed.relayRoutes
		routes.mu.Lock()
		feed.latest = data
		close(feed.next)
		feed.next = make(chan struct{})
		routes.mu.Unlock()
	}
}
func (h *browserHost) events(w http.ResponseWriter, r *http.Request) {
	browser := h.socket(w, r, 256, true)
	if browser == nil {
		return
	}
	defer browser.CloseNow()
	ctx := browser.CloseRead(r.Context())
	go heartbeat(ctx, browser)
	feed := h.watch()
	defer feed.leave()
	for {
		routes := h.relayRoutes
		routes.mu.Lock()
		data, next, status := feed.latest, feed.next, feed.ended
		routes.mu.Unlock()
		if status != 0 {
			_ = browser.Close(status, "")
			return
		}
		if data != nil {
			send, stop := context.WithTimeout(ctx, 10*time.Second)
			err := browser.Write(send, websocket.MessageText, data)
			stop()
			if err != nil {
				return
			}
		}
		select {
		case <-ctx.Done():
			return
		case <-next:
		}
	}
}
