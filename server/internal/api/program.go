package api

import (
	"encoding/json"
	"regexp"
	"strings"
	"unicode"
)

var (
	appPattern = regexp.MustCompile("^[a-zA-Z0-9_.+-]{1,32}$")
	bidi       = regexp.MustCompile("[\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]")
)

// Terminal-provided status is display data, never an agent permission request.
func ProgramStatus(raw map[string]any) map[string]any {
	state, _ := raw["state"].(string)
	switch state {
	case "idle", "working", "blocked", "error", "done":
	default:
		return nil
	}
	out := map[string]any{"state": state}
	if app, _ := raw["app"].(string); appPattern.MatchString(app) {
		out["app"] = app
	}
	if k, _ := raw["kind"].(string); state == "blocked" && (k == "permission" || k == "question" || k == "auth") {
		out["kind"] = k
	}
	p, ok := raw["progress"].(float64)
	if value, isNumber := raw["progress"].(json.Number); isNumber {
		n, err := value.Int64()
		p, ok = float64(n), err == nil
	}
	if ok && p >= 0 && p <= 100 && p == float64(int(p)) && (state == "working" || state == "blocked") {
		out["progress"] = int(p)
	}
	for k, n := range map[string]int{"title": 192, "msg": 2048} {
		if v, ok := raw[k].(string); ok && len(v) <= n && strings.IndexFunc(v, unicode.IsControl) < 0 {
			out[k] = bidi.ReplaceAllString(v, "")
		}
	}
	return out
}

func ValidRecordKey(k string) bool {
	if len(k) > 128 || strings.Count(k, "/") >= 8 {
		return false
	}
	for part := range strings.SplitSeq(k, "/") {
		if !appPattern.MatchString(part) {
			return false
		}
	}
	return true
}
