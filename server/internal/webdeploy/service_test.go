package webdeploy

import (
	"crypto/sha256"
	"errors"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"

	"ade/server/internal/userservice"
	"ade/server/internal/web"
)

// Tests use an empty PATH except for this fixture, never the user's systemd.
const managerStub = `#!/bin/sh
set -eu
[ "$1" = --user ]
unit="$HOME/.config/systemd/user/portico.service"
case "$2" in
show)
 [ "$3" = portico.service ]
 if [ ! -f "$unit" ]; then echo LoadState=not-found; exit; fi
 echo LoadState=loaded
 echo "FragmentPath=$unit"
 echo "DropInPaths=${DROP_IN:-}"
 if [ -s "$HOME/pid" ]; then echo ActiveState=active; echo MainPID=123
 else echo ActiveState=inactive; echo MainPID=0; fi
 ;;
daemon-reload) ;;
enable|restart)
 echo "$2" >>"$HOME/calls"
 if [ -s "$HOME/fail" ]; then : >"$HOME/fail"; exit 1; fi
 echo 123 >"$HOME/pid"
 ;;
disable) : >"$HOME/pid" ;;
*) exit 2;;
esac
`

func fakeGateway(t *testing.T) (*userservice.Manager, string) {
	t.Helper()
	home := t.TempDir()
	t.Setenv("HOME", home)
	t.Setenv("PATH", home)
	t.Setenv("XDG_CONFIG_HOME", "")
	if err := os.WriteFile(filepath.Join(home, "systemctl"), []byte(managerStub), 0700); err != nil {
		t.Fatal(err)
	}
	// Construct a manager here so the fake can run even in root-only CI.
	i := &userservice.Manager{Name: "portico", Unit: unit, Dir: filepath.Join(home, ".local/share/portico"),
		Entry: filepath.Join(home, ".local/bin/portico"), Service: filepath.Join(home, ".config/systemd/user/portico.service")}
	if os.Getuid() != 0 {
		opened, err := userservice.Open("portico", unit)
		if err != nil {
			t.Fatal(err)
		}
		t.Cleanup(func() { opened.Close() })
		i = opened
	} else {
		if err := os.MkdirAll(i.Dir, 0700); err != nil {
			t.Fatal(err)
		}
		i.Control = func(args ...string) error {
			return exec.Command("systemctl", append([]string{"--user"}, args...)...).Run()
		}
	}
	return i, filepath.Join(home, ".config/portico/config.json")
}

func TestRefuseSourceService(t *testing.T) {
	i, path := fakeGateway(t)
	if err := os.MkdirAll(filepath.Dir(i.Service), 0700); err != nil {
		t.Fatal(err)
	}
	orig := "[Service]\nExecStart=%h/src/portico/.venv/bin/python server.py --service\n"
	if err := os.WriteFile(i.Service, []byte(orig), 0600); err != nil {
		t.Fatal(err)
	}
	for _, action := range []string{"install", "update", "rollback"} {
		if err := manage(i, action, path, nil); err == nil || !strings.Contains(err.Error(), "custom unit") {
			t.Fatalf("accepted custom service for %s", action)
		}
	}
	if text, err := os.ReadFile(i.Service); err != nil || string(text) != orig {
		t.Fatal("source service modified")
	}
	if _, err := os.Stat(path); !errors.Is(err, os.ErrNotExist) {
		t.Fatal("created config during rejected upgrade")
	}
}

func TestGatewayLifecycle(t *testing.T) {
	i, path := fakeGateway(t)
	home := os.Getenv("HOME")
	cfg := `{"ade_web_port":51991,"ade_pair_targets":[]}`
	if err := os.MkdirAll(filepath.Dir(path), 0700); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(path, []byte(cfg), 0600); err != nil {
		t.Fatal(err)
	}
	check := func(pid int, selected string, c web.Config) error {
		if pid != 123 || selected != i.Current() || c.Port != 51991 {
			t.Fatal("probe checked the wrong candidate")
		}
		return nil
	}
	run := func(action string) {
		t.Helper()
		if err := manage(i, action, path, check); err != nil {
			t.Fatal(err)
		}
	}
	run("install")
	executable, err := os.Readlink(i.Current())
	if err != nil {
		t.Fatal(err)
	}
	run("install")
	if calls, _ := os.ReadFile(filepath.Join(home, "calls")); string(calls) != "enable\n" {
		t.Fatal("install restarted an existing service")
	}
	t.Setenv("DROP_IN", "override.conf")
	if err := manage(i, "update", path, check); err == nil {
		t.Fatal("accepted drop-in")
	}
	t.Setenv("DROP_IN", "")
	// Make a second content-addressed release without running it.
	data := []byte("old gateway")
	old := filepath.Join(i.Dir, fmt.Sprintf("%x", sha256.Sum256(data)), "portico")
	if err := os.MkdirAll(filepath.Dir(old), 0700); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(old, data, 0700); err != nil {
		t.Fatal(err)
	}
	if err := os.Symlink(old, filepath.Join(i.Dir, "previous")); err != nil {
		t.Fatal(err)
	}
	run("rollback")
	if err := os.WriteFile(filepath.Join(home, "fail"), []byte("fail once"), 0600); err != nil {
		t.Fatal(err)
	}
	if err := manage(i, "update", path, check); err == nil {
		t.Fatal("failed activation reported success")
	}
	if release, _ := os.Readlink(i.Current()); release != old {
		t.Fatal("failed update did not restore previous executable")
	}
	run("update")
	if release, _ := os.Readlink(i.Current()); release != executable {
		t.Fatal("update did not select staged executable")
	}
	if err := os.WriteFile(old, []byte("corrupt"), 0700); err != nil {
		t.Fatal(err)
	}
	if err := manage(i, "rollback", path, check); err == nil {
		t.Fatal("accepted a modified release")
	}
	if stored, _ := os.ReadFile(path); string(stored) != cfg {
		t.Fatal("overwrote existing configuration")
	}
}
