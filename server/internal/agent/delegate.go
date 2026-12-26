package agent

import (
	"bufio"
	"encoding/json"
	"io"
	"net"
	"os"
	"slices"
	"time"
)

// The private socket grants no host API access. Only the chosen worker and
// expected turn from an outstanding user authorization can be used.
func (s *Service) serveTools() {
	for {
		conn, err := s.listener.Accept()
		if err != nil {
			return
		}
		s.mu.Lock()
		if s.closed {
			s.mu.Unlock()
			conn.Close()
			return
		}
		s.tools[conn] = true
		s.mu.Unlock()
		s.wg.Go(func() {
			defer func() { conn.Close(); s.mu.Lock(); delete(s.tools, conn); s.mu.Unlock() }()
			conn.SetDeadline(time.Now().Add(5 * time.Second))
			var req object
			if json.NewDecoder(io.LimitReader(conn, 128<<10)).Decode(&req) == nil && s.consume(req) {
				conn.Write([]byte("1"))
			} else {
				conn.Write([]byte("0"))
			}
		})
	}
}
func (s *Service) consume(d object) bool {
	s.mu.Lock()
	defer s.mu.Unlock()
	if s.closed || !validTask(str(d["task"])) {
		return false
	}
	for _, a := range s.agents {
		if d["route"] != a.route || d["turn"] != float64(a.turn) || a.state != "running" || a.grant == nil {
			continue
		}
		g := a.grant
		a.grant = nil
		a.changed(false)
		if s.agents[g.peer.id] != g.peer || a.checkTarget(g.peer, float64(g.turn), false) != nil {
			return false
		}
		return a.delegate(g.peer, str(d["task"]), false, nil) == nil
	}
	return false
}
func dispatchTool(socket, route string, params object) string {
	args := obj(params["arguments"])
	if params["name"] != "delegate" || len(args) != 2 || args["turn"] == nil || args["task"] == nil {
		return "Provide a turn and task."
	}
	const uncertain = "Delivery unconfirmed. Do not send again."
	conn, e := net.DialTimeout("unix", socket, 5*time.Second)
	if e != nil {
		return uncertain
	}
	defer conn.Close()
	conn.SetDeadline(time.Now().Add(5 * time.Second))
	args["route"] = route
	if json.NewEncoder(conn).Encode(args) != nil {
		return uncertain
	}
	b := make([]byte, 1)
	if _, e := io.ReadFull(conn, b); e != nil {
		return uncertain
	}
	if b[0] != '1' {
		return "This turn has no available delegation grant or the peer changed."
	}
	return ""
}
func mcp(socket, route, method string, params object) object {
	versions := []string{"2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05"}
	server := object{"name": "ade", "version": "1"}
	capabilities := object{"tools": object{}}
	switch method {
	case "initialize":
		v := str(params["protocolVersion"])
		if !slices.Contains(versions, v) {
			v = versions[0]
		}
		return object{"protocolVersion": v, "serverInfo": server, "capabilities": capabilities}
	case "server/discover":
		return object{"supportedVersions": append([]string{"2026-07-28"}, versions...), "capabilities": capabilities, "_meta": object{"io.modelcontextprotocol/serverInfo": server}, "ttlMs": 0, "cacheScope": "private"}
	case "ping":
		return object{}
	case "tools/list":
		tool := object{"name": "delegate", "description": "Dispatch one task to the peer selected for this turn. Use only with an ADE delegation grant. Do not wait or retry.", "inputSchema": object{"type": "object", "properties": object{"task": object{"type": "string"}, "turn": object{"type": "integer"}}, "required": []string{"task", "turn"}, "additionalProperties": false}}
		return object{"tools": []object{tool}}
	case "tools/call":
		reason := dispatchTool(socket, route, params)
		failed := reason != ""
		if !failed {
			reason = "Delegated."
		}
		return object{"content": []object{{"type": "text", "text": reason}}, "isError": failed}
	}
	return nil
}

// Delegate serves the private stdio MCP command launched by the ACP provider.
func Delegate(socket, route string) {
	in := bufio.NewScanner(os.Stdin)
	in.Buffer(nil, 128<<10)
	out := json.NewEncoder(os.Stdout)
	for in.Scan() {
		var req object
		if json.Unmarshal(in.Bytes(), &req) != nil || req["id"] == nil {
			continue
		}
		result := mcp(socket, route, str(req["method"]), obj(req["params"]))
		reply := object{"jsonrpc": "2.0", "id": req["id"]}
		if result != nil {
			reply["result"] = result
		} else {
			reply["error"] = object{"code": -32601, "message": "Unsupported"}
		}
		if out.Encode(reply) != nil {
			return
		}
	}
}
