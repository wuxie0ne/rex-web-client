package disk

import (
	"bytes"
	"context"
	"crypto/sha256"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"os"
	"path/filepath"
	"sort"
	"strconv"
	"strings"
	"unicode"
	"unicode/utf8"

	"golang.org/x/sys/unix"
)

const previewLimit = 128 << 10

func validPath(path string) bool {
	if !utf8.ValidString(path) || strings.ContainsAny(path, "\x00\\") || len(path) > 4095 {
		return false
	}
	rel := strings.TrimPrefix(path, "/")
	if rel == "" {
		return true
	}
	for part := range strings.SplitSeq(rel, "/") {
		if part == "" || part == "." || part == ".." {
			return false
		}
	}
	return true
}

func printable(value string) bool {
	for _, c := range value {
		if !unicode.IsPrint(c) {
			return false
		}
	}
	return true
}

func forbidden(path string) bool {
	first, _, _ := strings.Cut(strings.TrimPrefix(path, "/"), "/")
	return first == "proc" || first == "sys" || first == "dev"
}

func resolve(path string, tree bool) (string, error) {
	if !validPath(path) {
		return "", httpError(400)
	}
	if !filepath.IsAbs(path) {
		home, err := os.UserHomeDir()
		if err != nil {
			return "", err
		}
		if path == "~" {
			path = ""
		}
		path = filepath.Join(home, strings.TrimPrefix(path, "~/"))
	}
	if tree {
		var err error
		path, err = filepath.EvalSymlinks(path)
		if err != nil {
			return "", err
		}
	}
	if forbidden(path) {
		return "", httpError(403)
	}
	return path, nil
}

// Linux openat2 keeps the entire traversal free of symlinks. Only a tree
// lookup follows a user-entered alias, before reopening its canonical path.
func confined(parent int, path string, flags int, noMount bool) (*os.File, error) {
	how := unix.OpenHow{Flags: uint64(flags | unix.O_CLOEXEC), Resolve: unix.RESOLVE_NO_SYMLINKS | unix.RESOLVE_BENEATH}
	if noMount {
		how.Resolve |= unix.RESOLVE_NO_XDEV
	}
	fd, err := unix.Openat2(parent, path, &how)
	if err != nil {
		return nil, err
	}
	return os.NewFile(uintptr(fd), path), nil
}

func openPath(path string, flags int) (*os.File, error) {
	root, err := unix.Open("/", unix.O_CLOEXEC|unix.O_PATH|unix.O_DIRECTORY, 0)
	if err != nil {
		return nil, err
	}
	defer unix.Close(root)
	rel := strings.TrimPrefix(path, "/")
	if rel == "" {
		rel = "."
	}
	return confined(root, rel, flags, false)
}

func fileno(f *os.File) int    { return int(f.Fd()) }
func fdPath(f *os.File) string { return "/proc/self/fd/" + strconv.Itoa(fileno(f)) }

func info(f *os.File) (unix.Stat_t, error) {
	var st unix.Stat_t
	err := unix.Fstat(fileno(f), &st)
	return st, err
}
func statAt(dir *os.File, name string) (unix.Stat_t, error) {
	var st unix.Stat_t
	err := unix.Fstatat(fileno(dir), name, &st, unix.AT_SYMLINK_NOFOLLOW)
	return st, err
}

func identity(st unix.Stat_t) string {
	prefix := fmt.Sprintf("%d:%d", st.Dev, st.Ino)
	if st.Mode&unix.S_IFMT == unix.S_IFDIR {
		return prefix
	}
	return prefix + ":" + strconv.FormatInt(st.Ctim.Nano(), 10)
}

// Match file_worker.version so drafts opened before an upgrade can still
// be saved against exactly the same inode, metadata and content.
func version(st unix.Stat_t, data []byte) string {
	h := sha256.New()
	fmt.Fprintf(h, "(%d, %d, %d, %d, %d)", st.Dev, st.Ino, st.Mtim.Nano(), st.Ctim.Nano(), st.Size)
	h.Write(data)
	return fmt.Sprintf("%x", h.Sum(nil))
}

func list(ctx context.Context, dir *os.File, prefix string, completion bool) ([]object, bool, error) {
	prefix = strings.ToLower(prefix)
	truncated := false

	rows := []object{}
scan:
	for {
		names, err := dir.Readdirnames(256)
		if err == io.EOF {
			break
		}
		if err != nil {
			return nil, false, err
		}
		if err = ctx.Err(); err != nil {
			return nil, false, err
		}
		for _, name := range names {
			if completion && !strings.Contains(strings.ToLower(name), prefix) {
				continue
			}
			if len(rows) >= 20000 {
				if completion {
					truncated = true
					break scan
				}
				return nil, false, httpError(413)
			}
			st, err := statAt(dir, name)
			if err == unix.ENOENT {
				continue
			}
			if err != nil {
				return nil, false, err
			}
			row := object{"name": name, "kind": "blocked", "identity": identity(st), "size": nil}
			if validPath(name) {
				switch st.Mode & unix.S_IFMT {
				case unix.S_IFREG:
					row["kind"] = "file"
					row["size"] = st.Size
				case unix.S_IFDIR:
					row["kind"] = "dir"
				}
			}
			if completion && row["kind"] == "blocked" {
				continue
			}
			rows = append(rows, row)
		}
	}
	sort.SliceStable(rows, func(i, j int) bool {
		a, b := rows[i], rows[j]
		if (a["kind"] == "dir") != (b["kind"] == "dir") {
			return a["kind"] == "dir"
		}
		return strings.ToLower(a["name"].(string)) < strings.ToLower(b["name"].(string))
	})
	return rows, truncated, nil
}

func preview(data []byte, st unix.Stat_t) object {
	row := object{"size": st.Size, "text": nil, "image": nil, "truncated": len(data) > previewLimit, "version": nil}
	switch {
	case bytes.HasPrefix(data, []byte("\x89PNG\r\n\x1a\n")):
		row["image"] = "image/png"
	case bytes.HasPrefix(data, []byte("\xff\xd8\xff")):
		row["image"] = "image/jpeg"
	case bytes.HasPrefix(data, []byte("GIF87a")), bytes.HasPrefix(data, []byte("GIF89a")):
		row["image"] = "image/gif"
	case len(data) >= 12 && string(data[:4]) == "RIFF" && string(data[8:12]) == "WEBP":
		row["image"] = "image/webp"
	case !bytes.ContainsRune(data, 0):
		prefix := data[:min(len(data), previewLimit)]
		if len(data) > previewLimit {
			// A cut through a UTF-8 scalar is not binary data.
			i := len(prefix) - 1
			for i > 0 && !utf8.RuneStart(prefix[i]) {
				i--
			}
			if !utf8.FullRune(prefix[i:]) {
				prefix = prefix[:i]
			}
		}
		if utf8.Valid(prefix) {
			row["text"] = string(prefix)
			if len(data) <= previewLimit && editable(st) {
				row["version"] = version(st, data)
			}
		}
	}
	return row
}

func editable(st unix.Stat_t) bool {
	return int(st.Uid) == os.Getuid() && st.Nlink == 1 && st.Mode&0200 != 0
}

func pinned(file *os.File) (*os.File, unix.Stat_t, error) {
	st, err := info(file)
	if err != nil {
		return nil, st, err
	}
	if st.Mode&unix.S_IFMT != unix.S_IFREG {
		return nil, st, httpError(403)
	}
	f, err := os.Open(fdPath(file))
	return f, st, err
}

func readPinned(file *os.File) ([]byte, unix.Stat_t, error) {
	f, st, err := pinned(file)
	if err != nil {
		return nil, st, err
	}
	defer f.Close()
	data, err := io.ReadAll(io.LimitReader(f, previewLimit+1))
	return data, st, err
}

func fileRequest(w http.ResponseWriter, r *http.Request, action string) (object, error) {
	raw := r.URL.Query().Get("path")
	path, err := resolve(raw, action == "tree")
	if err != nil {
		return nil, err
	}
	switch action {
	case "save":
		var body struct {
			Base string
			Text *string
		}
		if err = readJSON(r, 1<<20, &body); err != nil {
			return nil, err
		}
		if raw == "" || len(body.Base) != 64 || body.Text == nil || len(*body.Text) > previewLimit || strings.ContainsRune(*body.Text, 0) {
			return nil, httpError(400)
		}
		return save(r.Context(), path, body.Base, []byte(*body.Text))
	case "delete", "rename":
		if !filepath.IsAbs(raw) || raw == "/" {
			return nil, httpError(400)
		}
		return mutate(w, r, action, path)
	}
	file, err := openPath(path, unix.O_PATH)
	if err != nil {
		return nil, err
	}
	defer file.Close()
	if action == "tree" {
		st, err := info(file)
		if err != nil {
			return nil, err
		}
		switch st.Mode & unix.S_IFMT {
		case unix.S_IFREG:
			return object{"kind": "file", "path": path}, nil
		case unix.S_IFDIR:
			dir, err := os.Open(fdPath(file))
			if err != nil {
				return nil, err
			}
			defer dir.Close()
			q := r.URL.Query()
			items, truncated, err := list(r.Context(), dir, q.Get("prefix"), q.Has("prefix"))
			home, _ := os.UserHomeDir()
			row := object{"path": path, "home": home, "items": items}
			if q.Has("prefix") {
				row["truncated"] = truncated
			}
			return row, err
		default:
			return nil, httpError(403)
		}
	}
	if action == "preview" {
		data, st, err := readPinned(file)
		if err != nil {
			return nil, err
		}
		return preview(data, st), nil
	}
	f, st, err := pinned(file)
	if err != nil {
		return nil, err
	}
	defer f.Close()
	if err = r.Context().Err(); err != nil {
		return nil, err
	}
	h := w.Header()
	h.Set("Content-Type", "application/octet-stream")
	h.Set("Content-Disposition", "attachment; filename*=UTF-8''"+strings.ReplaceAll(url.QueryEscape(filepath.Base(path)), "+", "%20"))
	h.Set("Content-Length", strconv.FormatInt(st.Size, 10))
	h.Set("X-Content-Type-Options", "nosniff")
	h.Set("Cache-Control", "private, no-store")
	w.WriteHeader(200)
	buf := make([]byte, 64<<10)
	for left := st.Size; left > 0; {
		n, err := io.ReadFull(f, buf[:min(left, int64(len(buf)))])
		if err != nil || r.Context().Err() != nil {
			panic(http.ErrAbortHandler)
		}
		if _, err = w.Write(buf[:n]); err != nil {
			return nil, nil
		}
		left -= int64(n)
	}
	return nil, nil
}
