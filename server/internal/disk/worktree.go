package disk

import (
	"context"
	"net/http"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"unicode/utf8"
)

var taskLabel = regexp.MustCompile("^ade-[a-f0-9]{8}(-[0-9]+)?$")

func (s *service) repository(ctx context.Context, cwd string) (object, error) {
	code, out := s.command(ctx, cwd, "rev-parse", "--show-toplevel", "HEAD")
	text := strings.TrimRight(string(out), "\n")
	i := strings.LastIndexByte(text, '\n')
	if code != 0 || i <= 0 || !filepath.IsAbs(text[:i]) || !oid.MatchString(text[i+1:]) {
		return nil, httpError(400)
	}
	return object{"root": text[:i], "base": text[i+1:]}, nil
}

func (s *service) repoInfo(_ http.ResponseWriter, r *http.Request) (object, error) {
	cwd, err := directory(r.URL.Query().Get("path"))
	if err != nil {
		return nil, err
	}
	return s.repository(r.Context(), cwd)
}

func str(value any) string { v, _ := value.(string); return v }

func (s *service) worktree(_ http.ResponseWriter, r *http.Request) (object, error) {
	var data object
	if err := readJSON(r, 128<<10, &data); err != nil {
		return nil, err
	}
	source, base, branch, label := str(data["cwd"]), str(data["base"]), str(data["branch"]), str(data["label"])
	execute, ok := data["create"].(bool)
	if len(data) != 5 || !ok || !filepath.IsAbs(source) || source == "/" || strings.ContainsRune(source, 0) ||
		!taskLabel.MatchString(label) || branch == "" || utf8.RuneCountInString(branch) > 128 ||
		strings.HasPrefix(branch, "-") || strings.Contains(branch, "@{") || strings.ContainsRune(branch, 0) {
		return nil, httpError(400)
	}
	ctx := r.Context()
	if code, _ := s.run(ctx, 5, gitLimit, nil, "check-ref-format", "--branch", branch); code != 0 {
		return nil, httpError(400)
	}
	repo, err := s.repository(ctx, source)
	if err != nil {
		return nil, err
	}
	if repo["base"] != base || repo["root"] != source {
		return nil, httpError(409)
	}
	cwd := source + "-" + label
	if _, err = os.Lstat(cwd); !os.IsNotExist(err) {
		return nil, httpError(409)
	}
	if !execute {
		return object{"cwd": cwd}, nil
	}
	if err = ctx.Err(); err != nil {
		return nil, err
	}
	// Git accepts an existing empty directory. Reserve the destination so
	// a concurrent request cannot adopt another task's directory.
	if err = os.Mkdir(cwd, 0700); err != nil {
		return nil, err
	}
	code, _ := s.run(ctx, 60, gitLimit, nil, "-C", source, "-c", "core.hooksPath=/dev/null",
		"worktree", "add", "-b", branch, "--", cwd, base)
	return object{"created": code == 0}, nil
}
