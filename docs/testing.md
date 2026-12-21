# Testing

[Home](../README.md) · [Contributing](../CONTRIBUTING.md) · [Results](results.md)

## Local checks

Start with the smallest scenario that exercises the change. After [setup](setup.md), use `mise run check` to list local browser and protocol checks without running any. Pass one or more names to run them once each. For example, `mise run check tabs drag` checks tab switching and drag operations. A phone reply change usually needs only `mise run check reply`.

| Change | Choose the relevant names after `mise run check` |
| --- | --- |
| Workspace membership, tab order and migration, quick switch, session undo | `workspaces`, `tabs`, `navigation`, `sessions` |
| Drag and merge, keyboard placement, workspace transfer, moving a pane, tab overflow, native blocks | `drag`, `keyboard`, `transfer`, `move`, `overflow`, `blocks` |
| Phone progress, draft and send, extra keys and simulated IME, size ownership, workspace and split navigation | `overview`, `reply`, `keys`, `resize`, `phone-layout` |
| Desktop cursor, context menu, file dock, sign-out and read-only restore | `cursor`, `clipboard`, `dock`, `restore` |
| Paths, attachments and drafts, export, port discovery, notifications | `paths`, `drafts`, `history`, `ports`, `notifications` |
| Terminal input, data and control recovery, theme sync, session events | `input`, `reconnect`, `theme`, `activity` |
| Appearance, password, file browser, native transfers, HTTPS bridge | `appearance`, `password`, `files`, `native-files`, `https` |
| Display, images, animation, rendering, Vim and tmux | `display`, `image`, `motion`, `rendering`, `tui` |

For Python changes, select a module or method directly. Use `mise run test` without arguments for all unit tests.

```sh
mise run test tests.test_sessions
mise run test tests.test_sessions.Sessions.test_move_session
```

For shared code, choose representative scenarios for affected consumers or use a group from `mise run check`. The existing `tools-test` and `arrange-test` tasks run the `tools` and `arrange` groups. The `workspace-local` task runs all two-host desktop and phone scenarios. Keep new scenarios independent of earlier selections. Put common interactions in `tests/ui.py` and behavior-specific assertions in the scenario.

Browser checks require Playwright Chromium and its runtime libraries. Install the browser once with `mise exec -- .venv/bin/playwright install chromium --only-shell`. Build the editor with `mise run build` after changing `editor.js` or its dependencies. Checks using Rex need `rex` on PATH. The HTTPS fixture also needs OpenSSL.

Both `mise run check` and `mise run check-local` ignore remote test overrides and use disposable hosts where needed. Each Rex daemon has a private socket, home and state. Hosts still share the local filesystem. The desktop and phone fixtures map B and C to two private sockets. The single-host `phone-layout` scenario belongs to both `arrange` and `mobile`. It verifies that a phone reply reaches just one pane and preserves the desktop split. Simulated touch and IME events cover specific sequences. Validate native keyboard behavior on a physical device when relevant.

### Broader checks

- Use `mise run check-local` for a broad integration change or a release. It includes the editor build, Ruff, all unit tests and all local scenarios. The optional `tui` check requires both `vi` backed by Vim and `tmux`.
- For engine-specific layout issues, run the affected cases in an installed engine, for example `mise exec -- python -m tests.arrange_e2e --browser firefox drag keyboard`. WebKit uses `--browser webkit`.
- The `reconnect` scenario cuts aiohttp's underlying test transport. Recheck that fault injection on aiohttp upgrades. The `notifications` scenario simulates permission and tab visibility.
- To compare attach plus data connect against bootstrap, run `mise exec -- python -m tests.bootstrap_probe`. See [the benchmark results](results.md#terminal-connection-setup--2026-12-21) for the workload and limits.

To diagnose a native IME, open a writable pane and run `traceTerminalIME()` in the browser console. Focus the terminal and reproduce the issue within 30 seconds. The local `[IME]` log shows elapsed milliseconds, event types, data lengths, textarea length and selection offsets. It omits text and key values. An `onData` entry shows xterm output before the client filters device replies.

## Integration tests with Rex

Use dedicated test hosts. These commands can create temporary sessions, write files and connect to remote machines. Replace `devbox` with a trusted test SSH alias. Set `REX_TEST_SOCKET` to a disposable local Rex socket for the browser and transfer tests listed below. The remote side of an SSH test still uses its configured target.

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
| `https-test` | Requires OpenSSL and Rex. Checks mutual TLS over loopback, reconnects, expired browser logins, read-only folders, text and image previews, exact downloads, attachments and native transfers. With `REX_TEST_SSH` set, use an alias for the same test server and account to check switching SSH access. Network identity policy needs a separate check. |
| `activity-test` | Checks session creation, drag and menu ordering, title changes, search, rename, OSC 7501 events and deletion in two Chromium pages. Accepts `REX_TEST_SOCKET`. |
| `native-files-test` | Creates a temporary Rex FS session and private directory in `/var/tmp`, transfers random data both ways and cleans up. |
| `machines-test`, `write-test` | Create temporary sessions or files on the specified SSH host. |

`display-test`, `tui-test`, `activity-test`, `image-test`, `motion-test` and `render-test` accept `REX_TEST_SOCKET` for a local, dedicated daemon. The last three map the fixture named `C` to this socket. For remote `https-test` and `native-files-test`, set both `REX_TEST_SOCKET` and `REX_TEST_SSH` for the same account and host. SSH prepares and cleans up the fixture. Native transfers use the Rex data channel. The native file probe downloads a random marker to verify the destination before uploading.

## Live HTTPS without SSH

Run the following as the Web service user on the Web host. Replace `HOST_ID` with the ID at the start of a line from the first command.

```sh
mise run doctor
mise run https-live-test HOST_ID
```

The target must be an enabled HTTPS host on the allowlist. The official Rex CLI starts a temporary Python 3 session on the target and creates a private directory in `/var/tmp`. An isolated Web instance connects over real HTTPS/WSS. Chromium checks echo, read-only recovery after disconnection, filename conflicts and downloaded bytes.

The test removes the directory and checks that the session exited. If the network fails during cleanup, check the full session ID printed by the test. It does not change production host settings or verify authorization for other devices. On Linux, the browser helper can use preinstalled user libraries in `~/.local/share/rex-web/playwright/lib` and a sibling `fonts.conf`.

## Legacy probes

The older dual-host, model attachment and performance scripts assume a dedicated environment unless you use the local overrides above. Their `B` and `C` labels are fixture IDs. A normal installation needs neither field. The probes default to the local socket and `/run/user/<uid>/rex-web/c.sock` from [tunnel.sh](../tunnel.sh). Set `REX_TEST_SSH` to a test alias instead of adding a legacy tunnel to the application configuration.
