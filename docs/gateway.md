# Standalone Portico gateway

[Setup and configuration](setup.md) · [Execution host](host.md) · [Architecture](architecture.md)

The Linux gateway serves the embedded UI and coordinates work across execution hosts. The gateway machine needs no checkout, Python, Node or Go at runtime. Use the account that owns the workspace. A gateway restart ends browser logins and interrupts active requests. The [execution host](host.md) and its terminal core run independently.

## Get the executable

On a prepared build machine, run `mise run web-bundle`. Transfer the executable and matching checksum from `dist/` through a trusted channel. Use `portico-linux-arm64` for aarch64 or `portico-linux-amd64` for x86-64. These examples use ARM64. Stop if the checksum fails.

```sh
sha256sum -c portico-linux-arm64.sha256
chmod 700 portico-linux-arm64
./portico-linux-arm64 version
```

For a foreground run, use `./portico-linux-arm64 serve` from the directory containing `config.json`. To select a file explicitly, use `serve --config /path/to/config.json`. The default loopback address is [127.0.0.1:17835](http://127.0.0.1:17835). Use `./portico-linux-arm64 login` from another terminal to obtain a single-use code valid for five minutes. The login socket belongs to the Linux account across all checkouts.

## Install a managed gateway

If you already run a source service, follow [the migration steps](#move-from-a-source-service) first. Stop any foreground gateway before installing. The managed gateway uses `~/.config/portico/config.json`. Put your [settings](setup.md#configuration) there before installation if you need non-default hosts, ports or proxy access. The installer creates an empty JSON object if the file is absent.

```sh
./portico-linux-arm64 install
systemctl --user status portico.service
~/.local/bin/portico login
~/.local/bin/portico doctor --config "$HOME/.config/portico/config.json"
```

The installer enables and starts a user service. Its unit lives under `${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user/`. Keep the service command and unit unchanged for managed upgrades. Repeating `install` checks a running installation without upgrading it. If the gateway must run after logout, check the account's systemd lingering settings. After editing the configuration, use `systemctl --user restart portico.service` and sign in again.

## Move from a source service

The installer refuses to replace a custom service, a unit with drop-ins, or an unrelated `~/.local/bin/portico`. The Python service and the checkout-based Go service both count as custom. Keep your original checkout, matching executable or Python environment and configuration for recovery.

1. Save file edits, unsent drafts and important output, and let transfers finish. Check `systemctl --user cat portico.service` locally to find the actual working directory, unit and overrides. Keep private settings out of shared logs.
2. Copy the checkout's `config.json`, if present, to `~/.config/portico/config.json` with mode 0600. Create the parent directory with mode 0700 if needed. Reconcile existing files manually. Resolve relative paths against the original working directory and use absolute paths for the new service. Keep the same public origin, port and host IDs.
3. Stop and disable the old gateway with `systemctl --user disable --now portico.service`. Back up the complete `~/.local/state/portico/standalone/` directory privately, including the registry, paired credentials, identities, tasks, layouts and password verifier. Keep this directory in place. For older state roots follow [the Portico migration guide](setup.md#move-an-existing-installation-to-portico) first.
4. Move your old user unit and any drop-ins to a private backup outside systemd's unit search path. Run `systemctl --user daemon-reload`. If an administrator controls the unit, arrange the change with them.
5. Follow [the managed installation steps](#install-a-managed-gateway). Reload browser tabs, sign in and check saved hosts, tasks and open terminals before retrying interrupted actions. Never launch a second copy of an operation whose result is unknown.

For recovery after the **first** migration there is no previous managed release. Disable and stop the managed unit, move it and the managed command symlink aside, and restore the original unit and checkout. Restore matching state from backup only if necessary while all gateways are stopped. Back up any newer work first. Run `systemctl --user daemon-reload` and `systemctl --user enable --now portico.service`.

## Update and roll back

Save work as for a restart. Verify the new download as above, then run **update from that new executable**.

```sh
./portico-linux-arm64 update
~/.local/bin/portico version
~/.local/bin/portico login
```

Managed executables live under `~/.local/share/portico/` in digest-named directories. The installer checks the selected release, loaded service and running process. It switches the `current` link, restarts the service and verifies the executable, login socket and local UI. Offline remote hosts can be diagnosed separately with `doctor`. Failed activation attempts to restore the prior executable. Inspect `systemctl --user status portico.service` if recovery also fails.

After a successful update, use `~/.local/bin/portico rollback` to activate the verified previous release. Rollback also works with an inactive or failed managed unit. It changes only the executable. Configuration, gateway state, execution servers and reverse proxies keep their own lifecycles.
