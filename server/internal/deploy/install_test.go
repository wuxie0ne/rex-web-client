package deploy

import (
	"errors"
	"os"
	"path/filepath"
	"testing"

	"ade/server/internal/userservice"
)

func TestRollbackAfterRestartFailure(t *testing.T) {
	count := 0
	i := userservice.Manager{Name: "ade-server", Dir: t.TempDir(), Control: func(args ...string) error {
		count++
		if count == 1 {
			return errors.New("failed candidate")
		}
		return nil
	}, Probe: func() error { return nil }}
	old := "v1"
	next := "v2"
	if err := os.Symlink(old, i.Current()); err != nil {
		t.Fatal(err)
	}
	if i.Activate(old, next) == nil || count != 2 {
		t.Fatal("no recovery")
	}
	if path, _ := os.Readlink(i.Current()); path != old {
		t.Fatal(path)
	}
	if err := i.Activate(old, next); err != nil {
		t.Fatal(err)
	}
	if path, _ := os.Readlink(filepath.Join(i.Dir, "previous")); path != old {
		t.Fatal(path)
	}
}
