package agent

import (
	"context"
	"slices"
	"time"
	"unicode/utf8"
)

// Each short-lived page owns one pinned directory. Adapter session IDs and
// pagination cursors stay on the host even after the list process exits.
type page struct {
	scope
	dir          *directory
	cursor, next string
	tokens       map[string]string
	result       object
	err          *rejection
	done         chan struct{}
	cancel       context.CancelFunc
	timer        *time.Timer
	created      time.Time
	waiters      int
}

func validHandle(s string) bool { return s != "" && utf8.RuneCountInString(s) <= 4096 }
func (s *Service) active(sc scope, session string) bool {
	for a := range s.clients {
		if a.session == session && slices.Equal(s.profiles[sc.profile], s.profiles[a.profile]) {
			return true
		}
	}
	return false
}
func (s *Service) drop(key string, p *page) {
	if s.pages[key] != p {
		return
	}
	delete(s.pages, key)
	p.timer.Stop()
	p.cancel()
	select {
	case <-p.done:
		p.dir.file.Close()
	default:
	}
}
func (s *Service) beginPage(data object) *rejection {
	key := str(data["key"])
	sc, e := s.scope(data)
	if e != nil {
		return e
	}
	if s.pages[key] != nil {
		return stale
	}
	cursor := ""
	running := 0
	var oldest *page
	var oldKey string
	for k, p := range s.pages {
		if data["cursor"] != nil && p.scope == sc && p.cursor != "" && p.cursor == data["cursor"] && p.dir.current() {
			cursor = p.next
		}
		select {
		case <-p.done:
			if oldest == nil || p.created.Before(oldest.created) {
				oldest = p
				oldKey = k
			}
		default:
			running++
		}
	}
	if data["cursor"] != nil && cursor == "" {
		return stale
	}
	if running >= 4 {
		return busy
	}
	if len(s.pages) >= 16 {
		s.drop(oldKey, oldest)
	}
	dir, e := pin(sc.cwd)
	if e != nil {
		return e
	}
	ctx, cancel := context.WithTimeout(context.Background(), 15*time.Second)
	p := &page{scope: sc, dir: dir, tokens: map[string]string{}, done: make(chan struct{}), cancel: cancel, created: time.Now()}
	s.pages[key] = p
	p.timer = time.AfterFunc(5*time.Minute, func() { s.mu.Lock(); defer s.mu.Unlock(); s.drop(key, p) })
	s.wg.Go(func() {
		defer cancel()
		data, e := p.probe(ctx, s.profiles[sc.profile], cursor)
		s.mu.Lock()
		defer s.mu.Unlock()
		if s.pages[key] != p {
			dir.file.Close()
			e = unavailable
		}
		if e == nil {
			p.result, e = s.results(p, data)
		}
		p.err = e
		close(p.done)
	})
	return nil
}
func (p *page) probe(ctx context.Context, args []string, cursor string) (object, *rejection) {
	proc, e := start(args, p.dir, make(chan object, 32))
	if e != nil {
		return nil, e
	}
	defer proc.close()
	if e = proc.initialize(ctx, true); e != nil {
		return nil, e
	}
	if !p.dir.current() {
		return nil, cwdChanged
	}
	params := object{"cwd": p.cwd}
	if cursor != "" {
		params["cursor"] = cursor
	}
	data, e := proc.request(ctx, 2, "session/list", params, "", nil)
	if e == disconnected {
		return nil, reject("history_unavailable")
	}
	if e != nil {
		return nil, e
	}
	if !p.dir.current() {
		return nil, cwdChanged
	}
	return data, nil
}
func (s *Service) results(p *page, data object) (object, *rejection) {
	raw, ok := data["sessions"].([]any)
	if !ok {
		return nil, reject("history_unavailable")
	}
	seen := map[string]bool{}
	rows := []object{}
	for _, v := range raw {
		m := obj(v)
		id := str(m["sessionId"])
		if m["cwd"] != p.cwd || childOf(m).marked || !validHandle(id) || seen[id] {
			continue
		}
		seen[id] = true
		if len(seen) > 512 {
			return nil, reject("history_unavailable")
		}
		active := s.active(p.scope, id)
		var handle any
		if !active {
			k := token(24)
			p.tokens[k] = id
			handle = k
		}
		title := str(m["title"])
		if title == id {
			title = ""
		}
		updated := ""
		if t, err := time.Parse(time.RFC3339Nano, str(m["updatedAt"])); err == nil {
			updated = t.Format("2006-01-02T15:04:05.999999999-07:00")
		}
		rows = append(rows, object{"title": clean(title, 256), "updated_at": updated, "token": handle, "active": active})
	}
	var cursor any
	if data["nextCursor"] != nil {
		p.next = str(data["nextCursor"])
		if !validHandle(p.next) {
			return nil, protocol
		}
		p.cursor = token(24)
		cursor = p.cursor
	}
	return object{"cwd": p.cwd, "sessions": rows, "cursor": cursor}, nil
}
func (s *Service) readPage(ctx context.Context, key string) (object, *rejection) {
	p := s.pages[key]
	if p == nil {
		return nil, stale
	}
	p.waiters++
	s.mu.Unlock()
	select {
	case <-ctx.Done():
	case <-p.done:
	}
	s.mu.Lock()
	p.waiters--
	if p.waiters == 0 {
		p.cancel()
	}
	if ctx.Err() != nil || s.pages[key] != p {
		return nil, unavailable
	}
	return p.result, p.err
}
func (s *Service) selectSession(sc scope, handle string, dir *directory) (string, *rejection) {
	for _, p := range s.pages {
		session := p.tokens[handle]
		if p.scope != sc || session == "" {
			continue
		}
		if !p.dir.current() || !dir.current() {
			return "", cwdChanged
		}
		delete(p.tokens, handle)
		if s.active(sc, session) {
			return "", reject("already_active")
		}
		return session, nil
	}
	return "", stale
}
