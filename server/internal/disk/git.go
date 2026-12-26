package disk

import (
	"bytes"
	"context"
	"errors"
	"io"
	"net/http"
	"net/url"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"strings"
	"syscall"
	"time"
	"unicode/utf8"

	"golang.org/x/sys/unix"
)

const (
	gitLimit   = 4 << 20
	diffLimit  = 256 << 10
	pathLimit  = 2 << 20
	maxPaths   = 20000
	maxChanges = 500
)

var oid = regexp.MustCompile("^[0-9a-f]{40}([0-9a-f]{24})?$")
var diffOptions = []string{"diff", "--no-ext-diff", "--no-textconv", "--no-color", "--no-renames"}

// Git hooks may export bindings that override -C. Keep ordinary user config.
func gitEnvironment() []string {
	env := []string{"GIT_TERMINAL_PROMPT=0", "GIT_NO_LAZY_FETCH=1"}
	for _, pair := range os.Environ() {
		key, _, _ := strings.Cut(pair, "=")
		switch key {
		case "GIT_DIR", "GIT_COMMON_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY",
			"GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_NAMESPACE", "GIT_PREFIX", "GIT_SHALLOW_FILE",
			"GIT_GRAFT_FILE", "GIT_QUARANTINE_PATH", "GIT_ICASE_PATHSPECS", "GIT_GLOB_PATHSPECS",
			"GIT_NOGLOB_PATHSPECS", "GIT_LITERAL_PATHSPECS", "GIT_TERMINAL_PROMPT", "GIT_NO_LAZY_FETCH":
			continue
		}
		env = append(env, pair)
	}
	return env
}

// Keep at most limit+1 bytes to distinguish a complete reply from a prefix.
// Stop the process group too, so a child holding the pipe cannot stall a request.
func (s *service) run(ctx context.Context, seconds, limit int, input []byte, args ...string) (int, []byte) {
	ctx, cancel := context.WithTimeout(ctx, time.Duration(seconds)*time.Second)
	defer cancel()
	opts := []string{"--no-optional-locks", "--literal-pathspecs", "-c", "core.fsmonitor="}
	cmd := exec.CommandContext(ctx, s.git, append(opts, args...)...)
	cmd.Env = gitEnvironment()
	cmd.SysProcAttr = &syscall.SysProcAttr{Setpgid: true}
	cmd.Cancel = func() error { return syscall.Kill(-cmd.Process.Pid, syscall.SIGKILL) }
	if input != nil {
		cmd.Stdin = bytes.NewReader(input)
	}
	out, err := cmd.StdoutPipe()
	if err != nil || cmd.Start() != nil {
		return -1, nil
	}
	data, err := io.ReadAll(io.LimitReader(out, int64(limit)+1))
	if len(data) > limit || err != nil {
		_ = cmd.Cancel()
	}
	_ = cmd.Wait()
	if ctx.Err() != nil || err != nil {
		return -1, nil
	}
	if len(data) > limit {
		return 0, data
	}
	return cmd.ProcessState.ExitCode(), data
}

func (s *service) command(ctx context.Context, root string, args ...string) (int, []byte) {
	return s.run(ctx, 5, gitLimit, nil, append([]string{"-C", root}, args...)...)
}

func directory(raw string) (string, error) {
	if raw != "" && !filepath.IsAbs(raw) && raw != "~" && !strings.HasPrefix(raw, "~/") {
		if !validPath(raw) {
			return "", httpError(400)
		}
		p, err := filepath.Abs(raw)
		if err != nil {
			return "", err
		}
		raw = p
	}
	path, err := resolve(raw, true)
	if err != nil {
		return "", err
	}
	st, err := os.Stat(path)
	if err != nil {
		return "", err
	}
	if st.Mode().IsRegular() {
		path = filepath.Dir(path)
	}
	return path, nil
}

func relative(path string) bool {
	return path != "" && validPath(path) && !filepath.IsAbs(path) && path != ".git" && !strings.HasPrefix(path, ".git/")
}

func stamp(path string) any {
	var st unix.Stat_t
	err := unix.Lstat(path, &st)
	if errors.Is(err, unix.ENOENT) {
		return "missing"
	}
	if err != nil {
		return nil
	}
	return identity(st)
}

func snapshot(path string) any {
	file, err := openPath(path, unix.O_PATH)
	if errors.Is(err, unix.ENOENT) {
		return ""
	}
	if err != nil {
		return nil
	}
	defer file.Close()
	data, st, err := readPinned(file)
	if err != nil || len(data) > previewLimit {
		return nil
	}
	return preview(data, st)["text"]
}

func (s *service) paths(ctx context.Context, root string) (object, error) {
	names := []string{}
	seen := map[string]bool{}
	truncated := false
	left := pathLimit
	for i, args := range [][]string{{"--cached"}, {"--others", "--exclude-standard"}} {
		code, buf := s.run(ctx, 5-3*i, left, nil, append([]string{"-C", root, "ls-files", "-z"}, args...)...)
		if code != 0 {
			if i == 0 {
				return nil, httpError(503)
			}
			truncated = true
			break
		}
		size := len(buf)
		for len(buf) > 0 {
			path, tail, ok := bytes.Cut(buf, []byte{0})
			if !ok || len(path)+1 > left {
				truncated = true
				break
			}
			left -= len(path) + 1
			buf = tail
			rel := string(path)
			if !relative(rel) || !validPath(filepath.Join(root, rel)) || seen[rel] {
				continue
			}
			if len(names) >= maxPaths {
				truncated = true
				break
			}
			names = append(names, rel)
			seen[rel] = true
		}
		if truncated || i == 0 && (size >= pathLimit || len(names) >= maxPaths) {
			truncated = true
			break
		}
	}
	return object{"items": names, "truncated": truncated}, nil
}

func (s *service) changes(ctx context.Context, root, base string) (object, error) {
	code, branch := s.command(ctx, root, "branch", "--show-current")
	if code != 0 {
		return nil, httpError(503)
	}
	items := []object{}
	seen := map[string]bool{}
	truncated := false
	add := func(xy, rel string) {
		if rel == "" || seen[rel] {
			return
		}
		if len(items) >= maxChanges {
			truncated = true
			return
		}
		seen[rel] = true
		items = append(items, object{"path": rel, "status": xy, "stamp": stamp(filepath.Join(root, rel)),
			"staged": len(xy) == 2 && xy[0] != ' ' && xy[0] != '?', "unstaged": len(xy) == 1 || xy[1] != ' '})
	}
	if base == "" {
		code, out := s.command(ctx, root, "status", "--no-renames", "--porcelain=v1", "-z", "-uall")
		if code != 0 {
			return nil, httpError(503)
		}
		for row := range bytes.SplitSeq(out, []byte{0}) {
			if len(row) >= 4 {
				add(string(row[:2]), string(row[3:]))
			}
			if truncated {
				break
			}
		}
	} else {
		code, out := s.command(ctx, root, append(diffOptions, "--name-status", "-z", base, "--")...)
		if code != 0 {
			return nil, httpError(503)
		}
		fields := bytes.SplitN(out, []byte{0}, 2*maxChanges+2)
		for i := 0; i+1 < len(fields); i += 2 {
			add(string(fields[i]), string(fields[i+1]))
		}
		code, out = s.command(ctx, root, "ls-files", "--others", "--exclude-standard", "-z")
		if code != 0 {
			return nil, httpError(503)
		}
		for name := range bytes.SplitSeq(out, []byte{0}) {
			add("??", string(name))
			if truncated {
				break
			}
		}
	}
	return object{"branch": strings.TrimSpace(string(branch)), "items": items, "truncated": truncated}, nil
}

func patchResult(rel string, out []byte) object {
	return object{"file": rel, "diff": string(out[:min(diffLimit, len(out))]), "truncated": len(out) > diffLimit}
}

// Refuse links and special files before asking Git to read the working tree.
// Missing paths are valid for deleted files.
func safeFile(path string) error {
	file, err := openPath(path, unix.O_PATH)
	if errors.Is(err, unix.ENOENT) {
		return nil
	}
	if err != nil {
		return httpError(403)
	}
	defer file.Close()
	st, err := info(file)
	if err != nil || st.Mode&unix.S_IFMT != unix.S_IFREG {
		return httpError(403)
	}
	return nil
}

func (s *service) diff(ctx context.Context, root, rel, base string, previous []byte) (object, error) {
	if !relative(rel) {
		return nil, httpError(400)
	}
	full := filepath.Join(root, rel)
	if err := safeFile(full); err != nil {
		return nil, err
	}
	before := stamp(full)
	read := func(args ...string) ([]byte, error) {
		opts := append([]string{"-C", root}, diffOptions...)
		code, out := s.run(ctx, 5, diffLimit, previous, append(opts, args...)...)
		if code != 0 && !(code == 1 && args[0] == "--no-index") {
			return nil, httpError(503)
		}
		return out, nil
	}
	var text []byte
	var err error
	if previous != nil {
		path := "./" + rel
		if before == "missing" {
			path = os.DevNull
		}
		text, err = read("--no-index", "--", "-", path)
	} else {
		if base == "" {
			code, raw := s.command(ctx, root, "rev-parse", "--verify", "-q", "HEAD")
			if code == 1 {
				code, raw = s.command(ctx, root, "hash-object", "-t", "tree", "--stdin")
			}
			base = strings.TrimSpace(string(raw))
			if code != 0 || !oid.MatchString(base) {
				return nil, httpError(503)
			}
		}
		text, err = read(base, "--", rel)
		if err == nil && len(text) == 0 && before != "missing" {
			code, extra := s.command(ctx, root, "ls-files", "--others", "--exclude-standard", "-z", "--", rel)
			if code == 0 && len(extra) > 0 {
				text, err = read("--no-index", "--", os.DevNull, "./"+rel)
			}
		}
	}
	if err != nil {
		return nil, err
	}
	row := patchResult(rel, text)
	if previous == nil {
		row["base"] = base
	}
	row["stamp"] = before
	row["snapshot"] = nil
	if len(text) > 0 || previous != nil {
		row["snapshot"] = snapshot(full)
	}
	if stamp(full) != before {
		return nil, httpError(409)
	}
	return row, nil
}

const objectFormat = "--batch-check=%(objectname) %(objecttype)"

func objectRequest(base, head string) []byte { return []byte(base + "\n" + head + "\n") }
func exactCommits(objects []byte, base, head string) bool {
	return string(objects) == base+" commit\n"+head+" commit\n"
}

func (s *service) compare(ctx context.Context, root, base, head, rel string) (object, error) {
	// Pin attributes as well as object identities. Git <2.41 cannot do this.
	opts := []string{"--no-replace-objects", "-C", root, "--attr-source=" + head}
	code, raw := s.run(ctx, 5, gitLimit, objectRequest(base, head), append(opts, "cat-file", objectFormat)...)
	if code == 129 {
		return nil, httpError(501)
	}
	if code != 0 {
		return nil, httpError(503)
	}
	if !exactCommits(raw, base, head) {
		return nil, httpError(409)
	}
	opts = append(opts, "-c", "core.attributesFile="+os.DevNull, "--no-literal-pathspecs")
	opts = append(opts, diffOptions...)
	opts = append(opts, "-O"+os.DevNull, "--ignore-submodules=none", "--submodule=short", "--full-index")
	if rel != "" {
		code, out := s.run(ctx, 5, diffLimit, nil, append(opts, base, head, "--", ":(literal)"+rel, ":(exclude,literal)"+rel+"/")...)
		if code != 0 {
			return nil, httpError(503)
		}
		return patchResult(rel, out), nil
	}
	code, raw = s.run(ctx, 5, gitLimit, nil, append(opts, "--name-status", "-z", base, head, "--")...)
	if code != 0 {
		return nil, httpError(503)
	}
	fields := bytes.SplitN(raw, []byte{0}, 2*maxChanges+1)
	truncated := len(fields[len(fields)-1]) != 0
	items := []object{}
	for i := 0; i+2 < len(fields); i += 2 {
		path := string(fields[i+1])
		if !relative(path) {
			truncated = true
			continue
		}
		items = append(items, object{"path": path, "status": string(fields[i])})
	}
	return object{"items": items, "truncated": truncated}, nil
}

func exactQuery(q url.Values, keys ...string) bool {
	if len(q) != len(keys) {
		return false
	}
	for _, k := range keys {
		if len(q[k]) != 1 {
			return false
		}
	}
	return true
}

func (s *service) gitRequest(_ http.ResponseWriter, r *http.Request) (object, error) {
	ctx := r.Context()
	q, err := url.ParseQuery(r.URL.RawQuery)
	if err != nil {
		return nil, httpError(400)
	}
	action := filepath.Base(r.URL.Path)
	fixed := q.Has("head") || strings.Contains(r.URL.Path, "/commits/")
	path, base, head, rel := q.Get("path"), q.Get("base"), q.Get("head"), q.Get("file")
	if q.Has("base") && !oid.MatchString(base) {
		return nil, httpError(400)
	}
	if action == "git-files" {
		if !exactQuery(q, "path") || !filepath.IsAbs(path) {
			return nil, httpError(400)
		}
	} else if fixed {
		required := []string{"path", "base", "head"}
		if action == "git-diff" {
			required = append(required, "file")
			if !relative(rel) {
				return nil, httpError(400)
			}
		}
		if r.Method != "GET" || !exactQuery(q, required...) || !filepath.IsAbs(path) || !oid.MatchString(head) {
			return nil, httpError(400)
		}
	}
	var previous []byte
	if r.Method == "POST" {
		previous, err = readBody(r, previewLimit)
		if err != nil {
			return nil, err
		}
		if bytes.ContainsRune(previous, 0) {
			return nil, httpError(400)
		}
	}
	cwd, err := directory(path)
	if err != nil {
		return nil, err
	}
	code, top := s.command(ctx, cwd, "rev-parse", "--show-toplevel")
	if code < 0 && action == "git-files" {
		return nil, httpError(503)
	}
	if code != 0 || len(top) == 0 {
		if fixed {
			return nil, httpError(404)
		}
		return object{"repo": false, "items": []string{}}, nil
	}
	if !utf8.Valid(top) {
		return nil, httpError(400)
	}
	root, err := filepath.EvalSymlinks(strings.TrimSuffix(string(top), "\n"))
	if err != nil {
		return nil, err
	}
	var row object
	switch {
	case action == "git-files":
		if !validPath(root) {
			return nil, httpError(400)
		}
		if cwd != root && !strings.HasPrefix(cwd, strings.TrimSuffix(root, "/")+"/") {
			return nil, httpError(403)
		}
		row, err = s.paths(ctx, root)
	case fixed:
		if root != path {
			return nil, httpError(404)
		}
		row, err = s.compare(ctx, root, base, head, rel)
		if err == nil {
			row["base"] = base
			row["head"] = head
		}
	case action == "git-status":
		row, err = s.changes(ctx, root, base)
	default:
		row, err = s.diff(ctx, root, rel, base, previous)
	}
	if err != nil {
		return nil, err
	}
	row["repo"] = true
	row["root"] = root
	return row, nil
}
