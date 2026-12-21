# Testing

[Home](../README.md) · [Contributing](../CONTRIBUTING.md) · [Results](results.md)

## Local checks

Complete [setup](setup.md) first. The browser tests require Playwright Chromium and its runtime libraries. Leave `REX_TEST_DOWNLOAD` unset for local file checks.

```sh
mise run test
mise exec -- .venv/bin/playwright install chromium --only-shell
mise run files-test
mise run appearance-test
mise run password-test
mise run input-test
```

To diagnose a native IME, open a writable pane and run `traceTerminalIME()` in the browser console. Focus the terminal and reproduce the issue within 30 seconds. The local `[IME]` log shows elapsed milliseconds, event types, data lengths, textarea length and selection offsets. It omits text and key values. An `onData` entry shows xterm output before the client filters device replies.

## Integration tests with Rex

Use dedicated test hosts. These commands can create temporary sessions, write files and connect to remote machines. Replace `devbox` with a trusted test SSH alias.

```sh
mise run doctor
mise run display-test
mise run tui-test
mise run https-test
mise run activity-test
mise run native-files-test
REX_TEST_SSH=devbox mise run machines-test
REX_TEST_SSH=devbox mise run write-test
```

| Task | Prerequisites and scope |
| --- | --- |
| `doctor` | Checks configured endpoints and API compatibility. |
| `display-test` | Uses local Rex and Chromium. Checks fragmented screen clears, dense color frames, paired buffers, PNG replacement, search, history retention and simulated touch scrolling. |
| `tui-test` | Requires local Rex, vi backed by Vim, and tmux. Exercises editing and shortcuts in a disposable session. |
| `https-test` | Requires OpenSSL and Rex. Uses temporary certificates, a loopback mutual TLS proxy, a temporary cat pane and a private directory in `/var/tmp`. Does not test network identity policy. |
| `activity-test` | Checks session creation, drag and menu ordering, title changes, search, rename, OSC 7501 events and deletion in two Chromium pages. Accepts `REX_TEST_SOCKET`. |
| `native-files-test` | Creates a temporary Rex FS session and private directory in `/var/tmp`, transfers random data both ways and cleans up. |
| `machines-test`, `write-test` | Create temporary sessions or files on the specified SSH host. |

For remote `https-test` and `native-files-test`, set both `REX_TEST_SOCKET` and `REX_TEST_SSH` for the same account and host. SSH prepares and cleans up the fixture. Native transfers use the Rex data channel. The native file probe downloads a random marker to verify the destination before uploading.

## Live HTTPS without SSH

Run the following as the Web service user on the Web host. Replace `HOST_ID` with the ID at the start of a line from the first command.

```sh
mise run doctor
mise run https-live-test HOST_ID
```

The target must be an enabled HTTPS host on the allowlist. The official Rex CLI starts a temporary Python 3 session on the target and creates a private directory in `/var/tmp`. An isolated Web instance connects over real HTTPS/WSS. Chromium checks echo, read-only recovery after disconnection, filename conflicts and downloaded bytes.

The test removes the directory and checks that the session exited. If the network fails during cleanup, check the full session ID printed by the test. It does not change production host settings or verify authorization for other devices. On Linux, the browser helper can use preinstalled user libraries in `~/.local/share/rex-web/playwright/lib` and a sibling `fonts.conf`.

## Legacy probes

The older dual-host, model attachment and performance scripts assume a dedicated environment. Their `B` and `C` labels are fixture IDs. A normal installation needs neither field. The probes default to the local socket and `/run/user/<uid>/rex-web/c.sock` from [tunnel.sh](../tunnel.sh). Set `REX_TEST_SSH` to a test alias instead of adding a legacy tunnel to the application configuration.
