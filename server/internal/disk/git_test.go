package disk

import (
	"context"
	"errors"
	"net/http"
	"os"
	"os/exec"
	"strings"
	"testing"
)

func git(t *testing.T, path string, args ...string) string {
	t.Helper()
	cmd := exec.Command("git", append([]string{"-C", path}, args...)...)
	out, err := cmd.CombinedOutput()
	if err != nil {
		t.Fatalf("git %v: %v: %s", args, err, out)
	}
	return strings.TrimSpace(string(out))
}

func repository(t *testing.T) (*http.ServeMux, string, string, string) {
	t.Helper()
	mux, dir := fixture(t)
	for _, name := range []string{"GIT_CONFIG_GLOBAL", "GIT_CONFIG_SYSTEM"} {
		t.Setenv(name, os.DevNull)
	}
	t.Setenv("GIT_ATTR_NOSYSTEM", "1")
	root := dir + "/project"
	git(t, dir, "init", "-q", root)
	git(t, root, "config", "user.email", "test@example.com")
	git(t, root, "config", "user.name", "Test")
	put(t, root+"/app.py", "value = 1\n")
	git(t, root, "add", "app.py")
	git(t, root, "commit", "-qm", "initial")
	base := git(t, root, "rev-parse", "HEAD")
	put(t, root+"/app.py", "value = 2\n")
	git(t, root, "commit", "-qam", "update")
	return mux, root, base, git(t, root, "rev-parse", "HEAD")
}

func TestGit(t *testing.T) {
	mux, root, base, _ := repository(t)
	put(t, root+"/:(glob)*", "literal path\n")
	put(t, root+"/extra", "separate\n")
	t.Setenv("GIT_DIR", root+"/not-repo")
	path := "?path=" + root
	files := call(t, mux, "files/git-files"+path, nil, 200)
	names := files["items"].([]any)
	if len(names) != 3 || names[0] != "app.py" || files["truncated"] != false {
		t.Fatal(files)
	}
	changes := call(t, mux, "files/git-status"+path+"&base="+base, nil, 200)
	if len(changes["items"].([]any)) != 3 {
		t.Fatal(changes)
	}
	diff := "files/git-diff" + path + "&file="
	literal := call(t, mux, diff+":(glob)*", nil, 200)
	if literal["snapshot"] != "literal path\n" || !strings.Contains(str(literal["diff"]), "+literal path") ||
		strings.Contains(str(literal["diff"]), "separate") {
		t.Fatal(literal)
	}
	previous := call(t, mux, diff+"app.py", "value = 42\n", 200)
	if !strings.Contains(str(previous["diff"]), "-value = 42") || !strings.Contains(str(previous["diff"]), "+value = 2") {
		t.Fatal(previous)
	}
	call(t, mux, diff+"app.py&base=--help", nil, 400)
	call(t, mux, diff+"app.py", "\x00", 400)
	call(t, mux, diff+"app.py", strings.Repeat("a", previewLimit+1), 413)
	for _, name := range []string{"../x", "/root", ".git/config", "bad//path"} {
		call(t, mux, diff+name, nil, 400)
	}
	must(t, os.Symlink(root+"/app.py", root+"/alias"))
	call(t, mux, diff+"alias", "old", 403)
	put(t, root+"/app.py", strings.Repeat("change\n", 40000))
	large := call(t, mux, diff+"app.py", nil, 200)
	if large["snapshot"] != nil || large["truncated"] != true || len(str(large["diff"])) != diffLimit {
		t.Fatal("truncation")
	}
}

func modernGit(t *testing.T, root string) bool {
	t.Helper()
	return exec.Command("git", "-C", root, "--attr-source=HEAD", "rev-parse", "HEAD").Run() == nil
}

func TestFixedRange(t *testing.T) {
	mux, root, base, head := repository(t)
	query := "?path=" + root + "&base=" + base + "&head=" + head
	diff := "files/commits/git-diff" + query + "&file=app.py"
	call(t, mux, diff+"&file=second", nil, 400)
	call(t, mux, "files/commits/git-status?path="+root, nil, 400)
	if !modernGit(t, root) {
		call(t, mux, diff, nil, 501)
		return
	}
	put(t, root+"/app.py", "unrelated\n")
	put(t, root+"/.gitattributes", "*.py -diff\n")
	patch := call(t, mux, diff, nil, 200)
	if !strings.Contains(str(patch["diff"]), "+value = 2") || strings.Contains(str(patch["diff"]), "unrelated") {
		t.Fatal(patch)
	}
	row := call(t, mux, "files/commits/git-status"+query, nil, 200)
	if row["head"] != head || row["base"] != base || len(row["items"].([]any)) != 1 {
		t.Fatal(row)
	}
	tree := git(t, root, "rev-parse", "HEAD^{tree}")
	call(t, mux, strings.Replace(diff, head, tree, 1), nil, 409)
}

func TestWorktree(t *testing.T) {
	// A gateway may launch the server from an unrelated, broken checkout.
	cwd := t.TempDir()
	put(t, cwd+"/.git", "gitdir: missing\n")
	t.Chdir(cwd)
	mux, root, base, head := repository(t)
	repo := call(t, mux, "files/task-repo?path="+root+"/app.py", nil, 200)
	if repo["root"] != root || repo["base"] != head {
		t.Fatal(repo)
	}
	data := object{"cwd": root, "base": base, "branch": "new-work", "label": "ade-12345678", "create": false}
	call(t, mux, "worktree", data, 409)
	data["base"] = head
	data["branch"] = "--bad"
	call(t, mux, "worktree", data, 400)
	data["branch"] = "new-work"
	dest := root + "-ade-12345678"
	if call(t, mux, "worktree", data, 200)["cwd"] != dest {
		t.Fatal("destination")
	}
	data["create"] = true
	if call(t, mux, "worktree", data, 200)["created"] != true || git(t, dest, "rev-parse", "HEAD") != head {
		t.Fatal("worktree")
	}
	call(t, mux, "worktree", data, 409)
}

func TestReviewRange(t *testing.T) {
	_, root, base, head := repository(t)
	if !modernGit(t, root) {
		t.Skip("requires Git 2.41+")
	}
	ctx := t.Context()
	worker := root + "-worker"
	git(t, root, "worktree", "add", "-q", "--detach", worker, head)
	row, err := ReviewRange(ctx, "git", root, worker, base, "")
	must(t, err)
	if row["head"] != head || row["base"] != base {
		t.Fatal(row)
	}
	if _, err = ReviewRange(ctx, "git", root, root, base, head); err != errTree {
		t.Fatal(err)
	}
	put(t, worker+"/untracked", "a")
	if _, err = ReviewRange(ctx, "git", root, worker, base, head); err != errDirty {
		t.Fatal(err)
	}
	git(t, root, "commit", "-qm", "next", "--allow-empty")
	row, err = ReviewChanges(ctx, "git", root, base, head)
	must(t, err)
	if row["full"] != true || row["incremental"] != true || row["dirty"] != false {
		t.Fatal(row)
	}
	copied := root + "-copied"
	must(t, os.Mkdir(copied, 0700))
	put(t, copied+"/.git", get(t, worker+"/.git"))
	if _, err = ReviewRange(ctx, "git", root, copied, base, head); err != errTree {
		t.Fatal(err)
	}
}

type reviewFake struct {
	calls, deny int
	key         string
}

func (f *reviewFake) AuthorizeReview(_ object) error {
	f.calls++
	if f.calls == f.deny {
		return errors.New("stale")
	}
	return nil
}
func (f *reviewFake) Receipt(ctx context.Context, key string) (object, error) {
	if key != f.key {
		return nil, errors.New("wrong key")
	}
	return object{"id": "existing"}, nil
}
func (f *reviewFake) CreateChecked(ctx context.Context, data object, authorize func() error) (object, error) {
	if err := authorize(); err != nil {
		return nil, err
	}
	f.key = str(data["key"])
	return object{"id": "new"}, nil
}

func TestReviewChecks(t *testing.T) {
	_, root, base, head := repository(t)
	f := &reviewFake{}
	mux := http.NewServeMux()
	Register(mux, "git", f, f)
	run := "123456ab-cde0-1234-abcd-123456789012"
	cwd := root + "-check-123456abcde0"
	review := object{"source": root, "head": head, "base": base, "turn": 1, "create": true, "reports": []string{strings.Repeat("a", 32)}}
	data := object{"agent": run, "run": run, "cwd": cwd, "action": "run", "review": review, "argv": []string{"true"}}
	route := "review-checks"
	data["cwd"] = root + "-other"
	call(t, mux, route, data, 400)
	data["cwd"] = cwd
	if !modernGit(t, root) {
		if call(t, mux, route, data, 409)["error"] != "review_git" {
			t.Fatal("expected version gate")
		}
		return
	}
	f.deny = 2
	if call(t, mux, route, data, 409)["error"] != "review_stale" {
		t.Fatal("authorization")
	}
	if _, err := os.Stat(cwd); !os.IsNotExist(err) {
		t.Fatal("created after revocation")
	}
	f.calls = 0
	f.deny = 0
	call(t, mux, route, data, 200)
	if f.calls != 4 || f.key == "" || git(t, cwd, "rev-parse", "HEAD") != head {
		t.Fatal("checked launch")
	}
	calls := f.calls
	data["action"] = "lookup"
	delete(data, "argv")
	call(t, mux, route, data, 200)
	put(t, cwd+"/new", "uncommitted")
	data["action"] = "inspect_record"
	row := call(t, mux, route, data, 200)
	if row["source"] != "ready" || row["checkout"] != "review_dirty" || row["head"] != head || f.calls != calls {
		t.Fatal(row)
	}
	data["action"] = "inspect"
	review["create"] = false
	if call(t, mux, route, data, 409)["error"] != "review_dirty" {
		t.Fatal("dirty checkout")
	}
}
