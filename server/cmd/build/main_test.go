package main

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestRejectUnverifiedCore(t *testing.T) {
	// Neither a bad download nor an existing corrupt archive may replace
	// the installed executable or trigger a distribution build.
	root := t.TempDir()
	for _, dir := range []string{"server", "dist"} {
		if err := os.Mkdir(filepath.Join(root, dir), 0700); err != nil {
			t.Fatal(err)
		}
	}
	t.Chdir(filepath.Join(root, "server"))
	t.Setenv("PATH", root)
	if err := os.WriteFile(filepath.Join(root, "curl"), []byte("#!/bin/sh\necho corrupt\n"), 0700); err != nil {
		t.Fatal(err)
	}
	archive := filepath.Join(dist, "hc-"+coreVersion+"-"+cores["amd64"].arch+".tar.gz")
	if _, err := coreArchive("amd64"); err == nil || !strings.Contains(err.Error(), "SHA-256") {
		t.Fatalf("download verification: %v", err)
	}
	if _, err := os.Stat(archive); !os.IsNotExist(err) {
		t.Fatal("unexpected cached download")
	}
	if err := os.WriteFile(archive, []byte("corrupt"), 0600); err != nil {
		t.Fatal(err)
	}
	if _, err := coreArchive("amd64"); err == nil || !strings.Contains(err.Error(), "invalid core archive") {
		t.Fatalf("cache verification: %v", err)
	}
}
