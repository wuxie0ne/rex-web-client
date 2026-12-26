# Install and update the Portico gateway

[Documentation](README.md) · [Source setup](setup.md) · [Execution hosts](host.md) · [Sign-in and recovery](setup.md#sign-in-and-recovery)

The Linux gateway serves the embedded UI and stores workspace data under the account running it. A standalone installation needs no checkout or language toolchain. To run terminals on the same computer, also [install an execution host](host.md#install-an-execution-host) as the same user.

| Task | Use |
| --- | --- |
| First install | [Get the executable](#get-the-executable), then [install the service](#install-a-managed-gateway) |
| Replace a checkout service | [Move from a source service](#move-from-a-source-service) |
| Upgrade an existing managed service | [Update and roll back](#update-and-roll-back) |
| Connect another device | [Private HTTPS for the browser](setup.md#private-https-for-ade-web) |

## Get the executable

On the build machine, [prepare the checkout](setup.md#prepare-the-checkout) and run `mise run web-bundle`. Transfer the executable and matching checksum from `dist/` through a trusted channel. Run `uname -m` on the gateway machine to select the pair.

| Gateway architecture | Executable |
| --- | --- |
| `x86_64` | `portico-linux-amd64` |
| `aarch64` | `portico-linux-arm64` |

Run the following in the download directory. Substitute `arm64` throughout on ARM64. Stop if verification fails.

```sh
sha256sum -c portico-linux-amd64.sha256
chmod 700 portico-linux-amd64
./portico-linux-amd64 version
```

To run without systemd, use `./portico-linux-amd64 serve` in the directory containing `config.json` or pass `serve --config /path/to/config.json`. In a second terminal, run `./portico-linux-amd64 login` to sign in. Stop this foreground instance before installing a managed service.

## Install a managed gateway

Use the account that owns the workspace and a running systemd user manager. If you already run a checkout service, [move it first](#move-from-a-source-service). The installer uses `~/.config/portico/config.json` and creates an empty JSON object if the file is absent. Set up [non-default hosts, ports and proxy access](setup.md#configuration) there before installation.

```sh
./portico-linux-amd64 install
systemctl --user status portico.service
~/.local/bin/portico login
```

Open [http://127.0.0.1:17835](http://127.0.0.1:17835) on the gateway machine, adjusting the port if configured. Enter the one-use code within five minutes. If the gateway must run after logout, check systemd lingering for this account.

The installer enables and starts `portico.service` under `${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user/`. Keep the unit and command symlink unchanged for managed upgrades. Repeating `install` checks a running installation without changing its version.

### Check and restart the service

- **Browser unavailable.** Inspect `systemctl --user status portico.service`. Check the local loopback URL before checking the HTTPS proxy. For a login socket conflict, [locate the existing gateway](setup.md#sign-in-and-recovery).
- **Execution host unavailable.** Run `~/.local/bin/portico doctor --config "$HOME/.config/portico/config.json"` to check each enabled connection and its terminal core. For a single host, choose **Test** in **Settings → Hosts**. A local gateway without a running local host may report Studio as unavailable even when remote connections work.
- **Configuration changed.** Save drafts and edits and finish transfers. Run `systemctl --user restart portico.service`. A gateway restart ends browser logins and interrupts active requests. Execution hosts and their terminals continue independently. Reload the page and request a new code with `~/.local/bin/portico login`.

## Move from a source service

The installer leaves custom units, drop-ins and unrelated command symlinks untouched. Keep the same Linux account, browser origin, port and host IDs to preserve access to your workspace.

1. Inspect `systemctl --user cat portico.service` locally. Copy the checkout configuration to `~/.config/portico/config.json` with mode 0600. Use absolute paths for resources that depend on the original working directory. Reconcile an existing configuration before replacing it.
2. Save drafts and finish transfers. Stop the foreground gateway or user service. Disable a persistent checkout unit and move it and its drop-ins out of systemd's unit search path. Run `systemctl --user daemon-reload`. A transient unit disappears after it stops.
3. Keep `~/.local/state/portico/standalone/` in place. Follow the [installation steps](#install-a-managed-gateway), reload the page and sign in. Check saved hosts, tasks and open terminals before retrying an interrupted operation.

## Update and roll back

Save edits and drafts and finish transfers. [Verify the new executable](#get-the-executable). Run **update from that new executable** on the gateway machine.

```sh
./portico-linux-amd64 update
~/.local/bin/portico version
~/.local/bin/portico login
```

Reload all open browser tabs and sign in again. Check that the UI loads and that your workspace can still reach its hosts. The installer checks the local service independently of remote host availability.

Managed executables live under `~/.local/share/portico/` in digest-named directories. The installer checks the selected release, loaded service and running process. It switches the `current` link, restarts the service and verifies the executable, login socket and local UI. If activation fails, it attempts to restore the previous executable. Inspect the [service status](#check-and-restart-the-service) if recovery also fails.

After a successful update, run `~/.local/bin/portico rollback` to activate the verified previous release. Rollback also works with an inactive or failed managed unit. It changes only the executable. Configuration, [gateway state](host.md#lifecycle-and-recovery), execution hosts and reverse proxies have separate lifecycles.
