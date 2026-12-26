// Package agent owns ACP subprocesses independently of the lifetime of any
// individual browser or gateway connection.
package agent

import (
	"context"
	"crypto/rand"
	"crypto/sha256"
	"encoding/binary"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"maps"
	"net"
	"net/http"
	"os"
	"path/filepath"
	"regexp"
	"slices"
	"strconv"
	"strings"
	"sync"
	"time"
	"unicode"
	"unicode/utf8"

	"ade/server/internal/api"
	"github.com/google/uuid"
	"golang.org/x/sys/unix"
)

type object = map[string]any

func str(v any) string      { s, _ := v.(string); return s }
func obj(v any) object      { o, _ := v.(object); return o }
func encoded(v any) []byte  { b, _ := json.Marshal(v); return b }
func digest(v any) [32]byte { return sha256.Sum256(encoded(v)) }
func token(n int) string    { b := make([]byte, n); rand.Read(b); return hex.EncodeToString(b) }

type rejection struct {
	code   string
	status int
}

func (r *rejection) Error() string  { return r.code }
func reject(code string) *rejection { return &rejection{code, 409} }

var bad = &rejection{"bad_request", 400}
var stale = reject("stale")
var unavailable = reject("unavailable")
var busy = reject("busy")
var cwdChanged = reject("cwd_changed")
var unknownAgent = &rejection{"unknown_agent", 404}
var invalidCwd = &rejection{"invalid_cwd", 400}
var validKey = regexp.MustCompile("^[A-Za-z0-9_-]{16,80}$")

func validName(s string) bool {
	return strings.TrimSpace(s) != "" && utf8.RuneCountInString(s) <= 80 && strings.IndexFunc(s, func(r rune) bool { return !unicode.IsPrint(r) }) < 0
}
func validTask(s string) bool { return len(s) <= 32768 && strings.TrimSpace(s) != "" }

type scope struct{ profile, cwd string }
type directory struct {
	path string
	file *os.File
}

func pin(path string) (*directory, *rejection) {
	fd, err := unix.Open(path, unix.O_PATH|unix.O_DIRECTORY|unix.O_NOFOLLOW|unix.O_CLOEXEC, 0)
	if err != nil {
		return nil, cwdChanged
	}
	return &directory{path, os.NewFile(uintptr(fd), path)}, nil
}
func (d *directory) current() bool {
	initial, e := d.file.Stat()
	if e != nil {
		return false
	}
	now, e := os.Lstat(d.path)
	return e == nil && os.SameFile(initial, now)
}
func (s *Service) scope(data object) (scope, *rejection) {
	p := str(data["profile"])
	if s.profiles[p] == nil {
		return scope{}, &rejection{"unknown_profile", 400}
	}
	dir, ok := data["cwd"].(string)
	if (!ok && data["cwd"] != nil) || (dir == "" && data["action"] != "create") {
		return scope{}, invalidCwd
	}
	if dir == "" || dir == "~" || strings.HasPrefix(dir, "~/") {
		home, e := os.UserHomeDir()
		if e != nil {
			return scope{}, invalidCwd
		}
		dir = home + strings.TrimPrefix(dir, "~")
	}
	if !filepath.IsAbs(dir) {
		return scope{}, invalidCwd
	}
	path, err := filepath.EvalSymlinks(dir)
	if err != nil || len(path) > 4096 {
		return scope{}, invalidCwd
	}
	info, err := os.Stat(path)
	if err != nil || !info.IsDir() {
		return scope{}, invalidCwd
	}
	return scope{p, path}, nil
}

type receipt struct {
	hash   [32]byte
	result object
}

// mu protects the entire graph of live conversations. Delivery, turn checks
// and receipts must advance together. No adapter I/O or Git work holds mu.
type Service struct {
	mu          sync.Mutex
	wg          sync.WaitGroup
	closed      bool
	profiles    map[string][]string
	gitBin      string
	agents      map[string]*conversation
	order       []string
	actions     map[string]receipt
	actionOrder []string
	pages       map[string]*page
	clients     map[*conversation]bool
	changed     chan struct{}
	revision    uint64
	listener    net.Listener
	tools       map[net.Conn]bool
	socket      string
}

func New(stateDir string, profiles map[string][]string, gitBin string) (*Service, error) {
	if len(profiles) > 64 {
		return nil, errors.New("too many agent profiles")
	}
	for name, args := range profiles {
		if !validName(name) || len(args) == 0 || len(args) > 128 || strings.TrimSpace(args[0]) == "" || slices.ContainsFunc(args, func(v string) bool { return strings.ContainsRune(v, 0) }) {
			return nil, errors.New("invalid ACP profile")
		}
	}
	var seed [8]byte
	rand.Read(seed[:])
	s := &Service{profiles: profiles, gitBin: gitBin, agents: map[string]*conversation{}, actions: map[string]receipt{}, pages: map[string]*page{}, clients: map[*conversation]bool{}, changed: make(chan struct{}), revision: binary.LittleEndian.Uint64(seed[:]) >> 24}
	if len(profiles) > 0 {
		if len(stateDir) >= 80 {
			stateDir = ""
		}
		dir, err := os.MkdirTemp(stateDir, "ade-")
		if err != nil {
			return nil, err
		}
		s.socket = filepath.Join(dir, "tools")
		s.listener, err = net.Listen("unix", s.socket)
		if err != nil {
			os.RemoveAll(dir)
			return nil, err
		}
		s.tools = map[net.Conn]bool{}
		s.wg.Go(s.serveTools)
	}
	return s, nil
}
func (s *Service) Register(m *http.ServeMux) {
	m.HandleFunc("GET /v1/agents", s.list)
	m.HandleFunc("POST /v1/agents", s.post)
	m.HandleFunc("POST /v1/review-summary", s.post)
}
func (s *Service) Close() {
	s.mu.Lock()
	if s.closed {
		s.mu.Unlock()
		return
	}
	s.closed = true
	for conn := range s.tools {
		conn.Close()
	}
	s.notify()
	for _, a := range s.agents {
		a.end()
	}
	for key, p := range s.pages {
		s.drop(key, p)
	}
	s.mu.Unlock()
	if s.listener != nil {
		s.listener.Close()
	}
	s.wg.Wait()
	if s.socket != "" {
		os.RemoveAll(filepath.Dir(s.socket))
	}
}
func (s *Service) notify() {
	s.revision++
	close(s.changed)
	s.changed = make(chan struct{})
}

var capabilities = object{
	"conditional_detail": true, "report_review": true, "review_issues": true, "parallel_reports": true, "fixed_review": true,
	"review_followup": true, "review_checks": true, "review_receipts": true, "action_receipts": true, "recovery": true,
}

func (s *Service) list(w http.ResponseWriter, r *http.Request) {
	q := r.URL.Query()
	s.mu.Lock()
	if !s.closed && q.Get("since") == strconv.FormatUint(s.revision, 10) {
		ch := s.changed
		s.mu.Unlock()
		select {
		case <-ch:
		case <-time.After(5 * time.Second):
		case <-r.Context().Done():
			return
		}
		s.mu.Lock()
	}
	rows := make([]object, 0, len(s.order))
	for _, id := range s.order {
		rows = append(rows, s.agents[id].summary())
	}
	var detail object
	if a := s.agents[q.Get("id")]; a != nil && q.Get("detail_since") != strconv.FormatUint(a.revision, 10) {
		var base uint64
		if q.Get("tail") == "1" {
			base, _ = strconv.ParseUint(q.Get("detail_since"), 10, 64)
		}
		detail = a.detail(base)
	}
	profiles := slices.Sorted(maps.Keys(s.profiles))
	if profiles == nil {
		profiles = []string{}
	}
	// Freeze mutable history before releasing the lock, not while writing to a slow client.
	response := encoded(object{"revision": s.revision, "capabilities": capabilities, "profiles": profiles, "agents": rows, "detail": detail})
	s.mu.Unlock()
	w.Header().Set("Cache-Control", "no-store")
	w.Header().Set("Content-Type", "application/json")
	w.Write(response)
}
func (s *Service) post(w http.ResponseWriter, r *http.Request) {
	w.Header().Set("Cache-Control", "no-store")
	var data object
	dec := json.NewDecoder(http.MaxBytesReader(w, r.Body, 128<<10))
	if dec.Decode(&data) != nil || dec.Decode(new(any)) != io.EOF || !validKey.MatchString(str(data["key"])) {
		api.Error(w, 400, "bad_request")
		return
	}
	action := str(data["action"])
	if (action == "summarize_checked" || action == "lookup_summary") != (r.URL.Path == "/v1/review-summary") {
		api.Error(w, 400, "bad_request")
		return
	}
	result, e := s.dispatch(r.Context(), data)
	if e != nil {
		api.Error(w, e.status, e.code)
		return
	}
	api.JSON(w, 200, result)
}

var lookups = map[string][2]string{
	"lookup_start": {"create", "unknown_start"}, "lookup_review": {"request_review", "unknown_review"}, "lookup_summary": {"summarize_checked", "unknown_review"},
	"lookup_prompt": {"prompt", "unknown_action"}, "lookup_delegate": {"delegate", "unknown_action"}, "lookup_request_report": {"request_report", "unknown_action"}, "lookup_reply": {"reply", "unknown_action"},
}

func (s *Service) lookup(data object, old receipt, spec [2]string) (object, *rejection) {
	original := maps.Clone(data)
	original["action"] = spec[0]
	if old.result == nil || old.hash != digest(original) {
		return nil, reject(spec[1])
	}
	if spec[0] == "create" {
		a := s.agents[str(old.result["id"])]
		if a == nil {
			return nil, unknownAgent
		}
		sc, e := s.scope(data)
		if e != nil {
			return nil, e
		}
		if sc != a.scope {
			return nil, reject("unknown_start")
		}
	}
	return old.result, nil
}
func (s *Service) dispatch(ctx context.Context, data object) (object, *rejection) {
	key, action := str(data["key"]), str(data["action"])
	hash := digest(data)
	s.mu.Lock()
	defer s.mu.Unlock()
	if s.closed || ctx.Err() != nil {
		return nil, unavailable
	}
	if spec, ok := lookups[action]; ok {
		return s.lookup(data, s.actions[key], spec)
	}
	if action == "review_changes" {
		return s.reviewChanges(ctx, data)
	}
	fixed := action == "preview_review" || action == "request_review"
	var review object
	var prompt, preview string
	var e *rejection
	if _, seen := s.actions[key]; fixed && !seen {
		review, prompt, preview, e = s.prepareReview(ctx, data)
		if s.closed || ctx.Err() != nil {
			return nil, unavailable
		}
	}
	if old, ok := s.actions[key]; ok {
		if old.hash != hash {
			return nil, stale
		}
		if old.result == nil {
			return s.readPage(ctx, key)
		}
		return old.result, nil
	}
	if e != nil {
		return nil, e
	}
	var result object
	switch {
	case fixed:
		a, target, prior, e := s.reviewPair(data)
		if e != nil {
			return nil, e
		}
		if digest(prior) != digest(review["followup"]) {
			return nil, stale
		}
		result = object{"id": a.id, "name": a.name, "review": review}
		if action == "preview_review" {
			result["prompt"] = prompt
			result["preview"] = preview
			return result, nil
		}
		if e := a.delegate(target, prompt, true, review); e != nil {
			return nil, e
		}
	case action == "discover":
		if e := s.beginPage(data); e != nil {
			return nil, e
		}
	default:
		a, e := s.act(data)
		if e != nil {
			return nil, e
		}
		result = object{"id": a.id, "name": a.name}
	}
	if len(s.actionOrder) >= 2048 {
		delete(s.actions, s.actionOrder[0])
		s.actionOrder = s.actionOrder[1:]
	}
	s.actions[key] = receipt{hash, result}
	s.actionOrder = append(s.actionOrder, key)
	if result == nil {
		return s.readPage(ctx, key)
	}
	return result, nil
}
func (s *Service) create(data object) (*conversation, *rejection) {
	if len(s.order) >= 32 {
		return nil, reject("limit")
	}
	sc, e := s.scope(data)
	if e != nil {
		return nil, e
	}
	name := str(data["name"])
	if _, given := data["name"]; !given {
		taken := map[string]bool{}
		for _, a := range s.agents {
			taken[a.name] = true
		}
		name = strings.TrimSpace(sc.profile)
		for i := 2; taken[name]; i++ {
			suffix := fmt.Sprintf(" %d", i)
			name = cut(sc.profile, 80-len(suffix)) + suffix
		}
	}
	if !validName(name) {
		return nil, bad
	}
	dir, e := pin(sc.cwd)
	if e != nil {
		return nil, e
	}
	var session string
	if data["action"] == "restore" {
		session, e = s.selectSession(sc, str(data["token"]), dir)
		if e != nil {
			dir.file.Close()
			return nil, e
		}
	}
	ctx, cancel := context.WithCancel(context.Background())
	a := &conversation{s: s, id: uuid.NewString(), name: strings.TrimSpace(name), scope: sc, dir: dir, state: "starting", permissions: map[string]permission{}, outgoing: map[string]*delegation{}, session: session, route: token(24), cancel: cancel, send: make(chan object, 32)}
	s.agents[a.id] = a
	s.order = append(s.order, a.id)
	s.clients[a] = true
	a.changed(false)
	s.wg.Go(func() { a.run(ctx) })
	return a, nil
}
