package web

import (
	"context"
	"errors"
	"net/http"
	"sync"
)

// Pin one registration before reading the request. Re-enabling a host creates
// a new endpoint, even when the same host ID and address are reused.
type relayRoutes struct {
	hosts          *Registry
	tasks          *Tasks
	tools, uploads chan struct{}
	mu             sync.Mutex
	watches        map[*Endpoint]*activityWatch
}

type browserHost struct {
	*relayRoutes
	*Endpoint
	host string
}

type relayHandler func(*browserHost, http.ResponseWriter, *http.Request)

func registerRelay(mux *http.ServeMux, hosts *Registry, tasks *Tasks) {
	routes := &relayRoutes{hosts: hosts, tasks: tasks, tools: make(chan struct{}, 4), uploads: make(chan struct{}, 4), watches: make(map[*Endpoint]*activityWatch)}
	register := func(pattern string, handle relayHandler) {
		mux.HandleFunc(pattern, func(w http.ResponseWriter, r *http.Request) {
			host := r.PathValue("host")
			ep := hosts.Endpoint(host)
			if ep == nil {
				http.NotFound(w, r)
				return
			}
			handle(&browserHost{routes, ep, host}, w, r)
		})
	}
	register("GET /api/{host}/sessions", (*browserHost).sessions)
	register("POST /api/{host}/sessions", (*browserHost).manage)
	register("GET /api/{host}/overview", (*browserHost).overview)
	register("GET /api/{host}/events", (*browserHost).events)
	register("GET /api/{host}/cwd", (*browserHost).cwd)
	register("GET /api/{host}/terminal", (*browserHost).terminal)
	register("GET /api/{host}/files/write", (*browserHost).upload)
	register("GET /api/{host}/files/copy", (*browserHost).copyFile)
	register("GET /api/ade/{host}/agents", (*browserHost).agents)
	register("POST /api/ade/{host}/agents", (*browserHost).agents)
	// Literal routes prevent forwarding paths that only the execution host
	// exposes, including internal check and review operations.
	for _, action := range []string{"capture", "tree", "preview", "download"} {
		register("GET /api/{host}/terminal/"+action, (*browserHost).terminalTool)
	}
	for _, action := range []string{"tree", "preview", "download", "git-files", "git-status", "git-diff", "task-repo"} {
		register("GET /api/{host}/files/"+action, (*browserHost).files)
	}
	for _, action := range []string{"save", "rename", "delete", "git-diff"} {
		register("POST /api/{host}/files/"+action, (*browserHost).files)
	}
}

func (h *browserHost) current() bool { return h.hosts.Endpoint(h.host) == h.Endpoint }
func (h *browserHost) check(w http.ResponseWriter, r *http.Request) bool {
	if !authorized(r) {
		w.WriteHeader(401)
		return false
	}
	if !h.current() {
		relayError(w, 410, "portico.config_changed")
		return false
	}
	return true
}
func relayError(w http.ResponseWriter, status int, code string) {
	w.Header().Set("Content-Type", "text/plain; charset=utf-8")
	w.WriteHeader(status)
	_, _ = w.Write([]byte(code))
}

func readRelayBody(w http.ResponseWriter, r *http.Request, limit int64) object {
	var data object
	err := readJSON(r, limit, &data)
	if err != nil || data == nil {
		var tooLarge *http.MaxBytesError
		if errors.As(err, &tooLarge) {
			w.WriteHeader(413)
		} else {
			w.WriteHeader(400)
		}
		return nil
	}
	return data
}
func (h *browserHost) sessions(w http.ResponseWriter, r *http.Request) {
	data, err := h.Request(r.Context(), "terminals", nil, nil)
	if !h.check(w, r) {
		return
	}
	rows, ok := terminalRows(data)
	if err != nil || !ok {
		w.WriteHeader(503)
		return
	}
	w.Header().Set("X-Host-Label", labelHeader(h.hosts.Label(h.host)))
	writeJSON(w, 200, terminalTree(rows))
}
func (h *browserHost) manage(w http.ResponseWriter, r *http.Request) {
	data := readRelayBody(w, r, 32768)
	if data == nil || !h.check(w, r) {
		return
	}
	row, err := changeTerminal(r.Context(), h.Endpoint, data, nil)
	if err == nil {
		writeJSON(w, 200, row)
		return
	}
	var fault *HostError
	if !errors.As(err, &fault) {
		relayError(w, 502, "portico.session_uncertain")
		return
	}
	switch {
	case fault.Status == 404:
		relayError(w, 404, "portico.session_missing")
	case fault.Status == 400:
		relayError(w, 400, "portico.invalid_terminal")
	case fault.Code == "changed_label":
		relayError(w, 409, "portico.session_changed")
	default:
		relayError(w, 409, "portico.session_uncertain")
	}
}
func (h *browserHost) cwd(w http.ResponseWriter, r *http.Request) {
	q := r.URL.Query()
	row, err := describeTerminal(r.Context(), h.Endpoint, q.Get("session_id"), q.Get("block_id"))
	if !h.check(w, r) {
		return
	}
	if err != nil {
		terminalError(w, err, 503)
		return
	}
	writeJSON(w, 200, object{"cwd": row["cwd"]})
}
func terminalError(w http.ResponseWriter, err error, otherwise int) {
	var fault *HostError
	if errors.As(err, &fault) && (fault.Status == 404 || fault.Status == 400) {
		w.WriteHeader(fault.Status)
		return
	}
	w.WriteHeader(otherwise)
}

func (h *browserHost) agents(w http.ResponseWriter, r *http.Request) {
	if r.Method == "HEAD" {
		w.WriteHeader(405)
		return
	}
	route := "agents"
	ctx := r.Context()
	var payload any
	query := r.URL.Query()
	if r.Method == "POST" {
		body := readRelayBody(w, r, 128<<10)
		if body == nil || !h.check(w, r) {
			return
		}
		payload = body
		query = nil
		switch str(body["action"]) {
		case "summarize_checked", "lookup_summary":
			// The browser identifies a run. Only a completed host-observed
			// check for the original lead can supply the review evidence.
			if !taskFields(body, "action", "key", "id", "reports", "turn", "check", "note") {
				w.WriteHeader(400)
				return
			}
			evidence, status := h.tasks.evidence(h.host, str(body["id"]), str(body["check"]))
			if status == 409 {
				writeJSON(w, 409, object{"error": "stale"})
				return
			}
			if status >= 400 {
				w.WriteHeader(status)
				return
			}
			body["check"] = evidence
			route = "review-summary"
		}
		// Only history discovery starts a disposable agent tied to this
		// browser connection. Never interrupt a dispatched decision when
		// the caller leaves, or retry it after losing its receipt.
		if body["action"] != "discover" {
			ctx = context.WithoutCancel(ctx)
		}
	} else {
		for k := range query {
			switch k {
			case "id", "since", "detail_since", "tail":
				query.Set(k, query.Get(k))
			default:
				delete(query, k)
			}
		}
	}
	result, err := h.Request(ctx, route, payload, query)
	if !h.check(w, r) {
		return
	}
	if errors.Is(err, ErrCredentials) {
		w.Header().Set("X-ADE-Error", "credentials")
		writeJSON(w, 502, object{"error": "unavailable"})
		return
	}
	if err != nil {
		var fault *HostError
		if errors.As(err, &fault) {
			switch fault.Status {
			case 400, 404, 409, 413, 422, 429, 503:
				writeJSON(w, fault.Status, object{"error": fault.Code})
				return
			}
		}
		w.WriteHeader(502)
		return
	}
	writeJSON(w, 200, result)
}
