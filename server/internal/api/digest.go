package api

import (
	"bytes"
	"crypto/sha256"
	"encoding/json"
	"unicode/utf16"
)

// Digest preserves existing launch and review receipts. The Python host
// used json.dumps(data, sort_keys=True), including its ASCII escapes and
// separator spaces. Receipts use JSON maps, arrays, strings, integers,
// booleans and null. Do not use floating point fields in receipt keys.
func Digest(data any) []byte {
	var raw bytes.Buffer
	enc := json.NewEncoder(&raw)
	enc.SetEscapeHTML(false)
	if enc.Encode(data) != nil {
		return nil
	}
	out := make([]byte, 0, raw.Len())
	quoted, escaped := false, false
	for _, r := range raw.String() {
		switch {
		case escaped:
			escaped = false
		case r == '\\':
			escaped = true
		case r == '"':
			quoted = !quoted
		case !quoted && (r == ':' || r == ','):
			out = append(out, byte(r), ' ')
			continue
		case r == '\n':
			continue
		case r >= 0x10000:
			a, b := utf16.EncodeRune(r)
			out = escapeUnit(escapeUnit(out, a), b)
			continue
		case r >= 0x7f:
			out = escapeUnit(out, r)
			continue
		}
		out = append(out, byte(r))
	}
	digest := sha256.Sum256(out)
	return digest[:]
}
func escapeUnit(out []byte, r rune) []byte {
	const hex = "0123456789abcdef"
	return append(out, '\\', 'u', hex[r>>12], hex[r>>8&15], hex[r>>4&15], hex[r&15])
}
