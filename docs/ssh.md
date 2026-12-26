# Connect a host through OpenSSH

[Documentation](README.md) · [Gateway configuration](setup.md#configuration) · [Execution hosts](host.md)

Use this when the Linux gateway already has an SSH alias for a Linux execution account. [Install and start ADE Server](host.md#start-a-local-or-ssh-host) on the execution machine first. No pairing invitation is needed. The connector forwards one private Unix socket. Terminals, agents, files and Git still use the same ADE Server. The browser connects only to the gateway.

The forwarded socket grants the gateway user the execution account's ADE privileges. Use a trusted SSH configuration and a private gateway account. No network listener, separate SSH key store or public HTTPS endpoint is required.

## Check the alias

Run these commands **on the gateway** as the user running Portico. Replace `build` with an existing OpenSSH alias and use the remote account's actual absolute socket path throughout.

- Verify the SSH host key independently before accepting it. Check that `ssh -o BatchMode=yes -o StrictHostKeyChecking=yes build true` succeeds for an account with shell access. The connector uses the system SSH client, including configured identities, host names, ports and jump hosts. Use a dedicated alias without extra forwards, startup commands or interactive prompts.
- The remote SSH server must allow local Unix socket forwarding (`AllowStreamLocalForwarding local` or `yes`). Check the server's state directory for `host.sock`. The default is `~/.local/state/portico/host/host.sock` on the execution machine. Expand the remote home directory yourself.
- Use short paths. Linux socket paths must fit in 107 bytes. The connector rejects colons, dollar signs and percent signs in socket paths.

### Test the forwarded socket

On the gateway, use [the connector](../scripts/portico-ssh) and [the user service template](../deploy/portico-ssh@.service) from the checkout. A standalone gateway needs only these two project files for the SSH connection. Keep their `scripts/` and `deploy/` paths for the examples below. The helper uses Bash and the system OpenSSH client.

For a one-off check, run the connector in the foreground. Use a separate runtime directory so this check cannot collide with a managed instance.

```sh
runtime=$(mktemp -d)
printf '%s\n' "$runtime/portico-ssh-build/host.sock"
XDG_RUNTIME_DIR="$runtime" scripts/portico-ssh build /home/dev/.local/state/portico/host/host.sock
```

In a second terminal, replace the example path with the printed path.

```sh
curl -q --noproxy '*' --unix-socket /tmp/EXAMPLE/portico-ssh-build/host.sock \
  --max-time 10 -sS -o /dev/null -w '%{http_code}\n' http://localhost/v1/info
```

Expect **200**, or **401** if the host requires a fixed token. An established SSH connection alone does not prove the remote socket is reachable. Stop the foreground process with Ctrl+C. Remove only the disposable directory you just created.

## Run persistently

On the gateway, install the helper and template once. The service instance name is the SSH alias. Use letters, digits, dots, underscores and hyphens, starting with a letter or digit.

```sh
install -Dm755 scripts/portico-ssh "$HOME/.local/bin/portico-ssh"
install -Dm644 deploy/portico-ssh@.service "$HOME/.config/systemd/user/portico-ssh@.service"
install -d -m700 "$HOME/.config/portico/ssh"
printf '%s\n' 'REMOTE_SOCKET=/home/dev/.local/state/portico/host/host.sock' \
  > "$HOME/.config/portico/ssh/build.conf"
systemctl --user daemon-reload
systemctl --user enable --now portico-ssh@build.service
printf '%s\n' "$XDG_RUNTIME_DIR/portico-ssh-build/host.sock"
```

The service runs in the user manager's environment. If authentication relies on an SSH agent, make its socket available to that manager. For unattended operation the manager and credentials must remain available after logout. The connector disables connection sharing and agent forwarding, checks known host keys, and uses SSH keepalives. systemd recreates the private runtime directory and restarts the tunnel after disconnects.

## Register the forwarded host

Merge the following into the [gateway configuration](setup.md#configuration). Replace `/run/user/1000` with the literal path prefix printed above. An explicit `ade_hosts` map replaces automatic Studio discovery. Keep existing host IDs and entries. The gateway ID may differ from the SSH alias.

```json
{
  "ade_hosts": {
    "studio": {
      "label": "Studio",
      "socket": "~/.local/state/portico/host/host.sock"
    },
    "build": {
      "label": "Build",
      "socket": "/run/user/1000/portico-ssh-build/host.sock"
    }
  }
}
```

If the server requires a [fixed token](host.md#operator-managed-connections), add `token_file` to the gateway entry with its private local copy. Restart the gateway after changing its configuration. [Check the connection from the gateway](host.md#check-the-connection-from-the-gateway) before launching work. A reconnect replaces the local socket and the gateway rechecks the host identity. Keep the same host ID bound to the same execution account.

## Recovery and removal

- Inspect `systemctl --user status portico-ssh@build.service` and the local journal. Keep host details private. Check the host key, alias, service credentials, forwarding permission and remote socket path. A missing remote socket can recover without an SSH restart once ADE Server starts.
- After changing the alias or its environment file, run `systemctl --user restart portico-ssh@build.service`. The service owns its runtime directory exclusively. The helper refuses to replace any existing listener.
- To remove the connection, run `systemctl --user disable --now portico-ssh@build.service`, remove the gateway entry and restart the gateway. This disconnects viewers. Running terminals and remote files remain on the execution host.
