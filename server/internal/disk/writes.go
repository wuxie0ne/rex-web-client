package disk

import (
	"bytes"
	"context"
	"crypto/rand"
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"os"
	"path/filepath"
	"strings"
	"time"
	"unicode/utf8"

	"github.com/coder/websocket"
	"golang.org/x/sys/unix"
)

func tempFile(dir *os.File) (*os.File, error) {
	fd, err := unix.Openat(fileno(dir), ".", unix.O_TMPFILE|unix.O_WRONLY|unix.O_CLOEXEC, 0600)
	if err != nil {
		return nil, err
	}
	return os.NewFile(uintptr(fd), "temporary upload"), nil
}

// No directory entry before commit, even if the server is killed mid-upload.
// Linking the pinned descriptor fails on a concurrent create.
func publish(file, dir *os.File, name string) error {
	return unix.Linkat(unix.AT_FDCWD, fdPath(file), fileno(dir), name, unix.AT_SYMLINK_FOLLOW)
}

func lockDirectory(ctx context.Context, dir *os.File) error {
	for {
		err := unix.Flock(fileno(dir), unix.LOCK_EX|unix.LOCK_NB)
		if err != unix.EWOULDBLOCK {
			return err
		}
		select {
		case <-ctx.Done():
			return ctx.Err()
		case <-time.After(20 * time.Millisecond):
		}
	}
}

func save(ctx context.Context, path, base string, data []byte) (result object, err error) {
	defer func() {
		if errors.Is(err, unix.ENOENT) || errors.Is(err, unix.ENOTDIR) {
			err = httpError(409)
		}
	}()
	parent, name := filepath.Split(path)
	dir, err := openPath(parent, unix.O_DIRECTORY|unix.O_RDONLY)
	if err != nil {
		return nil, err
	}
	defer dir.Close()
	if err = lockDirectory(ctx, dir); err != nil {
		return nil, err
	}
	check := func() (uint32, error) {
		f, err := confined(fileno(dir), name, unix.O_PATH, false)
		if err != nil {
			return 0, err
		}
		defer f.Close()
		old, st, err := readPinned(f)
		if err != nil {
			return 0, err
		}
		if version(st, old) != base {
			return 0, httpError(409)
		}
		if !editable(st) {
			return 0, httpError(403)
		}
		if len(old) > previewLimit || !utf8.Valid(old) || bytes.ContainsRune(old, 0) {
			return 0, httpError(400)
		}
		return st.Mode & 0777, nil
	}
	mode, err := check()
	if err != nil {
		return nil, err
	}
	file, err := tempFile(dir)
	if err != nil {
		return nil, err
	}
	defer file.Close()
	if _, err = file.Write(data); err != nil {
		return nil, err
	}
	if err = unix.Fchmod(fileno(file), mode); err != nil {
		return nil, err
	}
	if err = file.Sync(); err != nil {
		return nil, err
	}
	tmp := ".portico-save-" + rand.Text()
	if err = publish(file, dir, tmp); err != nil {
		return nil, err
	}
	// A CLI writer may ignore the advisory lock. Check the base again as
	// close as possible to the atomic replacement.
	if _, err = check(); err == nil {
		err = ctx.Err()
	}
	if err == nil {
		err = unix.Renameat(fileno(dir), tmp, fileno(dir), name)
	}
	if err != nil {
		_ = unix.Unlinkat(fileno(dir), tmp, 0)
		return nil, err
	}
	if err = dir.Sync(); err != nil {
		return nil, err
	}
	st, err := info(file)
	if err != nil {
		return nil, err
	}
	return object{"version": version(st, data), "identity": identity(st)}, nil
}

func mutate(w http.ResponseWriter, r *http.Request, action, path string) (object, error) {
	var body struct {
		Identity, Name, Confirm string
		Permanent               bool
	}
	if err := readJSON(r, 128<<10, &body); err != nil {
		return nil, err
	}
	if body.Identity == "" {
		return nil, httpError(400)
	}
	if action == "delete" {
		if body.Confirm != path || !body.Permanent {
			return nil, httpError(400)
		}
		w.Header().Set("X-Delete-State", "unstarted")
	} else if body.Name == "" || !validPath(body.Name) || !printable(body.Name) || len(body.Name) > 255 || strings.Contains(body.Name, "/") {
		return nil, httpError(400)
	}
	home, err := os.UserHomeDir()
	if err != nil || path == home || strings.HasPrefix(home, path+"/") {
		return nil, httpError(403)
	}
	parent, name := filepath.Split(path)
	dir, err := openPath(parent, unix.O_DIRECTORY|unix.O_PATH)
	if err != nil {
		return nil, err
	}
	defer dir.Close()
	st, err := statAt(dir, name)
	if err != nil {
		return nil, err
	}
	isDir := st.Mode&unix.S_IFMT == unix.S_IFDIR
	if !isDir && st.Mode&unix.S_IFMT != unix.S_IFREG {
		return nil, httpError(403)
	}
	if body.Identity != identity(st) {
		return nil, httpError(412)
	}
	if err = r.Context().Err(); err != nil {
		return nil, err
	}
	if action == "rename" {
		err = unix.Renameat2(fileno(dir), name, fileno(dir), body.Name, unix.RENAME_NOREPLACE)
		path = filepath.Join(parent, body.Name)
	} else {
		err = removeEntry(r.Context(), dir, name, st)
		if err == nil {
			w.Header().Del("X-Delete-State")
		} else if isDir {
			w.Header().Set("X-Delete-State", "partial")
		}
	}
	return object{"done": true, "path": path}, err
}

func removeEntry(ctx context.Context, parent *os.File, name string, st unix.Stat_t) error {
	if err := ctx.Err(); err != nil {
		return err
	}
	if st.Mode&unix.S_IFMT != unix.S_IFDIR {
		// Unlink nested symlinks themselves, never their targets.
		return unix.Unlinkat(fileno(parent), name, 0)
	}
	dir, err := confined(fileno(parent), name, unix.O_DIRECTORY|unix.O_RDONLY, true)
	if err != nil {
		return err
	}
	defer dir.Close()
	check := func(current unix.Stat_t, err error) error {
		if err != nil {
			return err
		}
		if current.Dev != st.Dev || current.Ino != st.Ino {
			return unix.ESTALE
		}
		return nil
	}
	if err = check(info(dir)); err != nil {
		return err
	}
	for {
		names, err := dir.Readdirnames(128)
		if err == io.EOF {
			break
		}
		if err != nil {
			return err
		}
		for _, child := range names {
			meta, err := statAt(dir, child)
			if err != nil {
				return err
			}
			if err = removeEntry(ctx, dir, child, meta); err != nil {
				return err
			}
		}
	}
	if err = check(statAt(parent, name)); err != nil {
		return err
	}
	return unix.Unlinkat(fileno(parent), name, unix.AT_REMOVEDIR)
}

const chunkSize = 256 << 10

func upload(w http.ResponseWriter, r *http.Request) (object, error) {
	conn, err := websocket.Accept(w, r, nil)
	if err != nil {
		return nil, nil
	}
	defer conn.CloseNow()
	conn.SetReadLimit(chunkSize)
	ctx := r.Context()
	write := func(msg object) error {
		c, cancel := context.WithTimeout(ctx, 30*time.Second)
		defer cancel()
		payload, _ := json.Marshal(msg)
		return conn.Write(c, websocket.MessageText, payload)
	}
	read := func(timeout time.Duration) (websocket.MessageType, []byte, error) {
		c, cancel := context.WithTimeout(ctx, timeout)
		defer cancel()
		return conn.Read(c)
	}
	kind, data, err := read(15 * time.Second)
	if err != nil {
		return nil, nil
	}
	var header struct {
		Action, Path string
		Size         int64
	}
	if kind != websocket.MessageText || !utf8.Valid(data) || json.Unmarshal(data, &header) != nil ||
		header.Path == "" || !validPath(header.Path) || header.Size < 0 || header.Size >= 1<<53 ||
		(header.Action != "upload" && header.Action != "mkdir") {
		_ = write(object{"error": 502})
		return nil, nil
	}
	receive := func(file *os.File) error {
		for n := int64(0); ; {
			if err := write(object{"received": n}); err != nil {
				return err
			}
			kind, packet, err := read(30 * time.Second)
			if err != nil {
				return err
			}
			if n == header.Size {
				if kind != websocket.MessageText || string(packet) != "commit" {
					return httpError(400)
				}
				return file.Sync()
			}
			if kind != websocket.MessageBinary || int64(len(packet)) != min(header.Size-n, chunkSize) {
				return httpError(400)
			}
			if _, err = file.Write(packet); err != nil {
				return err
			}
			n += int64(len(packet))
		}
	}
	if err = create(ctx, header.Action, header.Path, receive); err != nil {
		_ = write(object{"error": status(err)})
	} else {
		_ = write(object{"done": true})
	}
	return nil, nil
}

func create(ctx context.Context, action, raw string, receive func(*os.File) error) error {
	path, err := resolve(raw, false)
	if err != nil {
		return err
	}
	parent, name := filepath.Split(path)
	if name == "" {
		return httpError(400)
	}
	dir, err := openPath(parent, unix.O_DIRECTORY|unix.O_PATH)
	if err != nil {
		return err
	}
	defer dir.Close()
	if err = ctx.Err(); err != nil {
		return err
	}
	if action == "mkdir" {
		return unix.Mkdirat(fileno(dir), name, 0700)
	}
	if _, err = statAt(dir, name); err == nil {
		return unix.EEXIST
	} else if err != unix.ENOENT {
		return err
	}
	file, err := tempFile(dir)
	if err != nil {
		return err
	}
	defer file.Close()
	if err = receive(file); err != nil {
		return err
	}
	if err = ctx.Err(); err != nil {
		return err
	}
	return publish(file, dir, name)
}
