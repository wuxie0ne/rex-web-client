package main

import (
	"bytes"
	"encoding/json"
	"errors"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"

	"ade/server/internal/state"
)

const (
	ghosttyRevision = "d38d376527b766581c06144abb3a262e23bb1bf1"
	ghosttyArchive  = "1fb7f782fc0fdfaa9a3f3ba0ca6307f1ecacfe3e4c1d5de6741ce51b40ac773b"
)

func vendorGhostty() error {
	tmp, err := os.MkdirTemp("", "ghostty-*")
	if err != nil {
		return err
	}
	defer os.RemoveAll(tmp)
	data, err := download("https://codeload.github.com/coder/ghostty-web/tar.gz/"+ghosttyRevision, ghosttyArchive)
	if err != nil {
		return err
	}
	extract := exec.Command("tar", "-xzf", "-", "-C", tmp)
	extract.Stdin = bytes.NewReader(data)
	extract.Stderr = os.Stderr
	if err = extract.Run(); err != nil {
		return err
	}
	root := filepath.Join(tmp, "ghostty-web-"+ghosttyRevision)
	manifest, err := os.ReadFile(filepath.Join(root, "ghostty-build.json"))
	if err != nil {
		return err
	}
	var build struct{ Version, WasmSHA256 string }
	if json.Unmarshal(manifest, &build) != nil || build.Version == "" || !regexp.MustCompile("^[0-9a-f]{64}$").MatchString(build.WasmSHA256) {
		return errors.New("invalid Ghostty build manifest")
	}
	wasm, err := download("https://release.files.ghostty.org/libghostty-vt/"+build.Version+"/ghostty-vt-"+build.Version+"-small.wasm", build.WasmSHA256)
	if err != nil {
		return err
	}
	license, err := os.ReadFile(filepath.Join(root, "LICENSE"))
	if err != nil {
		return err
	}
	// The browser passes a WASM instance directly and never uses the Node loader.
	js, err := output(exec.Command("../node_modules/.bin/esbuild", filepath.Join(root, "lib/index.ts"),
		"--bundle", "--platform=browser", "--target=es2022", "--format=esm", "--minify", "--external:fs/promises",
		"--banner:js=// coder/ghostty-web "+ghosttyRevision+" (MIT, see ghostty-web.LICENSE)"))
	if err != nil {
		return err
	}
	for name, content := range map[string][]byte{"ghostty-web.js": js, "ghostty-web.LICENSE": license, "ghostty.wasm": wasm} {
		if err = state.Write(filepath.Join("../static", name), content, 0644); err != nil {
			return err
		}
	}
	return nil
}
