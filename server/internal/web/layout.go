package web

import (
	"encoding/json"
	"errors"
	"net/http"
	"os"
	"slices"
	"strconv"
	"strings"
	"sync"
)

type layoutSnapshot struct {
	Revision int   `json:"revision"`
	Groups   []any `json:"workspaces"`
	pinned   bool
}

type layouts struct {
	mu      sync.Mutex
	path    string
	current layoutSnapshot
	revisions
}

func newLayouts(path string) (*layouts, error) {
	l := &layouts{path: path}
	data, err := os.ReadFile(path)
	if errors.Is(err, os.ErrNotExist) {
		return l, nil
	}
	if err != nil {
		return nil, err
	}
	l.current.Revision = -1
	if err := decodeJSON(data, &l.current); err != nil {
		return nil, err
	}
	if l.current.Revision < 0 || !l.current.valid() {
		return nil, errors.New("invalid workspace file")
	}
	l.publish(l.current.Revision)
	return l, nil
}

func layoutFields(v any, keys ...string) object {
	m, _ := v.(object)
	for k := range m {
		if !slices.Contains(keys, k) {
			return nil
		}
	}
	return m
}

func (l *layoutSnapshot) valid() bool {
	ids := map[string]bool{}
	type session struct{ host, id string }
	owners := map[session]int{}
	type pane struct {
		session
		block string
	}
	panes := map[pane]bool{}
	identity := func(m object) bool {
		id := str(m["id"])
		if id == "" || ids[id] {
			return false
		}
		ids[id] = true
		name, exists := m["name"]
		_, ok := name.(string)
		return ok || !exists
	}
	pair := func(m object) session { return session{str(m["host"]), str(m["session_id"])} }
	for i, v := range l.Groups {
		g := layoutFields(v, "id", "name", "members", "tabs")
		members, ok := g["members"].([]any)
		if !identity(g) || !ok || i == 0 && (g["id"] != "unassigned" || len(members) > 0) || i > 0 && strings.TrimSpace(str(g["name"])) == "" {
			return false
		}
		for _, member := range members {
			key := pair(layoutFields(member, "host", "session_id"))
			if !machineID.MatchString(key.host) || key.id == "" || owners[key] != 0 {
				return false
			}
			owners[key] = i
		}
	}
	for i, v := range l.Groups {
		tabs, _ := v.(object)["tabs"].([]any)
		if len(tabs) == 0 {
			return false
		}
		for _, raw := range tabs {
			tab := layoutFields(raw, "id", "name", "layout")
			if !identity(tab) {
				return false
			}
			pending := []any{tab["layout"]}
			leaves := 1
			for len(pending) > 0 {
				node, _ := pending[0].(object)
				pending = pending[1:]
				if node == nil {
					return false
				}
				if children, split := node["children"]; split {
					children, ok := children.([]any)
					ratio, _ := node["ratio"].(json.Number)
					n, err := ratio.Float64()
					leaves++
					if leaves > 4 || !ok || len(children) != 2 || len(node) != 3 || err != nil || n <= 0 || n >= 2 || node["direction"] != "horizontal" && node["direction"] != "vertical" {
						return false
					}
					pending = append(pending, children...)
					continue
				}
				if len(node) == 0 {
					continue
				}
				t := layoutFields(node["target"], "host", "session_id", "block_id", "label", "view")
				key := pane{pair(t), str(t["block_id"])}
				if len(node) != 1 || !machineID.MatchString(key.host) || key.id == "" || key.block == "" || owners[key.session] != i || panes[key] {
					return false
				}
				if label, exists := t["label"]; exists {
					if _, ok := label.(string); !ok {
						return false
					}
				}
				panes[key] = true
				if _, ok := t["view"]; ok || strings.HasPrefix(key.id, "view:") {
					if key.id != "view:"+key.block || !l.validView(t["view"]) {
						return false
					}
				}
			}
		}
	}
	return len(l.Groups) > 0
}

func (l *layoutSnapshot) validView(v any) bool {
	m := layoutFields(v, "kind", "path", "base", "head")
	p := str(m["path"])
	if !slices.Contains([]string{"files", "changes", "preview"}, str(m["kind"])) || !strings.HasPrefix(p, "/") || !resourcePath(p) {
		return false
	}
	if base, ok := m["base"]; ok && (m["kind"] != "changes" || !commitPattern.MatchString(str(base))) {
		return false
	}
	if head, ok := m["head"]; ok {
		if !commitPattern.MatchString(str(head)) || len(str(head)) != len(str(m["base"])) {
			return false
		}
		l.pinned = true
	}
	return true
}

func (l *layouts) save(r *http.Request) (int, any) {
	var body object
	if readJSON(r, 1<<20, &body) != nil {
		return 400, nil
	}
	n, _ := body["revision"].(json.Number)
	rev, err := strconv.Atoi(string(n))
	if err != nil {
		return 400, nil
	}
	groups, _ := body["workspaces"].([]any)
	next := layoutSnapshot{Revision: rev + 1, Groups: groups}
	valid := next.valid()
	l.mu.Lock()
	defer l.mu.Unlock()
	if !authorized(r) {
		return 401, nil
	}
	ranges := r.Header.Get("X-ADE-Layout") == "commit-ranges"
	if l.current.pinned && !ranges {
		return 412, nil
	}
	if rev != l.current.Revision {
		return 409, l.current
	}
	if !valid || next.Revision < 1 {
		return 400, nil
	}
	if next.pinned && !ranges {
		return 412, nil
	}
	if writeState(l.path, next) != nil {
		return 500, nil
	}
	l.current = next
	l.publish(next.Revision)
	return 200, object{"revision": next.Revision}
}

func (l *layouts) register(mux *http.ServeMux, hosts *Registry) {
	mux.HandleFunc("GET /api/sync/workspaces/events", l.events)
	mux.HandleFunc("POST /api/workspaces", func(w http.ResponseWriter, r *http.Request) {
		status, value := l.save(r)
		if value == nil {
			http.Error(w, http.StatusText(status), status)
			return
		}
		writeJSON(w, status, value)
	})
	get := func(w http.ResponseWriter, r *http.Request) {
		l.mu.Lock()
		current := l.current
		l.mu.Unlock()
		if current.pinned && r.Header.Get("X-ADE-Layout") != "commit-ranges" {
			http.Error(w, "Reload to use commit comparisons", 412)
			return
		}
		if r.URL.Path == "/api/bootstrap" {
			loginHeaders(w, r)
			writeJSON(w, 200, object{"layout": current, "fleet": hosts.View()})
		} else {
			writeJSON(w, 200, current)
		}
	}
	mux.HandleFunc("GET /api/workspaces", get)
	mux.HandleFunc("GET /api/bootstrap", get)
}
