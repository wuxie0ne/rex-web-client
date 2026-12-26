package terminal

import (
	"bytes"
	"context"
	"encoding/binary"
	"errors"
	"hash/crc32"
	"image/png"
	"os"
	"path/filepath"
	"regexp"
	"strconv"
	"strings"
	"sync"
	"syscall"
	"time"
)

const imageLimit = 12 << 20

var localAddress = regexp.MustCompile("^t[0-9]+$")

type process struct {
	name, tty, started string
	group              int
}

func procPath(pid int, entry string) string { return filepath.Join("/proc", strconv.Itoa(pid), entry) }
func processInfo(pid int) (process, bool) {
	b, err := os.ReadFile(procPath(pid, "stat"))
	if err != nil {
		return process{}, false
	}
	// comm may contain spaces or a closing parenthesis.
	start, end := bytes.IndexByte(b, '('), bytes.LastIndex(b, []byte(") "))
	if start < 0 || end <= start {
		return process{}, false
	}
	fields := strings.Fields(string(b[end+2:]))
	if len(fields) < 20 {
		return process{}, false
	}
	group, err := strconv.Atoi(fields[5])
	return process{string(b[start+1 : end]), fields[4], fields[19], group}, err == nil
}
func application(pid int, name string) string {
	switch name {
	case "node", "nodejs", "MainThread", "node-MainThread":
		path, err := os.Readlink(procPath(pid, "exe"))
		if err != nil || (filepath.Base(path) != "node" && filepath.Base(path) != "nodejs") {
			return ""
		}
		args, err := os.ReadFile(procPath(pid, "cmdline"))
		if err != nil {
			return ""
		}
		argv := bytes.SplitN(args, []byte{0}, 3)
		name = filepath.Base(string(argv[0]))
		if (name == "node" || name == "nodejs") && len(argv) > 1 {
			name = filepath.Base(string(argv[1]))
		}
	}
	switch name {
	case "codex", "pi", "agy":
		return name
	}
	return ""
}

type recipient struct {
	app     string
	pid     int
	started string
}

func foreground(r record) (recipient, bool) {
	pid := r.Foreground.PID
	if pid <= 0 || r.PID <= 0 || !localAddress.MatchString(r.Address) {
		return recipient{}, false
	}
	base, ok := processInfo(r.PID)
	if !ok || base.group != pid || base.tty == "0" {
		return recipient{}, false
	}
	fg, ok := processInfo(pid)
	if !ok || fg.group != pid || fg.tty != base.tty || fg.name != r.Foreground.Name {
		return recipient{}, false
	}
	app := application(pid, fg.name)
	return recipient{app, pid, fg.started}, app != ""
}
func (h *hub) recipient(ctx context.Context) (recipient, bool) {
	// hc 0.1.23 has no modes RPC. Inspect a fresh no-history paint only, up
	// to the win32 mode marker. Check the live tty identity again on paste.
	ctx, cancel := context.WithTimeout(ctx, 3*time.Second)
	defer cancel()
	c, err := dial(ctx, h.svc.socket)
	if err != nil {
		return recipient{}, false
	}
	defer c.Close()
	obs, err := c.attach(h.addr, h.id, grid{80, 24}, true, 0)
	if err != nil {
		return recipient{}, false
	}
	var paint []byte
	for {
		f, err := obs.next()
		if err != nil || f.kind == closeFrame || len(paint)+len(f.data) > 4<<20 {
			break
		}
		if f.kind != dataFrame {
			continue
		}
		offset := max(0, len(paint)-7)
		paint = append(paint, f.data...)
		if loc := paintEnd.FindIndex(paint[offset:]); loc != nil {
			prefix := paint[:offset+loc[0]]
			if bytes.LastIndex(prefix, []byte("\x1b[?2004h")) > bytes.LastIndex(prefix, []byte("\x1b[?2004l")) {
				return foreground(obs.Terminal)
			}
			break
		}
	}
	return recipient{}, false
}
func validPNG(data []byte) bool {
	if len(data) > imageLimit {
		return false
	}
	cfg, err := png.DecodeConfig(bytes.NewReader(data))
	if err != nil || cfg.Width > 32_000_000/cfg.Height {
		return false
	}
	// Check every chunk without allocating the uncompressed pixel buffer.
	body := data[8:]
	pixels := false
	for len(body) >= 12 {
		n := int(binary.BigEndian.Uint32(body))
		if n > len(body)-12 {
			return false
		}
		if crc32.ChecksumIEEE(body[4:8+n]) != binary.BigEndian.Uint32(body[8+n:]) {
			return false
		}
		switch string(body[4:8]) {
		case "IDAT":
			pixels = true
		case "IEND":
			return pixels && n == 0 && len(body) == 12
		}
		body = body[12+n:]
	}
	return false
}
func storeImage(root string, data []byte) (string, error) {
	if !validPNG(data) || !filepath.IsAbs(root) || !printable(root) {
		return "", invalid
	}
	if err := os.Mkdir(root, 0700); err != nil && !errors.Is(err, os.ErrExist) {
		return "", err
	}
	info, err := os.Lstat(root)
	if err != nil || !info.IsDir() || info.Mode().Perm()&0077 != 0 || int(info.Sys().(*syscall.Stat_t).Uid) != os.Getuid() {
		return "", os.ErrPermission
	}
	entries, err := os.ReadDir(root)
	if err != nil {
		return "", err
	}
	cutoff := time.Now().Add(-24 * time.Hour)
	for _, e := range entries {
		if strings.HasPrefix(e.Name(), "clip-") && strings.HasSuffix(e.Name(), ".png") {
			if i, err := e.Info(); err == nil && i.Mode().IsRegular() && i.ModTime().Before(cutoff) {
				os.Remove(filepath.Join(root, e.Name()))
			}
		}
	}
	f, err := os.CreateTemp(root, "clip-*.png")
	if err != nil {
		return "", err
	}
	_, err = f.Write(data)
	if e := f.Close(); err == nil {
		err = e
	}
	if err != nil {
		os.Remove(f.Name())
		return "", err
	}
	return f.Name(), nil
}

type clipboard struct {
	mu         sync.Mutex
	generation uint64
	busy       bool
	path       string
	target     recipient
}

func (c *clipboard) cancel() {
	c.mu.Lock()
	defer c.mu.Unlock()
	c.generation++
	if c.path != "" {
		os.Remove(c.path)
		c.path = ""
	}
}
func (c *clipboard) stage(v *viewer, b []byte) error {
	c.mu.Lock()
	if c.busy || c.path != "" {
		c.mu.Unlock()
		return v.message(object{"type": "imageError"})
	}
	c.busy = true
	generation := c.generation
	c.mu.Unlock()
	go func() {
		target, ok := v.h.recipient(v.ctx)
		var path string
		result := object{"type": "imageError"}
		if ok {
			var err error
			path, err = storeImage(v.h.svc.images, b)
			if err != nil {
				result["reason"] = "upload"
			} else {
				result = object{"type": "staged", "app": target.app}
			}
		}
		c.mu.Lock()
		c.busy = false
		if c.generation != generation || v.ctx.Err() != nil {
			c.mu.Unlock()
			if path != "" {
				os.Remove(path)
			}
			return
		}
		c.path, c.target = path, target
		c.mu.Unlock()
		v.message(result)
	}()
	return nil
}
func (c *clipboard) paste(v *viewer) error {
	c.mu.Lock()
	path, target := c.path, c.target
	c.path = ""
	c.mu.Unlock()
	if path != "" {
		b := []byte("\x1b[200~" + path + "\x1b[201~")
		sent, err := v.write(b, false, &target)
		if sent {
			return v.message(object{"type": "pasted", "app": target.app})
		}
		os.Remove(path)
		if err != nil {
			return err
		}
	}
	return v.message(object{"type": "imageError"})
}
