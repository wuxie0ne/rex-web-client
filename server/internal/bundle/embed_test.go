package bundle

import (
	"os"
	"path/filepath"
	"testing"
)

func TestCacheChecksContentAndPreservesVerifiedInode(t *testing.T) {
	path := filepath.Join(t.TempDir(), "ade-hc")
	if err := os.WriteFile(path, []byte("fake"), 0700); err != nil {
		t.Fatal(err)
	}
	for i := 0; i < 2; i++ {
		before, err := os.Stat(path)
		if err != nil {
			t.Fatal(err)
		}
		if err := ensure(path, []byte("core"), 0700); err != nil {
			t.Fatal(err)
		}
		after, err := os.Stat(path)
		if err != nil || os.SameFile(before, after) != (i == 1) {
			t.Fatal("unexpected cache replacement", i, err)
		}
		got, err := os.ReadFile(path)
		if err != nil || string(got) != "core" {
			t.Fatal("incorrect core", err)
		}
	}
}
