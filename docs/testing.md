# Testing

[Home](../README.md) · [Contributing](../CONTRIBUTING.md) · [Results](results.md)

## Local checks

Complete [setup](setup.md) first. The browser tests require Playwright Chromium and its runtime libraries. With Rex and OpenSSL on PATH, run the local suite from the project root.

```sh
mise exec -- .venv/bin/playwright install chromium --only-shell
mise run check-local
```

This builds the editor, runs Ruff and unit tests, then checks the browser, file transfers, graphics, motion and rendering serially. It launches private Rex servers on ephemeral Unix sockets and ignores remote test overrides. Each private server has its own home directory and state. The tests still share the host's filesystem. The Vim and tmux check runs when both `vi` and `tmux` are available. Use Vim for `vi`.

For individual local checks, leave `REX_TEST_DOWNLOAD` unset.

```sh
mise run test
mise run files-test
mise run appearance-test
mise run password-test
mise run input-test
mise run tools-test
mise run arrange-test
mise run workspace-local
mise exec -- python -m tests.bootstrap_probe
```

The last four commands require `rex` on PATH. They launch disposable daemons with private sockets, state and home directories. The browser checks also use ephemeral HTTP ports. They can run alongside a daily workspace. The private hosts share the local filesystem.

- `tools-test` covers workspace membership and deletion on desktop, session navigation on phones, input restoration, layout migration, tab ordering, split focus and undo across tabs, quick switch and keyboard focus, delayed path checks, drag and drop, file staging and cancellation, detached drafts, small visual viewports, theme changes, size takeover, export and clipboard across multiple Unicode chunks, split and session undo, data and control interruptions, notifications, a loopback listener and exit codes. It simulates notification permission and tab visibility. Its data fault injector cuts aiohttp's underlying test transport. Recheck that fault injection on aiohttp upgrades.
- `arrange-test` checks drag previews, pane moves, tab merges, keyboard placement, cancellation, cross-workspace moves, undo, limits and restoration. It covers overflowing tabs on resize, wheel scrolling and keyboard navigation. Disposable echo terminals verify that moves preserve live connections, drafts, locks and input isolation. One scenario switches a four-pane tab to the phone view, sends a reply to just one pane and restores the desktop layout. A native Rex split checks that two blocks travel together between workspaces while keeping separate tabs and locks.
- `workspace-local` runs desktop and touch workflows with two private Rex servers. The phone checks cover progress, switching hosts with an unsent draft, explicit input, simulated IME events, portrait and landscape navigation, sizing and read-only recovery. A desktop-sized terminal checks the visible prompt, scrollback during new output and return to live output. The fixture maps IDs B and C to Unix sockets. Use the live checks below to exercise a real tunnel. Physical keyboards and phone input methods need separate device checks.
- `tests.bootstrap_probe` compares attach plus data connect against bootstrap for the same terminal. See [the benchmark results](results.md#terminal-connection-setup--2026-12-21) for the workload and limits.

For layout changes, you can repeat the same scenarios with other installed Playwright engines. The title drag and keyboard merge cases catch differences in hit testing and Shift+F10 handling. The default local suite only requires Chromium.

```sh
mise exec -- python -m tests.arrange_e2e --browser firefox
mise exec -- python -m tests.arrange_e2e --browser webkit
```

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
