# Setup and remote access

[Home](../README.md) · [User guide](guide.md) · [Testing](testing.md)

## Start locally

To start without Rex, use the [independent quick start](../README.md#start-without-rex). To use an existing Rex installation alongside independent hosts, follow the steps below through `mise run setup` and continue with the [ADE preview](#ade-preview). The standard `doctor` command checks the standard profile's hosts.

For the standard Rex profile, use a Linux host with [mise](https://mise.jdx.dev/) and the official Rex Server running under your account. The Rex adapter requires API revision 31. Check out the project, review [mise.toml](../mise.toml) and run these commands from its root as the same user.

```sh
mise trust ./mise.toml
mise install
mise run setup
mise run doctor
mise run serve
```

Open [http://127.0.0.1:17832](http://127.0.0.1:17832) and enter a one-time code printed by the server. The first launch connects only to the local Rex Server. The host name comes from the OS and the default socket is `/run/user/<uid>/rex/server.sock`.

**Use a single trusted account.** A signed-in user can run commands, terminate sessions and access files available to the connected OS accounts, including sensitive configuration. Read-only mode prevents accidental terminal input. It does not restrict file access. Never share login codes or expose the service directly to the internet.

### ADE preview

Choose a gateway in the `feature/ade` checkout. For independent hosts, [start the execution host](host.md#install-an-execution-host) first. Keep the gateway running and request a one-use code in another terminal in the same checkout. Sign in within five minutes. Ctrl+C stops the foreground gateway. Restarting requires a fresh code.

| Gateway | Default address | Login | Hosts |
| --- | --- | --- | --- |
| `mise run ade-web` | [127.0.0.1:17835](http://127.0.0.1:17835) | `mise run ade-web-login` | Independent hosts only. Defaults to Studio, including when the host is temporarily offline. |
| `mise run ade` | [127.0.0.1:17834](http://127.0.0.1:17834) | `mise run ade-login` | Rex hosts and any configured independent hosts. Detects Studio at startup if its default socket exists and no independent hosts are listed. |

Run `mise run ade-doctor` to check independent hosts without contacting Rex. Use `mise exec -- python doctor.py --ade` for the mixed preview. Both checks use the same configuration and host registry as their gateway and can run while it is stopped.

To change the independent gateway's port, set `"ade_web_port": 8084` in `config.json` and restart `mise run ade-web`. Choose a port separate from your other profiles. Save any unsent drafts first. The new loopback address has separate browser storage and requires a fresh login. If you use a reverse proxy, update its upstream port too.

Each preview listens on `127.0.0.1` and ignores the standard profile's `origin`, `port` and `REX_WEB_STATE_DIR`. The mixed preview stores host labels, layouts, tasks and an optional password under `~/.local/state/rex-web-ade`. The independent preview uses its own `standalone/` subdirectory. Each has a separate login socket. Profiles that point to the same host can affect the same terminals and files. Use a separate terminal or [create a worktree](guide.md#manage-development-tasks) for experiments.

To open the workspace from another device, give the [Web gateway a private HTTPS address](#private-https-for-ade-web). To run terminals and agents on another machine, [connect its ADE host over HTTPS](host.md#connect-a-remote-host-over-https). These are separate addresses. Adding an execution host leaves the browser address unchanged.

After updating the gateway, refresh old pages before working on a two-commit comparison. An older page can still use ordinary layouts and tasks. It cannot synchronize a workspace that contains a fixed comparison or see fixed comparisons in task references. Keep any unsent drafts before refreshing.

### Private HTTPS for ade-web

The independent gateway accepts one optional HTTPS address alongside loopback. Use a private reverse proxy that preserves `Host` (including the port) and `Origin` and supports WebSocket upgrades. For example, run [Tailscale Serve](https://tailscale.com/docs/features/tailscale-serve) on the gateway computer and keep it running.

```sh
tailscale serve --https=9443 http://127.0.0.1:17835
```

In this checkout's [`config.json`](#configuration), add `"ade_web_origin": "https://devbox.example.ts.net:9443"` to the existing object. Replace the example with the HTTPS address printed by Serve. Include the public port and use a lowercase DNS name without a path. A final slash is optional. Reserve this address for the independent gateway to keep browser drafts and preferences separate from other profiles.

Restart only `mise run ade-web`, get a fresh code with `mise run ade-web-login` and open the HTTPS address. Loopback and HTTPS share the same workspace and require separate sign-ins. If the home page returns **403**, check the hostname and port in `ade_web_origin` and the `Host` header sent by the proxy. Remove the field and restart the gateway to return to loopback-only access.

## Configuration

Rex Web reads `config.json` from the working directory. If it is missing, Rex Web uses [config.example.json](../config.example.json). The two files are never merged. Copy the example before editing, keep your configuration out of Git and restart the Web service after changes.

| Field | When to set it | Meaning |
| --- | --- | --- |
| `port` | Required | Port on `127.0.0.1`, normally `17832` |
| `origin` | Required | Standard profile's exact browser origin including scheme and any nonstandard port, without a path or trailing slash. The external port may differ from `port`. |
| `ade_web_port` | Optional for `ade-web` | Overrides the standalone loopback port (default `17835`). Other profiles ignore it. |
| `ade_web_origin` | Optional for `ade-web` | One extra [private HTTPS browser address](#private-https-for-ade-web). The other profiles ignore it. |
| `https_targets` | For remote Rex servers | Allowed Rex addresses or domain patterns. Omit or use `[]` to disallow remote Rex connections. |
| `rex_actions` | Optional on official Rex hosts | [Allow named Lua actions](#allow-rex-actions) on the local Rex socket or an exact HTTPS origin. Defaults to none. |
| `local_socket` | For a custom socket | Overrides the local socket derived from the service user's UID. |
| `local_id` | For migration | Defaults to `local`. Keep existing IDs stable so saved hosts and layouts still match. |
| `ade_pair_targets` | To override [ADE pairing](host.md#use-your-own-private-proxy) | New pairings default to known Tailscale peers on port 8443. An explicit list replaces this policy. Use `[]` to stop new pairings. |
| `ade_hosts` | For fixed independent hosts | A map of IDs to local sockets or [remote HTTPS addresses and token files](host.md#operator-managed-connections). Independent and Rex IDs must be distinct. |

Check registered hosts in **Settings → Hosts**. The standard Rex profile uses `~/.local/state/rex-web/machines.json` and respects `REX_WEB_STATE_DIR`. The optional `labels` mapping supplies an initial name for the local Rex host. See [ADE preview](#ade-preview) for the independent and mixed state directories.

Each gateway’s state directory holds `workspaces.json` and `tasks.json`. Back them up with `machines.json` so host IDs and layout references stay together. Stop Rex Web before restoring these files and reload the browsers after restarting. During an upgrade, [initialize the shared layout](guide.md#organize-sessions-in-workspaces) from the browser whose layout you want to keep.

Existing Git panes continue to show uncommitted work. A [task comparison](guide.md#review-a-task) adds `base` to the saved Git view. Comparing two commits also saves `head` and needs Git 2.41 or later on the execution host. Update the gateway and host, then reload all open browsers before creating comparisons or applying presets. An older page can drop an endpoint when it saves the layout. Before downgrading, close comparisons that use unsupported fields and let the layout sync. The task retains its checkout and starting commit.

### Allow Rex actions

The standard and mixed gateways can expose selected [Rex custom actions](https://www.superlogical.com/rex/docs/customize/actions). Start with an existing action whose effects you have checked in the server configuration. Add the field below to your gateway configuration and restart the gateway.

```json
{
  "rex_actions": {
    "local": ["scratch"],
    "https://dev.example.test": ["review_window"]
  }
}
```

`local` refers to the local Rex socket even after changing `local_id`. A remote entry must match the registered HTTPS origin exactly, including any port. The host also needs to be enabled and allowed by `https_targets`. Wildcard access to a host never grants its actions. Independent hosts ignore this field.

Only list actions you trust all signed-in users of this gateway to run. Lua executes with the Rex server account’s privileges, and an administrator can change the script while keeping the same name. Rex Web only offers configured actions without arguments. It does not execute client-side requests returned by those actions. See [Run a Rex action](guide.md#run-a-rex-action).

## Run as a user service

The sample unit starts the standard Rex gateway. Stop its foreground instance first. Adjust `WorkingDirectory` and `ExecStart` in [rex-web.service](../deploy/rex-web.service) to match your installation. Copy the unit to `~/.config/systemd/user/` and run the following commands.

```sh
systemctl --user daemon-reload
systemctl --user enable --now rex-web.service
mise run login-code
```

The service user can generate a one-time login code valid for five minutes. Restarting Rex Web requires a new login. Stop and disable the service with `systemctl --user disable --now rex-web.service`.

## Private HTTPS access

For `mise run ade-web`, use [the independent gateway instructions](#private-https-for-ade-web). For the standard profile, configure an authenticated private HTTPS endpoint that proxies to the local loopback port. Preserve `Host` and `Origin` and allow WebSocket upgrades. Set `origin` to the exact URL the browser uses, including the scheme and any nonstandard port. Restart Rex Web.

For example, a proxy can serve `https://work.example.com:8443/` from `http://127.0.0.1:17832`. Set `origin` to `https://work.example.com:8443` and keep `port` at `17832`. A **403 on the home page** usually means the incoming `Host` differs from the configured browser address. Check the public port, the proxy's host header and the working directory of the running server. After a change, restart Rex Web and open the public URL. Direct requests using the loopback address will now fail the host check.

When two trusted instances share a hostname, use distinct public ports, loopback ports and state directories. Rex Web includes the explicit public port in the login cookie name so signing in or out of one instance leaves the other session intact. [Cookies are shared across ports](https://www.rfc-editor.org/rfc/rfc6265#section-8.5). Use separate hostnames for services with different trust boundaries.

This endpoint serves the browser. A remote Rex HTTPS endpoint connects **Rex Web to another Rex Server**. Configure the two independently.

## Sign-in and recovery

Sign in with a one-time code, then open **Settings → Login password**. Choose 15–128 printable characters. After setup, the same login field accepts either the password or a one-time code.

To change the password, enter the current password or an unused code. If you are signed out and forgot the password, use two different codes, one to sign in and another to authorize the change. In service mode, run `mise run login-code` for each.

The state directory's `password.json` contains a salt and a scrypt verifier. Saving a password invalidates other logins and unused codes while keeping the current login. Five failed password checks in 60 seconds temporarily limit further password attempts. One-time codes remain available.

By default, terminals become read-only after 15 minutes of inactivity and the service revokes the browser login after 60 minutes. Adjust [automatic locking](guide.md#automatic-locking) under **Settings → Security**. Restart Rex Web and refresh open pages after upgrading so the service and browsers use the same timeout protocol.

**Settings → Sign out** disconnects terminals and uploads sharing that browser login. Other independent logins and Rex jobs continue. Save drafts before signing out. If a login expires, signing in again on the same page can recover in-memory drafts and check for conflicts. Reloading, closing the page or explicitly signing out discards drafts. After an interrupted transfer, refresh to check whether the host had already committed it.

## Add a host

On the independent or mixed ADE gateway, use **Settings → Hosts → Add ADE host**. Paste the last line from `mise run ade-remote` on the [execution machine](host.md#connect-a-remote-host-over-https), check the address and select **Verify and add**. Pairing takes effect immediately and preserves the local Studio entry. Each gateway stores its own pairings. Back up its private `paired/` directory with `machines.json`.

On the standard and mixed gateways, the local Rex host uses a Unix socket. Remote Rex hosts connect through HTTPS/WSS. Test latency measures one `server.version` RPC after connecting. It excludes TLS setup, terminal rendering and program echo.

### Rex HTTPS

1. Prepare a [private Rex HTTPS endpoint](https://www.superlogical.com/rex/docs/linux/remote-access) reachable by the Web service account. Restrict access at the endpoint. Joining a private network such as Tailscale does not by itself enable Rex HTTPS. Rex Web does not enroll devices or change network policy.
2. Add trusted addresses or domain patterns to `config.json` and restart Rex Web. Keep your existing `origin` and `port` values. An example for local browser access follows.

```json
{
  "port": 17832,
  "origin": "http://127.0.0.1:17832",
  "https_targets": ["https://rex.example.com", "*.private.example.com"]
}
```

3. In **Settings → Hosts**, enter a specific URL such as `https://build.private.example.com`. Test it, then select **Verify and add**. This checks TLS, revision 31, the server version and the session list. Open a pane to verify the live stream. Run `mise run doctor` to check saved hosts.

Use lowercase DNS names with an optional port. Paths, trailing slashes, queries, credentials, redirects and plain HTTP are rejected. The OS trust store and hostname checks apply. Removing a rule and restarting revokes access to saved hosts that no longer match.

A pattern like `*.private.example.com` implies HTTPS. The asterisk matches a nonempty part of the leftmost label and never crosses a dot. Explicit ports need a separate rule such as `https://*.private.example.com:8443`. A wildcard includes future hosts. Prefer exact names or narrow patterns like `https://rex-*.private.example.com`. Never use a wildcard for `origin`.

### Upgrade from SSH

Save open drafts before restarting. Remove the retired `ssh_targets`, `initial_ssh` and `legacy_tunnel` settings. Rex Web ignores these settings and no longer reads alias configuration, opens forwards or installs a remote helper. If you installed the separate `rex-web-tunnel.service` user unit, retire it after moving any other clients that use it.

Existing HTTPS entries keep their IDs, labels, appearance and enabled state. Extra file bindings are ignored. An alias by itself cannot identify a trusted HTTPS origin, so alias-only hosts are omitted. Add each replacement under **Settings → Hosts**, verify the intended server and account, then reopen its sessions. This does not terminate sessions in Rex. Saved layouts tied to the old host ID cannot follow a new ID automatically.

The original registry stays untouched until the first host edit. When old entries need conversion, Rex Web keeps a recovery copy beside it as `machines.json.before-https` on that edit. To roll back, stop the service, save the current registry separately and restore the recovery copy with the earlier version and configuration.

### Host appearance

Select a host icon to preview a color and symbol, then save or cancel. Rex Web assigns unused colors first from a palette of 18. You can reuse colors manually. Existing hosts without styles receive defaults in saved order. Changes apply to the session list, pane titles and Overview. Refresh other devices to see them.
