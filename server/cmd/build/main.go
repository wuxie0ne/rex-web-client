// Command build stages verified dependencies and Linux distributions.
// Run from the server module through the repository's mise tasks.
package main

import (
	"crypto/sha256"
	"errors"
	"flag"
	"fmt"
	"log"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"strings"

	"ade/server/internal/bundle"
	"ade/server/internal/state"
)

const (
	dist        = "../dist"
	coreVersion = "0.1.23"
)

var cores = map[string]struct{ arch, digest string }{
	"amd64": {"x86_64", "c2779a183d8dae5183e08a3492b7fcb24e95d5da26386428365a884a9c02066d"},
	"arm64": {"aarch64", "7ea2d4a3ed1d5b8b93331f72666aabf6e219dc73c1791a84ab4ff4a6ef93483d"},
}

func main() {
	log.SetFlags(0)
	if err := run(os.Args[1:]); err != nil {
		log.Fatal(err)
	}
}

func run(args []string) error {
	if err := os.MkdirAll(dist, 0755); err != nil {
		return err
	}
	if len(args) == 1 {
		switch args[0] {
		case "core":
			return installCore()
		case "ghostty":
			return vendorGhostty()
		}
	}
	if len(args) == 0 || (args[0] != "web" && args[0] != "server") {
		return errors.New("usage: build core | ghostty | (server|web) [--arch amd64|arm64]")
	}
	flags := flag.NewFlagSet("build "+args[0], flag.ContinueOnError)
	arch := flags.String("arch", "", "target Linux architecture")
	if err := flags.Parse(args[1:]); err != nil {
		return err
	}
	if flags.NArg() != 0 || (*arch != "" && cores[*arch].arch == "") {
		return errors.New("expected --arch amd64 or --arch arm64")
	}
	targets := []string{"arm64", "amd64"}
	if *arch != "" {
		targets = []string{*arch}
	}
	version, err := output(exec.Command("git", "describe", "--always", "--dirty"))
	if err != nil {
		return err
	}
	for _, target := range targets {
		if err := build(args[0], target, strings.TrimSpace(string(version))); err != nil {
			return err
		}
	}
	return nil
}

func output(cmd *exec.Cmd) ([]byte, error) {
	cmd.Stderr = os.Stderr
	return cmd.Output()
}

func digest(data []byte) string { return fmt.Sprintf("%x", sha256.Sum256(data)) }

func download(url, expected string) ([]byte, error) {
	data, err := output(exec.Command("curl", "-q", "-fsSL", "--proto", "=https", "--retry", "2", "--max-time", "90", url))
	if err != nil {
		return nil, err
	}
	if digest(data) != expected {
		return nil, fmt.Errorf("unexpected SHA-256 for %s", url)
	}
	return data, nil
}

func coreArchive(cpu string) ([]byte, error) {
	core := cores[cpu]
	if core.arch == "" {
		return nil, errors.New("unsupported core architecture")
	}
	path := filepath.Join(dist, "hc-"+coreVersion+"-"+core.arch+".tar.gz")
	data, err := os.ReadFile(path)
	if errors.Is(err, os.ErrNotExist) {
		url := "https://releases.herdr.dev/core/" + coreVersion + "/herdr-core-linux-" + core.arch + ".tar.gz"
		data, err = download(url, core.digest)
		if err != nil {
			return nil, err
		}
		return data, state.Write(path, data, 0644)
	}
	if err != nil {
		return nil, err
	}
	if digest(data) != core.digest {
		return nil, fmt.Errorf("invalid core archive: remove %s and retry", path)
	}
	return data, nil
}

func installCore() error {
	if runtime.GOOS != "linux" {
		return errors.New("use Linux or configure hc_socket")
	}
	archive, err := coreArchive(runtime.GOARCH)
	if err != nil {
		return err
	}
	files, err := bundle.Unpack(archive)
	if err != nil {
		return err
	}
	notices := filepath.Join(dist, "share/herdr-core")
	if err = os.MkdirAll(notices, 0755); err != nil {
		return err
	}
	for _, name := range []string{"LICENSE", "THIRD-PARTY-NOTICES"} {
		if err = state.Write(filepath.Join(notices, name), files[name], 0644); err != nil {
			return err
		}
	}
	if err = state.Write(filepath.Join(dist, "ade-hc"), files["herdr-core"], 0755); err != nil {
		return err
	}
	fmt.Println("Installed herdr-core", coreVersion, "in dist/ade-hc")
	return nil
}

func build(kind, cpu, version string) error {
	staging, err := os.MkdirTemp(dist, "build-*")
	if err != nil {
		return err
	}
	defer os.RemoveAll(staging)
	program, symbol := "portico", "main.version"
	args := []string{"build", "-buildvcs=false", "-trimpath"}
	if kind == "server" {
		program, symbol = "ade-server", "ade/server/internal/host.Version"
		data, err := coreArchive(cpu)
		if err != nil {
			return err
		}
		// Embed exactly the bytes verified above even if another build refreshes the cache.
		archive := filepath.Join(staging, "core.tar.gz")
		if err = state.Write(archive, data, 0600); err != nil {
			return err
		}
		overlay := filepath.Join(staging, "overlay.json")
		if err = state.JSON(overlay, map[string]map[string]string{"Replace": {"internal/bundle/core.payload": archive}}); err != nil {
			return err
		}
		args = append(args, "-overlay="+overlay)
	}
	name := program + "-linux-" + cpu
	binary := filepath.Join(staging, name)
	args = append(args, "-ldflags", "-s -w -X "+symbol+"="+version, "-o", binary, "./cmd/"+program)
	cmd := exec.Command("go", args...)
	cmd.Env = append(os.Environ(), "CGO_ENABLED=0", "GOOS=linux", "GOARCH="+cpu)
	cmd.Stdout, cmd.Stderr = os.Stdout, os.Stderr
	if err = cmd.Run(); err != nil {
		return err
	}
	data, err := os.ReadFile(binary)
	if err != nil {
		return err
	}
	dest := filepath.Join(dist, name)
	if err = os.Rename(binary, dest); err != nil {
		return err
	}
	if err = state.Write(dest+".sha256", []byte(digest(data)+"  "+name+"\n"), 0644); err != nil {
		return err
	}
	fmt.Println(name, version, len(data), "bytes")
	return nil
}
