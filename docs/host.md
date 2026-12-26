# Independent ADE host

[Setup](setup.md) · [Managed agents](agents.md) · [Architecture](architecture.md) · [Testing](testing.md)

**Studio** is the default name for an execution host. One Web gateway handles browser sign-in, workspaces and tasks. Each execution host owns its own terminals, agents, file operations and Git processes. Installing the gateway and the host on the same machine is the simplest [quick start](../README.md#start-without-rex).

To add another machine, start with [remote pairing](#connect-a-remote-host-over-https).

## Install an execution host

Use an account you trust with the files and commands in this workspace. From the same revision of the checkout on a Linux x86-64 or ARM64 machine with Git, curl and mise, run the following.

```sh
mise trust ./mise.toml
mise install python uv
mise run ade-setup
```

The execution host uses [pinned Python dependencies](../requirements-host.txt) and needs no browser or frontend build. [The installer](../scripts/install_hc.py) verifies the architecture-specific archive for herdr-core 0.1.23 and installs it under `.venv/bin/ade-hc` with license notices in `.venv/share/herdr-core`. It leaves any system `hc` alone. Re-run the task after replacing the virtual environment.

For a local host, run `mise run ade-host` and keep it in the foreground. For a remote host, [configure authentication first](#connect-a-remote-host-over-https).

Update the execution host along with the gateway for live terminal previews. An older host can scroll a full-screen program when asked to read its history. New gateways decline that request for running terminals on older hosts. Finish any active ACP work before replacing a running host. See [lifecycle and recovery](#lifecycle-and-recovery).

The default host starts a dedicated core session. Its private state directory is `~/.local/state/rex-web-ade/host` (0700). A gateway on the same machine connects to `host.sock` (0600). With `--remote`, a private HTTPS proxy connects to a separate authenticated listener, `remote.sock` (0600). Only the host connects to `hc.sock`. Use short paths for Unix sockets. The host refuses to take over another live host's socket.

Optional settings go in the execution host's ignored `ade-host.json` in the working directory. To specify another file use `mise exec -- python -m ade.host --config /absolute/path/ade-host.json`. Settings are read on startup.

| Setting | Purpose |
| --- | --- |
| `state_dir` | Private directory for the sockets, launch registry and temporary attachments. Use a separate directory per host. |
| `hc_bin` | Path to a trusted compatible core executable. The default is the worktree's pinned binary. |
| `git_bin` | Absolute path to a trusted Git executable for ADE's Git operations. By default the host looks up `git` on its service path. |
| `hc_socket` | Connect to a separately managed dedicated core instead of starting one. This overrides `hc_bin`. Use an absolute path. |
| `agent_profiles` | Named argument lists for [trusted ACP programs](agents.md). The default is empty. |
| `token_file` | Optional bearer token for the local listener and [operator-managed connections](#operator-managed-connections). Paired gateways receive separate credentials automatically. |

The host runs processes with this account's privileges. The service provides no per-project sandbox. Consult the [agent permissions and recovery guide](agents.md#limits-and-recovery) before enabling a profile.

Fixed commit comparisons and reviews need Git 2.41 or later to read [attributes from the requested commit](https://git-scm.com/docs/git/2.41.0). On a machine with an older system Git, install a maintained Git distribution alongside it and set e.g. `"git_bin": "/opt/git/bin/git"` in the host configuration. Plan a host restart to apply it. Keep Git's helper programs with the installation. This setting leaves the gateway, shells and agent programs on their usual `PATH`. Working tree changes and terminals remain available without the upgrade.

## Connect a remote host over HTTPS

The browser keeps its usual [gateway address](setup.md#private-https-for-ade-web). The gateway connects to each execution machine over HTTPS and opens live streams over WSS. Terminals, files, Git and ACP share that connection policy. No SSH tunnel is needed.

### Prepare the remote machine

Use Linux x86-64 or ARM64 with Git, curl, mise and a systemd user manager. The default path needs Tailscale on both machines, HTTPS certificates enabled on the tailnet and a private route from the gateway to port 8443 on the execution machine. Keep the gateway's existing browser port, often 9443, unchanged.

Use the same revision on both machines. If the remote machine lacks a checkout, run `mise run ade-bundle` in the gateway checkout. Copy `dist/ade-host.tar.gz` over a trusted channel and extract it with `tar -xzf ade-host.tar.gz` in an empty directory on the execution machine. Enter `ade-host/`. The [bundle](../scripts/package_host.py) contains only host sources, the installer, pinned dependency information and host tasks. It excludes personal configuration, agent profiles, credentials and Web assets.

Review the supplied `mise.toml`. On first use, run `mise trust ./mise.toml` and `mise install python uv`. Keep this directory in a stable location. As the account that will own the work, run the following.

```sh
mise run ade-remote
```

The command installs missing host dependencies and enables the `rex-web-ade-host.service` user unit. It checks that anonymous requests to the remote listener return **401** before configuring [Tailscale Serve](https://tailscale.com/docs/reference/tailscale-cli/serve) in the background. The first Serve setup uses `sudo` because [serving a Unix socket on Linux requires root](https://tailscale.com/docs/reference/troubleshooting/linux/linux-operator-permission). The ADE service itself runs under your own account. If an existing configuration uses the port, the command leaves it intact. Keep this endpoint private to the gateway.

If the command warns about logout, check `loginctl show-user "$(id -u)" -p Linger`. Enable [user lingering](https://www.freedesktop.org/software/systemd/man/latest/loginctl.html) with `loginctl enable-linger` if this account should run services between logins. A running local-only host is left untouched. To use that host, first arrange a [planned restart](#lifecycle-and-recovery) with `--remote` or stop its foreground process and let `ade-remote` manage it.

### Add the host in the browser

1. Copy the **last line** printed by `mise run ade-remote`. It contains the HTTPS address and a one-use code. Keep the line private. The code expires after five minutes or five incorrect exchanges. Running the command again replaces the pending code without interrupting paired gateways.
2. In **Settings → Hosts → Add ADE host**, paste the line into **Host HTTPS address**. The form fills the code separately. You can also enter each field manually. Check the address and optionally give the machine a short name.
3. Choose **Verify and add**. The gateway checks the address and invitation, exchanges the code and opens a live WSS event stream before saving. The new host appears immediately alongside Studio. Use **New terminal** on the host card or **+** beside its name. No gateway configuration edit or restart is needed.
4. Close the installation shell. Use **Test** on the host card or `mise run ade-doctor` on the independent gateway. If the result of adding a host is uncertain, refresh the list before generating another code.

**Disable** disconnects all browsers using this gateway and retains the host ID and credential. **Enable** reconnects it. **Remove** deletes the local registration and asks the host to revoke this gateway's credential. Removing a connection leaves remote processes running. Adding the host again creates a new ID, so choose Disable for temporary interruptions.

The current page can retain recent unsent terminal drafts and their local attachments during a temporary disable. After enabling the same pairing, reopen the original terminal in that page. Nothing is sent automatically. Reloading the page, signing out, removing the pairing or changing its address clears the saved drafts.

**Credentials rejected** pauses automatic reconnection to that host in the current page. Your Web login, other hosts and unsent drafts remain available. Open **Hosts** from the disconnected terminal and select **Test** after correcting the gateway or host configuration. A successful check reconnects terminals using the page input setting. If the host revoked the pairing, save any drafts and attachments before removing the connection and pairing again. A temporary network interruption still retries automatically.

If revocation cannot be confirmed or a gateway has lost its credentials, `mise run ade-remote -- --revoke` on the execution machine invalidates **all** paired gateways and outstanding codes. Existing remote streams close. Other local clients and manually configured tokens are unaffected. Each disconnected gateway needs a fresh pairing.

### Use your own private proxy

Run `mise run ade-remote -- --url https://build.example.com` on the execution machine to use a separately managed proxy. This skips Tailscale setup. Without systemd, first run `mise run ade-host -- --remote` under your own supervisor after [installation](#install-an-execution-host).

Proxy `/v1/` to **`remote.sock`** in the host state directory. Preserve the Authorization header and WebSocket upgrades. Use a trusted certificate, disable caching and keep authorization headers and request bodies out of logs. Never publish `hc.sock`. The local `host.sock` can accept unauthenticated requests and issue invitations.

By default, the gateway checks new addresses against exact DNS names in its local Tailscale peer list on HTTPS port 8443. To replace this policy, set `"ade_pair_targets": ["https://build.example.com"]` in the gateway's `config.json` and restart the gateway once. The list supports the same [one-label patterns](setup.md#rex-https) as Rex. Use exact origins where possible. An empty list disables new invitations on the gateway. The policy governs enrollment. Disable or remove an existing host to withdraw its access.

### Service operations

- Check `systemctl --user status rex-web-ade-host.service` and `tailscale serve status` on the execution machine. The user unit runs from the directory where you first invoked `ade-remote`. Keep that directory in place.
- To update, replace the host sources in that directory, preserve `ade-host.json`, run `mise run ade-setup` and plan a host restart. Restarting the Web gateway alone leaves the host running.
- To retire the automatic setup, first remove the connection on each gateway. After confirming that the Serve entry on 8443 still belongs to this host, remove just that endpoint with `sudo tailscale serve --https=8443 off`. Stop and disable the unit with `systemctl --user disable --now rex-web-ade-host.service`. See [lifecycle and recovery](#lifecycle-and-recovery) before retiring the underlying core.

## Operator-managed connections

An existing installation can still define fixed connections in `ade_hosts`. This option is useful for infrastructure managed outside the UI. The browser can test and rename a fixed host. Only the gateway operator can change its address or remove it.

For a fixed remote endpoint, generate a unique key on the execution machine. The command fails if the file already exists.

```sh
install -d -m 700 "$HOME/.config/rex-web-ade"
.venv/bin/python -c 'import os, secrets
path = os.path.expanduser("~/.config/rex-web-ade/build.key")
with open(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w") as out:
    print(secrets.token_urlsafe(32), file=out)'
```

Merge this field into the execution machine's `ade-host.json`. Keep existing settings such as `agent_profiles`.

```json
{
  "token_file": "~/.config/rex-web-ade/build.key"
}
```

Run `.venv/bin/python -m ade.host --config ade-host.json` from the checkout under your service manager. The explicit config argument makes startup fail if the file is missing. This fixed-token setup uses the authenticated `host.sock` listener. Verify that a request without the token returns **401** before putting a private HTTPS proxy in front of it.

```sh
curl -q --unix-socket "$HOME/.local/state/rex-web-ade/host/host.sock" \
  --noproxy '*' -sS -o /dev/null -w '%{http_code}\n' http://localhost/v1/terminals
```

Transfer a copy of the token to the gateway over a trusted channel. Each copy must belong to the respective service account and have mode `0600`. Merge the following into the gateway's [configuration](setup.md#configuration), using the target's lowercase HTTPS origin without a trailing slash or path.

```json
{
  "ade_hosts": {
    "studio": {
      "label": "Studio",
      "socket": "~/.local/state/rex-web-ade/host/host.sock"
    },
    "build": {
      "label": "Build",
      "url": "https://build.example.ts.net:8443",
      "token_file": "~/.config/rex-web-ade/build.key"
    }
  }
}
```

A nonempty `ade_hosts` map replaces automatic Studio discovery. Keep `studio` for a local host or omit it for remote-only use. When migrating a forwarded socket for the same host, replace its `socket` field with `url` and `token_file`. Retain the ID so existing paths and tasks stay on that machine.

Run `mise run ade-doctor` and check for `OK` beside the remote ID. Restart the gateway after editing `config.json`. The gateway reads the token for each new connection. When rotating a fixed token, close existing connections and coordinate the new token with a host restart.

## Lifecycle and recovery

| Event | What to expect |
| --- | --- |
| Hide a terminal or close the browser | The shell keeps running. Reopen it from the host, workspace or switcher. Normal switches follow this page’s input setting. |
| Return to a terminal in another workspace tab | The browser can resume input on the same host process if no other Web viewer has input enabled. Older hosts without instance IDs require **Enable input** on return. |
| End a terminal | Confirm the displayed host and terminal. The host ends its PTY and removes the retained terminal. Detached services and files may remain. |
| Stop the Web gateway | Terminals and agents continue on their hosts. Use a new login code when the gateway starts again. |
| Stop the ADE host | Managed agents end and in-memory transcripts disappear. Restarting with the same state directory and live core restores the registered terminals. |
| Lose the remote connection | Restore HTTPS access and check the page input setting. Check prior work before retrying a failed launch, edit, prompt or permission decision. |
| Stop the underlying core or reboot | The gateway layout and launch registry alone cannot recover a PTY. Inspect the actual sessions and files before starting replacements. |

Stopping the gateway or the host leaves the dedicated core available. To retire the default core, first end its terminals and stop the ADE host. Inspect the correct private socket. Only when you intend to stop that core, run `HC_SOCKET="$HOME/.local/state/rex-web-ade/host/hc.sock" .venv/bin/ade-hc server stop` from this checkout. For an externally managed core, use its own operator procedure.

Back up gateway state and host state separately. Protect the gateway’s private `paired/` directory alongside `machines.json`. Preserve the execution host’s `gateways.json` with its state. The gateway stores layouts, task data, login settings and host labels. The host keeps the correspondence between launch keys and terminal IDs in `terminals.sqlite3`. Removing this file loses the host's knowledge of existing sessions. Do not reuse the same state directory concurrently or copy it onto a different machine as a way to migrate running processes.
