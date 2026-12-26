# Testing

[Documentation](README.md) · [Contributing](../CONTRIBUTING.md) · [Results](results.md)

## Local checks

Follow [setup](setup.md) first. Start with the smallest check that exercises the change. Run from the repository root.

| Change | First check |
| --- | --- |
| Documentation links, anchors and mise tasks | `mise run check-docs` and `git diff --check` |
| Browser state, imports and translations | `mise run check-ui` or a focused `mise exec -- node --test frontend/workspace/sync.test.ts` |
| Gateway | `mise run web-build` to refresh embedded assets, then `mise exec -- go -C server test ./internal/web/...` |
| Execution server | `mise exec -- go -C server test ./internal/disk` or the owning package |
| Gateway concurrency | `mise exec -- go -C server test -race ./internal/web` |
| Integration client | `mise run test tests.test_files` accepts module, class or method names. Omit the name for discovery. |
| Browser workflow | `mise run check tabs drag` or another selection below |
| Broad integration or release | `mise run check-local` builds and runs documentation, lint, unit, integration and local browser checks |

`check-ui` runs strict model checks, browser type checks, import checks, translation validation and Node tests without a gateway. Exercise dynamic messages in a browser.

### Browser and protocol scenarios

Use `mise run setup` and `mise run ade-setup` for the clients, server and disposable terminal core. Set `HC_TEST_BIN` to test a specific core. Install Chromium with `mise exec -- .venv/bin/playwright install chromium --only-shell`. TLS fixtures use OpenSSL. Fixed comparisons and the full suite need Git 2.41+ on PATH. The optional `tui` scenario needs vi and tmux.

`mise run check` builds the fixtures and lists the [available scenarios and groups](../tests/local_checks.py). Pass one or more names to run a selection.

| Workflow | Example |
| --- | --- |
| Shared layout, tab switching and dragging | `mise run check sync tabs drag` |
| Phone replies across hosts | `mise run check reply` |
| Silent socket loss and host restart | `mise run check stall host-return` |
| File transfers and pinned comparisons | `mise run check write commit-pane` |
| Agent delivery and permissions | `mise run check prompt-receipt permission-peek` |
| Terminal focus and composition | [Input checks](#terminal-focus-and-ime) |

Use the same runner for individual scenarios and groups. For example, the earlier file, phone and workspace test wrappers correspond to `mise run check files`, `mise run check mobile` and `mise run check desktop`. Use `mise run check sequence host-return` for the combined connection scenarios.

Before calling browser modules directly, run `mise run browser-build`. For example, with Firefox installed through Playwright, run `mise exec -- python -m tests.tools_e2e --browser firefox tabs`. Scenarios that inspect internal state use `dist/probe/app.bundle.js`. The isolated input page loads the engine and input probes separately. Keep probes out of production builds and measure startup with the production entry.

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

### Fixtures and boundaries

Use a [disposable host](../tests/ade_fixture.py), private state and temporary ports. Never point tests at a live user's socket, checkout, gateway or model account. Share [browser interactions](../tests/ui.py) and use [simulated ACP providers](../tests/fake_acp_provider.py).

The [gateway fixture](../tests/gateway.py) isolates credentials and state per test. The [browser client](../tests/web_client.py) gets a one-use login from its broker. Use the [Unix socket client](../tests/host_client.py) for independent host assertions. The [restart case](../tests/test_gateway_restart.py) exercises continuity across gateway processes. To test a native gateway from `mise run web-bundle`, set `PORTICO_TEST_GATEWAY` to its absolute path.

- Check the Go package that owns the behavior first. For a protocol change, also exercise the authenticated browser route through a real isolated binary. Cover Unix and HTTPS connections, incompatible handshakes, a revoked credential and a gateway reconnect.
- For files, verify cancellation before commit, a conflicting destination, permissions, stale versions and interrupted downloads. A failed host must never fall back to the gateway filesystem.
- For a release, test installation, pairing, update and rollback on clean Linux x86-64 and ARM64 machines. Record server, core and protocol versions. Test the user service after logout and confirm what happens to a disposable active shell and an active ACP request before documenting continuity guarantees.
- For terminal changes, check that two pages can choose different input states. Switch tabs and hosts, interrupt a connection, then reconnect in both modes. Only the focused pane should receive typed input. Keystrokes during an outage must never be replayed.

### Terminal focus and IME

Use `mise run check ghostty input host`. The Ghostty scenario blocks the WebAssembly download, checks that the pane closes its socket and verifies that input during the failure never reaches the PTY after **Retry**. The input scenario checks cursor visibility, blink scheduling, synchronized frames, focus report bytes and the textarea position at double pixel density. The host scenario uses two live shells. It switches via the title, margin and canvas, drags the divider, types a command and checks search, lock and reconnect.

For native validation, open a disposable shell, run a full-screen TUI such as Pi or Codex and start Chinese composition near the bottom. Move the insertion point horizontally, resize the pane and repeat. The underlined pinyin should update as you type and stay visible near the right edge. The candidate window should follow the insertion point even if the TUI hides the hardware cursor. Cancel once, commit once and check for missing or duplicated text. Simulated composition cannot verify a particular operating system's candidate popup.

To diagnose a native IME, open a writable pane and run `(await import(document.querySelector('script[type=module]').src)).traceTerminalIME()` in the browser console. Focus the terminal and reproduce the issue within 30 seconds. The local `[IME]` log shows elapsed milliseconds, event types, data lengths, textarea length and selection offsets. It omits text and key values. An `onData` entry shows engine output. Ghostty filters device replies before this event. Check the child process separately to confirm which bytes reached the PTY.

### Performance probes

Run `mise run browser-build` first. Run probes one at a time on an idle machine. Compare the same workload on both builds. Record revision, platform, sample count, network settings, latency, resource use and limitations alongside [the results](results.md). Separate browser task time, driver CPU and whole-process measurements.

| Command | Workload |
| --- | --- |
| `mise exec -- python -m tests.ade_latency` | Compare direct PTY and gateway round trips with identical echoes and bursts. Python CPU measures only the driver. |
| `mise exec -- python -m tests.ade_upload_latency` | Upload two 10 MiB files over a private TLS fixture and verify their contents. |
| `mise exec -- python -m tests.ade_startup` | Chromium opens a shared terminal with a cold cache and reloads the page at 2 Mbit/s. |
| `mise exec -- python -m tests.ade_panes` | Fit a four-pane terminal tab, switch keyboard focus with a populated tab strip and return from another tab. |
| `mise exec -- python -m tests.ade_weak_link` | Compare compression on a rate-limited terminal. Add `--browser` for Chromium echo and reconnect or `--slowdown` for a 500 ms slowdown at each burst. They can be combined. |
| `mise exec -- python -m tests.ade_parked` | A hidden full-screen program repaints while a foreground PTY records keys. Counts decoded bytes on loopback. Use `--logs` for regular output or `--history` to leave a scrolled viewer attached. Add `--hold` to the default or `--logs` run to pause reattachment and verify the inert preview. Add `--slow-probes` to delay only foreground pings and observe the background budget. |
| `mise exec -- python -m tests.ade_agent_stream` | A disposable ACP adapter streams a long reply over a throttled Chromium connection. Add `--split` to verify two concurrent tail readers on one host. |
