package agent

import (
	"bufio"
	"context"
	"encoding/json"
	"fmt"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"syscall"
	"time"
)

var protocol = reject("protocol_error")
var disconnected = reject("disconnected")

// The reader, writer and process have one owner. Stopping a conversation
// closes stdin even if a permission or a prompt is still pending.
type adapter struct {
	cmd    *exec.Cmd
	send   chan object
	events chan object
	done   chan struct{}
	exited chan struct{}
	stdout io.ReadCloser
}

func start(argv []string, dir *directory, send chan object) (*adapter, *rejection) {
	if !dir.current() {
		return nil, cwdChanged
	}
	name, err := exec.LookPath(argv[0])
	if err != nil {
		return nil, reject("launch_failed")
	}
	absolute, err := filepath.Abs(name)
	if err != nil {
		return nil, reject("launch_failed")
	}
	// Resolve the trusted executable before switching into a project. Anchor
	// chdir to the open inode so a renamed checkout cannot redirect the process.
	cmd := exec.Command(absolute, argv[1:]...)
	cmd.Dir = fmt.Sprintf("/proc/self/fd/%d", dir.file.Fd())
	cmd.SysProcAttr = &syscall.SysProcAttr{Setsid: true}
	cmd.Env = append(os.Environ(), "PWD="+dir.path)
	stdin, err := cmd.StdinPipe()
	if err != nil {
		return nil, reject("launch_failed")
	}
	stdout, err := cmd.StdoutPipe()
	if err != nil {
		stdin.Close()
		return nil, reject("launch_failed")
	}
	if cmd.Start() != nil {
		return nil, reject("launch_failed")
	}
	p := &adapter{cmd: cmd, send: send, events: make(chan object), done: make(chan struct{}), exited: make(chan struct{}), stdout: stdout}
	go func() {
		defer stdin.Close()
		out := json.NewEncoder(stdin)
		for msg := range send {
			if out.Encode(msg) != nil {
				stdout.Close()
				return
			}
		}
	}()
	go func() {
		defer close(p.events)
		scanner := bufio.NewScanner(stdout)
		scanner.Buffer(nil, 4<<20)
		for scanner.Scan() {
			var msg object
			if json.Unmarshal(scanner.Bytes(), &msg) != nil || msg == nil {
				msg = object{}
			}
			select {
			case p.events <- msg:
			case <-p.done:
				return
			}
		}
		if scanner.Err() != nil {
			select {
			case p.events <- object{}:
			case <-p.done:
			}
		}
	}()
	return p, nil
}
func (p *adapter) close() {
	close(p.done)
	close(p.send)
	go func() { p.cmd.Wait(); close(p.exited) }()
	group := -p.cmd.Process.Pid
	select {
	case <-p.exited:
	case <-time.After(500 * time.Millisecond):
	}
	if syscall.Kill(group, syscall.SIGTERM) == nil {
		for i := 0; i < 25 && syscall.Kill(group, 0) == nil; i++ {
			time.Sleep(20 * time.Millisecond)
		}
		_ = syscall.Kill(group, syscall.SIGKILL)
	}
	p.stdout.Close()
	<-p.exited
}
func call(id int, method string, params object) object {
	return object{"jsonrpc": "2.0", "id": id, "method": method, "params": params}
}
func permissionResult(id, option any) object {
	action := object{"outcome": "cancelled"}
	if option != nil {
		action = object{"outcome": "selected", "optionId": option}
	}
	return object{"jsonrpc": "2.0", "id": id, "result": object{"outcome": action}}
}
func (p *adapter) next(ctx context.Context) (object, *rejection) {
	select {
	case <-ctx.Done():
		return nil, reject("startup_timeout")
	case msg, ok := <-p.events:
		if !ok {
			return nil, disconnected
		}
		if msg["jsonrpc"] != "2.0" {
			return nil, protocol
		}
		return msg, nil
	}
}
func response(msg object, pending int) (object, *rejection) {
	if pending == 0 || msg["id"] != float64(pending) {
		return nil, protocol
	}
	if fault, ok := msg["error"]; ok {
		if obj(fault)["code"] == float64(-32000) {
			return nil, reject("auth_required")
		}
		return nil, nil
	}
	result := obj(msg["result"])
	if result == nil {
		return nil, protocol
	}
	return result, nil
}

// The adapter is never allowed to turn its own JSON-RPC methods into host
// filesystem or terminal calls. Only permissions for this session are handled.
func (p *adapter) event(msg object, session string, a *conversation, replay *history) bool {
	params := obj(msg["params"])
	same := session != "" && params["sessionId"] == session
	if id, ok := msg["id"]; ok {
		switch id.(type) {
		case string, float64:
		default:
			return false
		}
		reply := object{"jsonrpc": "2.0", "id": id, "error": object{"code": -32601, "message": "Unsupported"}}
		if same && msg["method"] == "session/request_permission" {
			if a != nil {
				return a.requestPermission(id, params)
			}
			reply = permissionResult(id, nil)
		}
		select {
		case p.send <- reply:
			return true
		default:
			return false
		}
	}
	if !same || msg["method"] != "session/update" {
		return true
	}
	u := obj(params["update"])
	if u == nil {
		return false
	}
	c := childOf(u)
	if c.marked && c.id == "" {
		return true
	}
	event := str(u["sessionUpdate"])
	h := replay
	if a != nil {
		h = &a.history
	}
	if h == nil {
		return true
	}
	switch event {
	case "plan", "plan_update", "plan_removed":
		if h.plan(u, c, a != nil && (a.state == "running" || a.state == "waiting")) && a != nil {
			a.changed(false)
		}
		return true
	}
	if a != nil && a.state != "running" && a.state != "waiting" && a.state != "cancelling" {
		return true
	}
	appended := false
	switch event {
	case "user_message_chunk", "agent_message_chunk":
		kind := "agent"
		if event == "user_message_chunk" {
			if a != nil {
				return true
			}
			kind = "user"
			if len(h.tools) > 0 {
				h.finish("interrupted", c.id)
			}
		}
		content := obj(u["content"])
		isText := content["type"] == "text"
		s, ok := content["text"].(string)
		if isText && !ok {
			return false
		}
		if a != nil && a.incoming != nil && !c.marked {
			a.incoming.collect(s, isText)
		}
		if !isText {
			return true
		}
		appended = h.chunk(kind, s, c)
	case "tool_call", "tool_call_update":
		if a == nil {
			u = object{"toolCallId": u["toolCallId"], "title": u["title"], "status": u["status"]}
		}
		if !h.tool(u, c) {
			return false
		}
	default:
		return true
	}
	if a != nil {
		a.changed(appended)
	}
	return true
}
func (p *adapter) request(ctx context.Context, id int, method string, params object, session string, replay *history) (object, *rejection) {
	select {
	case p.send <- call(id, method, params):
	case <-ctx.Done():
		return nil, reject("startup_timeout")
	}
	for {
		msg, e := p.next(ctx)
		if e != nil {
			return nil, e
		}
		if _, ok := msg["method"]; !ok {
			return response(msg, id)
		}
		if !p.event(msg, session, nil, replay) {
			return nil, protocol
		}
	}
}
func (p *adapter) initialize(ctx context.Context, recovery bool) *rejection {
	hello, e := p.request(ctx, 1, "initialize", object{"protocolVersion": 1, "clientCapabilities": object{"plan": object{}}, "clientInfo": object{"name": "ade-host", "version": "1"}}, "", nil)
	if e != nil {
		return e
	}
	if hello["protocolVersion"] != float64(1) {
		return reject("unsupported")
	}
	caps := obj(hello["agentCapabilities"])
	if recovery && (caps["loadSession"] != true || obj(obj(caps["sessionCapabilities"])["list"]) == nil) {
		return reject("history_unsupported")
	}
	return nil
}
func (a *conversation) run(ctx context.Context) {
	s := a.s
	defer func() {
		s.mu.Lock()
		delete(s.clients, a)
		a.dir.file.Close()
		s.mu.Unlock()
	}()
	if ctx.Err() != nil {
		return
	}
	p, e := start(s.profiles[a.profile], a.dir, a.send)
	if e == nil {
		e = a.loop(ctx, p)
	}
	s.mu.Lock()
	if !a.stopped() {
		if e == nil {
			e = disconnected
		}
		a.fail(e.code)
	}
	s.mu.Unlock()
	if p != nil {
		p.close()
	}
}
func (a *conversation) loop(ctx context.Context, p *adapter) *rejection {
	startup, cancel := context.WithTimeout(ctx, 30*time.Second)
	defer cancel()
	restoring := a.session != ""
	if e := p.initialize(startup, restoring); e != nil {
		return e
	}
	if !a.dir.current() {
		return cwdChanged
	}
	exe, err := os.Executable()
	if err != nil {
		return reject("launch_failed")
	}
	tools := object{"name": "ade", "command": exe, "args": []string{"acp-delegate", a.s.socket, a.route}, "env": []any{}}
	params := object{"cwd": a.cwd, "mcpServers": []object{tools}}
	method := "session/new"
	replay := history{}
	if restoring {
		method = "session/load"
		params["sessionId"] = a.session
	}
	result, e := p.request(startup, 2, method, params, a.session, &replay)
	if e != nil {
		return e
	}
	cancel()
	if !a.dir.current() {
		return cwdChanged
	}
	s := a.s
	s.mu.Lock()
	if a.stopped() {
		s.mu.Unlock()
		return nil
	}
	if restoring {
		if result == nil {
			s.mu.Unlock()
			return reject("history_unavailable")
		}
		replay.finish("interrupted", "")
		replay.add("status", "restored", nil)
		a.history = replay
	} else {
		a.session = str(result["sessionId"])
		if !validHandle(a.session) {
			s.mu.Unlock()
			return reject("launch_failed")
		}
	}
	a.seq = 2
	a.state = "idle"
	a.changed(false)
	s.mu.Unlock()
	for {
		msg, e := p.next(ctx)
		if e != nil {
			return e
		}
		s.mu.Lock()
		if a.stopped() {
			s.mu.Unlock()
			return nil
		}
		if _, method := msg["method"]; method {
			if !p.event(msg, a.session, a, nil) {
				e = protocol
			}
		} else {
			var result object
			result, e = response(msg, a.pending)
			a.pending = 0
			if e == nil && !a.finish(result) {
				e = protocol
			}
		}
		s.mu.Unlock()
		if e != nil {
			return e
		}
	}
}
