package deploy

import (
	"bytes"
	"crypto/sha256"
	"errors"
	"fmt"
	"net"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"syscall"
	"time"

	"ade/server/internal/host"
	"ade/server/internal/state"
)

const unitName = "ade-server.service"
const unit = `[Unit]
Description=ADE execution server

[Service]
WorkingDirectory=%h
ExecStart=%h/.local/bin/ade-server serve --remote
Restart=on-failure
RestartSec=3

[Install]
WantedBy=default.target
`

type installation struct {
	dir, entry, service string
	ctl                 func(...string) error
	probe               func() error
}

func manager(home string, c host.Config) installation {
	return installation{
		filepath.Join(home, ".local/share/ade-server"), filepath.Join(home, ".local/bin/ade-server"), filepath.Join(home, ".config/systemd/user", unitName),
		func(args ...string) error {
			cmd := exec.Command("systemctl", append([]string{"--user"}, args...)...)
			cmd.Stderr = os.Stderr
			return cmd.Run()
		},
		func() error {
			var info host.Info
			if err := Request(c, false, "info", nil, &info); err != nil {
				return err
			}
			if info.Protocol != host.Protocol {
				return errors.New("unexpected host API revision")
			}
			if err := Request(c, true, "info", nil, nil); err != nil {
				return err
			}
			return Request(c, false, "terminals", nil, new(map[string]any))
		},
	}
}
func ManagedConfig() string {
	file := filepath.Join(os.Getenv("HOME"), ".config/ade-server/host.json")
	if _, err := os.Stat(file); errors.Is(err, os.ErrNotExist) {
		return ""
	}
	return file
}
func (i installation) current() string { return filepath.Join(i.dir, "current") }
func swap(link, dest string) error {
	tmp, err := os.MkdirTemp(filepath.Dir(link), ".link-")
	if err != nil {
		return err
	}
	defer os.RemoveAll(tmp)
	if err = os.Symlink(dest, filepath.Join(tmp, "next")); err != nil {
		return err
	}
	return os.Rename(filepath.Join(tmp, "next"), link)
}
func (i installation) healthy() error {
	var err error
	for range 40 {
		if err = i.probe(); err == nil {
			return nil
		}
		time.Sleep(150 * time.Millisecond)
	}
	return err
}
func (i installation) start() error {
	if err := i.ctl("restart", unitName); err != nil {
		return err
	}
	return i.healthy()
}

// Switch the executable without replacing mutable state. A failed candidate
// restores the previous link before systemd is asked to start the service again.
func (i installation) activate(old, next string) error {
	if old == next {
		return i.probe()
	}
	if err := swap(i.current(), next); err != nil {
		return err
	}
	err := i.start()
	if err == nil {
		err = swap(filepath.Join(i.dir, "previous"), old)
	}
	if err == nil {
		return nil
	}
	if e := swap(i.current(), old); e != nil {
		return errors.Join(err, e)
	}
	if e := i.start(); e != nil {
		return fmt.Errorf("activation and recovery failed: %w", errors.Join(err, e))
	}
	return fmt.Errorf("previous server restored: %w", err)
}
func (i installation) stage() (string, error) {
	exe, err := os.Executable()
	if err != nil {
		return "", err
	}
	data, err := os.ReadFile(exe)
	if err != nil {
		return "", err
	}
	dest := filepath.Join(i.dir, fmt.Sprintf("%x", sha256.Sum256(data)), "ade-server")
	if err = os.MkdirAll(filepath.Dir(dest), 0700); err != nil {
		return "", err
	}
	if err = state.Write(dest, data, 0700); err != nil {
		return "", err
	}
	return dest, nil
}
func Install(action string, c host.Config) error {
	if os.Getuid() == 0 {
		return errors.New("run as the execution account, not root")
	}
	home, err := os.UserHomeDir()
	if err != nil {
		return err
	}
	i := manager(home, c)
	if err = os.MkdirAll(i.dir, 0700); err != nil {
		return err
	}
	if err = host.Private(i.dir, true); err != nil {
		return err
	}
	f, err := os.OpenFile(filepath.Join(i.dir, "install.lock"), os.O_CREATE|os.O_RDWR, 0600)
	if err != nil {
		return err
	}
	defer f.Close()
	if err = syscall.Flock(int(f.Fd()), syscall.LOCK_EX|syscall.LOCK_NB); err != nil {
		return errors.New("another installation is active")
	}
	stored, err := os.ReadFile(i.service)
	fresh := errors.Is(err, os.ErrNotExist)
	if !fresh && (err != nil || !bytes.Equal(stored, []byte(unit))) {
		return errors.New("refusing to change a custom unit")
	}
	if fresh && action != "install" {
		return errors.New("no managed installation")
	}
	entry, err := os.Readlink(i.entry)
	if fresh {
		if !errors.Is(err, os.ErrNotExist) {
			return errors.New("existing ade-server command; move it aside before installation")
		}
		for _, name := range []string{"host", "remote"} {
			if conn, e := net.DialTimeout("unix", c.SocketPath(name), time.Second); e == nil {
				conn.Close()
				return errors.New("existing host still running; schedule a migration before installing")
			}
		}
		for _, svc := range []string{unitName, "rex-web-ade-host.service"} {
			out, e := exec.Command("systemctl", "--user", "show", svc, "-p", "LoadState", "--value").Output()
			if e != nil || strings.TrimSpace(string(out)) != "not-found" {
				return errors.New("check user systemd and existing host services before installing")
			}
		}
		next, e := i.stage()
		if e != nil {
			return e
		}
		for _, p := range []string{i.entry, i.service} {
			if e = os.MkdirAll(filepath.Dir(p), 0700); e != nil {
				return e
			}
		}
		if e = swap(i.current(), next); e != nil {
			return e
		}
		if e = os.Symlink(i.current(), i.entry); e != nil {
			return e
		}
		file, e := os.OpenFile(i.service, os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0600)
		if e != nil {
			os.Remove(i.entry)
			return e
		}
		_, e = file.WriteString(unit)
		e = errors.Join(e, file.Close())
		if e == nil {
			e = i.ctl("daemon-reload")
		}
		if e == nil {
			e = i.ctl("enable", "--now", unitName)
		}
		if e == nil {
			e = i.healthy()
		}
		if e != nil {
			i.ctl("disable", "--now", unitName)
			os.Remove(i.service)
			os.Remove(i.entry)
			i.ctl("daemon-reload")
			return fmt.Errorf("installation failed, state retained: %w", e)
		}
		return nil
	}
	if err != nil || entry != i.current() {
		return errors.New("unexpected installed command path")
	}
	if action == "install" {
		return i.probe()
	}
	var summary struct{ Agents []any }
	if err = Request(c, false, "agents", nil, &summary); err != nil {
		return err
	}
	if len(summary.Agents) > 0 {
		return errors.New("finish and archive agent conversations before stopping the host")
	}
	if action == "uninstall" {
		if err = i.ctl("disable", "--now", unitName); err != nil {
			return err
		}
		if err = os.Remove(i.service); err != nil {
			return err
		}
		if err = os.Remove(i.entry); err != nil {
			return err
		}
		fmt.Println("Removed service and command. State, releases, terminal core and private proxy configuration retained.")
		return i.ctl("daemon-reload")
	}
	old, err := os.Readlink(i.current())
	if err != nil {
		return err
	}
	var next string
	if action == "rollback" {
		next, err = os.Readlink(filepath.Join(i.dir, "previous"))
	} else {
		next, err = i.stage()
	}
	if err != nil {
		return err
	}
	return i.activate(old, next)
}
