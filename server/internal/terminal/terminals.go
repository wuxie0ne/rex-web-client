package terminal

import (
	"bytes"
	"context"
	"database/sql"
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"os"
	"path/filepath"
	"regexp"
	"strconv"
	"strings"
	"sync"
	"unicode"
	"unicode/utf8"

	"ade/server/internal/api"
	"github.com/google/uuid"
	_ "modernc.org/sqlite"
)

var (
	keyPattern = regexp.MustCompile("^[a-zA-Z0-9-]{16,80}$")
	appPattern = regexp.MustCompile("^[a-zA-Z0-9_.+-]{1,32}$")
	bidi       = regexp.MustCompile("[\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]")
	invalid    = problem{400, "invalid_request"}
	missing    = problem{404, "missing_terminal"}
)

func str(v any) string { a, _ := v.(string); return a }
func printable(s string) bool {
	return strings.IndexFunc(s, func(r rune) bool { return !unicode.IsPrint(r) }) < 0
}

type record struct {
	grid
	Address    string
	Labels     map[string]string
	Cwd        string
	Argv       []string
	PID        int
	State      string
	Title      string
	ExitCode   *int `json:"exit_code"`
	Foreground struct {
		Name, Cwd string
		PID       int
	}
	Status  object
	Records map[string]object
}

func (r record) id() string { return r.Labels["ade.id"] }

// Terminal-provided status is display data, never an agent permission request.
func status(raw object) object {
	state := str(raw["state"])
	switch state {
	case "idle", "working", "blocked", "error", "done":
	default:
		return nil
	}
	out := object{"state": state}
	if app := str(raw["app"]); appPattern.MatchString(app) {
		out["app"] = app
	}
	if k := str(raw["kind"]); state == "blocked" && (k == "permission" || k == "question" || k == "auth") {
		out["kind"] = k
	}
	if p, ok := raw["progress"].(float64); ok && p >= 0 && p <= 100 && p == float64(int(p)) && (state == "working" || state == "blocked") {
		out["progress"] = int(p)
	}
	for k, n := range map[string]int{"title": 192, "msg": 2048} {
		if v, ok := raw[k].(string); ok && len(v) <= n && strings.IndexFunc(v, unicode.IsControl) < 0 {
			out[k] = bidi.ReplaceAllString(v, "")
		}
	}
	return out
}
func validRecordKey(k string) bool {
	if len(k) > 128 || strings.Count(k, "/") >= 8 {
		return false
	}
	for part := range strings.SplitSeq(k, "/") {
		if !appPattern.MatchString(part) {
			return false
		}
	}
	return true
}
func (r record) project() object {
	label := r.Labels["ade.label"]
	if label == "" {
		label = "Shell"
	}
	program := r.Foreground.Name
	if program == "" && len(r.Argv) > 0 {
		program = filepath.Base(r.Argv[0])
	}
	cwd := r.Foreground.Cwd
	if cwd == "" {
		cwd = r.Cwd
	}
	title := []rune(r.Title)
	root := status(r.Status)
	out := object{"id": r.id(), "label": label, "cwd": cwd, "program": program, "title": string(title[:min(256, len(title))]), "status": root, "cols": r.Cols, "rows": r.Rows, "live": r.State == "live", "exit_code": r.ExitCode}
	// Do not forward argv, PID, environment or arbitrary labels.
	children := object{}
	limit := 256
	if root != nil {
		limit--
	}
	for k, v := range r.Records {
		if len(children) >= limit {
			break
		}
		if validRecordKey(k) {
			if child := status(v); child != nil {
				children[k] = child
			}
		}
	}
	if len(children) > 0 {
		out["records"] = children
	}
	return out
}

type Service struct {
	socket, instance, images string
	db                       *sql.DB
	changes                  sync.Mutex
	mu                       sync.Mutex
	hubs                     map[string]*hub
	lifetime                 context.Context
	cancel                   context.CancelFunc
}

func New(stateDir, hcSocket string) (*Service, error) {
	db, err := sql.Open("sqlite", filepath.Join(stateDir, "terminals.sqlite3"))
	if err != nil {
		return nil, err
	}
	db.SetMaxOpenConns(1)
	if _, err = db.Exec("CREATE TABLE IF NOT EXISTS launches (key TEXT PRIMARY KEY, id TEXT UNIQUE, digest BLOB, position INTEGER)"); err != nil {
		db.Close()
		return nil, err
	}
	ctx, cancel := context.WithCancel(context.Background())
	return &Service{socket: hcSocket, instance: uuid.NewString(), images: filepath.Join(stateDir, "attachments"), db: db, hubs: map[string]*hub{}, lifetime: ctx, cancel: cancel}, nil
}
func (s *Service) Close() {
	s.cancel()
	s.mu.Lock()
	defer s.mu.Unlock()
	for _, h := range s.hubs {
		h.stop()
	}
	s.db.Close()
}
func (s *Service) Register(mux *http.ServeMux) {
	mux.HandleFunc("GET /v1/terminals", s.serve)
	mux.HandleFunc("POST /v1/terminals", s.serve)
	mux.HandleFunc("GET /v1/terminals/events", s.events)
	mux.HandleFunc("GET /v1/terminals/{id}/{op}", s.serve)
}
func respond(w http.ResponseWriter, v any, err error) {
	if err == nil {
		api.JSON(w, 200, v)
		return
	}
	var p problem
	if errors.As(err, &p) {
		api.Error(w, p.status, p.reason)
	} else {
		api.Error(w, 503, "unavailable")
	}
}

type listing struct {
	order []string
	byID  map[string]record
}

func (l listing) find(id any) (record, error) {
	r, ok := l.byID[str(id)]
	if !ok {
		return record{}, missing
	}
	return r, nil
}
func (s *Service) list(ctx context.Context, c *core) (listing, error) {
	var result struct{ Terminals []record }
	var l listing
	if err := c.call("terminal.list", object{"all": true}, &result); err != nil {
		return l, err
	}
	rows, err := s.db.QueryContext(ctx, "SELECT id FROM launches WHERE position IS NOT NULL ORDER BY position")
	if err != nil {
		return l, err
	}
	defer rows.Close()
	// Other ADE services may share the core. Only this registry determines
	// membership, including after a host restart.
	byID := map[string]record{}
	duplicate := map[string]bool{}
	for _, r := range result.Terminals {
		id := r.id()
		if id == "" {
			continue
		}
		if _, ok := byID[id]; ok {
			duplicate[id] = true
		}
		byID[id] = r
	}
	l.byID = map[string]record{}
	for rows.Next() {
		var id string
		if err := rows.Scan(&id); err != nil {
			return l, err
		}
		if duplicate[id] {
			return l, problem{409, "duplicate_identity"}
		}
		if r, ok := byID[id]; ok {
			l.order = append(l.order, id)
			l.byID[id] = r
		}
	}
	return l, rows.Err()
}
func (l listing) snapshot(version string) object {
	rows := make([]object, 0, len(l.order))
	for _, id := range l.order {
		rows = append(rows, l.byID[id].project())
	}
	return object{"version": version, "terminals": rows}
}

func (s *Service) serve(w http.ResponseWriter, r *http.Request) {
	if r.Method == "POST" {
		var data object
		body, err := io.ReadAll(http.MaxBytesReader(w, r.Body, 128<<10))
		if err != nil || !utf8.Valid(body) || json.Unmarshal(body, &data) != nil || data == nil {
			respond(w, nil, invalid)
			return
		}
		if strings.HasPrefix(str(data["key"]), "review-check-") {
			respond(w, nil, problem{400, "invalid_key"})
			return
		}
		result, err := s.change(r.Context(), data, false, nil)
		respond(w, result, err)
		return
	}
	ctx := r.Context()
	c, err := dial(ctx, s.socket)
	if err != nil {
		respond(w, nil, err)
		return
	}
	defer c.Close()
	l, err := s.list(ctx, c)
	if err != nil {
		respond(w, nil, err)
		return
	}
	op := r.PathValue("op")
	if op == "" {
		respond(w, l.snapshot(c.Version), ctx.Err())
		return
	}
	row, err := l.find(r.PathValue("id"))
	if err != nil {
		respond(w, nil, err)
		return
	}
	switch op {
	case "snapshot", "capture":
		// Any positive history count can scroll a live full-screen app in hc
		// 0.1.23. Read history only after this exact terminal has exited.
		finished := row.State == "finished"
		lines, scope := 0, "screen"
		if finished {
			lines, scope = 2000, "history"
		}
		var res struct {
			Text     string
			Complete bool
		}
		err = c.call("terminal.read", object{"terminal": row.Address, "lines": lines}, &res)
		respond(w, object{"text": res.Text, "scope": scope, "complete": finished && res.Complete}, err)
	case "stream":
		c.Close()
		if row.State != "live" {
			respond(w, nil, problem{410, "terminal_exited"})
			return
		}
		if r.URL.Query().Get("local_input") != row.id() {
			respond(w, nil, problem{400, "local_input_required"})
			return
		}
		s.serveStream(w, r, row)
	default:
		api.Error(w, 404, "not_found")
	}
}
func (s *Service) Receipt(ctx context.Context, key string) (object, error) {
	c, err := dial(ctx, s.socket)
	if err != nil {
		return nil, err
	}
	defer c.Close()
	l, err := s.list(ctx, c)
	if err != nil {
		return nil, err
	}
	var id string
	err = s.db.QueryRowContext(ctx, "SELECT id FROM launches WHERE key=? AND position IS NOT NULL", key).Scan(&id)
	if err != nil && !errors.Is(err, sql.ErrNoRows) {
		return nil, err
	}
	if row, ok := l.byID[id]; ok {
		return row.project(), nil
	}
	return nil, problem{404, "missing_receipt"}
}
func (s *Service) Create(ctx context.Context, data object) (object, error) {
	return s.change(ctx, data, true, nil)
}
func (s *Service) CreateChecked(ctx context.Context, data object, authorize func() error) (object, error) {
	return s.change(ctx, data, true, authorize)
}
func (s *Service) change(ctx context.Context, data object, create bool, authorize func() error) (object, error) {
	s.changes.Lock()
	defer s.changes.Unlock()
	c, err := dial(ctx, s.socket)
	if err != nil {
		return nil, err
	}
	defer c.Close()
	l, err := s.list(ctx, c)
	if err != nil {
		return nil, err
	}
	if err = ctx.Err(); err != nil {
		return nil, err
	}
	action := str(data["action"])
	if create || action == "create" {
		return s.create(ctx, c, l, data, authorize)
	}
	row, err := l.find(data["id"])
	if err != nil {
		return nil, err
	}
	id := row.id()
	p := object{"terminal": row.Address}
	label := row.Labels["ade.label"]
	if action != "move" && (label == "" || label != data["expected"]) {
		return nil, problem{409, "changed_label"}
	}
	switch action {
	case "move":
		before, ok := data["before"]
		if !ok || before == id {
			return nil, invalid
		}
		if before != nil {
			if _, err = l.find(before); err != nil {
				return nil, err
			}
		}
		if err = s.reorder(ctx, l.order, id, str(before)); err != nil {
			return nil, err
		}
		p["labels"] = object{"ade.order": uuid.NewString()}
		err = c.call("terminal.label", p, nil)
	case "rename":
		name, ok := validName(data["label"])
		if !ok {
			return nil, problem{400, "invalid_name"}
		}
		p["labels"] = object{"ade.label": name}
		err = c.call("terminal.label", p, nil)
	case "destroy":
		if label != data["confirm"] {
			return nil, invalid
		}
		if row.State == "live" {
			if err = c.call("terminal.kill", p, nil); err != nil {
				return nil, err
			}
		}
		if err = c.call("terminal.rm", p, nil); err != nil {
			return nil, err
		}
		_, err = s.db.ExecContext(ctx, "UPDATE launches SET position=NULL WHERE id=?", id)
	default:
		return nil, invalid
	}
	return object{"id": id}, err
}
func (s *Service) reorder(ctx context.Context, order []string, id, before string) error {
	tx, err := s.db.BeginTx(ctx, nil)
	if err != nil {
		return err
	}
	defer tx.Rollback()
	next := []string{}
	for _, key := range order {
		if key == before {
			next = append(next, id)
		}
		if key != id {
			next = append(next, key)
		}
	}
	if before == "" {
		next = append(next, id)
	}
	for i, key := range next {
		if _, err = tx.ExecContext(ctx, "UPDATE launches SET position=? WHERE id=?", i+1, key); err != nil {
			return err
		}
	}
	return tx.Commit()
}
func validName(v any) (string, bool) {
	s := str(v)
	name := strings.TrimSpace(s)
	return name, name != "" && utf8.RuneCountInString(name) <= 128 && printable(s)
}
func (s *Service) create(ctx context.Context, c *core, l listing, data object, authorize func() error) (object, error) {
	key := str(data["key"])
	if !keyPattern.MatchString(key) {
		return nil, problem{400, "invalid_key"}
	}
	p := object{"size": []int{100, 30}, "no_parent": true}
	if a := data["argv"]; a != nil {
		b, err := json.Marshal(a)
		var argv []*string
		if err != nil || json.Unmarshal(b, &argv) != nil || len(argv) == 0 {
			return nil, problem{400, "invalid_command"}
		}
		for _, v := range argv {
			if v == nil || strings.ContainsRune(*v, 0) {
				return nil, problem{400, "invalid_command"}
			}
		}
		p["argv"] = argv
	}
	digest := api.Digest(data)
	if authorize != nil {
		if err := authorize(); err != nil {
			return nil, err
		}
	}
	var id string
	var old []byte
	err := s.db.QueryRowContext(ctx, "SELECT id,digest FROM launches WHERE key=?", key).Scan(&id, &old)
	if err == nil {
		if r, ok := l.byID[id]; ok && bytes.Equal(digest, old) {
			return r.project(), nil
		}
		return nil, problem{409, "check_previous_launch"}
	}
	if !errors.Is(err, sql.ErrNoRows) {
		return nil, err
	}
	if src, ok := data["source"]; ok {
		r, err := l.find(src)
		if err != nil {
			return nil, err
		}
		if expected := str(data["expected"]); expected != "" && r.Labels["ade.label"] != expected {
			return nil, problem{409, "changed_label"}
		}
	}
	label := "Shell"
	if v, exists := data["label"]; exists {
		var ok bool
		label, ok = validName(v)
		if !ok {
			return nil, problem{400, "invalid_name"}
		}
	} else {
		used := map[string]bool{}
		for _, r := range l.byID {
			used[r.Labels["ade.label"]] = true
		}
		for i := 2; used[label]; i++ {
			label = "Shell " + strconv.Itoa(i)
		}
	}
	if raw, ok := data["cwd"]; ok {
		cwd := str(raw)
		if !filepath.IsAbs(cwd) || strings.ContainsRune(cwd, 0) || len(cwd) > 4095 {
			return nil, problem{400, "invalid_directory"}
		}
		if info, err := os.Stat(cwd); err != nil || !info.IsDir() {
			return nil, problem{409, "missing_directory"}
		}
		p["cwd"] = cwd
	}
	if authorize != nil {
		if err := authorize(); err != nil {
			return nil, err
		}
	}
	id = uuid.NewString()
	// Commit the intent before spawning. Losing the RPC response must never
	// launch a second process, even after a service restart.
	if _, err = s.db.ExecContext(ctx, "INSERT INTO launches SELECT ?,?,?,coalesce(max(position),0)+1 FROM launches", key, id, digest); err != nil {
		return nil, err
	}
	p["labels"] = object{"ade.id": id, "ade.label": label}
	var r record
	if err = c.call("terminal.run", p, &r); err != nil {
		return nil, err
	}
	if r.id() != id {
		return nil, errProtocol
	}
	return r.project(), nil
}
