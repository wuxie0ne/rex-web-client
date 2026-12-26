package deploy

import (
	"bytes"
	"context"
	"crypto/sha256"
	"errors"
	"fmt"
	"net"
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
func inspectManaged(service string) (int, error) {
	props, err := inspectUnit(unitName, "FragmentPath", "DropInPaths", "LoadState", "MainPID", "ActiveState")
	if err != nil {
		return 0, err
	}
	if props["LoadState"] != "loaded" || props["FragmentPath"] != service || props["DropInPaths"] != "" {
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
	return 0, errors.New("service in transition; check systemctl --user status ade-server.service")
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

func manager(home string, c host.Config) installation {
	service := filepath.Join(home, ".config/systemd/user", unitName)
	dir := filepath.Join(home, ".local/share/ade-server")
	if config := os.Getenv("XDG_CONFIG_HOME"); filepath.IsAbs(config) {
		service = filepath.Join(config, "systemd/user", unitName)
	}

	i := installation{dir: dir, entry: filepath.Join(home, ".local/bin/ade-server"), service: service}
	i.ctl = func(args ...string) error { _, err := invoke(systemctl(args...), 45*time.Second); return err }
	i.probe = func() error {
		pid, err := inspectManaged(service)
		if err != nil {
			return err
		}
		if pid == 0 {
			return errors.New("managed service is stopped")
		}
		return verifyRunning(c, i.current(), pid, nil)
	}
	return i
}

func verifyRunning(c host.Config, path string, pid int, prior *host.Info) error {
	exe, err := os.Stat(fmt.Sprintf("/proc/%d/exe", pid))
	if err != nil {
		return err
	}
	target, err := os.Stat(path)
	if err != nil || !os.SameFile(exe, target) {
		return errors.New("service is not running the selected executable")
	}
	var info host.Info
	if err = request(c, false, "info", nil, &info, &pid); err != nil {
		return err
	}
	if info.Protocol != host.Protocol || info.Instance == "" || info.Version == "" {
		return errors.New("unexpected server identity or protocol")
	}
	id, err := os.ReadFile(filepath.Join(c.State, "host.id"))
	if err != nil || string(id) != info.HostID {
		return errors.New("unexpected server state directory")
	}
	if prior != nil {
		if prior.HostID != "" && (info.HostID != prior.HostID || info.Instance == prior.Instance) {
			return errors.New("server identity changed or previous process still running")
		}
		*prior = info
	}
	if err = request(c, true, "info", nil, nil, &pid); err != nil {
		return err
	}
	return request(c, false, "terminals", nil, new(map[string]any), &pid)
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
	for deadline := time.Now().Add(20 * time.Second); time.Now().Before(deadline); {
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
	// Read the inode executing this command even if its source path was replaced.
	data, err := os.ReadFile("/proc/self/exe")
	if err != nil {
		return "", err
	}
	dest := filepath.Join(i.dir, fmt.Sprintf("%x", sha256.Sum256(data)), "ade-server")
	if err = os.MkdirAll(filepath.Dir(dest), 0700); err != nil {
		return "", err
	}
	if err = host.Private(filepath.Dir(dest), true); err != nil {
		return "", err
	}
	if _, err = os.Lstat(dest); err == nil {
		if err = verifyRelease(i.dir, dest); err != nil {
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
func verifyRelease(root, path string) error {
	invalid := errors.New("unexpected or corrupt managed release")
	dir := filepath.Dir(path)
	if filepath.Dir(dir) != root || filepath.Join(dir, "ade-server") != path || host.Private(dir, true) != nil || host.Private(path, false) != nil {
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

func idleListeners(c host.Config) error {
	for _, name := range []string{"host", "remote"} {
		path := c.SocketPath(name)
		f, e := os.Lstat(path)
		if errors.Is(e, os.ErrNotExist) {
			continue
		}
		if e != nil || f.Mode()&os.ModeSocket == 0 {
			return errors.New("unexpected listener path in server state")
		}
		conn, e := net.DialTimeout("unix", path, time.Second)
		if e == nil {
			conn.Close()
		}
		if !errors.Is(e, syscall.ECONNREFUSED) {
			return errors.New("existing host still running or unavailable; schedule migration before installation")
		}
	}
	return nil
}

func (i installation) install(c host.Config) (err error) {
	if _, e := os.Lstat(i.entry); !os.IsNotExist(e) {
		return errors.New("existing ade-server command; move it aside before installation")
	}
	if _, e := os.Lstat(filepath.Join(i.dir, "previous")); !os.IsNotExist(e) {
		return errors.New("existing release history; inspect the previous installation")
	}
	if err = os.MkdirAll(c.State, 0700); err != nil {
		return err
	}
	if err = host.Private(c.State, true); err != nil {
		return err
	}
	lock, err := host.MaintenanceLock(c.State, true)
	if err != nil {
		return err
	}
	defer lock.Close()
	if err = idleListeners(c); err != nil {
		return err
	}
	for _, name := range []string{unitName, "rex-web-ade-host.service"} {
		fields, e := inspectUnit(name, "LoadState")
		if e != nil || fields["LoadState"] != "not-found" {
			return errors.New("check user systemd and existing host services before installing")
		}
	}
	for _, path := range []string{i.entry, i.service} {
		if err = os.MkdirAll(filepath.Dir(path), 0700); err != nil {
			return err
		}
	}
	next, err := i.stage()
	if err != nil {
		return err
	}
	if err = os.Symlink(next, i.current()); err != nil {
		return err
	}
	entry, service, enabled := false, false, false
	defer func() {
		if err == nil {
			return
		}
		if enabled {
			if e := i.ctl("disable", "--now", unitName); e != nil {
				err = fmt.Errorf("installation failed and service shutdown unconfirmed; retained installation for inspection: %w", errors.Join(err, e))
				return
			}
		}
		if service {
			err = errors.Join(err, os.Remove(i.service), i.ctl("daemon-reload"))
		}
		if entry {
			err = errors.Join(err, os.Remove(i.entry))
		}
		err = fmt.Errorf("installation failed, state retained: %w", errors.Join(err, os.Remove(i.current())))
	}()
	if err = os.Symlink(i.current(), i.entry); err != nil {
		return err
	}
	entry = true
	file, err := os.OpenFile(i.service, os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0600)
	if err != nil {
		return err
	}
	service = true
	_, err = file.WriteString(unit)
	if err = errors.Join(err, file.Sync(), file.Close()); err != nil {
		return err
	}
	if err = i.ctl("daemon-reload"); err != nil {
		return err
	}
	pid, err := inspectManaged(i.service)
	if err != nil {
		return err
	}
	if pid != 0 {
		return errors.New("service unexpectedly active")
	}
	enabled = true
	if err = i.ctl("enable", "--now", unitName); err != nil {
		return err
	}
	return i.healthy()
}

func Install(action string, c host.Config) error {
	if os.Getuid() == 0 {
		return errors.New("run as the execution account, not root")
	}
	home, err := os.UserHomeDir()
	if err != nil {
		return err
	}
	if !filepath.IsAbs(home) {
		return errors.New("HOME must be absolute")
	}
	i := manager(home, c)
	if err = os.MkdirAll(i.dir, 0700); err != nil {
		return err
	}
	if err = host.Private(i.dir, true); err != nil {
		return err
	}
	f, err := os.OpenFile(filepath.Join(i.dir, "install.lock"), os.O_CREATE|os.O_RDWR|syscall.O_NOFOLLOW, 0600)
	if err != nil {
		return err
	}
	defer f.Close()
	if err = syscall.Flock(int(f.Fd()), syscall.LOCK_EX|syscall.LOCK_NB); err != nil {
		return errors.New("another installation is active")
	}
	st, err := os.Lstat(i.service)
	if os.IsNotExist(err) {
		if action != "install" {
			return errors.New("no managed installation")
		}
		if err = i.install(c); err != nil {
			return err
		}
		WarnLinger()
		return nil
	}
	if err != nil || !st.Mode().IsRegular() || st.Sys().(*syscall.Stat_t).Uid != uint32(os.Getuid()) {
		return errors.New("unexpected service path")
	}
	stored, err := os.ReadFile(i.service)
	if err != nil || !bytes.Equal(stored, []byte(unit)) {
		return errors.New("refusing to change a custom unit")
	}
	entry, err := os.Readlink(i.entry)
	if err != nil || entry != i.current() {
		return errors.New("unexpected installed command path")
	}
	old, err := os.Readlink(i.current())
	if err != nil {
		return err
	}
	if err = verifyRelease(i.dir, old); err != nil {
		return err
	}
	if previous, e := os.Readlink(filepath.Join(i.dir, "previous")); !os.IsNotExist(e) {
		if e != nil || verifyRelease(i.dir, previous) != nil {
			return errors.New("unexpected previous release")
		}
	}
	if action == "install" {
		// Re-running install may issue a new invitation, but must not silently upgrade.
		if err = i.probe(); err != nil {
			return err
		}
		WarnLinger()
		return nil
	}
	if err = host.Private(c.State, true); err != nil {
		return err
	}
	lock, err := host.MaintenanceLock(c.State, true)
	if err != nil {
		return err
	}
	defer lock.Close()
	pid, err := inspectManaged(i.service)
	if err != nil {
		return err
	}
	var prior host.Info
	if pid == 0 {
		if action != "rollback" && action != "uninstall" {
			return errors.New("server stopped; use rollback to recover")
		}
		if err = idleListeners(c); err != nil {
			return err
		}
		id, err := os.ReadFile(filepath.Join(c.State, "host.id"))
		if err != nil {
			return err
		}
		prior.HostID = string(id)
	} else {
		if err = verifyRunning(c, old, pid, &prior); err != nil {
			return err
		}
		var summary struct{ Agents []any }
		if err = request(c, false, "agents", nil, &summary, &pid); err != nil {
			return err
		}
		if summary.Agents == nil || len(summary.Agents) > 0 {
			return errors.New("finish and delete agent conversations before stopping the host")
		}
	}
	if action == "uninstall" {
		if err = i.ctl("disable", "--now", unitName); err != nil {
			return err
		}
		if err = idleListeners(c); err != nil {
			return err
		}
		if err = os.Remove(i.service); err != nil {
			return err
		}
		if err = os.Remove(i.entry); err != nil {
			return err
		}
		if err = os.Remove(i.current()); err != nil {
			return err
		}
		if err = os.Remove(filepath.Join(i.dir, "previous")); err != nil && !os.IsNotExist(err) {
			return err
		}
		fmt.Println("Removed service and command. State, releases, terminal core and private proxy configuration retained.")
		return i.ctl("daemon-reload")
	}
	var next string
	if action == "rollback" {
		next, err = os.Readlink(filepath.Join(i.dir, "previous"))
		if err == nil {
			err = verifyRelease(i.dir, next)
		}
	} else {
		next, err = i.stage()
	}
	if err != nil {
		return err
	}
	if old == next {
		return i.probe()
	}
	i.probe = func() error {
		currentPID, e := inspectManaged(i.service)
		if e != nil {
			return e
		}
		if currentPID == 0 {
			return errors.New("server failed to start")
		}
		before := prior
		if e = verifyRunning(c, i.current(), currentPID, &before); e != nil {
			return e
		}
		target, e := os.Readlink(i.current())
		if e != nil {
			return e
		}
		if action == "update" && target == next && before.Version != host.Version {
			return errors.New("server version mismatch")
		}
		return nil
	}
	return i.activate(old, next)
}
