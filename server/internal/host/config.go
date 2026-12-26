package host

import (
	"crypto/sha256"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"syscall"
)

type Config struct {
	Instance  string              `json:"-"`
	State     string              `json:"state_dir"`
	Core      string              `json:"hc_bin"`
	Socket    string              `json:"hc_socket"`
	Git       string              `json:"git_bin"`
	Profiles  map[string][]string `json:"agent_profiles"`
	TokenFile string              `json:"token_file"`
	Token     string              `json:"-"`
}

func Path(s string) string {
	if strings.HasPrefix(s, "~/") {
		return filepath.Join(os.Getenv("HOME"), s[2:])
	}
	return s
}

func Private(path string, dir bool) error {
	f, err := os.Lstat(path)
	if err != nil {
		return err
	}
	if f.Sys().(*syscall.Stat_t).Uid != uint32(os.Getuid()) || f.Mode().Perm()&0077 != 0 || f.IsDir() != dir || (!dir && !f.Mode().IsRegular()) {
		return errors.New("use a private state directory (0700) and token file (0600) owned by this account")
	}
	return nil
}

func Load(config string) (Config, error) {
	var c Config
	home, err := os.UserHomeDir()
	if err != nil {
		return c, err
	}
	c.State = filepath.Join(home, ".local/state/rex-web-ade/host")
	if config != "" {
		f, err := os.Open(Path(config))
		if err != nil {
			return c, err
		}
		defer f.Close()
		dec := json.NewDecoder(f)
		dec.DisallowUnknownFields()
		if err = dec.Decode(&c); err != nil {
			return c, err
		}
		if dec.Decode(new(any)) != io.EOF {
			return c, errors.New("invalid host configuration")
		}
	}
	if config != "" {
		base, err := filepath.Abs(filepath.Dir(Path(config)))
		if err != nil {
			return c, err
		}
		resolve := func(path string) string {
			if path == "" || filepath.IsAbs(Path(path)) {
				return Path(path)
			}
			return filepath.Join(base, path)
		}
		c.State = resolve(c.State)
		c.Socket = resolve(c.Socket)
		c.TokenFile = resolve(c.TokenFile)
		c.Core = resolve(c.Core)
		for _, argv := range c.Profiles {
			if len(argv) > 0 && strings.Contains(argv[0], "/") {
				argv[0] = resolve(argv[0])
			}
		}
	}
	if c.State == "" {
		return c, errors.New("empty state directory")
	}
	c.State, err = filepath.Abs(Path(c.State))
	if err != nil {
		return c, err
	}
	if c.Git != "" {
		f, e := os.Stat(c.Git)
		if e != nil || !filepath.IsAbs(c.Git) || !f.Mode().IsRegular() || f.Mode().Perm()&0111 == 0 {
			return c, errors.New("git_bin must be an absolute path to an executable")
		}
	} else {
		c.Git = "git"
	}
	if c.Socket != "" {
		c.Socket, err = filepath.Abs(Path(c.Socket))
		if err != nil {
			return c, err
		}
	}
	if c.Core != "" {
		c.Core, err = filepath.Abs(Path(c.Core))
		if err != nil {
			return c, err
		}
	}
	if c.TokenFile != "" {
		path := Path(c.TokenFile)
		if err = Private(path, false); err != nil {
			return c, err
		}
		data, err := os.ReadFile(path)
		if err != nil {
			return c, err
		}
		token := strings.TrimSpace(string(data))
		if !regexp.MustCompile("^[a-zA-Z0-9_-]{32,256}$").MatchString(token) {
			return c, errors.New("invalid token")
		}
		c.Token = "Bearer " + token
	}
	return c, nil
}
func (c Config) SocketPath(name string) string { return filepath.Join(c.State, name+".sock") }
func (c Config) CoreEnv() []string {
	env := []string{}
	for _, s := range os.Environ() {
		if !strings.HasPrefix(s, "HC_") {
			env = append(env, s)
		}
	}
	digest := sha256.Sum256([]byte(c.State))
	return append(env, fmt.Sprintf("HC_SESSION=ade-%x", digest[:8]), "HC_SOCKET="+c.SocketPath("hc"))
}
