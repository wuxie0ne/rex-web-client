// Portico is the standalone browser gateway. The execution host runs
// independently so gateway upgrades do not own terminal lifetime.
package main

import (
	"context"
	"embed"
	"errors"
	"flag"
	"fmt"
	"io/fs"
	"os"
	"os/signal"
	"path/filepath"
	"syscall"

	"ade/server/internal/web"
	"ade/server/internal/webassets"
	"ade/server/internal/webdeploy"
)

//go:embed all:public
var assets embed.FS
var version = "dev"

func main() {
	if err := run(os.Args[1:]); err != nil {
		fmt.Fprintln(os.Stderr, "portico:", err)
		os.Exit(1)
	}
}

func run(args []string) error {
	if len(args) == 0 {
		return errors.New("usage: portico serve | login | doctor | install | update | rollback | version")
	}
	cmd := args[0]
	flags := flag.NewFlagSet(cmd, flag.ContinueOnError)
	var config, dir, login, dev string
	var port int
	switch cmd {
	case "serve", "doctor":
		home, err := os.UserHomeDir()
		if err != nil {
			return err
		}
		flags.StringVar(&config, "config", "", "gateway JSON file")
		flags.StringVar(&dir, "state-dir", filepath.Join(home, ".local/state/portico/standalone"), "private gateway directory")
		if cmd == "serve" {
			flags.IntVar(&port, "port", -1, "loopback port (0 chooses a free port)")
			flags.StringVar(&login, "login-socket", "", "private login socket")
			flags.StringVar(&dev, "assets", "", "development UI source directory")
		}
	case "login":
		flags.StringVar(&login, "login-socket", "", "private login socket")
	case "install", "update", "rollback":
		return webdeploy.Run(cmd, args[1:])
	case "version":
		fmt.Println("Portico", version)
		return nil
	default:
		return errors.New("unknown command")
	}
	if err := flags.Parse(args[1:]); err != nil {
		if err == flag.ErrHelp {
			return nil
		}
		return err
	}
	if flags.NArg() != 0 {
		return errors.New("unexpected arguments")
	}
	if cmd == "login" {
		code, err := web.LoginCode(login)
		if err != nil {
			return err
		}
		fmt.Println(code)
		return nil
	}
	implicit := config == ""
	if implicit {
		config = "config.json"
		if _, err := os.Stat(config); os.IsNotExist(err) && cmd == "doctor" {
			home, _ := os.UserHomeDir()
			config = filepath.Join(home, ".config/portico/config.json")
		}
	}
	cfg, err := web.ReadConfig(config)
	if err != nil && !(implicit && os.IsNotExist(err)) {
		return err
	}
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()
	if cmd == "doctor" {
		return cfg.Doctor(ctx, dir, os.Stdout)
	}
	if port < -1 || port > 65535 {
		return errors.New("invalid port")
	}
	if port >= 0 {
		cfg.Port = port
	}
	public, err := fs.Sub(assets, "public/ui")
	if err != nil {
		return err
	}
	var source fs.FS
	if dev != "" {
		source = os.DirFS(dev)
	}
	ui, err := webassets.New(public, source)
	if err != nil {
		return err
	}
	return cfg.Serve(ctx, dir, login, ui, os.Stdout)
}
