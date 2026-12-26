package web

import (
	"context"
	"errors"
	"maps"
	"reflect"
	"slices"
	"strconv"
	"strings"
	"unicode/utf8"
)

// The original gateway used shlex.split on printable text. Split only ASCII
// spaces, preserve quoted empty arguments and never evaluate shell syntax.
func launchArgs(value string) ([]string, *taskError) {
	if utf8.RuneCountInString(value) > 4096 || !taskPrintable(value) {
		return nil, invalidTask
	}
	var args []string
	var word strings.Builder
	var quote rune
	escaped, started := false, false
	for _, c := range value {
		switch {
		case escaped:
			if quote == '"' && c != '"' && c != '\\' {
				word.WriteByte('\\')
			}
			word.WriteRune(c)
			escaped = false
		case c == '\\' && quote != '\'':
			escaped = true
		case quote != 0:
			if c == quote {
				quote = 0
			} else {
				word.WriteRune(c)
			}
		case c == '"' || c == '\'':
			quote = c
		case c == ' ':
			if started {
				args = append(args, word.String())
				word.Reset()
				started = false
			}
			continue
		default:
			word.WriteRune(c)
		}
		started = true
	}
	if quote != 0 || escaped {
		return nil, &taskError{400, "portico.invalid_arguments"}
	}
	if started {
		args = append(args, word.String())
	}
	if len(args) == 0 || len(args) > 128 || args[0] == "" || strings.HasPrefix(args[0], "-") {
		return nil, invalidTask
	}
	return args, nil
}

func launchOptions(options object) ([]string, *taskError) {
	fields := []string{"host", "program", "cwd"}
	var argv []string
	switch program := str(options["program"]); program {
	case "acp":
		fields = append(fields, "profile")
		if n := utf8.RuneCountInString(str(options["profile"])); n < 1 || n > 80 {
			return nil, invalidTask
		}
	case "custom":
		fields = append(fields, "command")
		var err *taskError
		argv, err = launchArgs(str(options["command"]))
		if err != nil {
			return nil, err
		}
	case "shell":
	case "codex", "claude", "pi", "omp", "gemini":
		argv = []string{program}
	default:
		return nil, invalidTask
	}
	cwd, ok := options["cwd"].(string)
	if !ok || (!strings.HasPrefix(cwd, "/") && (options["program"] != "shell" || cwd != "")) {
		return nil, invalidTask
	}
	if !resourcePath(cwd) {
		return nil, &taskError{400, "portico.cwd_unavailable"}
	}
	if _, ok := options["branch"]; ok {
		fields = append(fields, "branch", "base")
		if cwd == "" || str(options["branch"]) == "" || !commitPattern.MatchString(str(options["base"])) {
			return nil, invalidTask
		}
	}
	if !taskFields(options, fields...) || !machineID.MatchString(str(options["host"])) {
		return nil, invalidTask
	}
	return argv, nil
}

func prepareLaunch(r taskRequest, task, options object) (object, []string, *Endpoint, *taskError) {
	argv, err := launchOptions(options)
	if err != nil {
		return nil, nil, nil, err
	}
	host := str(options["host"])
	ep, err := r.lookup(host)
	if err != nil {
		return nil, nil, nil, err
	}
	if ep == nil {
		return nil, nil, nil, invalidTask
	}
	id, version := str(task["id"]), taskInt(task["version"])
	label := "ade-" + id[:8]
	if version > 0 {
		label += "-" + strconv.Itoa(version)
	}
	launch := maps.Clone(options)
	delete(launch, "command")
	launch["label"], launch["state"] = label, "starting"
	unreachable := &taskError{502, "portico.host_unreachable"}
	if launch["program"] == "acp" {
		listing, e := ep.Request(r.Context(), "agents", nil, nil)
		if e != nil {
			return nil, nil, nil, unreachable
		}
		if _, err := r.lookup(host); err != nil {
			return nil, nil, nil, err
		}
		profiles, ok := listing["profiles"].([]any)
		if !ok {
			return nil, nil, nil, unreachable
		}
		if !slices.Contains(profiles, launch["profile"]) {
			return nil, nil, nil, &taskError{400, "portico.profile_missing"}
		}
		launch["key"] = id + "-" + strconv.Itoa(version+1)
	}
	if _, ok := launch["branch"]; ok {
		launch["source"] = launch["cwd"]
		check, e := ep.Request(r.Context(), "worktree", worktreeBody(launch, false), nil)
		if e != nil {
			if problem, ok := errors.AsType[*HostError](e); ok {
				if problem.Status == 409 {
					return nil, nil, nil, &taskError{409, "portico.repository_changed"}
				}
				return nil, nil, nil, &taskError{400, "portico.invalid_branch"}
			}
			return nil, nil, nil, unreachable
		}
		if _, err := r.lookup(host); err != nil {
			return nil, nil, nil, err
		}
		if !strings.HasPrefix(str(check["cwd"]), "/") {
			return nil, nil, nil, unreachable
		}
		launch["cwd"] = check["cwd"]
	}
	return launch, argv, ep, nil
}

func worktreeBody(launch object, create bool) object {
	return object{"cwd": launch["source"], "branch": launch["branch"], "base": launch["base"], "label": launch["label"], "create": create}
}

func launchAgentBody(launch object, action string) object {
	return object{"action": action, "key": launch["key"], "profile": launch["profile"], "cwd": launch["cwd"]}
}

func launchAgentTarget(result object) object {
	id, name := str(result["id"]), str(result["name"])
	if !taskUUID.MatchString(id) || !taskPrintable(name) || strings.TrimSpace(name) == "" || utf8.RuneCountInString(name) > 80 {
		return nil
	}
	return object{"session_id": "agent:" + id, "block_id": id, "label": name}
}

func startLaunch(r taskRequest, record, launch object, ep *Endpoint, argv []string) string {
	host, cwd := str(launch["host"]), str(launch["cwd"])
	if _, err := r.lookup(host); err != nil {
		return "stopped"
	}
	// Once dispatched, let the bounded host request collect its receipt even
	// if the browser disconnects. Each subsequent effect needs a fresh check.
	ctx := context.WithoutCancel(r.Context())
	if launch["branch"] != nil {
		result, e := ep.Request(ctx, "worktree", worktreeBody(launch, true), nil)
		if e != nil || result["created"] != true {
			return "worktree"
		}
		if _, err := r.lookup(host); err != nil {
			return "stopped"
		}
	}
	var target object
	if launch["program"] == "acp" {
		reply, e := ep.Request(ctx, "agents", launchAgentBody(launch, "create"), nil)
		if problem, ok := errors.AsType[*HostError](e); ok && (problem.Status == 400 || problem.Status == 409) {
			switch problem.Code {
			case "invalid_cwd", "unknown_profile", "limit":
				launch["error"] = problem.Code
				return "stopped"
			}
		}
		target = launchAgentTarget(reply)
	} else {
		body := object{"action": "create", "key": str(record["id"]) + "-" + strconv.Itoa(taskInt(record["version"])), "label": launch["label"]}
		if cwd != "" {
			body["cwd"] = cwd
		}
		target, _ = changeTerminal(ctx, ep, body, argv)
	}
	if target == nil || r.hosts.Endpoint(host) != ep {
		return "unknown"
	}
	verified := target["cwd_verified"] != false
	delete(target, "cwd_verified")
	target["host"] = host
	launch["target"] = target
	if !verified {
		return "directory"
	}
	return "ready"
}

func (s *Tasks) recoverLaunch(r taskRequest, data object) (object, *taskError) {
	key, version := str(data["key"]), taskInt(data["version"])
	if !taskFields(data, "key", "version") || key == "" || version < 0 {
		return nil, invalidTask
	}
	id := r.PathValue("task")
	task := s.snapshot().Tasks[id]
	if task == nil || task["archived"] == true || version != taskInt(task["version"]) || launchPending(task) {
		return nil, changedTask
	}
	launches := slices.Clone(taskList(task["launches"]))
	index := slices.IndexFunc(launches, func(item any) bool {
		launch := taskObject(item)
		return launch["program"] == "acp" && launch["key"] == key && (launch["state"] == "unknown" || launch["state"] == "conflict")
	})
	if index < 0 {
		return nil, invalidTask
	}
	launch := maps.Clone(taskObject(launches[index]))
	host := str(launch["host"])
	ep, err := r.lookup(host)
	if err != nil {
		return nil, err
	}
	if ep == nil {
		return nil, hostUnavailable
	}
	reply, e := ep.Request(r.Context(), "agents", launchAgentBody(launch, "lookup_start"), nil)
	missing := &taskError{409, "portico.launch_missing"}
	if problem, ok := errors.AsType[*HostError](e); ok && (problem.Status == 400 || problem.Status == 404 || problem.Status == 409) {
		return nil, missing
	}
	target := launchAgentTarget(reply)
	if e != nil || target == nil {
		return nil, &taskError{502, ""}
	}
	target["host"] = host
	s.mu.Lock()
	defer s.mu.Unlock()
	if _, err := r.lookup(host); err != nil {
		return nil, err
	}
	if taskInt(s.doc.Tasks[id]["version"]) != version {
		return nil, changedTask
	}
	if old := launch["target"]; old != nil && !reflect.DeepEqual(old, target) {
		return nil, missing
	}
	if s.doc.occupied([]any{target}, id) {
		return nil, &taskError{409, "portico.conversation_linked"}
	}
	targets := taskList(task["targets"])
	if !containsTarget(targets, target) {
		if len(targets) >= 32 {
			return nil, invalidTask
		}
		targets = append(slices.Clone(targets), target)
	}
	launch["state"], launch["target"] = "ready", target
	launches[index] = launch
	next := maps.Clone(task)
	next["targets"], next["launches"] = targets, launches
	return s.saveLocked(next)
}
