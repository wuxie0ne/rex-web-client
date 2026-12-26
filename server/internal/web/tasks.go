package web

import (
	"encoding/json"
	"errors"
	"io"
	"maps"
	"net/http"
	"os"
	"reflect"
	"regexp"
	"slices"
	"strconv"
	"strings"
	"sync"
	"time"
	"unicode"
	"unicode/utf8"
)

type taskDocument struct {
	Revision int               `json:"revision"`
	Tasks    map[string]object `json:"tasks"`
	Checks   map[string]object `json:"checks"`
}

// One lock covers reservations, references, run receipts and revisions. Published
// rows are immutable. Readers and host calls hold snapshots without retaining the
// lock, so a slow or disconnected host cannot block unrelated tasks.
type Tasks struct {
	mu      sync.Mutex
	path    string
	hosts   *Registry
	changes revisions
	doc     taskDocument
}

func newTasks(path string, hosts *Registry) (*Tasks, error) {
	s := &Tasks{path: path, hosts: hosts}
	s.doc.Checks = make(map[string]object)
	data, err := os.ReadFile(path)
	if errors.Is(err, os.ErrNotExist) {
		s.doc.Tasks = make(map[string]object)
	} else if err != nil {
		return nil, err
	} else {
		if decodeJSON(data, &s.doc) != nil || s.doc.Tasks == nil || s.doc.Checks == nil {
			return nil, errors.New("invalid tasks document")
		}
	}
	// Reconcile interrupted work by lookup only. No startup path resends it.
	for id, row := range s.doc.Tasks {
		if !taskUUID.MatchString(id) || row["id"] != id {
			return nil, errors.New("invalid task id")
		}
		if old := taskObject(row["launch"]); old != nil {
			delete(row, "launch")
			old["label"] = "ade-" + id[:8]
			for _, item := range taskList(row["targets"]) {
				target := taskObject(item)
				if target["host"] == old["host"] && target["label"] == old["label"] {
					old["target"] = target
				}
			}
			row["launches"] = []any{old}
		}
		for _, item := range taskList(row["launches"]) {
			launch := taskObject(item)
			if launch["state"] == "starting" {
				launch["state"] = "unknown"
			}
		}
	}
	for _, run := range s.doc.Checks {
		if run["state"] == "starting" {
			run["state"] = "unknown"
		}
	}
	s.changes.publish(s.doc.Revision)
	return s, nil
}

func (s *Tasks) register(mux *http.ServeMux) {
	mux.HandleFunc("GET /api/tasks", s.list)
	mux.HandleFunc("GET /api/sync/tasks/events", s.changes.events)
	mux.HandleFunc("POST /api/tasks", s.handle(65536, s.edit))
	mux.HandleFunc("POST /api/tasks/{task}/references", s.handle(32768, s.references))
	mux.HandleFunc("POST /api/tasks/{task}/recover", s.handle(1024, s.recoverLaunch))
	mux.HandleFunc("POST /api/tasks/{task}/checks", s.handle(65536, s.check))
}

type taskError struct {
	status int
	code   string
}

var (
	invalidTask      = &taskError{400, ""}
	changedTask      = &taskError{409, "portico.task_changed"}
	hostUnavailable  = &taskError{409, "portico.host_unreachable"}
	taskUnauthorized = &taskError{401, ""}
	taskUUID         = regexp.MustCompile(`^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$`)

	taskDigest = regexp.MustCompile(`^[0-9a-f]{64}$`)
)

// Pin registrations before reading the request. A host disabled and re-enabled
// while the body is arriving is a different destination.
type taskRequest struct {
	*http.Request
	initial map[string]*Endpoint
	hosts   *Registry
}

func (r taskRequest) lookup(host string) (*Endpoint, *taskError) {
	if !authorized(r.Request) {
		return nil, taskUnauthorized
	}
	ep := r.initial[host]
	if r.hosts.Endpoint(host) != ep {
		return nil, &taskError{409, "portico.config_changed"}
	}
	return ep, nil
}

func (s *Tasks) handle(limit int64, fn func(taskRequest, object) (object, *taskError)) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		req := taskRequest{r, s.hosts.Snapshot(), s.hosts}
		var data object
		if err := readJSON(r, limit, &data); err != nil || data == nil {
			http.Error(w, "Bad Request", 400)
			return
		}
		result, failure := fn(req, data)
		if !authorized(r) {
			failure = taskUnauthorized
		}
		if failure != nil {
			if failure.code != "" {
				w.Header().Set("Content-Type", "text/plain; charset=utf-8")
				w.WriteHeader(failure.status)
				io.WriteString(w, failure.code)
			} else {
				http.Error(w, http.StatusText(failure.status), failure.status)
			}
			return
		}
		if result["targets"] != nil {
			result = visibleTask(r, result)
		}
		writeJSON(w, 200, result)
	}
}

func (s *Tasks) snapshot() taskDocument {
	s.mu.Lock()
	defer s.mu.Unlock()
	return s.doc
}

func (s *Tasks) commitLocked(next taskDocument) *taskError {
	next.Revision++
	if writeState(s.path, next) != nil {
		return &taskError{500, ""}
	}
	s.doc = next
	s.changes.publish(next.Revision)
	return nil
}

func (s *Tasks) saveLocked(row object) (object, *taskError) {
	saved := maps.Clone(row)
	saved["version"] = taskInt(row["version"]) + 1
	saved["updated"] = time.Now().UnixMilli()
	next := s.doc
	next.Tasks = maps.Clone(next.Tasks)
	next.Tasks[str(row["id"])] = saved
	return saved, s.commitLocked(next)
}

func taskObject(v any) object { x, _ := v.(object); return x }
func taskList(v any) []any    { x, _ := v.([]any); return x }
func taskInt(v any) int {
	switch n := v.(type) {
	case int:
		return n
	case json.Number:
		i, err := strconv.Atoi(n.String())
		if err == nil {
			return i
		}
	}
	return -1
}

func taskFields(data object, keys ...string) bool {
	if len(data) != len(keys) {
		return false
	}
	for _, key := range keys {
		if _, ok := data[key]; !ok {
			return false
		}
	}
	return true
}

func taskPrintable(s string) bool {
	return strings.IndexFunc(s, func(r rune) bool { return !unicode.IsPrint(r) }) < 0
}
func taskName(v any) string {
	value := str(v)
	name := strings.TrimSpace(value)
	if !taskPrintable(value) || utf8.RuneCountInString(name) > 128 {
		return ""
	}
	return name
}

func targetKey(row object) [3]string {
	return [3]string{str(row["host"]), str(row["session_id"]), str(row["block_id"])}
}

func containsTarget(rows []any, target object) bool {
	key := targetKey(target)
	return slices.ContainsFunc(rows, func(v any) bool { return targetKey(taskObject(v)) == key })
}

func (d taskDocument) occupied(rows []any, except string) bool {
	if len(rows) == 0 {
		return false
	}
	for id, other := range d.Tasks {
		if id == except || other["archived"] == true {
			continue
		}
		for _, item := range taskList(other["targets"]) {
			if containsTarget(rows, taskObject(item)) {
				return true
			}
		}
	}
	return false
}

func validateTask(data object) *taskError {
	fields := []string{"id", "version", "title", "goal", "stage", "archived", "targets"}
	if _, ok := data["launch"]; ok {
		fields = append(fields, "launch")
	}
	goal, goalOK := data["goal"].(string)
	_, archivedOK := data["archived"].(bool)
	targets, targetsOK := data["targets"].([]any)
	if !taskFields(data, fields...) || !taskUUID.MatchString(str(data["id"])) || taskInt(data["version"]) < 0 ||
		!goalOK || utf8.RuneCountInString(goal) > 8000 || strings.ContainsRune(goal, 0) ||
		!archivedOK || !targetsOK || len(targets) > 32 {
		return invalidTask
	}
	if name := taskName(data["title"]); name != "" {
		data["title"] = name
	} else {
		return &taskError{400, "portico.invalid_session_name"}
	}
	switch data["stage"] {
	case "active", "review", "done":
	default:
		return invalidTask
	}
	seen := map[[3]string]bool{}
	for _, item := range targets {
		ref := taskObject(item)
		k := targetKey(ref)
		label, ok := ref["label"].(string)
		if !taskFields(ref, "host", "session_id", "block_id", "label") || !machineID.MatchString(k[0]) ||
			!taskUUID.MatchString(k[2]) || k[1] != "term:"+k[2] && k[1] != "agent:"+k[2] ||
			!ok || utf8.RuneCountInString(label) > 256 || seen[k] {
			return invalidTask
		}
		seen[k] = true
	}
	return nil
}

func visibleTask(r *http.Request, task object) object {
	refs := taskList(task["references"])
	if len(refs) == 0 || r.Header.Get("X-ADE-Layout") == "commit-ranges" {
		return task
	}
	output := maps.Clone(task)
	output["references"] = slices.DeleteFunc(slices.Clone(refs), func(v any) bool {
		return taskObject(taskObject(v)["source"])["head"] != nil
	})
	return output
}

func (s *Tasks) list(w http.ResponseWriter, r *http.Request) {
	doc := s.snapshot()
	if r.Header.Get("X-ADE-Layout") != "commit-ranges" {
		doc.Tasks = maps.Clone(doc.Tasks)
		for id, row := range doc.Tasks {
			doc.Tasks[id] = visibleTask(r, row)
		}
	}
	writeJSON(w, 200, doc)
}

func launchPending(row object) bool {
	return slices.ContainsFunc(taskList(row["launches"]), func(v any) bool { return taskObject(v)["state"] == "starting" })
}

func (s *Tasks) edit(r taskRequest, data object) (object, *taskError) {
	if err := validateTask(data); err != nil {
		return nil, err
	}
	targets := taskList(data["targets"])
	options, launching := data["launch"]
	var launch object
	var argv []string
	var ep *Endpoint
	if launching {
		if len(targets) >= 32 || data["archived"] == true {
			return nil, invalidTask
		}
		delete(data, "launch")
		var failure *taskError
		launch, argv, ep, failure = prepareLaunch(r, data, taskObject(options))
		if failure != nil {
			return nil, failure
		}
	}
	s.mu.Lock()
	record, err := s.reserveLocked(r, data, launch)
	s.mu.Unlock()
	if err != nil || !launching {
		return record, err
	}

	// No task edits can supersede a starting launch. Keep the reservation
	// intact until the outcome is known, including lost acknowledgements.
	launch = maps.Clone(launch)
	state := startLaunch(r, record, launch, ep, argv)
	s.mu.Lock()
	defer s.mu.Unlock()
	if target := taskObject(launch["target"]); target != nil {
		if s.doc.occupied([]any{target}, "") {
			state = "conflict"
		} else {
			targets = append(slices.Clone(targets), target)
		}
	}
	launch["state"] = state
	launches := slices.Clone(taskList(record["launches"]))
	launches[len(launches)-1] = launch
	final := maps.Clone(record)
	final["launches"], final["targets"] = launches, targets
	return s.saveLocked(final)
}

func (s *Tasks) reserveLocked(r taskRequest, data, launch object) (object, *taskError) {
	id := str(data["id"])
	previous := s.doc.Tasks[id]
	version := taskInt(data["version"])
	targets := taskList(data["targets"])
	if previous == nil && version != 0 || previous != nil && taskInt(previous["version"]) != version || launchPending(previous) {
		return nil, changedTask
	}
	if launch != nil {
		if !slices.EqualFunc(targets, taskList(previous["targets"]), reflect.DeepEqual) {
			return nil, changedTask
		}
		if _, err := r.lookup(str(launch["host"])); err != nil {
			return nil, err
		}
	}
	if data["archived"] == false && s.doc.occupied(targets, id) {
		return nil, &taskError{409, "portico.terminal_linked"}
	}
	if !authorized(r.Request) {
		return nil, taskUnauthorized
	}
	if refs, ok := previous["references"]; ok {
		data["references"] = refs
	}
	history := taskList(previous["launches"])
	if launch != nil {
		history = append(slices.Clone(history), launch)
	}
	if len(history) > 0 {
		data["launches"] = history
	}
	return s.saveLocked(data)
}

func validReference(data object) bool {
	if !taskUUID.MatchString(str(data["id"])) || taskInt(data["version"]) < 0 {
		return false
	}
	if data["action"] == "remove" {
		return taskFields(data, "id", "action", "version")
	}
	if data["action"] != "add" || !taskFields(data, "id", "action", "version", "source", "digest", "format", "partial") ||
		!taskDigest.MatchString(str(data["digest"])) {
		return false
	}
	if _, ok := data["partial"].(bool); !ok {
		return false
	}
	src := taskObject(data["source"])
	for _, v := range src {
		if _, ok := v.(string); !ok {
			return false
		}
	}
	if !machineID.MatchString(str(src["host"])) {
		return false
	}
	if src["kind"] == "terminal" {
		_, ok := terminalID(str(src["session_id"]), str(src["block_id"]))
		return ok && data["format"] == "screen" && taskFields(src, "host", "kind", "session_id", "block_id")
	}
	path := str(src["path"])
	if !strings.HasPrefix(path, "/") || !resourcePath(path) {
		return false
	}
	switch strings.SplitN(path, "/", 3)[1] {
	case "dev", "proc", "sys":
		return false
	}
	if src["kind"] == "file" {
		return path != "/" && taskFields(src, "kind", "host", "path") && (data["format"] == "text" || data["format"] == "image")
	}
	file, base := str(src["file"]), str(src["base"])
	fields := []string{"host", "kind", "path", "file", "base"}
	if head, ok := src["head"]; ok {
		if !commitPattern.MatchString(str(head)) || len(str(head)) != len(base) {
			return false
		}
		fields = append(fields, "head")
	}
	return src["kind"] == "diff" && data["format"] == "diff" && taskFields(src, fields...) &&
		commitPattern.MatchString(base) && file != "" && !strings.HasPrefix(file, "/") && file != ".git" && !strings.HasPrefix(file, ".git/") &&
		resourcePath(strings.TrimSuffix(path, "/")+"/"+file)
}

func (s *Tasks) references(r taskRequest, data object) (object, *taskError) {
	if !validReference(data) {
		return nil, &taskError{400, "portico.invalid_reference"}
	}
	remove := data["action"] == "remove"
	if !remove && s.hosts.Endpoint(str(taskObject(data["source"])["host"])) == nil {
		return nil, &taskError{409, "portico.reference_unavailable"}
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	task := s.doc.Tasks[r.PathValue("task")]
	if task == nil || taskInt(task["version"]) != taskInt(data["version"]) || launchPending(task) || (!remove && task["archived"] == true) {
		return nil, changedTask
	}
	refs := slices.Clone(taskList(task["references"]))
	if remove {
		count := len(refs)
		refs = slices.DeleteFunc(refs, func(v any) bool { return taskObject(v)["id"] == data["id"] })
		if len(refs) == count {
			return nil, changedTask
		}
	} else {
		for _, item := range refs {
			ref := taskObject(item)
			if ref["id"] == data["id"] || ref["digest"] == data["digest"] && reflect.DeepEqual(ref["source"], data["source"]) {
				return nil, &taskError{409, "portico.reference_exists"}
			}
		}
		if len(refs) >= 24 {
			return nil, &taskError{409, "portico.reference_limit"}
		}
		delete(data, "action")
		delete(data, "version")
		data["created"] = time.Now().UnixMilli()
		refs = append(refs, data)
	}
	if !authorized(r.Request) {
		return nil, taskUnauthorized
	}
	next := maps.Clone(task)
	next["references"] = refs
	return s.saveLocked(next)
}
