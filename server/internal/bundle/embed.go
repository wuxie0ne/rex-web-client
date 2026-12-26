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

	"ade/server/internal/state"
)

//go:embed core.payload
var data []byte

func Extract(dir string) (string, error) {
	if len(data) < 1024 {
		return "", errors.New("development build: configure hc_bin or run mise run ade-bundle")
	}
	dest := filepath.Join(dir, "runtime", fmt.Sprintf("%x", sha256.Sum256(data))[:16])
	if err := os.MkdirAll(dest, 0700); err != nil {
		return "", err
	}
	path := filepath.Join(dest, "ade-hc")
	if f, err := os.Stat(path); err == nil && f.Mode().IsRegular() && f.Mode().Perm() == 0700 {
		return path, nil
	}
	gz, err := gzip.NewReader(bytes.NewReader(data))
	if err != nil {
		return "", err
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
			return "", err
		}
		switch h.Name {
		case "herdr-core", "LICENSE", "THIRD-PARTY-NOTICES":
			b, err := io.ReadAll(r)
			if err != nil {
				return "", err
			}
			files[h.Name] = b
		}
	}
	if len(files) != 3 {
		return "", errors.New("incomplete embedded runtime")
	}
	for _, name := range []string{"LICENSE", "THIRD-PARTY-NOTICES"} {
		if err = state.Write(filepath.Join(dest, name), files[name], 0600); err != nil {
			return "", err
		}
	}
	return path, state.Write(path, files["herdr-core"], 0700)
}
