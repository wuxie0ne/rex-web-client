// Package webdeploy manages the gateway independently of all execution hosts.
package webdeploy

import (
	"errors"
	"fmt"
	"net/http"
	"os"
	"path/filepath"
	"strings"
	"time"

	"ade/server/internal/userservice"
	"ade/server/internal/web"
)

const unit = `[Unit]
Description=Portico managed web gateway

[Service]
WorkingDirectory=%h/.config/portico
ExecStart=%h/.local/bin/portico serve --config %h/.config/portico/config.json
Restart=on-failure
RestartSec=5
UMask=0077
NoNewPrivileges=yes

[Install]
WantedBy=default.target
`

func Run(action string, args []string) error {
	if len(args) != 0 || (action != "install" && action != "update" && action != "rollback") {
		return errors.New("usage: portico install | update | rollback")
	}
	i, err := userservice.Open("portico", unit)
	if err != nil {
		return err
	}
	defer i.Close()
	config := filepath.Join(os.Getenv("HOME"), ".config/portico/config.json")
	if err := manage(i, action, config, probe); err != nil {
		return err
	}
	fmt.Println("Portico gateway ready. Run ~/.local/bin/portico login to sign in.")
	return nil
}

func initConfig(path string) error {
	if err := os.MkdirAll(filepath.Dir(path), 0700); err != nil {
		return err
	}
	f, err := os.OpenFile(path, os.O_CREATE|os.O_EXCL|os.O_WRONLY, 0600)
	if os.IsExist(err) {
		return nil
	}
	if err != nil {
		return err
	}
	_, err = f.WriteString("{}\n")
	return errors.Join(err, f.Sync(), f.Close())
}

// An offline remote host must not prevent a gateway upgrade. Verify the
// local process, login socket and embedded UI independently of the fleet.
func probe(pid int, selected string, cfg web.Config) error {
	if err := userservice.VerifyProcess(selected, pid); err != nil {
		return err
	}
	if err := web.CheckLoginBroker(pid); err != nil {
		return err
	}
	client := http.Client{Timeout: 2 * time.Second, Transport: &http.Transport{DisableKeepAlives: true},
		CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}
	origin := strings.TrimSuffix(fmt.Sprintf("http://127.0.0.1:%d", cfg.Port), ":80")
	res, err := client.Get(origin + "/")
	if err != nil {
		return err
	}
	defer res.Body.Close()
	if res.StatusCode != 200 || !strings.HasPrefix(res.Header.Get("Content-Type"), "text/html") {
		return errors.New("managed gateway did not serve the web UI")
	}
	return nil
}

func manage(i *userservice.Manager, action, config string, check func(int, string, web.Config) error) error {
	old, err := i.Selected(action)
	if err != nil {
		return err
	}
	if old == "" {
		if err = initConfig(config); err != nil {
			return err
		}
	}
	cfg, err := web.ReadConfig(config)
	if err != nil {
		return err
	}
	i.Probe = func() error {
		pid, err := i.PID()
		if err != nil {
			return err
		}
		if pid == 0 {
			return errors.New("managed gateway is stopped")
		}
		return check(pid, i.Current(), cfg)
	}
	if old == "" {
		return i.Install()
	}
	pid, err := i.PID()
	if err != nil {
		return err
	}
	if pid == 0 {
		if action != "rollback" {
			return errors.New("managed gateway is stopped; start it or use rollback")
		}
	} else if err = check(pid, i.Current(), cfg); err != nil {
		return err
	}
	if action == "install" {
		return nil
	}
	next, err := i.Next(action)
	if err != nil {
		return err
	}
	return i.Activate(old, next)
}
