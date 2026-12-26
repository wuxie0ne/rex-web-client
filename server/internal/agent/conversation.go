package agent

import (
	"context"
	"slices"
	"strings"
	"time"
	"unicode/utf8"
)

type permission struct {
	number any
	item   object
}
type grant struct {
	peer *conversation
	turn int
}
type conversation struct {
	s                               *Service
	id, name, state, session, route string
	scope
	dir                *directory
	turn, seq, pending int
	revision           uint64
	failure            any
	history            history
	permissions        map[string]permission
	permissionOrder    []string
	offsets            map[uint64]int
	grant              *grant
	incoming           *delegation
	outgoing           map[string]*delegation
	receiving          []object
	send               chan object
	cancel             context.CancelFunc
	timer              *time.Timer
}

func (a *conversation) changed(appended bool) {
	if !appended {
		a.offsets = nil
	}
	a.s.notify()
	a.revision = a.s.revision
}
func (a *conversation) unread() (int, int) {
	n, m := 0, 0
	for _, v := range a.history.messages {
		if v["kind"] == "report" && v["status"] == "received" {
			n++
		}
		if v["kind"] == "report_issue" && v["status"] == "unread" {
			m++
		}
	}
	return n, m
}
func (a *conversation) summary() object {
	n, m := a.unread()
	var to, from, granted any
	manual := 0
	for _, id := range a.s.order {
		if d := a.outgoing[id]; d != nil {
			if to == nil {
				to = id
			}
			if d.manual {
				manual++
			}
		}
	}
	if a.grant != nil {
		granted = a.grant.peer.id
	}
	if a.incoming != nil {
		from = a.incoming.lead.id
	}
	o := object{"id": a.id, "name": a.name, "profile": a.profile, "cwd": a.cwd, "state": a.state, "turn": a.turn, "revision": a.revision, "permissions": len(a.permissions), "grant_to": granted, "delegated_to": to, "manual_pending": manual, "from": from, "reports": n, "review_issues": m, "error": a.failure}
	a.history.progress(o)
	return o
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

func (s *Service) act(d object) (*conversation, *rejection) {
	action := str(d["action"])
	if action == "create" || action == "restore" {
		return s.create(d)
	}
	a := s.agents[str(d["id"])]
	if a == nil {
		return nil, unknownAgent
	}
	if action == "reply" {
		option, present := d["option"]
		if !present {
			return nil, bad
		}
		child := d["child"]
		if child == nil {
			child = false
		}
		return a, a.answer(str(d["permission"]), option, child)
	}
	if d["turn"] != float64(a.turn) {
		return nil, stale
	}
	switch action {
	case "prompt", "delegate", "request_report":
		task := str(d["text"])
		if !validTask(task) {
			return nil, bad
		}
		var g *grant
		if action != "prompt" || d["target"] != nil {
			target := s.agents[str(d["target"])]
			if target == nil {
				return nil, unknownAgent
			}
			manual := action == "request_report"
			if e := a.checkTarget(target, d["target_turn"], manual); e != nil {
				return nil, e
			}
			if action != "prompt" {
				return a, a.delegate(target, task, manual, nil)
			}
			g = &grant{target, target.turn}
		}
		if !a.dir.current() {
			return nil, cwdChanged
		}
		if e := a.prompt(task, g); e != nil {
			return nil, e
		}
		a.history.add("user", task, nil)
	case "acknowledge_review":
		for _, m := range a.history.messages {
			if m["kind"] == "report_issue" && m["id"] == d["report"] {
				if m["status"] == "unread" {
					m["status"] = "read"
					a.changed(false)
				}
				return a, nil
			}
		}
		return nil, stale
	case "review_report", "summarize", "summarize_reports", "summarize_checked":
		return a, a.review(d)
	case "cancel":
		return a, a.cancelTurn()
	case "end":
		a.end()
	case "remove":
		if !a.stopped() {
			return nil, busy
		}
		delete(s.agents, a.id)
		s.order = slices.DeleteFunc(s.order, func(id string) bool { return id == a.id })
		a.changed(false)
	default:
		return nil, bad
	}
	return a, nil
}
func (a *conversation) stopped() bool { return a.state == "failed" || a.state == "ended" }
func (a *conversation) queue(v object) *rejection {
	select {
	case a.send <- v:
		return nil
	default:
		a.fail("disconnected")
		return unavailable
	}
}
func (a *conversation) prompt(message string, g *grant) *rejection {
	if a.state != "idle" {
		return busy
	}
	a.turn++
	a.state = "running"
	a.grant = g
	blocks := []object{{"type": "text", "text": message}}
	if g != nil {
		directive := object{"ADE": "You may call delegate once this turn using this turn number.", "turn": a.turn, "peer": g.peer.name}
		blocks = append(blocks, object{"type": "text", "text": string(encoded(directive))})
	}
	a.seq++
	a.pending = a.seq
	if e := a.queue(call(a.seq, "session/prompt", object{"sessionId": a.session, "prompt": blocks})); e != nil {
		return e
	}
	a.changed(false)
	return nil
}
func (a *conversation) requestPermission(id any, p object) bool {
	if a.state != "running" && a.state != "waiting" || len(a.permissions) >= 8 {
		return a.queue(permissionResult(id, nil)) == nil
	}
	for _, prev := range a.permissions {
		if prev.number == id {
			return false
		}
	}
	item := a.history.permission(p)
	if item == nil {
		return false
	}
	key := token(16)
	item["id"] = key
	a.permissions[key] = permission{id, item}
	a.permissionOrder = append(a.permissionOrder, key)
	a.state = "waiting"
	a.changed(false)
	return true
}
func (a *conversation) answer(key string, option, child any) *rejection {
	p, ok := a.permissions[key]
	if !ok {
		return stale
	}
	m := p.item
	status := "cancelled"
	if option != nil {
		status = ""
		for _, choice := range m["options"].([]object) {
			if choice["id"] == option {
				status = str(choice["kind"])
				break
			}
		}
		if status == "" {
			return bad
		}
		if status == "allow_once" {
			if child != (m["child"] != nil) {
				return stale
			}
			if !a.dir.current() {
				return cwdChanged
			}
		}
	}
	if e := a.queue(permissionResult(p.number, option)); e != nil {
		return e
	}
	fields := object{"detail": m["detail"], "status": status}
	if m["child"] != nil {
		fields["child"] = m["child"]
	}
	a.history.add("permission", str(m["title"]), fields)
	delete(a.permissions, key)
	a.permissionOrder = slices.DeleteFunc(a.permissionOrder, func(k string) bool { return key == k })
	if len(a.permissions) == 0 && a.state == "waiting" {
		a.state = "running"
	}
	a.changed(false)
	return nil
}
func (a *conversation) cancelTurn() *rejection {
	if a.state != "running" && a.state != "waiting" {
		return stale
	}
	a.state = "cancelling"
	a.grant = nil
	a.detachAll()
	a.history.finish("cancelled", "")
	if e := a.queue(object{"jsonrpc": "2.0", "method": "session/cancel", "params": object{"sessionId": a.session}}); e != nil {
		return e
	}
	for len(a.permissionOrder) > 0 {
		if e := a.answer(a.permissionOrder[0], nil, false); e != nil {
			return e
		}
	}
	turn := a.turn
	a.timer = time.AfterFunc(10*time.Second, func() {
		a.s.mu.Lock()
		defer a.s.mu.Unlock()
		if a.turn == turn && a.state == "cancelling" {
			a.fail("cancel_timeout")
		}
	})
	a.changed(false)
	return nil
}
func (a *conversation) finishReport(status string) {
	if status != "completed" && status != "cancelled" {
		status = "failed"
	}
	for _, m := range a.receiving {
		m["status"] = status
	}
	a.receiving = nil
}
func (a *conversation) finish(reply object) bool {
	if len(a.permissions) > 0 {
		return false
	}
	if a.timer != nil {
		a.timer.Stop()
		a.timer = nil
	}
	status := "interrupted"
	switch {
	case a.state == "cancelling" || reply["stopReason"] == "cancelled":
		status = "cancelled"
	case reply["stopReason"] == "end_turn":
		status = "completed"
	case len(reply) == 0:
		status = "rejected"
	}
	a.grant = nil
	a.history.finish("cancelled", "")
	if status != "completed" {
		a.history.add("status", status, nil)
	}
	a.finishReport(status)
	a.state = "idle"
	a.changed(false)
	if a.incoming != nil {
		a.incoming.finish(status)
	}
	if status != "completed" {
		a.detachAll()
	} else {
		for _, d := range a.outgoing {
			d.deliver()
		}
	}
	return true
}
func (a *conversation) fail(code string) {
	if a.stopped() {
		return
	}
	if a.timer != nil {
		a.timer.Stop()
	}
	status := "failed"
	a.state = "failed"
	a.failure = code
	if code == "" {
		status = "cancelled"
		a.state = "ended"
		a.failure = nil
	}
	a.grant = nil
	clear(a.permissions)
	a.permissionOrder = nil
	a.history.finish("cancelled", "")
	a.finishReport(status)
	if a.incoming != nil {
		a.incoming.finish(status)
	}
	a.detachAll()
	a.cancel()
	a.changed(false)
}
func (a *conversation) end() {
	if a.state == "running" || a.state == "waiting" {
		a.cancelTurn()
	}
	a.fail("")
}

type delegation struct {
	lead, worker    *conversation
	manual          bool
	request, report object
	answer          strings.Builder
	size            int
	issue           string
}

func (a *conversation) checkTarget(t *conversation, turn any, manual bool) *rejection {
	if turn != float64(t.turn) {
		return stale
	}
	if a == t || a.state != "running" && a.state != "idle" || a.incoming != nil || a.grant != nil || t.state != "idle" || t.incoming != nil || len(t.outgoing) > 0 || len(a.outgoing) >= 3 || !manual && len(a.outgoing) > 0 {
		return busy
	}
	for _, d := range a.outgoing {
		if !d.manual {
			return busy
		}
	}
	n, m := a.unread()
	if manual && n+m+len(a.outgoing) >= 6 {
		return reject("review_limit")
	}
	if !a.dir.current() || !t.dir.current() {
		return cwdChanged
	}
	return nil
}
func (a *conversation) delegate(t *conversation, task string, manual bool, review object) *rejection {
	fields := object{"peer": t.id, "status": "running"}
	other := object{"peer": a.id}
	if review != nil {
		fields["review"] = review
		other["review"] = review
	}
	d := &delegation{lead: a, worker: t, manual: manual, request: a.history.add("delegate", task, fields)}
	t.history.add("delegate", task, other)
	a.outgoing[t.id] = d
	t.incoming = d
	a.changed(false)
	return t.prompt(task, nil)
}
func (d *delegation) collect(s string, text bool) {
	if d.issue != "" {
		return
	}
	d.size += utf8.RuneCountInString(s)
	if !text {
		d.issue = "non_text"
	} else if d.size > 32768 {
		d.issue = "too_long"
	} else {
		d.answer.WriteString(s)
	}
}
func (d *delegation) finish(status string) {
	a, t := d.lead, d.worker
	t.incoming = nil
	switch {
	case status == "cancelled":
		d.issue = "cancelled"
	case status != "completed":
		d.issue = "failed"
		status = "failed"
	case !t.dir.current():
		d.issue = "cwd_changed"
		status = "failed"
	case d.issue != "":
		status = "failed"
	case strings.TrimSpace(d.answer.String()) == "":
		d.issue = "empty"
		status = "failed"
	}
	d.request["status"] = status
	a.changed(false)
	if a.outgoing[t.id] != d {
		return
	}
	source := object{"peer": t.id, "peer_name": t.name, "cwd": t.cwd}
	if d.manual {
		source["id"] = token(16)
		source["detail"] = d.request["text"]
		if review := d.request["review"]; review != nil {
			source["review"] = review
		}
	}
	if status == "completed" {
		source["status"] = "queued"
		if d.manual {
			source["status"] = "received"
		}
		d.report = a.history.add("report", d.answer.String(), source)
		if !d.manual {
			d.deliver()
			return
		}
	} else if d.manual {
		source["reason"] = d.issue
		source["status"] = "unread"
		a.history.add("report_issue", "", source)
	}
	delete(a.outgoing, t.id)
}
func (a *conversation) detachAll() {
	for id, d := range a.outgoing {
		delete(a.outgoing, id)
		if d.worker.incoming == d {
			d.worker.incoming = nil
			d.worker.changed(false)
			d.request["status"] = "cancelled"
		}
		if d.report != nil {
			d.report["status"] = "cancelled"
		}
	}
}
func (d *delegation) deliver() {
	if d.manual || d.report == nil || d.lead.state != "idle" {
		return
	}
	delete(d.lead.outgoing, d.worker.id)
	if e := d.lead.summarize([]object{d.report}, str(d.request["text"]), nil, ""); e != nil {
		d.report["status"] = "failed"
	}
}
