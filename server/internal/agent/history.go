package agent

import (
	"encoding/json"
	"reflect"
	"slices"
	"strings"
	"unicode"
	"unicode/utf8"
)

// History is a bounded projection, never a log of raw ACP traffic. The client
// sees a child title but never an adapter session ID or a chain of thought.
type child struct {
	id, title string
	marked    bool
}
type reference struct{ child, id string }
type history struct {
	messages                   []object
	truncated                  bool
	tools                      map[reference]object
	toolOrder                  []reference
	plans                      map[reference]object
	planOrder                  []reference
	plansTruncated, incomplete bool
	streaming                  bool
	streamChild                child
}

func cut(s string, limit int) string {
	if len(s) <= limit {
		return s
	}
	for i := range s {
		if limit == 0 {
			return s[:i]
		}
		limit--
	}
	return s
}
func clip(s string, n int) string {
	v := cut(s, n)
	if len(v) < len(s) {
		return v + "…"
	}
	return s
}
func clean(s string, n int) string {
	return strings.TrimSpace(strings.Map(func(r rune) rune {
		if !unicode.IsPrint(r) {
			return -1
		}
		return r
	}, cut(s, n)))
}
func childOf(u object) child {
	raw, ok := obj(u["_meta"])["opencode/child-session"]
	if !ok {
		return child{}
	}
	m := obj(raw)
	id, title := str(m["id"]), str(m["title"])
	if id == "" || utf8.RuneCountInString(id) > 4096 {
		return child{marked: true}
	}
	if title == id || title == str(m["parentID"]) {
		title = ""
	}
	return child{id, clean(title, 160), true}
}
func (c child) tag(o object) {
	if c.marked {
		o["child"] = object{"title": c.title}
	}
}
func (h *history) add(kind, text string, row object) object {
	if row == nil {
		row = object{}
	}
	row["kind"], row["text"] = kind, text
	h.streaming = false
	h.messages = append(h.messages, row)
	h.trim()
	return row
}
func pinned(m object) bool {
	switch m["kind"] {
	case "report", "report_issue", "delegate":
		switch m["status"] {
		case "unread", "queued", "running", "received":
			return true
		}
	}
	return false
}
func (h *history) trim() bool {
	left := 128 << 10
	for i := len(h.messages) - 1; i >= 0; i-- {
		m := h.messages[i]
		s := str(m["text"])
		n := utf8.RuneCountInString(s) + utf8.RuneCountInString(str(m["detail"]))
		if len(h.messages)-i <= 256 && n <= left {
			left -= n
			continue
		}
		if len(h.messages)-i <= 256 && left > 0 && (m["kind"] == "agent" || m["kind"] == "user") {
			r := []rune(s)
			m["text"] = string(r[len(r)-left:])
			i--
			h.truncated = true
		}
		// Preserve unread reports and outstanding requests until acknowledged.
		rows := make([]object, 0, 256)
		for j, v := range h.messages {
			if j > i || pinned(v) {
				rows = append(rows, v)
			} else {
				h.truncated = true
			}
		}
		for len(rows) > 256 {
			idx := slices.IndexFunc(rows, func(v object) bool { return !pinned(v) })
			if idx < 0 {
				idx = 0
			}
			rows = slices.Delete(rows, idx, idx+1)
			h.truncated = true
		}
		h.messages = rows
		return true
	}
	return false
}
func (h *history) chunk(kind, s string, c child) bool {
	if h.streaming && h.streamChild == c && len(h.messages) > 0 {
		m := h.messages[len(h.messages)-1]
		if m["kind"] == kind {
			m["text"] = str(m["text"]) + s
			return !h.trim()
		}
	}
	row := object{}
	c.tag(row)
	h.add(kind, s, row)
	h.streaming = true
	h.streamChild = c
	return false
}
func toolID(tool object, c child) (reference, bool) {
	id := str(tool["toolCallId"])
	return reference{c.id, id}, id != "" && utf8.RuneCountInString(id) <= 512
}
func describe(tool, prior object, c child) (string, string) {
	title := str(tool["title"])
	if title == "" {
		title = str(prior["text"])
	}
	id := str(tool["toolCallId"])
	if c.marked && title == id {
		title = ""
	}
	if !c.marked && title == "" {
		title = id
	}
	detail := str(prior["detail"])
	if utf8.RuneCountInString(detail) > 8192 {
		return clip(title, 512), detail
	}
	fields := object{}
	if detail != "" {
		_ = json.Unmarshal([]byte(detail), &fields)
	}
	for _, k := range []string{"locations", "rawInput", "content"} {
		v := tool[k]
		if v == nil || v == "" || v == false || reflect.DeepEqual(v, object{}) || reflect.DeepEqual(v, []any{}) {
			continue
		}
		fields[k] = v
	}
	if len(fields) > 0 {
		// Unknown permission arguments are shown verbatim. Keep them readable
		// without sacrificing approval of proposals that fit in compact form.
		data, _ := json.MarshalIndent(fields, "", "  ")
		if utf8.RuneCount(data) > 8192 {
			data, _ = json.Marshal(fields)
		}
		detail = string(data)
	}
	return clip(title, 512), clip(detail, 8192)
}
func (h *history) tool(u object, c child) bool {
	ref, ok := toolID(u, c)
	if !ok {
		return false
	}
	if h.tools == nil {
		h.tools = map[reference]object{}
	}
	m := h.tools[ref]
	if m == nil {
		if len(h.toolOrder) >= 256 {
			delete(h.tools, h.toolOrder[0])
			h.toolOrder = h.toolOrder[1:]
		}
		m = object{"status": "pending"}
		c.tag(m)
		h.add("tool", "", m)
		h.tools[ref] = m
		h.toolOrder = append(h.toolOrder, ref)
	}
	m["text"], m["detail"] = describe(u, m, c)
	switch u["status"] {
	case "pending", "in_progress", "completed", "failed":
		m["status"] = u["status"]
	}
	h.trim()
	return true
}
func (h *history) permission(params object) object {
	tool := obj(params["toolCall"])
	c := childOf(tool)
	ref, ok := toolID(tool, c)
	if !ok {
		return nil
	}
	prior := h.tools[ref]
	if c.marked && c.id == "" {
		prior = nil
	}
	title, detail := describe(tool, prior, c)
	allow := utf8.RuneCountInString(title) <= 512 && utf8.RuneCountInString(detail) <= 8192 && (title != ref.id || detail != "")
	if c.marked && (c.id == "" || detail == "") {
		allow = false
	}
	options := []object{}
	seen := map[string]bool{}
	raw, ok := params["options"].([]any)
	if !ok {
		return nil
	}
	for _, v := range raw {
		opt := obj(v)
		id, ok := opt["optionId"].(string)
		if !ok || seen[id] || utf8.RuneCountInString(id) > 512 {
			return nil
		}
		seen[id] = true
		if len(options) < 8 && (opt["kind"] == "reject_once" || allow && opt["kind"] == "allow_once") {
			name, ok := opt["name"].(string)
			if !ok {
				return nil
			}
			options = append(options, object{"name": clip(name, 160), "id": id, "kind": opt["kind"]})
		}
	}
	m := object{"title": title, "detail": detail, "options": options}
	c.tag(m)
	return m
}
func (h *history) finish(status, childID string) {
	if childID == "" {
		h.streaming = false
		h.incomplete = false
		for _, v := range h.plans {
			v["active"] = false
		}
	}
	h.toolOrder = slices.DeleteFunc(h.toolOrder, func(ref reference) bool {
		if childID != "" && ref.child != childID {
			return false
		}
		m := h.tools[ref]
		if m["status"] == "pending" || m["status"] == "in_progress" {
			m["status"] = status
		}
		delete(h.tools, ref)
		return true
	})
}
func planView(data object, kind string) object {
	v := object{"type": kind}
	if kind == "markdown" {
		s, ok := data["content"].(string)
		if !ok {
			return nil
		}
		v["content"] = cut(s, 8192)
		if v["content"] != s {
			v["truncated"] = true
		}
		return v
	}
	raw, ok := data["entries"].([]any)
	if kind != "items" || !ok {
		return nil
	}
	if len(raw) == 0 {
		return object{}
	}
	if len(raw) > 32 {
		v["truncated"] = true
		raw = raw[:32]
	}
	entries := []object{}
	for _, item := range raw {
		e := obj(item)
		s, ok := e["content"].(string)
		status := str(e["status"])
		if !ok || status != "pending" && status != "in_progress" && status != "completed" {
			v["truncated"] = true
			continue
		}
		var priority any
		switch e["priority"] {
		case "low", "medium", "high":
			priority = e["priority"]
		}
		content := cut(s, 256)
		if content != s {
			v["truncated"] = true
		}
		entries = append(entries, object{"content": content, "status": status, "priority": priority})
	}
	v["entries"] = entries
	return v
}
func (h *history) plan(u object, c child, active bool) bool {
	event := str(u["sessionUpdate"])
	data := u
	kind := "items"
	if event == "plan_update" {
		data = obj(u["plan"])
		kind = str(data["type"])
	}
	ref := reference{child: c.id}
	if event != "plan" {
		ref.id = str(data["planId"])
		if ref.id == "" || utf8.RuneCountInString(ref.id) > 512 {
			return false
		}
	}
	v := object{}
	if event != "plan_removed" {
		v = planView(data, kind)
		if v == nil {
			return false
		}
	}
	if len(v) == 0 {
		if h.plans[ref] == nil {
			return false
		}
		delete(h.plans, ref)
		h.planOrder = slices.DeleteFunc(h.planOrder, func(k reference) bool { return k == ref })
		if len(h.plans) == 0 {
			h.plansTruncated = false
		}
		return true
	}
	v["active"] = active
	c.tag(v)
	if reflect.DeepEqual(h.plans[ref], v) {
		return false
	}
	if h.plans == nil {
		h.plans = map[reference]object{}
	}
	if h.plans[ref] == nil {
		count, drop := 0, -1
		for i, k := range h.planOrder {
			if (k.child == "") != (ref.child == "") {
				continue
			}
			count++
			if drop < 0 || h.plans[h.planOrder[drop]]["active"] == true && h.plans[k]["active"] == false {
				drop = i
			}
		}
		if count >= 4 {
			k := h.planOrder[drop]
			old := h.plans[k]
			if !c.marked && old["active"] == true && old["type"] == "items" {
				h.incomplete = true
			}
			delete(h.plans, k)
			h.planOrder = slices.Delete(h.planOrder, drop, drop+1)
			h.plansTruncated = true
		}
		h.planOrder = append(h.planOrder, ref)
	}
	h.plans[ref] = v
	return true
}
func (h *history) progress(summary object) {
	if h.incomplete {
		return
	}
	done, total := 0, 0
	for _, v := range h.plans {
		if v["active"] != true || v["child"] != nil || v["type"] != "items" {
			continue
		}
		if v["truncated"] == true {
			return
		}
		for _, e := range v["entries"].([]object) {
			total++
			if e["status"] == "completed" {
				done++
			}
		}
	}
	if total > 0 {
		summary["plan_done"] = done
		summary["plan_total"] = total
	}
}
