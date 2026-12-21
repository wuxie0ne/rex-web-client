# Setup and remote access

[Home](../README.md) · [User guide](guide.md) · [Testing](testing.md)

## Start locally

Use a Linux host with [mise](https://mise.jdx.dev/) and the official Rex Server running under your account. Rex Web requires API revision 31. Check out the project, review [mise.toml](../mise.toml) and run these commands from its root as the same user.

```sh
mise trust ./mise.toml
mise install
mise run setup
mise run doctor
mise run serve
```

Open [http://127.0.0.1:17832](http://127.0.0.1:17832) and enter a one-time code printed by the server. The first launch connects only to the local Rex Server. The host name comes from the OS and the default socket is `/run/user/<uid>/rex/server.sock`.

**Use a single trusted account.** A signed-in user can run commands, terminate sessions and access files available to the connected OS accounts, including sensitive configuration. Read-only mode prevents accidental terminal input. It does not restrict file access. Never share login codes or expose the service directly to the internet.

## Configuration

Rex Web reads `config.json` from the working directory. If it is missing, Rex Web uses [config.example.json](../config.example.json). The two files are never merged. Copy the example before editing, keep your configuration out of Git and restart the Web service after changes.

| Field | When to set it | Meaning |
| --- | --- | --- |
| `port` | Required | Port on `127.0.0.1`, normally `17832` |
| `origin` | Required | Exact browser origin including scheme and any nonstandard port, without a path or trailing slash. The external port may differ from `port`. |
| `https_targets` | For remote HTTPS | Allowed Rex addresses or domain patterns. Omit or use `[]` to disallow remote HTTPS. The Web UI's own address does not belong here. |
| `ssh_targets` | To restrict SSH | Allowed aliases. Omit to discover explicit aliases in the service user's SSH config. Use `[]` to disable all SSH candidates. Listing an alias does not connect to it. |
| `local_socket` | For a custom socket | Overrides the local socket derived from the service user's UID. |
| `local_id` | For migration | Defaults to `local`. Keep existing IDs stable so saved hosts and layouts still match. |

Manage hosts in **Settings → Hosts**. The registry lives in `~/.local/state/rex-web/machines.json`. Set `REX_WEB_STATE_DIR` to relocate the state directory. Older installations can keep `labels` and `initial_ssh`, a mapping of host IDs to SSH aliases used only when no registry exists. Review file access on all hosts after migration.

## Run as a user service

Stop any foreground instance first. Adjust `WorkingDirectory` and `ExecStart` in [rex-web.service](../deploy/rex-web.service) to match your installation. Copy the unit to `~/.config/systemd/user/` and run the following commands.

```sh
systemctl --user daemon-reload
systemctl --user enable --now rex-web.service
mise run login-code
```

The service user can generate a one-time login code valid for five minutes. Restarting Rex Web requires a new login. Stop and disable the service with `systemctl --user disable --now rex-web.service`.

## Private HTTPS access

To use another device, configure an authenticated private HTTPS endpoint that proxies to the local loopback port. Preserve `Host` and `Origin` and allow WebSocket upgrades. Set `origin` to the exact URL the browser uses, including the scheme and any nonstandard port. Restart Rex Web.

For example, a proxy can serve `https://work.example.com:8443/` from `http://127.0.0.1:17832`. Set `origin` to `https://work.example.com:8443` and keep `port` at `17832`. A **403 on the home page** usually means the incoming `Host` differs from the configured browser address. Check the public port, the proxy's host header and the working directory of the running server. After a change, restart Rex Web and open the public URL. Direct requests using the loopback address will now fail the host check.

When two trusted instances share a hostname, use distinct public ports, loopback ports and state directories. Rex Web includes the explicit public port in the login cookie name so signing in or out of one instance leaves the other session intact. [Cookies are shared across ports](https://www.rfc-editor.org/rfc/rfc6265#section-8.5). Use separate hostnames for services with different trust boundaries.

This endpoint serves the browser. A remote Rex HTTPS endpoint connects **Rex Web to another Rex Server**. Configure the two independently.

## Sign-in and recovery

Sign in with a one-time code, then open **Settings → Login password**. Choose 15–128 printable characters. After setup, the same login field accepts either the password or a one-time code.

To change the password, enter the current password or an unused code. If you are signed out and forgot the password, use two different codes, one to sign in and another to authorize the change. In service mode, run `mise run login-code` for each.

The state directory's `password.json` contains a salt and a scrypt verifier. Saving a password invalidates other logins and unused codes while keeping the current login. Five failed password checks in 60 seconds temporarily limit further password attempts. One-time codes remain available.

**Settings → Sign out** disconnects terminals and uploads sharing that browser login. Other independent logins and Rex jobs continue. Save drafts before signing out. If a login expires, signing in again on the same page can recover in-memory drafts and check for conflicts. Reloading, closing the page or explicitly signing out discards drafts. After an interrupted transfer, refresh to check whether the host had already committed it.

## Add a host

Local Unix, SSH and HTTPS connections can coexist. Test latency measures one `server.version` RPC after connecting. It excludes TLS setup, terminal rendering and program echo.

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

3. In **Settings → Hosts**, choose **Rex HTTPS** and enter a specific URL such as `https://build.private.example.com`. Test it, then select **Verify and add**. This checks TLS, revision 31, the server version and the session list. Open a pane to verify the live stream. Run `mise run doctor` to check saved hosts.
4. Leave SSH disabled for terminals, status updates, session management, read-only folder browsing and native file transfers. No remote agent is required. To hide all SSH candidates, set `"ssh_targets": []`.

Use lowercase DNS names with an optional port. Paths, trailing slashes, queries, credentials, redirects and plain HTTP are rejected. The OS trust store and hostname checks apply. Removing a rule and restarting revokes access to saved hosts that no longer match.

A pattern like `*.private.example.com` implies HTTPS. The asterisk matches a nonempty part of the leftmost label and never crosses a dot. Explicit ports need a separate rule such as `https://*.private.example.com:8443`. A wildcard includes future hosts. Prefer exact names or narrow patterns like `https://rex-*.private.example.com`. Never use a wildcard for `origin`.

### SSH

Configure an explicit `Host` alias in the service user's `~/.ssh/config`. Check the host key and confirm that login works without prompts. The remote Linux account needs Rex Server and Python 3. Restrict aliases with `"ssh_targets": ["devbox"]` if needed.

- **SSH connection** — Select the alias in **Settings → Hosts**, verify and add it. Rex Web manages the tunnel. To stop using SSH for the terminal, first add and test a separate HTTPS connection.
- **Optional SSH for an HTTPS host** — Choose **Enable SSH for editing and image paste**, select an allowed alias and click **Test SSH**. Choose **Verify and add** or **Save SSH settings**. The check covers login, executable `/usr/bin/python3`, socket forwarding and matching Rex `server.status` host IDs and accounts. Save repeats the check. Retest after changing SSH configuration because host identity is not checked on every file read.

HTTPS hosts default to native transfers. With a terminal on that host, choose **Folders** to browse read-only through Rex. SSH enables the full editor and filesystem actions. Choose **Transfer** to return to native transfers. If SSH fails, native transfers remain available. Clearing the option and saving keeps the terminal on HTTPS.

### Host appearance

Select a host icon to preview a color and symbol, then save or cancel. Rex Web assigns unused colors first from a palette of 18. You can reuse colors manually. Existing hosts without styles receive defaults in saved order. Changes apply to the session list, pane titles and Overview. Refresh other devices to see them.
