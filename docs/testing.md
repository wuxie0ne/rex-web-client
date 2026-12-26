# Testing

[Home](../README.md) · [Contributing](../CONTRIBUTING.md) · [Results](results.md)

## Gateway and host

Run `mise exec -- go -C server test ./...` for both Go services. For concurrency changes include `mise exec -- go -C server test -race ./internal/web`. Browser scenarios build the embedded gateway and launch it on a disposable port with private state and a dedicated login socket. Run `mise run web-bundle` to build both Linux architectures. Set `PORTICO_TEST_GATEWAY` to an absolute binary path to check a matching native bundle. The private HTTPS fixture builds its DNS-enabled test command once per Python process. Each test still owns its gateway process, certificate, credentials, ports and state.

Run `mise run test` for integration tests. The [browser client](../tests/web_client.py) gets a one-use login through the isolated broker. The [host client](../tests/host_client.py) talks directly to a temporary Unix socket for setup and independent assertions. Use [the restart case](../tests/test_gateway_restart.py) to check terminal continuity and persistence across gateway restarts. Keep implementation-level checks beside their Go packages.

## Choosing a test layer

Identify the failure a change could cause and which component can observe it. If a shared function enforces the rule, exercise its edge cases there. Add a higher-level case when crossing that boundary introduces a distinct risk.

| Question | Where to check |
| --- | --- |
| What happens if a peer notification overtakes a local save? | Use the [layout journal](../frontend/workspace/sync.test.ts) with explicit revisions. Reserve `sync` for two pages and real storage. |
| Which uploads can start, and how does an active upload respond to a smaller window? | Use [transfer tests](../frontend/transport/upload.test.ts). Keep real WebSocket cancellation and on-disk checks in `write`. |
| Is a resource path valid? Can a pinned comparison mix commit lengths? | Table cases in [Go layout tests](../server/internal/web/layout_test.go). |
| Can two writers both commit the same revision? | Concurrent Go tests with the race detector. Verify the public conflict response and revision notification through the [HTTP client](../tests/test_workspaces.py). |
| Will a deployed page load its assets? | Follow the embedded HTML, check load order and fetch the referenced files. Bundle counts and generated comments can change. |
| Does a phone reply reach the original terminal after switching hosts? | Run the `reply` browser scenario with disposable terminals. |

Before adding a scenario, check the [registry](../tests/local_checks.py) for a workflow that already reaches the same state. Extend it if the new assertion belongs to the same user action. Keep separate tests for independently reproducible failures, especially cancellation, lost replies and authorization changes.

## Local checks

Start with the smallest scenario that exercises the change. After [setup](setup.md), use `mise run check` to list local browser and protocol checks without running any. Pass one or more names to run them once each. For example, `mise run check tabs drag` checks tab switching and drag operations. A phone reply change usually needs only `mise run check reply`.

| Change | Choose the relevant names after `mise run check` |
| --- | --- |
| Independent hosts and terminal continuity | `host`, `stall`, `terminal-journey`, `reflow`, `terminal-missing`, `host-return`, `parallel-input`, `details-target`, `prompts`, `program-records`, `pairing` |
| Split views, keyboard focus and references | `pane-start`, `pane-identity`, `pane-return`, `pane-history`, `tab-preview`, `inspector`, `file-finder`, `inline-comments`, `review-passage`, `task-focus`, `task-references`, `reference-reader`, `check-peek`, `attention`, `resources`, `tree-preview`, `commit-pane`, `targets` |
| ACP, collaboration and recovery | `agents`, `prompt-receipt`, `permission-peek`, `reports`, `parallel-reports`, `fixed-review`, `review-updates`, `report-locations`, `review-checks`, `review-record`, `review-issue`, `report-handoff`, `quote-return`, `task-agent`, `agent-recovery`, `agent-draft-recovery` |
| ADE inbox, task edits across browsers, phone replies, worktree launch, review and cross-host verification | `tasks`, `launch`, `review`, `collaboration`, `verification` (group `ade`) |
| Workspace membership, cross-device sync and conflict recovery, tab order and focus, quick switch, session undo | `workspaces`, `sync`, `tabs`, `navigation`, `pane-identity`, `pane-return`, `sessions` |
| Drag and merge, keyboard placement, workspace transfer, moving a pane, tab overflow | `drag`, `keyboard`, `transfer`, `move`, `overflow` |
| Phone progress, draft and send, extra keys and simulated IME, size ownership, workspace and split navigation | `overview`, `reply`, `keys`, `resize`, `phone-layout` |
| Desktop cursor, context menu, file dock, sign-out and read-only restore | `cursor`, `clipboard`, `dock`, `restore` |
| Terminal file links, paths, drafts and notifications | `links`, `paths`, `drafts`, `notifications` |
| Terminal input, silent WebSocket loss and recovery | `ghostty`, `input`, `stall`, `host-return`, `sequence` |
| Appearance, password, idle locking, file browser and transfers | `appearance`, `password`, `idle`, `files`, `write` |
| Display, images, animation, rendering, Vim and tmux | `display`, `image`, `motion`, `rendering`, `tui` |

Run `mise run setup` and `mise run ade-setup` before running gateway tests. In a build-only checkout, add the test clients with `mise run setup-tests`. Rebuild the binary after Go changes. Use a disposable Git repository with Git 2.41 or later on the test process's PATH to exercise fixed comparisons. Install Chromium once with `mise exec -- .venv/bin/playwright install chromium --only-shell`. Loopback TLS fixtures also use OpenSSL.

```sh
mise exec -- go -C server test ./internal/disk
mise exec -- go -C server test ./...
mise run test tests.test_files tests.test_git_evidence tests.test_sessions
mise run check host pairing host-return
```

Run `mise run check-ui` for the frontend without building either service. It checks the TypeScript model in strict mode, type-checks the browser UI, verifies ES imports and runs Node tests. For one module use `mise exec -- node --test frontend/workspace/sync.test.ts`. Production TypeScript compiles without Node globals. The test configuration adds Node types. The lint task checks literal translation calls and Chinese template labels against the English catalog. Dynamic messages still need browser coverage.

`mise run check` builds the browser fixtures automatically. Before invoking browser modules directly, run `mise run browser-build` to refresh the production gateway and the separate `dist/probe/app.bundle.js` used by scenarios that inspect internal state. The isolated input page also loads `dist/probe/engines.js` and `dist/probe/terminal-input.js` with the embedded Ghostty adapter, fonts and WebAssembly runtime. Startup measurements use the production entry. Keep probe access out of production code.

Use `mise run check-local` for broad changes and release verification. The [scenario registry](../tests/local_checks.py) maps each name to its fixture. Keep scenarios independent of earlier selections and share browser interactions in [tests/ui.py](../tests/ui.py). Tests must never target a live user's socket, checkout, paired gateway or model account. Use the [disposable server fixture](../tests/ade_fixture.py) and simulated ACP programs.

### Server and gateway

- Check the Go package that owns the behavior first. For a protocol change, also exercise the authenticated browser route through a real isolated binary. Cover Unix and HTTPS connections, incompatible handshakes, a revoked credential and a gateway reconnect.
- For files, verify cancellation before commit, a conflicting destination, permissions, stale versions and interrupted downloads. A failed host must never fall back to the gateway filesystem.
- For a release, test installation, pairing, update and rollback on clean Linux x86-64 and ARM64 machines. Record server, core and protocol versions. Test the user service after logout and confirm what happens to a disposable active shell and an active ACP request before documenting continuity guarantees.
- For terminal changes, check that two pages can choose different input states. Switch tabs and hosts, interrupt a connection, then reconnect in both modes. Only the focused pane should receive typed input. Keystrokes during an outage must never be replayed.

### Limited network links

Use the private ADE runtime for these measurements. Run one at a time on an otherwise idle machine. See the [network measurements](results.md#restoring-a-terminal-on-a-limited-link) for assumptions and limits.

| Command | Workload |
| --- | --- |
| `mise exec -- python -m tests.ade_latency` | Compare direct PTY and gateway round trips with identical echoes and bursts. Python CPU measures only the driver. |
| `mise exec -- python -m tests.ade_upload_latency` | Upload two 10 MiB files over a private TLS fixture and verify their contents. |
| `mise exec -- python -m tests.ade_startup` | Chromium opens a shared terminal with a cold cache and reloads the page at 2 Mbit/s. |
| `mise exec -- python -m tests.ade_panes` | Fit a four-pane terminal tab, switch keyboard focus with a populated tab strip and return from another tab. |
| `mise exec -- python -m tests.ade_weak_link` | Compare compression on a rate-limited terminal. Add `--browser` for Chromium echo and reconnect or `--slowdown` for a 500 ms slowdown at each burst. They can be combined. |
| `mise exec -- python -m tests.ade_parked` | A hidden full-screen program repaints while a foreground PTY records keys. Counts decoded bytes on loopback. Use `--logs` for regular output or `--history` to leave a scrolled viewer attached. Add `--hold` to the default or `--logs` run to pause reattachment and verify the inert preview. Add `--slow-probes` to delay only foreground pings and observe the background budget. |
| `mise exec -- python -m tests.ade_agent_stream` | A disposable ACP adapter streams a long reply over a throttled Chromium connection. Add `--split` to verify two concurrent tail readers on one host. |

Keep the workload and network settings fixed across builds. Record interaction latency, resource use and measurement limitations in [results](results.md).

### Terminal focus and IME

Use `mise run check ghostty input host`. The Ghostty scenario blocks the WebAssembly download, checks that the pane closes its socket and verifies that input during the failure never reaches the PTY after **Retry**. The input scenario checks cursor visibility, blink scheduling, synchronized frames, focus report bytes and the textarea position at double pixel density. The host scenario uses two live shells. It switches via the title, margin and canvas, drags the divider, types a command and checks search, lock and reconnect.

For native validation, open a disposable shell, run a full-screen TUI such as Pi or Codex and start Chinese composition near the bottom. Move the insertion point horizontally, resize the pane and repeat. The underlined pinyin should update as you type and stay visible near the right edge. The candidate window should follow the insertion point even if the TUI hides the hardware cursor. Cancel once, commit once and check for missing or duplicated text. Simulated composition cannot verify a particular operating system's candidate popup.

To diagnose a native IME, open a writable pane and run `(await import(document.querySelector('script[type=module]').src)).traceTerminalIME()` in the browser console. Focus the terminal and reproduce the issue within 30 seconds. The local `[IME]` log shows elapsed milliseconds, event types, data lengths, textarea length and selection offsets. It omits text and key values. An `onData` entry shows engine output. Ghostty filters device replies before this event. Check the child process separately to confirm which bytes reached the PTY.
