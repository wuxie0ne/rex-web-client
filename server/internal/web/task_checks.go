package web

import (
	"context"
	"encoding/json"
	"errors"
	"maps"
	"reflect"
	"regexp"
	"slices"
	"strings"
	"time"
	"unicode/utf8"
)

var (
	changedCheck = &taskError{409, "portico.check_changed"}
	reportID     = regexp.MustCompile(`^[a-f0-9]{32}$`)
)

func reviewBody(run object, action string) object {
	return object{"run": run["id"], "action": action, "agent": taskObject(run["source"])["block_id"], "cwd": run["cwd"], "review": run["review"]}
}

func reviewRejection(e error) string {
	problem, ok := errors.AsType[*HostError](e)
	if !ok {
		return ""
	}
	if problem.Status == 404 {
		return "review_unsupported"
	}
	if problem.Status == 409 {
		switch problem.Code {
		case "review_git", "review_missing", "review_worktree", "review_range", "review_dirty", "review_unavailable", "review_exists", "review_create", "review_uncertain", "review_stale":
			return problem.Code
		}
	}
	return ""
}

func validReview(id, cwd string, review object) bool {
	if !taskFields(review, "source", "base", "head", "turn", "reports", "create") {
		return false
	}
	source, base, head := str(review["source"]), str(review["base"]), str(review["head"])
	reports := taskList(review["reports"])
	create, ok := review["create"].(bool)
	if !ok || !strings.HasPrefix(source, "/") || !taskPrintable(source) || len(source) > 4095 ||
		!commitPattern.MatchString(base) || !commitPattern.MatchString(head) || base == head || len(base) != len(head) ||
		taskInt(review["turn"]) < 0 || len(reports) < 1 || len(reports) > 3 {
		return false
	}
	seen := map[string]bool{}
	for _, v := range reports {
		report := str(v)
		if !reportID.MatchString(report) || seen[report] {
			return false
		}
		seen[report] = true
	}
	return !create || cwd == source+"-check-"+strings.ReplaceAll(id, "-", "")[:12]
}

func validObservation(run, record object) bool {
	// Historical comparisons must retain the requested paths and commits.
	// Hosts supply observations, never a new target.
	unavailable := func(v any) bool {
		switch v {
		case "review_missing", "review_worktree", "review_range", "review_git", "review_unavailable":
			return true
		}
		return false
	}
	if !taskFields(record, "run", "source", "checkout", "head") || record["run"] != run["id"] ||
		record["source"] != "ready" && !unavailable(record["source"]) {
		return false
	}
	status := record["checkout"]
	if unavailable(status) {
		return record["head"] == nil
	}
	head := str(record["head"])
	expected := str(taskObject(run["review"])["head"])
	return (status == "ready" || status == "review_dirty" || status == "review_moved") &&
		commitPattern.MatchString(head) && len(head) == len(expected) && (status == "review_moved") == (head != expected)
}

func reviewTerminal(ctx context.Context, ep *Endpoint, run object, argv []string) (object, error) {
	body := reviewBody(run, "lookup")
	if argv != nil {
		body["action"], body["argv"] = "run", argv
	}
	data, err := ep.Request(ctx, "review-checks", body, nil)
	if err != nil {
		return nil, err
	}
	row := taskObject(data["terminal"])
	if data["run"] != run["id"] || row["label"] != run["label"] || !taskUUID.MatchString(str(row["id"])) {
		return nil, errors.New("invalid reviewed terminal")
	}
	return row, nil
}

func checkArgv(cwd, command string) []string {
	// Never interpolate the working directory into the shell source.
	return []string{"/bin/sh", "-c", `CDPATH= cd "$1" || exit 125; exec /bin/sh -c "$2"`, "ade-check", cwd, command}
}

func checkExit(v any) (int, bool) {
	switch n := v.(type) {
	case int:
		return n, true
	case json.Number:
		value, e := n.Int64()
		return int(value), e == nil
	}
	return 0, false
}
func finishCheck(row object, state string) {
	row["state"], row["finished"] = state, time.Now().UnixMilli()
}
func checkOutcome(row object, code int) {
	state := "passed"
	if code != 0 {
		state = "failed"
	}
	row["exit_code"] = code
	finishCheck(row, state)
}

// A browser cannot submit its own evidence. The completed review must
// still belong to the same host, lead and active task.
func (s *Tasks) evidence(host, agent, key string) (object, int) {
	if !taskUUID.MatchString(key) || !taskUUID.MatchString(agent) {
		return nil, 400
	}
	doc := s.snapshot()
	run := doc.Checks[key]
	task := doc.Tasks[str(run["task_id"])]
	review, source := taskObject(run["review"]), taskObject(run["source"])
	_, ok := checkExit(run["exit_code"])
	if task == nil || task["archived"] == true || review == nil || !ok ||
		run["state"] != "passed" && run["state"] != "failed" || taskObject(run["target"])["host"] != host ||
		targetKey(source) != [3]string{host, "agent:" + agent, agent} || !containsTarget(taskList(task["targets"]), source) {
		return nil, 409
	}
	data := object{}
	for _, k := range []string{"id", "name", "cwd", "started", "exit_code"} {
		data[k] = run[k]
	}
	for _, k := range []string{"source", "base", "head"} {
		data[k] = review[k]
	}
	return data, 200
}

func (s *Tasks) tracked(host string) []object {
	var result []object
	for _, run := range s.snapshot().Checks {
		if run["state"] == "running" && taskObject(run["source"])["host"] == host {
			result = append(result, run)
		}
	}
	return result
}

func (s *Tasks) saveChecksLocked(rows ...object) *taskError {
	next := s.doc
	next.Checks = maps.Clone(next.Checks)
	for _, row := range rows {
		next.Checks[str(row["id"])] = row
	}
	return s.commitLocked(next)
}

// Reconcile only runs already tracked at the start of this read. A late
// snapshot may not undo a newer exit or explicit stop.
func (s *Tasks) observe(tracked, blocks []object, full bool) error {
	if len(tracked) == 0 {
		return nil
	}
	live := map[string]object{}
	for _, block := range blocks {
		live[str(block["block_id"])] = block
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	var updates []object
	for _, run := range tracked {
		if !reflect.DeepEqual(s.doc.Checks[str(run["id"])], run) {
			continue
		}
		target := taskObject(run["target"])
		block := live[str(target["block_id"])]
		if block["session_id"] != target["session_id"] {
			block = nil
		}
		if code, ok := checkExit(block["exit_code"]); ok {
			next := maps.Clone(run)
			checkOutcome(next, code)
			updates = append(updates, next)
		} else if full && (block == nil || block["live"] == false) {
			next := maps.Clone(run)
			finishCheck(next, "unknown")
			updates = append(updates, next)
		}
	}
	if len(updates) > 0 && s.saveChecksLocked(updates...) != nil {
		return errors.New("save check updates")
	}
	return nil
}

func (s *Tasks) check(r taskRequest, data object) (object, *taskError) {
	doc := s.snapshot()
	task := doc.Tasks[r.PathValue("task")]
	if task == nil {
		return nil, &taskError{404, ""}
	}
	action := str(data["action"])
	switch action {
	case "run", "run_review", "inspect_review":
		return s.startCheck(r, task, data)
	}
	id, ok := data["id"].(string)
	if !ok || !taskFields(data, "id", "action") {
		return nil, invalidTask
	}
	run := doc.Checks[id]
	if run == nil || run["task_id"] != task["id"] {
		return nil, &taskError{404, ""}
	}
	switch action {
	case "inspect_record":
		if run["review"] == nil {
			return nil, invalidTask
		}
		return s.inspectCheck(r, nil, run)
	case "recover":
		return s.recoverCheck(r, run)
	case "close":
		return s.closeCheck(r, run)
	case "forget", "acknowledge":
		s.mu.Lock()
		defer s.mu.Unlock()
		next := maps.Clone(s.doc.Checks[id])
		if next["state"] == "running" || next["state"] == "starting" {
			return nil, invalidTask
		}
		if !authorized(r.Request) {
			return nil, taskUnauthorized
		}
		if action == "forget" {
			delete(next, "command")
		} else {
			next["acknowledged"] = true
		}
		return next, s.saveChecksLocked(next)
	default:
		return nil, invalidTask
	}
}

func (s *Tasks) inspectCheck(r taskRequest, task, run object) (object, *taskError) {
	host := str(taskObject(run["source"])["host"])
	ep, err := r.lookup(host)
	if err != nil {
		return nil, err
	}
	if ep == nil {
		return nil, hostUnavailable
	}
	action := "inspect"
	if task == nil {
		action = "inspect_record"
	}
	reply, e := ep.Request(r.Context(), "review-checks", reviewBody(run, action), nil)
	if _, err := r.lookup(host); err != nil {
		return nil, err
	}
	doc := s.snapshot()
	result := object{"reason": "review_unavailable"}
	if task == nil {
		if !reflect.DeepEqual(doc.Checks[str(run["id"])], run) {
			return nil, changedCheck
		}
		if problem, ok := errors.AsType[*HostError](e); ok && (problem.Status == 400 || problem.Status == 404) {
			result["reason"] = "review_unsupported"
		}
		if validObservation(run, reply) {
			return reply, nil
		}
	} else {
		if !reflect.DeepEqual(doc.Tasks[str(task["id"])], task) {
			return nil, changedTask
		}
		expected := object{"run": run["id"], "cwd": run["cwd"], "head": taskObject(run["review"])["head"]}
		if reflect.DeepEqual(expected, reply) {
			return expected, nil
		}
		if reason := reviewRejection(e); reason != "" {
			result["reason"] = reason
		}
	}
	return result, nil
}

func (s *Tasks) startCheck(r taskRequest, task, data object) (object, *taskError) {
	inspect := data["action"] == "inspect_review"
	fixed := inspect || data["action"] == "run_review"
	fields := []string{"action", "id", "version", "source", "cwd"}
	if !inspect {
		fields = append(fields, "name", "command", "remember")
	}
	if fixed {
		fields = append(fields, "review")
	}
	id, cwd := str(data["id"]), str(data["cwd"])
	if !taskFields(data, fields...) || !taskUUID.MatchString(id) || taskInt(data["version"]) < 0 {
		return nil, invalidTask
	}
	if !resourcePath(cwd) {
		return nil, &taskError{400, "portico.cwd_unavailable"}
	}
	if !strings.HasPrefix(cwd, "/") || !taskPrintable(cwd) {
		return nil, invalidTask
	}
	if taskInt(data["version"]) != taskInt(task["version"]) || task["archived"] == true {
		return nil, changedTask
	}
	source := taskObject(data["source"])
	if source == nil || !slices.ContainsFunc(taskList(task["targets"]), func(v any) bool { return reflect.DeepEqual(v, source) }) {
		return nil, invalidTask
	}
	key := targetKey(source)
	ep, err := r.lookup(key[0])
	if err != nil {
		return nil, err
	}
	if ep == nil {
		return nil, invalidTask
	}
	review := taskObject(data["review"])
	if fixed && (key[1] != "agent:"+key[2] || !validReview(id, cwd, review)) {
		return nil, invalidTask
	}
	if inspect {
		if review["create"] != false {
			return nil, invalidTask
		}
		return s.inspectCheck(r, task, data)
	}
	name := taskName(data["name"])
	if name == "" {
		return nil, &taskError{400, "portico.invalid_session_name"}
	}
	command := str(data["command"])
	remember, ok := data["remember"].(bool)
	if !ok || strings.TrimSpace(command) == "" || utf8.RuneCountInString(command) > 8000 || strings.ContainsRune(command, 0) {
		return nil, invalidTask
	}
	run := object{"id": id, "task_id": task["id"], "source": source, "label": "check-" + id[:8], "state": "starting", "started": time.Now().UnixMilli(), "name": name, "cwd": cwd}
	if remember {
		run["command"] = command
	}
	if fixed {
		run["review"] = review
	}
	if problem := s.reserveCheck(r, task, run); problem != nil {
		return nil, problem
	}
	return s.dispatchCheck(r, task, run, ep, command)
}

func (s *Tasks) reserveCheck(r taskRequest, task, run object) *taskError {
	s.mu.Lock()
	defer s.mu.Unlock()
	host := str(taskObject(run["source"])["host"])
	if _, err := r.lookup(host); err != nil {
		return err
	}
	if !reflect.DeepEqual(s.doc.Tasks[str(task["id"])], task) {
		return changedTask
	}
	for _, other := range s.doc.Checks {
		if other["id"] == run["id"] || other["task_id"] == task["id"] && other["name"] == run["name"] &&
			taskObject(other["source"])["host"] == host && other["cwd"] == run["cwd"] && (other["state"] == "running" || other["state"] == "starting") {
			return &taskError{409, "portico.check_submitted"}
		}
	}
	run["order"] = s.doc.Revision + 1
	return s.saveChecksLocked(run)
}

func (s *Tasks) dispatchCheck(r taskRequest, task, run object, ep *Endpoint, command string) (object, *taskError) {
	key := targetKey(taskObject(run["source"]))
	host, sid, bid := key[0], key[1], key[2]
	id, cwd := str(run["id"]), str(run["cwd"])
	permitted := func() bool {
		_, err := r.lookup(host)
		return err == nil && reflect.DeepEqual(s.snapshot().Tasks[str(task["id"])], task)
	}
	argv := checkArgv(cwd, command)
	ctx := context.WithoutCancel(r.Context())
	var created object
	var e error
	sent := false
	if run["review"] != nil {
		if permitted() {
			sent = true
			created, e = reviewTerminal(ctx, ep, run, argv)
		}
	} else {
		body := object{"action": "create", "key": "check-" + id, "label": run["label"], "cwd": cwd, "argv": argv}
		found := false
		if sid == "agent:"+bid {
			if listing, err := ep.Request(r.Context(), "agents", nil, nil); err == nil {
				found = slices.ContainsFunc(taskList(listing["agents"]), func(v any) bool { return taskObject(v)["id"] == bid })
			}
		} else if tid, ok := terminalID(sid, bid); ok {
			body["source"] = tid
			found = true
		}
		if found && permitted() {
			sent = true
			created, e = ep.Request(ctx, "terminals", body, nil)
		}
	}
	next := maps.Clone(run)
	if e != nil || !taskUUID.MatchString(str(created["id"])) || s.hosts.Endpoint(host) != ep {
		// Only an explicit refusal proves that a sent request did not run.
		if reason := reviewRejection(e); run["review"] != nil && reason != "" {
			next["reason"] = reason
			sent = false
		} else if problem, ok := errors.AsType[*HostError](e); ok && problem.Status == 409 && problem.Code == "missing_directory" {
			sent = false
		}
		if sent {
			finishCheck(next, "unknown")
		} else {
			finishCheck(next, "skipped")
		}
	} else {
		target := terminalTarget(created)
		target["host"] = host
		next["target"], next["state"] = target, "running"
	}
	s.mu.Lock()
	err := s.saveChecksLocked(next)
	s.mu.Unlock()
	if err != nil {
		return nil, err
	}
	if next["state"] == "running" {
		if _, err := r.lookup(host); err == nil {
			target := taskObject(next["target"])
			row, e := describeTerminal(r.Context(), ep, str(target["session_id"]), str(target["block_id"]))
			if e == nil && s.hosts.Endpoint(host) == ep {
				target = maps.Clone(target)
				target["exit_code"] = row["exit_code"]
				if s.observe([]object{next}, []object{target}, false) != nil {
					return nil, &taskError{500, ""}
				}
			}
		}
	}
	return s.snapshot().Checks[id], nil
}

func (s *Tasks) recoverCheck(r taskRequest, run object) (object, *taskError) {
	if run["review"] == nil || run["state"] != "unknown" || run["target"] != nil {
		return nil, changedCheck
	}
	host := str(taskObject(run["source"])["host"])
	ep, err := r.lookup(host)
	if err != nil {
		return nil, err
	}
	if ep == nil {
		return nil, hostUnavailable
	}
	row, e := reviewTerminal(r.Context(), ep, run, nil)
	if e != nil {
		return nil, &taskError{409, "portico.check_missing"}
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	if _, err := r.lookup(host); err != nil {
		return nil, err
	}
	if !reflect.DeepEqual(s.doc.Checks[str(run["id"])], run) {
		return nil, changedCheck
	}
	next := maps.Clone(run)
	target := terminalTarget(row)
	target["host"] = host
	next["target"] = target
	delete(next, "acknowledged")
	if code, ok := checkExit(row["exit_code"]); ok {
		checkOutcome(next, code)
	} else if row["live"] == true {
		delete(next, "finished")
		next["state"] = "running"
	}
	return next, s.saveChecksLocked(next)
}

func (s *Tasks) closeCheck(r taskRequest, run object) (object, *taskError) {
	if run["target"] == nil || run["closed"] == true {
		return nil, changedCheck
	}
	id := str(run["id"])
	key := targetKey(taskObject(run["target"]))
	host, sid, bid := key[0], key[1], key[2]
	ep, err := r.lookup(host)
	if err != nil {
		return nil, err
	}
	if ep == nil {
		return nil, &taskError{404, ""}
	}
	row, e := describeTerminal(r.Context(), ep, sid, bid)
	if _, err := r.lookup(host); err != nil {
		return nil, err
	}
	if e != nil {
		if problem, ok := errors.AsType[*HostError](e); ok && problem.Status == 404 {
			return nil, &taskError{404, ""}
		}
		return nil, &taskError{502, "portico.session_uncertain"}
	}
	code, exited := checkExit(row["exit_code"])
	if row["label"] != run["label"] || !reflect.DeepEqual(s.snapshot().Checks[id], run) || run["state"] != "running" && !exited {
		return nil, changedCheck
	}
	_, e = changeTerminal(context.WithoutCancel(r.Context()), ep, object{"action": "destroy", "session_id": sid, "expected": run["label"], "confirm": run["label"]}, nil)
	if e != nil {
		return nil, &taskError{502, "portico.session_uncertain"}
	}
	// An activity update or a command removal may have completed during
	// the RPC. Merge with the latest row instead of restoring earlier fields.
	s.mu.Lock()
	defer s.mu.Unlock()
	next := maps.Clone(s.doc.Checks[id])
	next["closed"] = true
	if run["state"] == "running" && next["exit_code"] == nil {
		if exited {
			checkOutcome(next, code)
		} else {
			finishCheck(next, "stopped")
		}
	}
	return next, s.saveChecksLocked(next)
}
