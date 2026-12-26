package web

import (
	"regexp"
	"strings"
	"unicode/utf8"
)

var commitPattern = regexp.MustCompile(`^[0-9a-f]{40}(?:[0-9a-f]{24})?$`)

// Validate syntax only. The selected execution host owns all path resolution.
func resourcePath(path string) bool {
	if !utf8.ValidString(path) || strings.ContainsAny(path, "\x00\\") || len(path) > 4095 {
		return false
	}
	rest := strings.TrimPrefix(path, "/")
	if rest == "" {
		return true
	}
	for part := range strings.SplitSeq(rest, "/") {
		if part == "" || part == "." || part == ".." {
			return false
		}
	}
	return true
}
