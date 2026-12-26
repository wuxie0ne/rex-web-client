package agent

import (
	"net/http"
	"strconv"
	"time"
)

// List rows contain only immutable display data. A changed conversation
// invalidates its own projection under Service.mu. Readers can then encode
// previously published rows without retaining live conversations or tools.
type agentSummary struct {
	ID            string  `json:"id"`
	Name          string  `json:"name"`
	Profile       string  `json:"profile"`
	Cwd           string  `json:"cwd"`
	State         string  `json:"state"`
	Turn          int     `json:"turn"`
	Revision      uint64  `json:"revision"`
	Permissions   int     `json:"permissions"`
	GrantTo       *string `json:"grant_to"`
	DelegatedTo   *string `json:"delegated_to"`
	ManualPending int     `json:"manual_pending"`
	From          *string `json:"from"`
	Reports       int     `json:"reports"`
	ReviewIssues  int     `json:"review_issues"`
	Error         *string `json:"error"`
	*planProgress
}

type planProgress struct {
	Done  int `json:"plan_done"`
	Total int `json:"plan_total"`
}

func (a *conversation) summary() *agentSummary {
	if a.projection != nil {
		return a.projection
	}
	row := &agentSummary{
		ID: a.id, Name: a.name, Profile: a.profile, Cwd: a.cwd, State: a.state,
		Turn: a.turn, Revision: a.revision, Permissions: len(a.permissions),
		Error: a.failure, planProgress: a.history.progress(),
	}
	row.Reports, row.ReviewIssues = a.unread()
	for _, id := range a.s.order {
		if d := a.outgoing[id]; d != nil {
			if row.DelegatedTo == nil {
				row.DelegatedTo = new(id)
			}
			if d.manual {
				row.ManualPending++
			}
		}
	}
	if a.grant != nil {
		row.GrantTo = new(a.grant.peer.id)
	}
	if a.incoming != nil {
		row.From = new(a.incoming.lead.id)
	}
	a.projection = row
	return row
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
	rows := make([]*agentSummary, 0, len(s.order))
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
	profiles := s.profileNames
	if profiles == nil {
		profiles = []string{}
	}
	snapshot := object{"revision": s.revision, "capabilities": capabilities, "profiles": profiles, "agents": rows, "detail": detail}
	// Detail references mutable history. Freeze it in a single pass while
	// locked. Summary-only polls can encode without delaying ACP updates.
	var response []byte
	if detail != nil {
		response = encoded(snapshot)
		s.mu.Unlock()
	} else {
		s.mu.Unlock()
		response = encoded(snapshot)
	}
	w.Header().Set("Cache-Control", "no-store")
	w.Header().Set("Content-Type", "application/json")
	w.Write(response)
}

func (a *conversation) detail(base uint64) object {
	p := []object{}
	for _, k := range a.permissionOrder {
		p = append(p, a.permissions[k].item)
	}
	h := &a.history
	o := object{"id": a.id, "permissions": p, "truncated": h.truncated}
	if h.messages == nil {
		h.messages = []object{}
	}
	o["messages"] = h.messages
	if h.streaming && len(h.messages) > 0 {
		text := str(h.messages[len(h.messages)-1]["text"])
		if off, ok := a.offsets[base]; ok && off <= len(text) {
			delete(o, "messages")
			o["base"] = base
			o["append"] = text[off:]
		}
		if a.offsets == nil {
			a.offsets = map[uint64]int{}
		}
		a.offsets[a.revision] = len(text)
		if len(a.offsets) > 16 {
			min := a.revision
			for k := range a.offsets {
				if k < min {
					min = k
				}
			}
			delete(a.offsets, min)
		}
	}
	if len(h.plans) > 0 {
		plans := []object{}
		for _, k := range h.planOrder {
			plans = append(plans, h.plans[k])
		}
		o["plans"] = plans
		if h.plansTruncated {
			o["plans_truncated"] = true
		}
	}
	return o
}
