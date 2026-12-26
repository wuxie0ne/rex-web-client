// Package bundle installs a versioned terminal core without ever replacing a
// running core. Distribution builds inject the verified archive via go -overlay.
package bundle

import (
	"archive/tar"
	"bytes"
	"compress/gzip"
	"crypto/sha256"
	_ "embed"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"

	"ade/server/internal/host"
	"ade/server/internal/state"
)

//go:embed core.payload
var data []byte

func Embedded() bool { return len(data) >= 1024 }

func Extract(dir string) (string, error) {
	if !Embedded() {
		return "", errors.New("development build: configure hc_bin or run mise run ade-bundle")
	}
	dest := filepath.Join(dir, "runtime", fmt.Sprintf("%x", sha256.Sum256(data))[:16])
	for _, d := range []string{filepath.Dir(dest), dest} {
		if err := os.Mkdir(d, 0700); err != nil && !os.IsExist(err) {
			return "", err
		}
		if err := host.Private(d, true); err != nil {
			return "", err
		}
	}
	path := filepath.Join(dest, "ade-hc")
	files, err := Unpack(data)
	if err != nil {
		return "", err
	}
	for _, name := range []string{"LICENSE", "THIRD-PARTY-NOTICES"} {
		if err = ensure(filepath.Join(dest, name), files[name], 0600); err != nil {
			return "", err
		}
	}
	return path, ensure(path, files["herdr-core"], 0700)
}

// Unpack reads the same verified core and license files for development
// installs and embedded distribution builds.
func Unpack(data []byte) (map[string][]byte, error) {
	gz, err := gzip.NewReader(bytes.NewReader(data))
	if err != nil {
		return nil, err
	}
	defer gz.Close()
	r := tar.NewReader(gz)
	files := map[string][]byte{}
	for {
		h, err := r.Next()
		if err == io.EOF {
			break
		}
		if err != nil {
			return nil, err
		}
		switch h.Name {
		case "herdr-core", "LICENSE", "THIRD-PARTY-NOTICES":
			b, err := io.ReadAll(r)
			if err != nil {
				return nil, err
			}
			files[h.Name] = b
		}
	}
	if len(files) != 3 {
		return nil, errors.New("incomplete core archive")
	}
	return files, nil
}

// A cache name alone cannot vouch for its contents. Rename replacements
// atomically so stale symlinks and running binaries are never written through.
func ensure(path string, expected []byte, mode os.FileMode) error {
	if f, err := os.Lstat(path); err == nil && f.Mode() == mode && f.Size() == int64(len(expected)) && host.Private(path, false) == nil {
		if current, err := os.ReadFile(path); err == nil && bytes.Equal(current, expected) {
			return nil
		}
	}
	return state.Write(path, expected, mode)
}
