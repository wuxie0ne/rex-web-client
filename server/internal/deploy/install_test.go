package deploy

import (
	"errors"
	"os"
	"path/filepath"
	"testing"
)

func TestRollbackAfterRestartFailure(t *testing.T) {
	count := 0
	i := installation{dir: t.TempDir(), ctl: func(args ...string) error {
		count++
		if count == 1 {
			return errors.New("failed candidate")
		}
		return nil
	}, probe: func() error { return nil }}
	old := "v1"
	next := "v2"
	if err := swap(i.current(), old); err != nil {
		t.Fatal(err)
	}
	if i.activate(old, next) == nil || count != 2 {
		t.Fatal("no recovery")
	}
	if path, _ := os.Readlink(i.current()); path != old {
		t.Fatal(path)
	}
	if err := i.activate(old, next); err != nil {
		t.Fatal(err)
	}
	if path, _ := os.Readlink(filepath.Join(i.dir, "previous")); path != old {
		t.Fatal(path)
	}
}
