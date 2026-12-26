// Package deploy manages one execution account's installation. Serving the API
// needs neither Tailscale nor a systemd user manager.
package deploy

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net"
	"net/http"
	"net/url"
	"os"
	"os/exec"
	"slices"
	"strings"
	"time"

	"ade/server/internal/access"
	"ade/server/internal/host"
)

func Request(c host.Config, remote bool, path string, body, output any) error {
	socket := "host"
	if remote {
		socket = "remote"
	}
	client := http.Client{CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }, Timeout: 6 * time.Second, Transport: &http.Transport{DisableKeepAlives: true, DialContext: func(ctx context.Context, _, _ string) (net.Conn, error) {
		var d net.Dialer
		return d.DialContext(ctx, "unix", c.SocketPath(socket))
	}}}
	method := "GET"
	var payload io.Reader
	if body != nil {
		method = "POST"
		data, err := json.Marshal(body)
		if err != nil {
			return err
		}
		payload = bytes.NewReader(data)
	}
	req, err := http.NewRequest(method, "http://localhost/v1/"+path, payload)
	if err != nil {
		return err
	}
	req.Header.Set("Content-Type", "application/json")
	if !remote && c.Token != "" {
		req.Header.Set("Authorization", c.Token)
	}
	resp, err := client.Do(req)
	if err != nil {
		return fmt.Errorf("cannot reach %s listener: %w", socket, err)
	}
	defer resp.Body.Close()
	if remote {
		if resp.StatusCode != 401 {
			return errors.New("remote listener did not reject anonymous access")
		}
		return nil
	}
	if resp.StatusCode != 200 {
		return fmt.Errorf("%s: HTTP %d", path, resp.StatusCode)
	}
	return json.NewDecoder(io.LimitReader(resp.Body, 8<<20)).Decode(output)
}

func tailscaleStatus(v any, args ...string) error {
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	out, err := exec.CommandContext(ctx, "tailscale", append(args, "status", "--json")...).Output()
	if err != nil {
		return errors.New("check Tailscale login and installation, or specify --url for a private proxy")
	}
	return json.Unmarshal(out, v)
}

type serveConfig struct {
	TCP map[string]struct{ HTTPS bool }
	Web map[string]struct {
		Handlers map[string]struct{ Proxy string }
	}
	AllowFunnel map[string]bool
	Foreground  map[string]serveConfig
}

func (s serveConfig) needed(authority, target string) (bool, error) {
	conflict := errors.New("port 8443 already in use by Serve or Funnel; use a private proxy and --url")
	for _, child := range s.Foreground {
		if ok, e := child.needed(authority, target); !ok || e != nil {
			return false, conflict
		}
	}
	for addr, on := range s.AllowFunnel {
		if on && strings.HasSuffix(addr, ":8443") {
			return false, conflict
		}
	}
	listener, used := s.TCP["8443"]
	for addr := range s.Web {
		if strings.HasSuffix(addr, ":8443") {
			if addr != authority {
				return false, conflict
			}
			used = true
		}
	}
	if !used {
		return true, nil
	}
	handlers := s.Web[authority].Handlers
	if listener.HTTPS && len(handlers) == 1 && handlers["/"].Proxy == target {
		return false, nil
	}
	return false, conflict
}

func Tailnet(c host.Config) (string, error) {
	var status struct {
		BackendState string
		Self         struct{ DNSName string }
		CertDomains  []string
	}
	if err := tailscaleStatus(&status); err != nil {
		return "", err
	}
	name := strings.ToLower(strings.TrimSuffix(status.Self.DNSName, "."))
	if status.BackendState != "Running" || !strings.HasSuffix(name, ".ts.net") || !slices.Contains(status.CertDomains, name) {
		return "", errors.New("sign in and enable HTTPS certificates for this Tailscale device")
	}
	origin, err := access.Origin("https://" + name + ":8443")
	if err != nil {
		return "", err
	}
	u, _ := url.Parse(origin)
	var config serveConfig
	if err = tailscaleStatus(&config, "serve"); err != nil {
		return "", err
	}
	target := "unix:" + c.SocketPath("remote")
	needed, err := config.needed(u.Host, target)
	if err != nil {
		return "", err
	}
	if needed {
		cmd := exec.Command("sudo", "tailscale", "serve", "--bg", "--https=8443", target)
		cmd.Stdin = os.Stdin
		cmd.Stdout = os.Stdout
		cmd.Stderr = os.Stderr
		if err = cmd.Run(); err != nil {
			return "", err
		}
	}
	return origin, nil
}
func Pair(c host.Config, tail bool, origin string) error {
	if os.Getuid() == 0 {
		return errors.New("pair as the execution account, not root")
	}
	if err := host.Private(c.State, true); err != nil {
		return err
	}
	var info host.Info
	if err := Request(c, false, "info", nil, &info); err != nil {
		return err
	}
	if info.Protocol != host.Protocol {
		return errors.New("unsupported server protocol")
	}
	if tail == (origin != "") {
		return errors.New("choose exactly one of --tailscale or --url")
	}
	if err := Request(c, true, "info", nil, nil); err != nil {
		return err
	}
	var err error
	if tail {
		origin, err = Tailnet(c)
	} else {
		origin, err = access.Origin(origin)
	}
	if err != nil {
		return err
	}
	var reply struct{ Code string }
	if err = Request(c, false, "pair/admin", map[string]string{"origin": origin}, &reply); err != nil {
		return err
	}
	fmt.Println("Paste this private invitation into Settings → Hosts within 5 minutes.")
	fmt.Println(origin, reply.Code)
	return nil
}
