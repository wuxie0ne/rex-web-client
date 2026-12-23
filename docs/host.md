# Independent ADE host

[Setup](setup.md) · [Managed agents](agents.md) · [Architecture](architecture.md) · [Testing](testing.md)

**Studio** is the default name for an execution host. One Web gateway handles browser sign-in, workspaces and tasks. Each execution host owns its own terminals, agents, file operations and Git processes. Installing the gateway and the host on the same machine is the simplest [quick start](../README.md#start-without-rex).

## Install an execution host

Use an account you trust with the files and commands in this workspace. From the same revision of the checkout on a Linux x86-64 or ARM64 machine with Git, curl and mise, run the following.

```sh
mise trust ./mise.toml
mise install python uv
mise run ade-setup
mise run ade-host
```

The execution host uses [pinned Python dependencies](../requirements-host.txt) and needs no browser or frontend build. [The installer](../scripts/install_hc.py) verifies the architecture-specific archive for herdr-core 0.1.23 and installs it under `.venv/bin/ade-hc` with license notices in `.venv/share/herdr-core`. It leaves any system `hc` alone. Re-run the task after replacing the virtual environment. A successful host launch leaves the process in the foreground.

The default host starts a dedicated core session. Its private state directory is `~/.local/state/rex-web-ade/host` (0700). The gateway connects to `host.sock` (0600). Only the host connects to `hc.sock`. Use short paths for Unix sockets. The host refuses to take over another live host's socket.

Optional settings go in the execution host's ignored `ade-host.json` in the working directory. To specify another file use `mise exec -- python -m ade.host --config /absolute/path/ade-host.json`. Settings are read on startup.

| Setting | Purpose |
| --- | --- |
| `state_dir` | Private directory for the sockets, launch registry and temporary attachments. Use a separate directory per host. |
| `hc_bin` | Path to a trusted compatible core executable. The default is the worktree's pinned binary. |
| `hc_socket` | Connect to a separately managed dedicated core instead of starting one. This overrides `hc_bin`. Use an absolute path. |
| `agent_profiles` | Named argument lists for [trusted ACP programs](agents.md). The default is empty. |
| `token_file` | Path to a private bearer token for authenticated gateway connections. Configure the same token at both ends when using HTTPS. |

The host runs processes with this account's privileges. The service provides no per-project sandbox. Consult the [agent permissions and recovery guide](agents.md#limits-and-recovery) before enabling a profile.

## Reach a remote machine over SSH

Keep the host running on the remote machine. Forward **only the host socket** from the computer running the gateway. Replace the SSH destination and remote account path in this example.

```sh
dir="$HOME/.local/state/rex-web-ade/links"
install -d -m 700 "$dir"
ssh -NT -o ExitOnForwardFailure=yes \
  -L "$dir/build.sock:/home/dev/.local/state/rex-web-ade/host/host.sock" dev@build
```

The forwarding process stays in the foreground. If the tunnel stops, check that the old forward has exited before unlinking its stale **local** socket and starting a new forward. An SSH connection to the remote host needs permission for Unix socket forwarding. No additional network listener is required.

On the gateway, copy [config.example.json](../config.example.json) to `config.json` if needed. Keep any existing settings. Add an `ade_hosts` object, using stable IDs and absolute socket paths for the gateway account. The following complete example includes both local and remote hosts.

```json
{
  "origin": "http://127.0.0.1:17832",
  "port": 17832,
  "https_targets": [],
  "ade_hosts": {
    "studio": {
      "label": "Studio",
      "socket": "/home/dev/.local/state/rex-web-ade/host/host.sock"
    },
    "build": {
      "label": "Build",
      "socket": "/home/dev/.local/state/rex-web-ade/links/build.sock"
    }
  }
}
```

If you only want the remote host, omit the `studio` entry. Defining any entries replaces automatic Studio discovery. Run `mise run ade-doctor` on the gateway computer to check connectivity, then restart the gateway. Open `http://127.0.0.1:17835` or the [private HTTPS address](setup.md#private-https-for-ade-web) configured for `ade-web`. In **Settings → Hosts**, use the connection check and verify the host label before entering a command. Hosts configured by the operator cannot be redirected from the browser. Use a new ID for a different machine to avoid retargeting existing paths and tasks.

## Optional private HTTPS gateway link

An operator can terminate trusted TLS in front of the remote host's Unix socket. Configure authentication **before** allowing any network traffic. Generate a private file on the host in an existing private directory, for example with the following command, which fails if the destination exists.

```sh
mise exec -- python -c 'import os, secrets
with open(os.open("ade-token.key", os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w") as out:
    print(secrets.token_urlsafe(32), file=out)'
```

Place a copy on the gateway over a trusted channel. Each copy must belong to the service user and have no group or other permissions. Set `"token_file": "/private/host/ade-token.key"` in the remote host configuration, then restart that host. Configure a distinct HTTPS origin on the gateway using an entry of this form under `ade_hosts`.

```json
{
  "build": {
    "label": "Build",
    "url": "https://build.example.com",
    "token_file": "/private/gateway/ade-token.key"
  }
}
```

Use an exact lower-case DNS name with a trusted certificate, an optional port and no path. Forward `/v1/` to the private socket, including the Authorization header and WebSocket upgrades. Disable caching and authorization logging. HTTP redirects are rejected. Keep this private API separate from the browser origin and the Rex HTTPS allowlist. It grants the same access as the execution account. The token is read at host startup and on new gateway connections. Stop old connections when rotating it.

## Lifecycle and recovery

| Event | What to expect |
| --- | --- |
| Hide a terminal or close the browser | The shell keeps running. Reopen it from the host, workspace or switcher. Reconnecting starts read-only. |
| End a terminal | Confirm the displayed host and terminal. The host ends its PTY and removes the retained terminal. Detached services and files may remain. |
| Stop the Web gateway | Terminals and agents continue on their hosts. Use a new login code when the gateway starts again. |
| Stop the ADE host | Managed agents end and in-memory transcripts disappear. Restarting with the same state directory and live core restores the registered terminals. |
| Lose the SSH link | Restore the forward and wait for the connection. Check prior work before retrying a failed launch, edit, prompt or permission decision. |
| Stop the underlying core or reboot | The gateway layout and launch registry alone cannot recover a PTY. Inspect the actual sessions and files before starting replacements. |

Stopping the gateway or the host leaves the dedicated core available. To retire the default core, first end its terminals and stop the ADE host. Inspect the correct private socket. Only when you intend to stop that core, run `HC_SOCKET="$HOME/.local/state/rex-web-ade/host/hc.sock" .venv/bin/ade-hc server stop` from this checkout. For an externally managed core, use its own operator procedure.

Back up gateway state and host state separately. The gateway stores layouts, task data, login settings and host labels. The host keeps the correspondence between launch keys and terminal IDs in `terminals.sqlite3`. Removing this file loses the host's knowledge of existing sessions. Do not reuse the same state directory concurrently or copy it onto a different machine as a way to migrate running processes.
