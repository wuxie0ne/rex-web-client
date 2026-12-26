package deploy

import (
	"errors"
	"fmt"
	"net"
	"os"
	"path/filepath"
	"syscall"
	"time"

	"ade/server/internal/host"
	"ade/server/internal/userservice"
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

func WarnLinger() { userservice.WarnLinger() }

func verifyRunning(c host.Config, path string, pid int, prior *host.Info) error {
	if err := userservice.VerifyProcess(path, pid); err != nil {
		return err
	}
	var info host.Info
	if err := request(c, false, "info", nil, &info, &pid); err != nil {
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
	if err := request(c, true, "info", nil, nil, &pid); err != nil {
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

func install(i *userservice.Manager, c host.Config) error {
	var err error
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
	return i.Install()
}

func Install(action string, c host.Config) error {
	i, err := userservice.Open("ade-server", unit)
	if err != nil {
		return err
	}
	defer i.Close()
	old, err := i.Selected(action)
	if err != nil {
		return err
	}
	i.Probe = func() error {
		pid, err := i.PID()
		if err != nil {
			return err
		}
		if pid == 0 {
			return errors.New("managed service is stopped")
		}
		return verifyRunning(c, i.Current(), pid, nil)
	}

	if old == "" {
		if err = install(i, c); err != nil {
			return err
		}
		WarnLinger()
		return nil
	}
	if action == "install" {
		// Re-running install may issue a new invitation, but must not silently upgrade.
		if err = i.Probe(); err != nil {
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
	pid, err := i.PID()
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
		if err = i.Control("disable", "--now", unitName); err != nil {
			return err
		}
		if err = idleListeners(c); err != nil {
			return err
		}
		if err = os.Remove(i.Service); err != nil {
			return err
		}
		if err = os.Remove(i.Entry); err != nil {
			return err
		}
		if err = os.Remove(i.Current()); err != nil {
			return err
		}
		if err = os.Remove(filepath.Join(i.Dir, "previous")); err != nil && !os.IsNotExist(err) {
			return err
		}
		fmt.Println("Removed service and command. State, releases, terminal core and private proxy configuration retained.")
		return i.Control("daemon-reload")
	}

	next, err := i.Next(action)
	if err != nil {
		return err
	}
	if old == next {
		return i.Probe()
	}
	i.Probe = func() error {
		currentPID, e := i.PID()
		if e != nil {
			return e
		}
		if currentPID == 0 {
			return errors.New("server failed to start")
		}
		before := prior
		if e = verifyRunning(c, i.Current(), currentPID, &before); e != nil {
			return e
		}
		target, e := os.Readlink(i.Current())
		if e != nil {
			return e
		}
		if action == "update" && target == next && before.Version != host.Version {
			return errors.New("server version mismatch")
		}
		return nil
	}
	return i.Activate(old, next)
}
