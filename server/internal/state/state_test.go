package state

import (
	"os"
	"path/filepath"
	"testing"
)

func TestPrivateReplacement(t *testing.T) {
	dir := t.TempDir()
	path := filepath.Join(dir, "state.json")
	if err := os.WriteFile(path, []byte("old"), 0644); err != nil {
		t.Fatal(err)
	}
	if err := JSON(path, map[string]int{"revision": 1}); err != nil {
		t.Fatal(err)
	}
	if err := JSON(path, make(chan int)); err == nil {
		t.Fatal("unsupported value saved")
	}
	data, err := os.ReadFile(path)
	if err != nil || string(data) != `{"revision":1}` {
		t.Fatal("previous revision lost", err)
	}
	info, err := os.Stat(path)
	if err != nil || info.Mode().Perm() != 0600 {
		t.Fatal("state file must be private", err)
	}
	if err := os.Mkdir(filepath.Join(dir, "occupied"), 0700); err != nil {
		t.Fatal(err)
	}
	if err := JSON(filepath.Join(dir, "occupied"), 1); err == nil {
		t.Fatal("replaced directory")
	}
	entries, err := os.ReadDir(dir)
	if err != nil || len(entries) != 2 {
		t.Fatal("staging file leaked after failed rename", err)
	}
}
