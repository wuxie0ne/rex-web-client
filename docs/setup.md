# Setup and remote access

[Home](../README.md) · [User guide](guide.md) · [Testing](testing.md)

## Start locally

Use the [quick start](../README.md#quick-start) on Linux x86-64 or ARM64. The gateway serves the browser and stores the workspace. A Go execution server on each machine owns the terminals, files, Git operations and managed agents. Both components can run on one machine. Remote execution machines need only the [server distribution](host.md) and the tools that will run there.

Review [mise.toml](../mise.toml) before trusting the checkout. It pins the build tools, including Go, Python, Node and uv.

```sh
mise trust ./mise.toml
mise install
mise run setup
mise run ade-setup
mise run web-build
```

Each Linux user has one ADE login socket across all checkouts, even when their HTTP ports differ. To load gateway changes, press Ctrl+C in the original gateway terminal and start it again from the updated checkout. Use `ss -xlpn | grep "portico-code-$(id -u)-ade-web"` to find the process and `ps -p PID -o tty,args` to identify its terminal. The socket disappears when the process exits.

Run `mise run ade-host` on the execution machine. In a separate terminal on the gateway, run `mise run ade-web`. From another terminal in the same checkout, use `mise run ade-web-login` and sign in at [127.0.0.1:17835](http://127.0.0.1:17835) within five minutes. Run `mise run ade-doctor` on the gateway to check the configured hosts.

**Use one trusted account.** A signed-in browser can run commands, terminate programs, approve agent actions and permanently delete files as the account on each connected machine. The page input lock only prevents accidental terminal input. Keep the gateway on loopback or behind a private HTTPS proxy.

To open the workspace from another device, give the [Web gateway a private HTTPS address](#private-https-for-ade-web). To run terminals and agents on another machine, [connect its ADE host over HTTPS](host.md#connect-a-remote-host-over-https). These are separate addresses. Adding an execution host leaves the browser address unchanged.

After updating the gateway, refresh old pages before working on a two-commit comparison. An older page can still use ordinary layouts and tasks. It cannot synchronize a workspace that contains a fixed comparison or see fixed comparisons in task references. Keep any unsent drafts before refreshing.

### Private HTTPS for ade-web

The independent gateway accepts one optional HTTPS address alongside loopback. Use a private reverse proxy that preserves `Host` (including the port) and `Origin` and supports WebSocket upgrades. For example, run [Tailscale Serve](https://tailscale.com/docs/features/tailscale-serve) on the gateway computer and keep it running.

```sh
tailscale serve --https=9443 http://127.0.0.1:17835
```

In this checkout's [`config.json`](#configuration), add `"ade_web_origin": "https://devbox.example.ts.net:9443"` to the existing object. Replace the example with the HTTPS address printed by Serve. Include the public port and use a lowercase DNS name without a path. A final slash is optional. Reserve this address for the independent gateway to keep browser drafts and preferences private to this gateway.

Restart only `mise run ade-web`, get a fresh code with `mise run ade-web-login` and open the HTTPS address. Loopback and HTTPS share the same workspace and require separate sign-ins. If the home page returns **403**, check the hostname and port in `ade_web_origin` and the `Host` header sent by the proxy. Remove the field and restart the gateway to return to loopback-only access.

## Configuration

Portico reads `config.json` from the working directory. If it is missing, the foreground gateway uses built-in defaults. The [managed gateway](gateway.md) uses `~/.config/portico/config.json`. See [config.example.json](../config.example.json) for a minimal configuration. Copy the example before editing, keep your configuration out of Git and restart the Web service after changes.

| Field | When to set it | Meaning |
| --- | --- | --- |
| `ade_web_port` | Optional | Loopback port, default `17835`. Changing it changes browser storage and requires a fresh login. |
| `ade_web_origin` | Optional | One extra [private HTTPS browser address](#private-https-for-ade-web). |
| `ade_pair_targets` | Optional | Allowed private HTTPS origins for new pairings. The default checks Tailscale peers on port 8443. An explicit list replaces that policy. An empty list disables new invitations. |
| `ade_hosts` | Optional | Fixed IDs mapped to Unix sockets or private HTTPS endpoints and token files. A nonempty map replaces automatic Studio discovery. |

The gateway stores state in `~/.local/state/portico/standalone/`. Preserve `machines.json`, `paired/`, `identities/`, `workspaces.json`, `tasks.json` and `password.json` together. Keep backups private. Stop the gateway before restoring a backup. A host ID identifies targets in tasks and layouts, so preserve it when updating a connection.

Fixed commit comparisons require Git 2.41 or later on the execution host. Older Git versions still support ordinary working-tree changes. Check the [server guide](host.md) before upgrading the server and refresh browsers after updating the gateway.

## Move an existing installation to Portico

The default state root is now `~/.local/state/portico`. Neither component looks for old paths. The terminal core derives its session name from the host path, so a move requires downtime. Upgrade each machine separately.

1. Save drafts and terminal work, finish agent conversations and stop the gateway. Back up both state directories privately. For a managed Go host using the old default, run the old `~/.local/bin/ade-server uninstall` before switching binaries. This retains the host state. Otherwise stop the foreground host. Shut down the corresponding terminal core.
2. Move `~/.local/state/rex-web-ade` to `~/.local/state/portico` as one directory. If both exist, stop and reconcile them first. Never overwrite an identity or combine registries. Update explicit paths in host configuration, gateway settings and service units.
3. Install the new [host binary](host.md) or start the updated foreground host. If this host owns the private Tailscale Serve route on 8443, update it with `sudo tailscale serve --bg --https=8443 "unix:$HOME/.local/state/portico/host/remote.sock"`. Update any custom proxy to the new socket.
4. Verify the host with `~/.local/bin/ade-server doctor --remote` for a managed installation. Start the updated gateway and check each saved connection with **Test**. If recovery is necessary, stop the new processes and restore the matching binaries, state and proxy configuration together.

## Run as a user service

For a standalone executable, follow the [managed gateway guide](gateway.md). For a checkout service, run `mise run web-build` after each update. The resulting `dist/portico` includes the UI. Use `mise run serve` for development when editing existing public files.

**Upgrading a Python checkout service.** Keep the old checkout revision, unit, configuration and environment for recovery. Build the new gateway first. Save drafts and finish transfers. Stop only `portico.service`, then privately back up `~/.local/state/portico/standalone/` and leave its contents in place. Keep the same working directory, origin, port and host IDs. Replace the Python command in the service with the absolute path to `dist/portico serve` as shown below, preserving any overrides. A temporary `server.py` launcher can also start the built binary from the prior unit. Remove the launcher once checkout services have migrated. After restarting, refresh tabs, sign in and verify the existing hosts, tasks and terminals. For recovery, stop the gateway and restore the prior checkout and service. Preserve newer work before restoring state.

The sample unit starts the Web gateway. Stop its foreground instance first. Adjust `WorkingDirectory` and `ExecStart` in [portico.service](../deploy/portico.service) to match your installation. Copy the unit to `~/.config/systemd/user/` and run the following commands.

```sh
systemctl --user daemon-reload
systemctl --user enable --now portico.service
mise run ade-web-login
```

The service user can generate a one-time login code valid for five minutes. Restarting Portico requires a new login. Stop and disable the service with `systemctl --user disable --now portico.service`.

## Sign-in and recovery

Sign in with a one-time code, then open **Settings → Login password**. Choose 15–128 printable characters. After setup, the same login field accepts either the password or a one-time code.

To change the password, enter the current password or an unused code. If you are signed out and forgot the password, use two different codes, one to sign in and another to authorize the change. In service mode, run `mise run ade-web-login` for each.

The state directory's `password.json` contains a salt and a scrypt verifier. Saving a password invalidates other logins and unused codes while keeping the current login. Five failed password checks in 60 seconds temporarily limit further password attempts. One-time codes remain available.

By default, terminals become read-only after 15 minutes of inactivity and the service revokes the browser login after 60 minutes. Adjust [automatic locking](guide.md#automatic-locking) under **Settings → Security**. Restart Portico and refresh open pages after upgrading so the service and browsers use the same timeout protocol.

**Settings → Sign out** disconnects terminals and uploads sharing that browser login. Other independent logins and running programs continue. Save drafts before signing out. If a login expires, signing in again on the same page can recover in-memory drafts and check for conflicts. Reloading, closing the page or explicitly signing out discards drafts. After an interrupted transfer, refresh to check whether the host had already committed it.

## Add a host

Open **Settings → Hosts → Add ADE host**. Paste the one-use invitation from the [remote server](host.md), check the address and select **Verify and add**. A successful pairing makes the host available immediately. Use **Test** on its card to diagnose a later failure.

### Host appearance

Select a host icon to preview a color and symbol, then save or cancel. Portico assigns unused colors first from a palette of 18. You can reuse colors manually. Existing hosts without styles receive defaults in saved order. Changes apply to the session list, pane titles and Overview. Refresh other devices to see them.
