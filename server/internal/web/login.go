package web

import (
	"bufio"
	"crypto/rand"
	"encoding/base64"
	"errors"
	"fmt"
	"net"
	"os"
	"strconv"
	"strings"
	"time"

	"golang.org/x/sys/unix"
)

func loginAddress(name string) string {
	if name == "" {
		return "@portico-code-" + strconv.Itoa(os.Getuid()) + "-ade-web"
	}
	return name
}

// Linux abstract sockets have no filesystem permissions. Both ends must
// validate the peer, including the client requesting a login code.
func loginPeer(c *net.UnixConn, pid int) bool {
	raw, err := c.SyscallConn()
	if err != nil {
		return false
	}
	var ok bool
	err = raw.Control(func(fd uintptr) {
		cred, e := unix.GetsockoptUcred(int(fd), unix.SOL_SOCKET, unix.SO_PEERCRED)
		ok = e == nil && int(cred.Uid) == os.Getuid() && (pid == 0 || int(cred.Pid) == pid)
	})
	return err == nil && ok
}

func loginToken(size int) string {
	buf := make([]byte, size)
	rand.Read(buf)
	return base64.RawURLEncoding.EncodeToString(buf)
}

func (a *auth) code() string {
	a.mu.Lock()
	defer a.mu.Unlock()
	if a.closed {
		return ""
	}
	now := time.Now()
	for code, expiry := range a.codes {
		if !now.Before(expiry) {
			delete(a.codes, code)
		}
	}
	code := loginToken(16)
	a.codes[code] = now.Add(5 * time.Minute)
	return code
}

func (a *auth) listen(name string) (net.Listener, error) {
	listener, err := net.ListenUnix("unix", &net.UnixAddr{Name: loginAddress(name), Net: "unix"})
	if errors.Is(err, unix.EADDRINUSE) {
		return nil, fmt.Errorf("login socket in use: stop the existing gateway before restarting: %w", err)
	}
	if err != nil {
		return nil, err
	}
	go func() {
		for {
			conn, err := listener.AcceptUnix()
			if err != nil {
				return
			}
			if loginPeer(conn, 0) {
				_ = conn.SetWriteDeadline(time.Now().Add(3 * time.Second))
				_, _ = fmt.Fprintln(conn, a.code())
			}
			conn.Close()
		}
	}()
	return listener, nil
}

func LoginCode(name string) (string, error) { return readLoginCode(name, 0) }

// CheckLoginBroker links the managed process to the active login listener.
// Never return the short-lived probe credential to the installer.
func CheckLoginBroker(pid int) error {
	_, err := readLoginCode("", pid)
	return err
}

func readLoginCode(name string, pid int) (string, error) {
	conn, err := net.DialTimeout("unix", loginAddress(name), 3*time.Second)
	if err != nil {
		return "", fmt.Errorf("start the gateway first: %w", err)
	}
	defer conn.Close()
	if !loginPeer(conn.(*net.UnixConn), pid) {
		return "", errors.New("unexpected gateway owner or process")
	}
	_ = conn.SetReadDeadline(time.Now().Add(3 * time.Second))
	line, err := bufio.NewReader(conn).ReadSlice('\n')
	if err != nil {
		return "", err
	}
	code := strings.TrimSpace(string(line))
	decoded, err := base64.RawURLEncoding.DecodeString(code)
	if err != nil || len(decoded) != 16 {
		return "", errors.New("invalid login response")
	}
	return code, nil
}
