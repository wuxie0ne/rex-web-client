package web

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"maps"
	"regexp"
	"slices"
	"strings"
	"unicode/utf16"

	"ade/server/internal/api"
)

var terminalPattern = regexp.MustCompile(`^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$`)

func terminalID(sid, bid string) (string, bool) {
	return bid, sid == "term:"+bid && terminalPattern.MatchString(bid)
}

func terminalTarget(row object) object {
	id := str(row["id"])
	return object{"block_id": id, "session_id": "term:" + id, "label": row["label"]}
}

func describeTerminal(ctx context.Context, ep *Endpoint, sid, bid string) (object, error) {
	tid, ok := terminalID(sid, bid)
	if !ok {
		return nil, &HostError{Status: 400}
	}
	data, err := ep.Request(ctx, "terminals", nil, nil)
	if err != nil {
		return nil, err
	}
	rows, ok := terminalRows(data)
	if !ok {
		return nil, errors.New("invalid terminals")
	}
	for _, row := range rows {
		if row["id"] == tid {
			return row, nil
		}
	}
	return nil, &HostError{Status: 404}
}

func changeTerminal(ctx context.Context, ep *Endpoint, data object, argv []string) (object, error) {
	body, err := terminalCommand(data, argv)
	if err != nil {
		return nil, err
	}
	row, err := ep.Request(ctx, "terminals", body, nil)
	if err != nil {
		return nil, err
	}
	if body["action"] != "create" {
		return object{"session_id": data["session_id"]}, nil
	}
	if !terminalPattern.MatchString(str(row["id"])) {
		return nil, errors.New("invalid terminal")
	}
	target := terminalTarget(row)
	if cwd, ok := body["cwd"]; ok {
		target["cwd_verified"] = str(cwd) == str(row["cwd"])
	}
	return target, nil
}

// The browser cannot supply argv. Only a validated task launch can.
func terminalCommand(data object, argv []string) (object, error) {
	action := str(data["action"])
	body := object{"action": action}
	include := func(fields ...string) {
		for _, key := range fields {
			if value, ok := data[key]; ok {
				body[key] = value
			}
		}
	}
	if action == "create" {
		include("key", "cwd", "label")
		if argv != nil {
			body["argv"] = argv
		}
		return body, nil
	}
	invalid := &HostError{Status: 400}
	sid := str(data["session_id"])
	tid, ok := terminalID(sid, strings.TrimPrefix(sid, "term:"))
	if !ok {
		return nil, invalid
	}
	body["id"] = tid
	switch action {
	case "rename", "destroy":
		include("expected", "confirm", "label")
	case "move":
		before, present := data["before_session_id"]
		if !present {
			return nil, invalid
		}
		body["before"] = nil
		if before != nil {
			sid := str(before)
			id, ok := terminalID(sid, strings.TrimPrefix(sid, "term:"))
			if !ok {
				return nil, invalid
			}
			body["before"] = id
		}
	default:
		return nil, invalid
	}
	return body, nil
}

// Browser fetch exposes response headers as Latin-1, not UTF-8.
func labelHeader(label string) string {
	encoded, _ := json.Marshal(label)
	var out strings.Builder
	for _, unit := range utf16.Encode([]rune(string(encoded))) {
		if unit >= 127 {
			fmt.Fprintf(&out, "\\u%04x", unit)
		} else {
			out.WriteByte(byte(unit))
		}
	}
	return out.String()
}

// OSC 7501 records are display data. Ignore all other fields, even when
// a program describes a permission request that resembles an ACP prompt.
func programRecords(row object) []object {
	records := make(map[string]object)
	if raw, ok := row["status"].(object); ok {
		if root := api.ProgramStatus(raw); root != nil {
			records[""] = root
		}
	}
	children, _ := row["records"].(object)
	for _, key := range slices.Sorted(maps.Keys(children)) {
		if len(records) == 256 {
			break
		}
		if !api.ValidRecordKey(key) {
			continue
		}
		if raw, ok := children[key].(object); ok {
			if child := api.ProgramStatus(raw); child != nil {
				records[key] = child
			}
		}
	}
	result := make([]object, 0, len(records))
	for _, key := range slices.Sorted(maps.Keys(records)) {
		record := records[key]
		record["id"] = key
		// Children inherit the nearest app, even across missing parents.
		for parent := key; ; {
			if app, ok := records[parent]["app"].(string); ok {
				record["effective_app"] = app
				break
			}
			if parent == "" {
				break
			}
			parent = parent[:max(0, strings.LastIndexByte(parent, '/'))]
		}
		result = append(result, record)
	}
	return result
}

func terminalRows(data object) ([]object, bool) {
	raw, ok := data["terminals"].([]any)
	if !ok {
		return nil, false
	}
	rows := make([]object, 0, len(raw))
	for _, item := range raw {
		row, ok := item.(object)
		if !ok || !terminalPattern.MatchString(str(row["id"])) {
			return nil, false
		}
		rows = append(rows, row)
	}
	return rows, true
}

func terminalHeading(row object) string {
	if title := str(row["title"]); title != "" {
		return title
	}
	return str(row["program"])
}

func terminalTree(rows []object) []object {
	tree := make([]object, 0, len(rows))
	for _, row := range rows {
		id := str(row["id"])
		tree = append(tree, object{"session_id": "term:" + id, "label": row["label"],
			"items": []object{{"window_id": id, "block_id": id, "window": row["label"], "label": terminalHeading(row)}}})
	}
	return tree
}

func terminalBlocks(rows []object) []object {
	blocks := make([]object, 0, len(rows))
	for _, row := range rows {
		id := str(row["id"])
		blocks = append(blocks, object{
			"block_id": id, "session_id": "term:" + id, "session": row["label"], "window": row["label"],
			"block": terminalHeading(row), "program": row["program"], "cwd": row["cwd"],
			"records": programRecords(row), "exit_code": row["exit_code"], "live": row["live"],
		})
	}
	return blocks
}
