# Independent ADE host

[Gateway setup](setup.md) · [Managed agents](agents.md) · [Protocol](protocol.md)

Run one ADE Server as the account that owns the work on each Linux execution machine. The Web gateway connects to the server over a local Unix socket or private HTTPS and WSS. The browser stays on the [gateway address](setup.md#private-https-for-ade-web). A connected gateway can run commands, approve agent actions and delete files with that account's privileges.

**Already running the Python ADE host?** Follow [migration](#migrate-an-existing-python-host) before enabling a new service.

## Install an execution host

Run `mise run ade-bundle` in a [prepared checkout](setup.md#start-locally) on the build machine. The [builder](../scripts/build_server.py) verifies and embeds the matching herdr-core archive. Transfer the executable and its `.sha256` file together over a trusted channel. The execution machine needs no checkout, Go or Python for ADE Server itself.

| Execution machine (`uname -m`) | File in `dist/` |
| --- | --- |
| `x86_64` | `ade-server-linux-amd64` |
| `aarch64` | `ade-server-linux-arm64` |

Run the following in the download directory as the execution account. Substitute `arm64` on ARM64. Stop if verification fails.

```sh
sha256sum -c ade-server-linux-amd64.sha256
chmod 700 ade-server-linux-amd64
./ade-server-linux-amd64 version
```

For a local foreground server, run `./ade-server-linux-amd64 serve`. The gateway's default Studio connection uses `~/.local/state/rex-web-ade/host/host.sock`. For remote access, choose [Tailscale](#prepare-the-remote-machine) or [your own proxy](#use-your-own-private-proxy) before starting the server.

### Configure the execution account

The optional service configuration is `~/.config/ade-server/host.json`. Create it before installation if you need custom settings. Use a JSON object, omit unused fields and keep the file private. An example for a separately installed Git follows.

```json
{
  "git_bin": "/opt/git/bin/git",
  "state_dir": "~/.local/state/rex-web-ade/host"
}
```

| Field | Behavior |
| --- | --- |
| `state_dir` | Private directory owned by the execution account, mode `0700`. Defaults to the path above. Use a distinct directory for each host. |
| `git_bin` | Absolute path to an executable. Otherwise ADE looks up `git` on the service PATH. Fixed commit comparisons and reviews need Git 2.41 or later for commit-specific attributes. Keep Git's helpers with it. |
| `agent_profiles` | Named argument lists for [trusted ACP programs](agents.md#configure-the-execution-host). Defaults to empty. Check that the service can find the programs and their credentials. |
| `hc_bin` | Override the embedded core with a trusted compatible executable. |
| `hc_socket` | Connect to a dedicated, independently managed core. This takes precedence over `hc_bin` and skips starting a core. |
| `token_file` | Require a bearer token on the local control listener for [operator-managed connections](#operator-managed-connections). |

The service reads settings at startup. For another supervisor, use `serve --config /path/to/host.json` and pass the same `--config` to administration commands such as `pair` and `doctor`. Relative state, core and token paths resolve from the configuration file's directory. The checkout task `mise run ade-host` explicitly selects the checkout's `ade-host.json` if present. Managed install, update, rollback and uninstall always use the standard configuration location.

## Connect a remote host over HTTPS

### Prepare the remote machine

For automatic setup, use a systemd user manager and sign in to Tailscale on both the gateway and the execution machine. Enable HTTPS certificates for the execution machine and allow the gateway to reach its private TCP port 8443. Run the following on the execution machine.

```sh
./ade-server-linux-amd64 install --tailscale
~/.local/bin/ade-server doctor --remote
```

The installer stages a versioned executable under `~/.local/share/ade-server/`, links `~/.local/bin/ade-server` and enables `ade-server.service` in the user manager. It places the unit under `$XDG_CONFIG_HOME/systemd/user/` or `~/.config/systemd/user/`. Keep the account's home and service environment consistent. Check the linger warning if the service must survive logout. Where permitted, `loginctl enable-linger` enables this for the current account.

The server starts two private sockets. Pairing verifies that the account owns both listeners, that one process serves them and that anonymous requests to `remote.sock` return **401**. Initial [Tailscale Serve](https://tailscale.com/docs/reference/tailscale-cli/serve) setup requests sudo for the Unix socket mapping. Run ADE itself as the execution account. The helper reuses an exact private mapping and refuses conflicting Serve or Funnel configurations on 8443. Leave existing mappings alone and use a separate private origin if necessary.

If installation succeeded but proxy setup failed, fix the proxy and run `~/.local/bin/ade-server pair --tailscale`. This also generates a fresh invitation without restarting a healthy host.

### Add the host in the browser

1. In **Settings → Hosts → Add ADE host**, paste the entire invitation line into either field. It contains the HTTPS origin and a one-use code. Keep it private. A new code replaces the previous one and expires in five minutes.
2. Alternatively, enter the address and code separately. With the default gateway policy, a short name such as `build` must match exactly one Tailscale peer. A bare name ending in `.ts.net` also expands to HTTPS on 8443. Verify the intended machine before submitting.
3. Choose **Verify and add**. The gateway checks the target, exchanges the code, verifies the server identity and receives a live WSS terminal snapshot before saving. The host appears without restarting the gateway.
4. After closing the installation shell, choose **Test** on the host card or run `mise run ade-doctor` on the gateway. If the browser lost the reply, refresh the host list before issuing another invitation.

The gateway resolves the execution host independently of the browser and its access proxy. If system DNS cannot resolve a `.ts.net` name, the gateway looks for one exact DNS name in the local Tailscale peer list and uses its Tailscale addresses. HTTPS and WSS still verify the original hostname. This also applies when reconnecting. The gateway does not change system DNS or retry a pairing submission.

If the browser receives a proxy error page during pairing, refresh the host list before submitting another invitation. If the host is missing, check the gateway's ability to reach the remote service and generate a fresh code. Keep browser access controls enabled. An upstream pairing failure reported by ADE uses HTTP 424 so an intermediary is less likely to replace the diagnostic with a generic gateway error page.

### Use your own private proxy

This route works without Tailscale. Reserve a private HTTPS origin with a certificate the gateway trusts. Route HTTP and WebSocket upgrades to the execution account's `~/.local/state/rex-web-ade/host/remote.sock`, adjusting for `state_dir`. Run the proxy with access to this private socket. Preserve paths, `Authorization` and `X-ADE-Host`. Avoid redirects, response buffering on streams and short idle timeouts. Keep `host.sock` and `hc.sock` private.

On the gateway, merge the allowed origin into [config.json](setup.md#configuration) and restart the gateway once.

```json
{
  "ade_pair_targets": ["https://build.example.com"]
}
```

An explicit list replaces Tailscale peer discovery for new pairings. Use full HTTPS origins, including any nondefault port. An empty list disables enrollment. Existing connections retain access until disabled or revoked.

On the execution machine, install the service and issue the invitation.

```sh
./ade-server-linux-amd64 install --url https://build.example.com
```

For an existing managed installation use `~/.local/bin/ade-server pair --url https://build.example.com`. Without systemd, supervise `./ade-server-linux-amd64 serve --remote` yourself and run `./ade-server-linux-amd64 pair --url https://build.example.com` from another shell. The URL option only sets the invitation origin. Configure and test the proxy separately, then [add the host](#add-the-host-in-the-browser).

### Service operations

Use the installed command to inspect the running service and paired device IDs.

```sh
~/.local/bin/ade-server status
~/.local/bin/ade-server doctor --remote
~/.local/bin/ade-server devices
systemctl --user status ade-server.service
```

The remote check exercises the two Unix listeners. Use **Test** from the gateway to check the network path. If pairing fails after the code exchange, check WebSocket upgrades and generate a fresh code. If Tailscale setup fails, inspect `tailscale serve status` before making changes.

To withdraw one gateway's access, run `~/.local/bin/ade-server revoke ID` with its device ID. Use `revoke all` if you cannot identify the lost credential. This disconnects all paired gateways and invalidates the outstanding invitation. Fixed tokens are managed separately.

**Disable** pauses a paired connection while retaining its credentials. **Pair again** on a previously verified host rotates credentials or changes the address while preserving its workspace ID. The new endpoint must prove the same host identity. **Remove** forgets the connection and attempts revocation. If revocation cannot be confirmed, check `devices` on the execution machine and revoke outstanding access there.

## Operator-managed connections

For a fixed local connection, configure a private Unix socket. For a fixed remote connection, provision a distinct high-entropy bearer token on both machines. Use a secret manager to generate at least 32 random bytes encoded as unpadded URL-safe Base64. Each token file must belong to its service account with mode `0600`. Transfer secrets privately and keep them out of configuration files, command history and Git.

Set `"token_file": "~/.config/ade-server/build.key"` in the **host** configuration and start the server. This authenticates every request to `host.sock`, including local control operations. Verify anonymous access returns **401** before proxying this listener.

```sh
curl -q --unix-socket "$HOME/.local/state/rex-web-ade/host/host.sock" \
  --noproxy '*' -sS -o /dev/null -w '%{http_code}\n' http://localhost/v1/info
```

For this fixed-token deployment only, use a dedicated private HTTPS proxy to the authenticated `host.sock`. The bearer token grants administrative access. The paired listener `remote.sock` uses separate per-gateway credentials. Never point a pairing origin at the control listener.

Merge the following into the **gateway** configuration. The token path here refers to the gateway's private copy.

```json
{
  "ade_hosts": {
    "studio": {
      "label": "Studio",
      "socket": "~/.local/state/rex-web-ade/host/host.sock"
    },
    "build": {
      "label": "Build",
      "url": "https://build.example.com",
      "token_file": "~/.config/ade-server/build.key"
    }
  }
}
```

A nonempty `ade_hosts` map replaces automatic Studio discovery. Include a `token_file` on a local entry too if its listener requires one. Keep each ID stable for tasks and layouts. Restart the gateway and run `mise run ade-doctor`. For token rotation, close connections, replace both private copies and schedule a host restart.

## Upgrade, roll back or uninstall

Save important transcripts, finish and remove all managed ACP conversations, and let transfers and edits finish. The installer checks for conversations and blocks new ACP actions during maintenance. A manual service restart bypasses this protection. Verify the dedicated core is independently supervised before relying on terminal survival, especially with a custom `XDG_RUNTIME_DIR`.

Verify the new download as in [installation](#install-an-execution-host). Run **update from the new binary** on the execution machine.

```sh
./ade-server-linux-amd64 update
~/.local/bin/ade-server doctor --remote
```

The installer checks the managed unit and process, switches the executable, restarts the service and verifies the selected executable, instance, host identity, protocol, version and terminal access. If activation fails it attempts to restore the previous release. Inspect service status if recovery also fails. Repeating `install` on a healthy installation checks it without switching versions.

Use `~/.local/bin/ade-server rollback` to switch to the verified previous release. A stopped or failed managed service can roll back when neither listener is active. The installer refuses ambiguous processes, custom unit overrides and unverified releases. Rollback changes executables only. It does not restore files, databases or a previous running core.

To retire a host, remove the connection from each gateway and verify revocation. Remove only the private proxy route you own. For Tailscale, inspect the route before using `sudo tailscale serve --https=8443 off`. Run `~/.local/bin/ade-server uninstall` to remove the user service and command. State, staged releases and proxy configuration remain on disk. Check for a surviving core before disposing of any files.

## Migrate an existing Python host

The independent gateway requires [protocol version 2](protocol.md). Upgrade the gateway and execution servers together during a maintenance window. The old Python service and the binary cannot share a live state directory.

1. Record the old configuration, state path, actual core socket and private proxy target. Save drafts, work and agent transcripts. Stop the gateway and back up its [state](#lifecycle-and-recovery). Retain the previous checkout, service file and configuration for offline recovery.
2. Check whether the old core runs independently. If you need the live PTYs and cannot confirm this, finish their work before stopping the service. For the former managed unit, inspect `systemctl --user cat rex-web-ade-host.service`. Once confirmed, run `systemctl --user disable --now rex-web-ade-host.service`, move its unit file outside the unit search path and run `systemctl --user daemon-reload`. Stop any foreground Python host separately. The installer refuses an existing legacy unit even when stopped.
3. Back up the quiescent host state. Transfer the relevant settings from `ade-host.json` to `~/.config/ade-server/host.json`. Keep the same absolute state directory and execution account. Replace relative paths with absolute paths and remove references to the old virtual environment unless you deliberately manage those programs. To attach to a surviving separately managed core, set `hc_socket` to its existing private socket.
4. Run `./ade-server-linux-amd64 install` and `~/.local/bin/ade-server doctor --remote`. Keep an existing private proxy if it still targets the correct paired listener. The binary reads the previous ADE launch registry and gateway grants. It creates a persistent `host.id` on first start if missing.
5. Start the updated gateway with the same registry and keys. Check each saved host with **Test** and inspect the actual terminals before launching replacements. Verify the addresses carefully on first connection, when the gateway records each server identity. Do not add duplicate entries for the same machine.

The first binary installation has no Python release to roll back to. If migration fails, keep the gateway stopped, stop the new server, preserve any new work and restore the matching old server, gateway and private backups together. Check for changed or revoked credentials before allowing connections again.

## Lifecycle and recovery

| Event | What survives |
| --- | --- |
| Hide a terminal or close the browser | The shell continues. Reopened terminals follow the page's single input switch. |
| Restart the Web gateway | Hosts continue running terminals and agents. Sign in again. |
| Restart ADE Server | Managed ACP processes and in-memory conversations end. Registered terminals return only with the same state and live core. |
| Lose connectivity | Check actual work before retrying a launch, edit, prompt or approval. Interrupted terminal input is never replayed. |
| Stop the core or reboot | Running PTYs are lost. Layouts and launch records cannot recreate processes. |

Back up the two private state directories separately with their writers stopped. Preserve ownership and permissions. Exclude live sockets and keep repository and working-file backups separately.

- **Gateway** — `~/.local/state/rex-web-ade/standalone/` includes `machines.json`, `paired/`, `identities/`, layouts, tasks and login settings. Keep the keys and identity bindings with the machine registry.
- **Execution host** — preserve `host.id`, `gateways.json`, `terminals.sqlite3` and attachments in `state_dir`. Back up configuration and fixed credentials separately. The runtime cache can be rebuilt from the binary.

Restore only to the intended machine with the services stopped. Never run two hosts with cloned identities or share a state directory between active installations. If an identity check fails, verify the address and recover the matching state before reconnecting. Use a distinct registration for a replacement machine. Restoring an old grant registry can restore revoked access, so review and revoke stale grants before reopening the private proxy.
