# Run Portico and connect a browser

[Documentation](README.md) · [Managed gateway](gateway.md) · [Execution hosts](host.md) · [User guide](guide.md)

Run the **gateway** (`portico`) where you want to keep your workspace and tasks. Run an **execution host** (`ade-server`) on each Linux account where you want to work. The browser connects only to the gateway. One computer can run both processes.

| Goal | Where to start |
| --- | --- |
| Try a local shell from this checkout | [Start locally](#start-locally) |
| Use standalone binaries without a checkout | [Install the host](host.md#install-an-execution-host), then [install the gateway](gateway.md) |
| Open the same workspace from a phone or another computer | [Give the gateway a private HTTPS address](#private-https-for-ade-web) |
| Run commands on another machine | [Pair over private HTTPS](host.md#connect-a-remote-host-over-https) or [forward a Unix socket over SSH](ssh.md) |
| Configure a password or recover access | [Sign-in and recovery](#sign-in-and-recovery) |

Use a trusted account. Anyone signed in can run commands, approve agent actions and delete files with the privileges of each connected execution account. The page input lock helps prevent accidental typing. Keep the gateway on loopback or behind a private HTTPS proxy.

## Start locally

Use Linux x86-64 or ARM64 with [mise](https://mise.jdx.dev/), Git and curl. The browser needs WebAssembly for Ghostty. Review [mise.toml](../mise.toml) before trusting it. Run the commands from the checkout root as your regular user.

### Prepare the checkout

```sh
mise trust ./mise.toml
mise install
mise run setup-ui
```

Go builds the services and Node builds the UI. To work on the [test suite](testing.md#local-checks), run `mise run setup` instead of `mise run setup-ui`, or add `mise run setup-tests` later. Python and uv support the test clients. The full suite needs Git 2.41 or later on the test process's PATH.

### Start the host and gateway

Check for an existing installation first. Checkouts under the same Linux account share the default state directories, host socket and login socket. Changing only the HTTP port cannot isolate a second gateway. If the host already runs, reuse it. If the gateway already runs, go to [sign-in](#sign-in-and-recovery).

1. In the first terminal, prepare the development core and start the execution host.

   ```sh
   mise run ade-setup
   mise run ade-host
   ```

2. Leave the host running. In a second terminal, start the gateway. This builds the browser assets into `dist/portico`.

   ```sh
   mise run ade-web
   ```

3. In a third terminal, check that the gateway can reach the host and request a one-use login code.

   ```sh
   mise run ade-doctor
   mise run ade-web-login
   ```

4. Open [http://127.0.0.1:17835](http://127.0.0.1:17835) on the gateway machine and enter the code within five minutes. Choose **+** beside **Studio** to [open a terminal](guide.md#open-a-terminal).

The checkout host uses `dist/ade-server` with the separate core in `dist/ade-hc`. It reads `ade-host.json` in the checkout if present, otherwise the account's [host configuration](host.md#configure-the-execution-account). To deploy elsewhere, build the [self-contained server](host.md#install-an-execution-host) and [gateway](gateway.md#get-the-executable).

### Private HTTPS for ade-web

This connects a browser to an existing gateway. It does not add an execution host. The gateway accepts one extra HTTPS origin alongside loopback. Use a private reverse proxy that preserves `Host` (including the port) and `Origin` and supports WebSocket upgrades.

For example, run [Tailscale Serve](https://tailscale.com/docs/features/tailscale-serve) on the gateway computer and leave it running. This example routes browser traffic from port 9443 to the gateway's default local port.

```sh
tailscale serve --https=9443 http://127.0.0.1:17835
```

Merge `"ade_web_origin": "https://devbox.example.ts.net:9443"` into the gateway's [configuration](#configuration). Substitute the HTTPS origin printed by Serve. Include any nondefault port and use a lowercase DNS name without a path. Reserve this origin for Portico to isolate browser drafts and preferences.

Restart only the gateway, request a fresh code and open the HTTPS address. Loopback and HTTPS share workspace data and require separate sign-ins. For **403** on the home page, check the configured hostname and port against the proxy's `Host` header. To return to loopback only, remove the field, restart the gateway and stop its proxy route.

## Configuration

Use [config.example.json](../config.example.json) as a starting point. Keep the file private and outside version control. Restart the gateway after editing it.

| Gateway | Configuration file | How to load changes |
| --- | --- | --- |
| Checkout | `config.json` in the project root | Stop the gateway with Ctrl+C, then run `mise run ade-web` |
| Foreground binary | `config.json` in the working directory or `serve --config /path/to/config.json` | Restart the same command |
| Managed gateway | `~/.config/portico/config.json` | `systemctl --user restart portico.service` |

With no explicit file, `serve` uses built-in defaults when the working directory has no `config.json`. In that case `doctor` first looks for the managed configuration. Use `doctor --config /path/to/config.json` when checking a particular installation.

| Optional field | Behavior |
| --- | --- |
| `ade_web_port` | Loopback port, default `17835`. Changing the port changes the browser origin and requires a fresh login. |
| `ade_web_origin` | One extra [private HTTPS browser address](#private-https-for-ade-web). |
| `ade_pair_targets` | Allowed HTTPS origins for new [host pairings](host.md#use-your-own-private-proxy). By default the gateway checks Tailscale peers on port 8443. A list replaces that policy. An empty list disables new invitations. |
| `ade_hosts` | [Fixed connections](host.md#operator-managed-connections) by ID. A nonempty map replaces automatic Studio discovery. Hosts paired in the browser are stored separately. |

Keep host IDs stable for tasks and layouts. The gateway stores its registry, credentials, host identities, workspace, tasks and password verifier together under `~/.local/state/portico/standalone/`. See [lifecycle and recovery](host.md#lifecycle-and-recovery) before moving or restoring state.

## Run as a user service

For a standalone executable, use the [managed gateway installer](gateway.md#install-a-managed-gateway). To run directly from a checkout, stop the foreground gateway, run `mise run web-build` and adjust `WorkingDirectory` and `ExecStart` in [the sample unit](../deploy/portico.service) to match your installation. Save the unit as `~/.config/systemd/user/portico.service`. Both installation methods use that unit name. Choose one.

```sh
systemctl --user daemon-reload
systemctl --user enable --now portico.service
mise run ade-web-login
```

After a checkout update, rebuild with `mise run web-build`, restart the service, reload the browser and sign in again. To stop and disable it, run `systemctl --user disable --now portico.service`. For live development, see [Contributing](../CONTRIBUTING.md).

## Sign-in and recovery

Request a code as the gateway's Linux user. Use `mise run ade-web-login` from a built checkout, `~/.local/bin/portico login` for a managed install or the foreground binary's `login` command. The code works once for five minutes. A gateway restart ends existing logins.

- **Set a password.** Open **Settings → Login password**. Choose 15–128 printable characters. The login field accepts either the password or a one-use code.
- **Change or recover a password.** Enter the current password or an unused code. If locked out, use one code to sign in and another to authorize the change. Saving invalidates other logins and unused codes. Five failed password checks within 60 seconds temporarily limit password attempts. Codes remain available.
- **Idle lock.** By default, terminals become read-only after 15 minutes without interaction. The gateway expires the login after 60 minutes. Adjust [automatic locking](guide.md#automatic-locking) in **Settings → Security**.
- **Sign out.** Save drafts and finish transfers first. **Settings → Sign out** disconnects terminals and uploads sharing this browser login. Other logins and running programs continue. If a login expires, sign in on the same page to recover in-memory drafts. Reloading, closing the page or explicitly signing out discards them. Check the destination before retrying an interrupted transfer.

If a gateway reports that its socket or state is in use, inspect `systemctl --user status portico.service` and `ss -xlpn | grep "portico-code-$(id -u)-ade-web"` on the gateway machine. Use `ps -p PID -o tty,args` with the reported process ID to identify a foreground instance before restarting it.

## Add a host

Choose [HTTPS pairing](host.md#add-the-host-in-the-browser) for an invitation, [OpenSSH](ssh.md) for an existing alias or [fixed connections](host.md#operator-managed-connections) for operator-provisioned endpoints. Adding a host leaves the browser address unchanged. Use **Test** on the host card to check connectivity.

### Host appearance

In **Settings → Hosts**, select a host icon to preview a color and symbol. Choose **Save appearance** to apply the changes to the session list, pane titles and Overview. Refresh other devices to see them.
