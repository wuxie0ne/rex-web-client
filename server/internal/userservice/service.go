// Package userservice stages and switches immutable Linux user-service
// releases. Each product supplies its own unit, preflight and health probe.
package userservice

import (
	"bytes"
	"context"
	"crypto/sha256"
	"errors"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"strconv"
	"strings"
	"syscall"
	"time"

	"ade/server/internal/host"
	"ade/server/internal/state"
)

type Manager struct {
	Name, Unit          string
	Dir, Entry, Service string
	Control             func(...string) error
	Probe               func() error
	lock                *os.File
}

func Open(name, unit string) (*Manager, error) {
	if os.Getuid() == 0 {
		return nil, errors.New("run as the service account, not root")
	}
	home, err := os.UserHomeDir()
	if err != nil {
		return nil, err
	}
	if !filepath.IsAbs(home) {
		return nil, errors.New("HOME must be absolute")
	}
	config := os.Getenv("XDG_CONFIG_HOME")
	if !filepath.IsAbs(config) {
		config = filepath.Join(home, ".config")
	}
	i := &Manager{Name: name, Unit: unit, Dir: filepath.Join(home, ".local/share", name),
		Entry: filepath.Join(home, ".local/bin", name), Service: filepath.Join(config, "systemd/user", name+".service")}
	i.Control = func(args ...string) error { _, err := invoke(systemctl(args...), 45*time.Second); return err }
	if err = os.MkdirAll(i.Dir, 0700); err != nil {
		return nil, err
	}
	if err = host.Private(i.Dir, true); err != nil {
		return nil, err
	}
	f, err := os.OpenFile(filepath.Join(i.Dir, "install.lock"), os.O_CREATE|os.O_RDWR|syscall.O_NOFOLLOW, 0600)
	if err != nil {
		return nil, err
	}
	if err = syscall.Flock(int(f.Fd()), syscall.LOCK_EX|syscall.LOCK_NB); err != nil {
		f.Close()
		return nil, errors.New("another installation is active")
	}
	i.lock = f
	return i, nil
}

func (i *Manager) Close() error { return i.lock.Close() }

func systemctl(args ...string) *exec.Cmd {
	return exec.Command("systemctl", append([]string{"--user"}, args...)...)
}

func invoke(cmd *exec.Cmd, d time.Duration) ([]byte, error) {
	ctx, cancel := context.WithTimeout(context.Background(), d)
	defer cancel()
	c := exec.CommandContext(ctx, cmd.Path, cmd.Args[1:]...)
	c.WaitDelay = time.Second
	c.Stderr = os.Stderr
	return c.Output()
}

func inspectUnit(service string, props ...string) (map[string]string, error) {
	out, err := invoke(systemctl("show", service, "--all", "--property="+strings.Join(props, ",")), 4*time.Second)
	if err != nil {
		return nil, err
	}
	fields := map[string]string{}
	for line := range strings.SplitSeq(string(out), "\n") {
		if k, v, ok := strings.Cut(line, "="); ok {
			fields[k] = v
		}
	}
	for _, k := range props {
		if _, ok := fields[k]; !ok {
			return nil, errors.New("incomplete systemd response")
		}
	}
	return fields, nil
}

// Check the unit loaded by systemd. A matching file in the home directory
// can be shadowed by a higher priority fragment or a drop-in.
func (i *Manager) PID() (int, error) {
	props, err := inspectUnit(i.Name+".service", "FragmentPath", "DropInPaths", "LoadState", "MainPID", "ActiveState")
	if err != nil {
		return 0, err
	}
	if props["LoadState"] != "loaded" || props["FragmentPath"] != i.Service || props["DropInPaths"] != "" {
		return 0, errors.New("refusing to change an unverified service or a unit with overrides")
	}
	pid, err := strconv.Atoi(props["MainPID"])
	if err == nil {
		switch props["ActiveState"] {
		case "active":
			if pid > 0 {
				return pid, nil
			}
		case "inactive", "failed":
			if pid == 0 {
				return 0, nil
			}
		}
	}
	return 0, errors.New("service in transition; check systemctl --user status " + i.Name + ".service")
}

func WarnLinger() {
	if run := os.Getenv("XDG_RUNTIME_DIR"); run != "" && run != fmt.Sprintf("/run/user/%d", os.Getuid()) {
		fmt.Fprintln(os.Stderr, "Custom XDG_RUNTIME_DIR: verify the terminal core runs independently before restarting the service.")
	}
	out, err := invoke(exec.Command("loginctl", "show-user", strconv.Itoa(os.Getuid()), "-p", "Linger", "--value"), 3*time.Second)
	if err != nil || strings.TrimSpace(string(out)) != "yes" {
		fmt.Fprintln(os.Stderr, "To keep this service running after logout, check loginctl enable-linger for this account.")
	}
}

func (i *Manager) Current() string { return filepath.Join(i.Dir, "current") }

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

func (i *Manager) healthy() error {
	var err error
	for deadline := time.Now().Add(20 * time.Second); time.Now().Before(deadline); {
		if err = i.Probe(); err == nil {
			return nil
		}
		time.Sleep(150 * time.Millisecond)
	}
	return err
}

func (i *Manager) start() error {
	if err := i.Control("restart", i.Name+".service"); err != nil {
		return err
	}
	return i.healthy()
}

// Switch the executable without replacing mutable state. A failed candidate
// restores the previous link before systemd is asked to start the service again.
func (i *Manager) Activate(old, next string) error {
	if old == next {
		return i.Probe()
	}
	if err := swap(i.Current(), next); err != nil {
		return err
	}
	err := i.start()
	if err == nil {
		err = swap(filepath.Join(i.Dir, "previous"), old)
	}
	if err == nil {
		return nil
	}
	if e := swap(i.Current(), old); e != nil {
		return errors.Join(err, e)
	}
	if e := i.start(); e != nil {
		return fmt.Errorf("activation and recovery failed: %w", errors.Join(err, e))
	}
	return fmt.Errorf("previous server restored: %w", err)
}

func (i *Manager) stage() (string, error) {
	// Read the inode executing this command even if its source path was replaced.
	data, err := os.ReadFile("/proc/self/exe")
	if err != nil {
		return "", err
	}
	dest := filepath.Join(i.Dir, fmt.Sprintf("%x", sha256.Sum256(data)), i.Name)
	if err = os.MkdirAll(filepath.Dir(dest), 0700); err != nil {
		return "", err
	}
	if err = host.Private(filepath.Dir(dest), true); err != nil {
		return "", err
	}
	if _, err = os.Lstat(dest); err == nil {
		if err = i.verify(dest); err != nil {
			return "", err
		}
		return dest, nil
	} else if !os.IsNotExist(err) {
		return "", err
	}
	if err = state.Write(dest, data, 0700); err != nil {
		return "", err
	}
	return dest, nil
}

func (i *Manager) verify(path string) error {
	root := i.Dir
	invalid := errors.New("unexpected or corrupt managed release")
	dir := filepath.Dir(path)
	if filepath.Dir(dir) != root || filepath.Join(dir, i.Name) != path || host.Private(dir, true) != nil || host.Private(path, false) != nil {
		return invalid
	}
	st, err := os.Lstat(path)
	if err != nil || st.Mode().Perm() != 0700 {
		return invalid
	}
	data, err := os.ReadFile(path)
	if err != nil || fmt.Sprintf("%x", sha256.Sum256(data)) != filepath.Base(dir) {
		return invalid
	}
	return nil
}

func (i *Manager) Install() (err error) {
	if _, e := os.Lstat(i.Entry); !os.IsNotExist(e) {
		return errors.New("existing " + i.Name + " command; move it aside before installation")
	}
	if _, e := os.Lstat(filepath.Join(i.Dir, "previous")); !os.IsNotExist(e) {
		return errors.New("existing release history; inspect the previous installation")
	}
	fields, err := inspectUnit(i.Name+".service", "LoadState")
	if err != nil || fields["LoadState"] != "not-found" {
		return errors.New("check user systemd and existing service before installing")
	}
	for _, path := range []string{i.Entry, i.Service} {
		if err = os.MkdirAll(filepath.Dir(path), 0700); err != nil {
			return err
		}
	}
	next, err := i.stage()
	if err != nil {
		return err
	}
	if err = os.Symlink(next, i.Current()); err != nil {
		return err
	}
	entry, service, enabled := false, false, false
	defer func() {
		if err == nil {
			return
		}
		if enabled {
			if e := i.Control("disable", "--now", i.Name+".service"); e != nil {
				err = fmt.Errorf("installation failed and service shutdown unconfirmed; retained installation for inspection: %w", errors.Join(err, e))
				return
			}
		}
		if service {
			err = errors.Join(err, os.Remove(i.Service), i.Control("daemon-reload"))
		}
		if entry {
			err = errors.Join(err, os.Remove(i.Entry))
		}
		err = fmt.Errorf("installation failed, state retained: %w", errors.Join(err, os.Remove(i.Current())))
	}()
	if err = os.Symlink(i.Current(), i.Entry); err != nil {
		return err
	}
	entry = true
	file, err := os.OpenFile(i.Service, os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0600)
	if err != nil {
		return err
	}
	service = true
	_, err = file.WriteString(i.Unit)
	if err = errors.Join(err, file.Sync(), file.Close()); err != nil {
		return err
	}
	if err = i.Control("daemon-reload"); err != nil {
		return err
	}
	pid, err := i.PID()
	if err != nil {
		return err
	}
	if pid != 0 {
		return errors.New("service unexpectedly active")
	}
	enabled = true
	if err = i.Control("enable", "--now", i.Name+".service"); err != nil {
		return err
	}
	return i.healthy()
}

// Selected returns the verified current release, or an empty path for a
// first installation. Never adopt a source checkout, drop-in or custom unit.
func (i *Manager) Selected(action string) (string, error) {
	st, err := os.Lstat(i.Service)
	if os.IsNotExist(err) {
		if action != "install" {
			return "", errors.New("no managed installation")
		}
		return "", nil
	}
	if err != nil || !st.Mode().IsRegular() || st.Sys().(*syscall.Stat_t).Uid != uint32(os.Getuid()) {
		return "", errors.New("unexpected service path")
	}
	stored, err := os.ReadFile(i.Service)
	if err != nil || !bytes.Equal(stored, []byte(i.Unit)) {
		return "", errors.New("refusing to change a custom unit")
	}
	entry, err := os.Readlink(i.Entry)
	if err != nil || entry != i.Current() {
		return "", errors.New("unexpected installed command path")
	}
	old, err := os.Readlink(i.Current())
	if err != nil {
		return "", err
	}
	if err = i.verify(old); err != nil {
		return "", err
	}
	if previous, e := os.Readlink(filepath.Join(i.Dir, "previous")); !os.IsNotExist(e) {
		if e != nil || i.verify(previous) != nil {
			return "", errors.New("unexpected previous release")
		}
	}

	return old, nil
}

func (i *Manager) Next(action string) (string, error) {
	if action == "update" {
		return i.stage()
	}
	if action != "rollback" {
		return "", errors.New("unknown release action")
	}
	next, err := os.Readlink(filepath.Join(i.Dir, "previous"))
	if err != nil {
		return "", err
	}
	return next, i.verify(next)
}

func VerifyProcess(path string, pid int) error {
	exe, err := os.Stat(fmt.Sprintf("/proc/%d/exe", pid))
	if err != nil {
		return err
	}
	target, err := os.Stat(path)
	if err != nil || !os.SameFile(exe, target) {
		return errors.New("service is not running the selected executable")
	}
	return nil
}
