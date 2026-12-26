package disk

import (
	"bytes"
	"context"
	"errors"
	"io"
	"os"
	"path/filepath"
	"strings"
	"time"

	"golang.org/x/sys/unix"
)

var (
	errTree        = errors.New("review_worktree")
	errRange       = errors.New("review_range")
	errMissing     = errors.New("review_missing")
	errUnavailable = errors.New("review_unavailable")
	errDirty       = errors.New("review_dirty")
	errExists      = errors.New("review_exists")
	errCreate      = errors.New("review_create")
	errUncertain   = errors.New("review_uncertain")
	errGit         = errors.New("review_git")
)

type checkout struct {
	common, private, head string
}

func (s *service) reviewGit(ctx context.Context, cwd string, failure error, limit int, input []byte, args ...string) ([]byte, error) {
	opts := []string{"--no-replace-objects", "-C", cwd, "-c", "core.hooksPath=/dev/null"}
	code, out := s.run(ctx, 5, limit, input, append(opts, args...)...)
	switch {
	case code < 0:
		return nil, errUnavailable
	case code == 129 && args[0] == "--attr-source=HEAD":
		return nil, errGit
	case code != 0:
		return nil, failure
	default:
		return out, nil
	}
}

func (s *service) checkout(ctx context.Context, path string) (checkout, error) {
	out, err := s.reviewGit(ctx, path, errTree, 16384, nil, "--attr-source=HEAD", "rev-parse",
		"--path-format=absolute", "--show-toplevel", "--git-common-dir", "--absolute-git-dir", "HEAD^{commit}")
	if err != nil {
		return checkout{}, err
	}
	parts := strings.Split(strings.TrimSuffix(string(out), "\n"), "\n")
	if len(parts) != 4 || parts[0] != path || !oid.MatchString(parts[3]) {
		return checkout{}, errTree
	}
	tree := checkout{parts[1], parts[2], parts[3]}
	if tree.common != tree.private {
		// A copied .git file may point into another worktree's index.
		f, err := os.OpenFile(filepath.Join(tree.private, "gitdir"), os.O_RDONLY|unix.O_NOFOLLOW|unix.O_NONBLOCK, 0)
		if err != nil {
			return checkout{}, errTree
		}
		defer f.Close()
		raw, err := io.ReadAll(io.LimitReader(f, 4097))
		if err != nil || len(raw) > 4096 {
			return checkout{}, errTree
		}
		owner := strings.TrimRight(string(raw), "\r\n")
		if !filepath.IsAbs(owner) {
			owner = filepath.Join(tree.private, owner)
		}
		if filepath.Clean(owner) != filepath.Join(path, ".git") {
			return checkout{}, errTree
		}
	}
	return tree, nil
}

func (s *service) registered(ctx context.Context, root string, others ...string) error {
	out, err := s.reviewGit(ctx, root, errTree, 1<<20, nil, "worktree", "list", "--porcelain", "-z")
	if err != nil {
		return err
	}
	out = append([]byte{0}, out...)
	for _, path := range append(others, root) {
		if !bytes.Contains(out, []byte("\x00worktree "+path+"\x00")) {
			return errTree
		}
	}
	return nil
}

func rootIdentity(path string) (os.FileInfo, error) {
	if !filepath.IsAbs(path) || filepath.Clean(path) != path || path == "/" || strings.ContainsRune(path, 0) {
		return nil, errTree
	}
	real, err := filepath.EvalSymlinks(path)
	if os.IsNotExist(err) {
		return nil, errMissing
	}
	if err != nil {
		return nil, errUnavailable
	}
	if real != path {
		return nil, errTree
	}
	info, err := os.Stat(path)
	if err != nil {
		return nil, errUnavailable
	}
	return info, nil
}

func unchanged(path string, id os.FileInfo) error {
	after, err := rootIdentity(path)
	if err != nil {
		return err
	}
	if !os.SameFile(id, after) {
		return errTree
	}
	return nil
}

func (s *service) linked(ctx context.Context, source string, author checkout, cwd string) (checkout, error) {
	tree, err := s.checkout(ctx, cwd)
	if err != nil {
		return checkout{}, err
	}
	for i, pair := range [][2]string{{author.common, tree.common}, {author.private, tree.private}, {source, cwd}} {
		left, err := os.Stat(pair[0])
		if err != nil {
			return checkout{}, errUnavailable
		}
		right, err := os.Stat(pair[1])
		if err != nil {
			return checkout{}, errUnavailable
		}
		if os.SameFile(left, right) != (i == 0) {
			return checkout{}, errTree
		}
	}
	return tree, nil
}

func (s *service) commits(ctx context.Context, path, base, head string) error {
	if !oid.MatchString(base) || !oid.MatchString(head) || base == head || len(base) != len(head) {
		return errRange
	}
	out, err := s.reviewGit(ctx, path, errRange, 16384, objectRequest(base, head), "cat-file", objectFormat)
	if err != nil {
		return err
	}
	if !exactCommits(out, base, head) {
		return errRange
	}
	_, err = s.reviewGit(ctx, path, errRange, 16384, nil, "merge-base", "--is-ancestor", base, head)
	return err
}

func (s *service) clean(ctx context.Context, path, head string) error {
	out, err := s.reviewGit(ctx, path, errUnavailable, 0, nil, "--attr-source="+head, "status",
		"--porcelain=v1", "-z", "--untracked-files=all", "--ignore-submodules=none")
	if err != nil {
		return err
	}
	if len(out) > 0 {
		return errDirty
	}
	return nil
}

func (s *service) recheck(ctx context.Context, path string, expected checkout, failure error) error {
	tree, err := s.checkout(ctx, path)
	if err != nil {
		return err
	}
	if tree != expected {
		return failure
	}
	return nil
}

// ReviewRange observes two clean linked checkouts at the same commit. A
// successful observation does not lock either checkout across an agent turn.
func ReviewRange(ctx context.Context, gitBin, source, worker, base, head string) (object, error) {
	if gitBin == "" {
		gitBin = "git"
	}
	s := service{git: gitBin}
	ctx, cancel := context.WithTimeout(ctx, 12*time.Second)
	defer cancel()
	author, err := s.checkout(ctx, source)
	if err != nil {
		return nil, err
	}
	reviewer, err := s.linked(ctx, source, author, worker)
	if err != nil {
		return nil, err
	}
	if err = s.registered(ctx, source, worker); err != nil {
		return nil, err
	}
	if author.head != reviewer.head || head != "" && author.head != head {
		return nil, errRange
	}
	head = author.head
	if err = s.commits(ctx, source, base, head); err != nil {
		return nil, err
	}
	for _, path := range []string{source, worker} {
		if err = s.clean(ctx, path, head); err != nil {
			return nil, err
		}
	}
	if err = s.recheck(ctx, source, author, errRange); err != nil {
		return nil, err
	}
	if err = s.recheck(ctx, worker, reviewer, errRange); err != nil {
		return nil, err
	}
	return object{"base": base, "head": head, "source": source, "worker": worker}, nil
}

// ReviewChanges checks only the author. A rewrite may invalidate one range
// while leaving the other useful for a follow-up review.
func ReviewChanges(ctx context.Context, gitBin, source, start, previous string) (object, error) {
	if gitBin == "" {
		gitBin = "git"
	}
	s := service{git: gitBin}
	ctx, cancel := context.WithTimeout(ctx, 12*time.Second)
	defer cancel()
	id, err := rootIdentity(source)
	if err != nil {
		return nil, err
	}
	author, err := s.checkout(ctx, source)
	if err != nil {
		return nil, err
	}
	if err = s.registered(ctx, source); err != nil {
		return nil, err
	}
	row := object{"source": source, "start": start, "previous": previous, "head": author.head}
	for k, base := range map[string]string{"incremental": previous, "full": start} {
		row[k] = false
		if author.head != previous {
			err = s.commits(ctx, source, base, author.head)
			if err != nil && err != errRange {
				return nil, err
			}
			row[k] = err == nil
		}
	}
	err = s.clean(ctx, source, author.head)
	if err != nil && err != errDirty {
		return nil, err
	}
	row["dirty"] = err == errDirty
	if err = s.registered(ctx, source); err != nil {
		return nil, err
	}
	if err = s.recheck(ctx, source, author, errRange); err != nil {
		return nil, err
	}
	if err = unchanged(source, id); err != nil {
		return nil, errRange
	}
	return row, nil
}

type scope struct{ source, base, head, cwd string }

func (s *service) checkCheckout(ctx context.Context, q scope) error {
	ctx, cancel := context.WithTimeout(ctx, 12*time.Second)
	defer cancel()
	source, err := rootIdentity(q.source)
	if err != nil {
		return err
	}
	cwd, err := rootIdentity(q.cwd)
	if err != nil {
		return err
	}
	author, err := s.checkout(ctx, q.source)
	if err != nil {
		return err
	}
	target := author
	if q.source != q.cwd {
		target, err = s.linked(ctx, q.source, author, q.cwd)
		if err != nil {
			return err
		}
	}
	if err = s.registered(ctx, q.source, q.cwd); err != nil {
		return err
	}
	if target.head != q.head {
		return errRange
	}
	if err = s.commits(ctx, q.source, q.base, q.head); err != nil {
		return err
	}
	if err = s.clean(ctx, q.cwd, q.head); err != nil {
		return err
	}
	if err = unchanged(q.source, source); err != nil {
		return err
	}
	if err = unchanged(q.cwd, cwd); err != nil {
		return err
	}
	return s.recheck(ctx, q.cwd, target, errRange)
}

func (s *service) prepareCheckout(ctx context.Context, q scope, authorize func() error) error {
	check, cancel := context.WithTimeout(ctx, 12*time.Second)
	defer cancel()
	id, err := rootIdentity(q.source)
	if err != nil {
		return err
	}
	if _, err = os.Lstat(q.cwd); !os.IsNotExist(err) {
		return errExists
	}
	if _, err = s.checkout(check, q.source); err != nil {
		return err
	}
	if err = s.registered(check, q.source); err != nil {
		return err
	}
	if err = s.commits(check, q.source, q.base, q.head); err != nil {
		return err
	}
	if err = unchanged(q.source, id); err != nil {
		return err
	}
	if err = authorize(); err != nil {
		return err
	}
	if err = os.Mkdir(q.cwd, 0700); err != nil {
		if os.IsExist(err) {
			return errExists
		}
		return errCreate
	}
	code, _ := s.run(ctx, 60, gitLimit, nil, "--no-replace-objects", "-C", q.source, "-c", "core.hooksPath=/dev/null",
		"worktree", "add", "--detach", "--", q.cwd, q.head)
	if code < 0 {
		return errUncertain
	}
	if code != 0 {
		return errCreate
	}
	return s.checkCheckout(ctx, q)
}

// Inspect both roots independently. Losing the author need not prevent a
// historical comparison from the check folder. This never authorizes a run.
func (s *service) inspectRecord(ctx context.Context, q scope) object {
	inspect := func(path string, author *checkout) (string, *checkout) {
		ctx, cancel := context.WithTimeout(ctx, 12*time.Second)
		defer cancel()
		id, err := rootIdentity(path)
		if err != nil {
			return err.Error(), nil
		}
		var tree checkout
		if author == nil {
			tree, err = s.checkout(ctx, path)
		} else {
			tree, err = s.linked(ctx, q.source, *author, path)
		}
		if err != nil {
			return err.Error(), nil
		}
		if err = s.registered(ctx, path); err != nil {
			return err.Error(), nil
		}
		if err = s.commits(ctx, path, q.base, q.head); err != nil {
			return err.Error(), nil
		}
		state := "ready"
		if path == q.cwd {
			if tree.head != q.head {
				state = "review_moved"
			} else if err = s.clean(ctx, path, q.head); err != nil {
				state = err.Error()
			}
		}
		if err = s.recheck(ctx, path, tree, errTree); err != nil {
			return err.Error(), nil
		}
		if err = unchanged(path, id); err != nil {
			return err.Error(), nil
		}
		return state, &tree
	}
	source, tree := inspect(q.source, nil)
	state := source
	if q.source == q.cwd {
		if tree != nil {
			source = "ready"
		}
	} else {
		state, tree = inspect(q.cwd, tree)
	}
	row := object{"source": source, "checkout": state, "head": nil}
	if tree != nil && (state == "ready" || state == "review_dirty" || state == "review_moved") {
		row["head"] = tree.head
	}
	return row
}
