package main

import (
	"context"
	"errors"
	"flag"
	"fmt"
	"net/http"
	"os"
	"os/signal"
	"syscall"

	"ade/server/internal/access"
	"ade/server/internal/agent"
	"ade/server/internal/bundle"
	"ade/server/internal/deploy"
	"ade/server/internal/disk"
	"ade/server/internal/host"
	"ade/server/internal/terminal"
)

func register(m *http.ServeMux, c host.Config) (func(), error) {
	t, err := terminal.New(c.State, c.Socket, c.Instance)
	if err != nil {
		return nil, err
	}
	a, err := agent.New(c.State, c.Profiles, c.Git)
	if err != nil {
		t.Close()
		return nil, err
	}
	t.Register(m)
	a.Register(m)
	disk.Register(m, c.Git, t, a)
	return func() { t.Close(); a.Close() }, nil
}
func main() {
	if len(os.Args) == 4 && os.Args[1] == "acp-delegate" {
		agent.Delegate(os.Args[2], os.Args[3])
		return
	}
	if err := run(os.Args[1:]); err != nil {
		fmt.Fprintln(os.Stderr, "ade-server:", err)
		os.Exit(1)
	}
}
func run(args []string) error {
	if len(args) == 0 || args[0] == "--help" {
		fmt.Println("ade-server install | update | rollback | uninstall | serve | pair | devices | revoke | status | doctor | version")
		return nil
	}
	name := args[0]
	if name == "version" || name == "--version" {
		fmt.Println(host.Version)
		return nil
	}
	flags := flag.NewFlagSet(name, flag.ContinueOnError)
	var path, origin string
	var remote, tail bool
	switch name {
	case "install", "update", "rollback", "uninstall":
	case "serve", "pair", "devices", "revoke", "doctor", "status":
		flags.StringVar(&path, "config", "", "host configuration file")
	default:
		return errors.New("unknown command")
	}
	if name == "serve" || name == "doctor" || name == "status" {
		flags.BoolVar(&remote, "remote", false, "enable or check authenticated remote.sock")
	}
	if name == "pair" || name == "install" {
		flags.BoolVar(&tail, "tailscale", false, "configure private Tailscale Serve")
		flags.StringVar(&origin, "url", "", "private HTTPS proxy origin")
	}
	if err := flags.Parse(args[1:]); err != nil {
		return err
	}
	if flags.NArg() != 0 && name != "revoke" {
		return errors.New("unexpected arguments")
	}
	var invalid error
	flags.Visit(func(f *flag.Flag) {
		if (f.Name == "config" || f.Name == "url") && f.Value.String() == "" {
			invalid = fmt.Errorf("empty --%s", f.Name)
		}
	})
	if invalid != nil {
		return invalid
	}
	if tail && origin != "" || (name == "pair" && !tail && origin == "") {
		return errors.New("choose exactly one of --tailscale or --url")
	}
	if origin != "" {
		if _, err := access.Origin(origin); err != nil {
			return err
		}
	}
	config := path
	if config == "" {
		config = deploy.ManagedConfig()
	}
	c, err := host.Load(config)
	if err != nil {
		return err
	}
	switch name {
	case "install", "update", "rollback", "uninstall":
		if (name == "install" || name == "update") && c.Socket == "" && c.Core == "" && !bundle.Embedded() {
			return errors.New("install a distribution build with an embedded core")
		}
		if err = deploy.Install(name, c); err != nil {
			return err
		}
		if name == "install" && (tail || origin != "") {
			return deploy.Pair(c, tail, origin)
		}
		return nil
	case "serve":
		if c.Core == "" && c.Socket == "" {
			if dev := os.Getenv("ADE_HC_BIN"); dev != "" && !bundle.Embedded() {
				c.Core = dev
			} else {
				if err = os.MkdirAll(c.State, 0700); err != nil {
					return err
				}
				if err = host.Private(c.State, true); err != nil {
					return err
				}
				c.Core, err = bundle.Extract(c.State)
				if err != nil {
					return err
				}
			}
		}
		ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
		defer stop()
		return host.Run(ctx, c, remote, register)
	case "pair":
		return deploy.Pair(c, tail, origin)
	case "devices":
		var reply struct{ Devices []string }
		if err := deploy.Request(c, false, "pair/admin", map[string]bool{"list": true}, &reply); err != nil {
			return err
		}
		for _, id := range reply.Devices {
			fmt.Println(id)
		}
	case "revoke":
		if flags.NArg() != 1 {
			return errors.New("specify a device ID or all")
		}
		input := map[string]any{"device": flags.Arg(0)}
		if flags.Arg(0) == "all" {
			input = map[string]any{"revoke": true}
		}
		var result struct{ Revoked bool }
		return deploy.Request(c, false, "pair/admin", input, &result)
	case "status", "doctor":
		var info host.Info
		if err := deploy.Request(c, false, "info", nil, &info); err != nil {
			return err
		}
		fmt.Printf("ADE Server %s · %s · API %d\n", info.Version, info.Arch, info.Protocol)
		if name == "doctor" && path == "" {
			deploy.WarnLinger()
		}
		if name == "doctor" || remote {
			if remote {
				if err := deploy.CheckListeners(c, new(int)); err != nil {
					return err
				}
				fmt.Println("Remote authentication OK")
			}
			var t struct {
				Version   string
				Terminals []any
			}
			if err := deploy.Request(c, false, "terminals", nil, &t); err != nil {
				return err
			}
			fmt.Printf("Core %s · %d terminals\n", t.Version, len(t.Terminals))
		}
	default:
		return errors.New("unknown command")
	}
	return nil
}
