# Testing

[Home](../README.md) · [Contributing](../CONTRIBUTING.md) · [Results](results.md)

## Local checks

Start with the smallest scenario that exercises the change. After [setup](setup.md), use `mise run check` to list local browser and protocol checks without running any. Pass one or more names to run them once each. For example, `mise run check tabs drag` checks tab switching and drag operations. A phone reply change usually needs only `mise run check reply`.

| Change | Choose the relevant names after `mise run check` |
| --- | --- |
| Independent hosts and terminal continuity | `host`, `stall`, `terminal-journey`, `reflow`, `terminal-missing`, `host-return`, `parallel-input`, `details-target`, `prompts`, `program-records`, `pairing` |
| Split views, keyboard focus and references | `pane-start`, `pane-identity`, `pane-return`, `pane-history`, `tab-preview`, `inspector`, `file-finder`, `inline-comments`, `review-passage`, `task-focus`, `task-references`, `reference-reader`, `check-peek`, `attention`, `resources`, `tree-preview`, `commit-pane`, `targets` |
| ACP, collaboration and recovery | `agents`, `prompt-receipt`, `permission-peek`, `reports`, `parallel-reports`, `fixed-review`, `review-updates`, `report-locations`, `review-checks`, `review-record`, `review-issue`, `report-handoff`, `quote-return`, `task-agent`, `agent-recovery`, `agent-draft-recovery` |
| All three groups above | `independent` |
| Independent host and official Rex in the same browser split | `mixed` (requires both runtimes) |
| Opt-in official Rex actions, desktop chooser, partial execution and lost replies | `rex-actions` with a private Rex server. Use `tests.test_rex_actions` for scope and ticket checks. |
| ADE inbox, task edits across browsers, phone replies, worktree launch, review and cross-host verification | `tasks`, `launch`, `review`, `collaboration`, `verification` (group `ade`) |
| Workspace membership, cross-device sync and conflict recovery, tab order and migration, quick switch, session undo | `workspaces`, `sync`, `tabs`, `navigation`, `pane-identity`, `pane-return`, `sessions` |
| Drag and merge, keyboard placement, workspace transfer, moving a pane, tab overflow, native blocks | `drag`, `keyboard`, `transfer`, `move`, `overflow`, `blocks` |
| Phone progress, draft and send, extra keys and simulated IME, size ownership, workspace and split navigation | `overview`, `reply`, `keys`, `resize`, `phone-layout` |
| Desktop cursor, context menu, file dock, sign-out and read-only restore | `cursor`, `clipboard`, `dock`, `restore` |
| Ghostty startup, snapshot and title, glyph widths, raw input, recovery under the page input setting and pane isolation | `ghostty` |
| Terminal file links, paths, attachments and drafts, export, port discovery, notifications | `links`, `paths`, `drafts`, `history`, `ports`, `notifications` |
| Terminal input, silent WebSocket loss, Rex connection recovery, output across reloads, theme sync, session events | `input`, `stall`, `reconnect`, `sequence`, `theme`, `activity` |
| Appearance, password, idle locking, file browser, local writes, native transfers, HTTPS bridge | `appearance`, `password`, `idle`, `files`, `write`, `native-files`, `https` |
| Display, images, animation, rendering, Vim and tmux | `display`, `image`, `motion`, `rendering`, `tui` |

For Python changes, select a module or method directly. Use `mise run test` without arguments for all unit tests. The full suite needs Git 2.41 or later on the test process's `PATH` for fixed commit comparisons, even if the running host has a separate [Git executable](host.md#install-an-execution-host).

```sh
mise run test tests.test_sessions
mise run test tests.test_sessions.Sessions.test_move_session
```

For shared code, choose representative scenarios for affected consumers or use a group from `mise run check`. The existing `tools-test` and `arrange-test` tasks run the `tools` and `arrange` groups. The `workspace-local` task runs all two-host desktop and phone scenarios. Keep new scenarios independent of earlier selections. Put common interactions in `tests/ui.py` and behavior-specific assertions in the scenario.

Browser checks require Playwright Chromium and its runtime libraries. Install the browser once with `mise exec -- .venv/bin/playwright install chromium --only-shell`. Build the editor with `mise run build` after changing `editor.js` or its dependencies. Checks using Rex need `rex` on PATH. The HTTPS fixture also needs OpenSSL.

Both `mise run check` and `mise run check-local` ignore remote test overrides and use disposable hosts where needed. Each Rex daemon has a private socket, home and state. Hosts still share the local filesystem. The desktop and phone fixtures connect directly to private socket B and reach C through a loopback TLS bridge. The single-host `phone-layout` scenario belongs to both `arrange` and `mobile`. It verifies that a phone reply reaches just one pane and preserves the desktop split. Simulated touch and IME events cover specific sequences. Validate native keyboard behavior on a physical device when relevant.

### Limited network links

Use the private ADE runtime for these measurements. Run one at a time on an otherwise idle machine. See the [network measurements](results.md#restoring-a-terminal-on-a-limited-link) for assumptions and limits.

| Command | Workload |
| --- | --- |
| `mise exec -- python -m tests.ade_startup` | Chromium opens a shared terminal with a cold cache and reloads the page at 2 Mbit/s. |
| `mise exec -- python -m tests.ade_weak_link` | Compare separate and combined initial input grants, then measure key echo when idle and after a log burst, with and without compressed WebSockets. |
| `mise exec -- python -m tests.ade_panes` | Fit a four-pane terminal tab, switch keyboard focus with a populated tab strip and return from another tab. |
| `mise exec -- python -m tests.ade_parked` | A hidden full-screen program repaints while a foreground PTY records keys. Counts decoded bytes on loopback. Use `--logs` for regular output or `--history` to leave a scrolled viewer attached. Add `--hold` to the default or `--logs` run to pause reattachment and verify the inert preview. |
| `mise exec -- python -m tests.ade_agent_stream` | A disposable ACP adapter streams a long reply over a throttled Chromium connection. Add `--split` to verify two concurrent tail readers on one host. |
| `mise exec -- python -m tests.ade_upload_latency` | Chromium uploads two 10 MiB files over a delayed gateway-to-host TLS link. Requires OpenSSL. |

Use `mise run test tests.test_assets tests.test_ade_proxy` for version changes, conditional responses and upload acknowledgements. Use `mise run check write https` for local cancellation, queued transfers and native Rex transfers.

### Independent execution

After the Web setup and Chromium installation, run `mise run ade-setup` to install the pinned core. The following checks run without an installed Rex server or a model account.

```sh
mise run test tests.test_hc tests.test_hc_stream tests.test_ade_host tests.test_ade_status tests.test_ade_slow_viewer tests.test_pairing tests.test_host_bundle tests.test_ade_proxy tests.test_acp tests.test_acp_review
mise run check independent
```

The tests start private cores, hosts and a Web gateway in temporary directories. They use a disposable Git repository and [Echo](agents.md#try-without-a-model) over stdio. The HTTPS test uses a local test CA. The `host` scenario also checks Vim when available. For a compatible development build set `HC_TEST_BIN` to its absolute path. The full runner skips the independent browser group and the mixed check if no compatible executable can be found. Explicitly requesting the group fails in that case.

Use `mise run check terminal-journey` for a desktop paste across frames, tab moves and a reconnect with input enabled with real PTY size and input assertions. On a core upgrade, try this scenario with immediate writer detach before keeping the [disconnect workaround](architecture.md#independent-host).

Run `mise run check reflow` with the pinned executable and again with `HC_TEST_BIN` pointing at a candidate. It copies full-width rows, an intentional line break and a space followed by wide characters. A negotiated observer must preserve all three after a read-only reload. The legacy run reports the soft-wrap limitation separately. Clipboard writes are intercepted inside Chromium.

Use `mise run check pane-return` to check where the first keystroke goes after closing a file tree or a Git view. The fixture also moves the read-only opener and removes a background split.

Use `mise run check file-finder` to search a five-level path from two full-screen PTYs, check the host, line and next key, drop a late result and keep a file in a new pane. Use `mise run check inline-comments` to review the same file from two terminal splits, switch inspectors with a selection and a comment in progress, change HEAD without touching the file and recover the text after the patch disappears.

Use `mise run check tree-preview` to browse ten files in a full four-pane tab, interrupt a read and check that neither draft, the TUI grid nor shared layout changes. A second case switches tabs in the same frame as a scroll and checks fresh content at the saved position.

Use `mise run check tab-preview` to browse same-name splits running four raw PTYs. It checks terminal keys, grid sizes, layout writes, socket activity, direct keyboard selection, a locked neighbor and a local draft. A second case previews an agent, files, a document and a fixed Git comparison without reading files or showing the unsent message.

Run `mise run check agent-draft-recovery` to restart a private host and reopen a missing conversation's unsent text by task or undo. The scenario checks a second browser, an identically named agent, explicit deletion and sign-out.

With Rex on PATH, run `mise run check mixed` to verify that the two runtimes coexist and recover independently. For a headless measurement of PTY echo latency, burst throughput and Python CPU, use [the relay probe](results.md#relay-cost).

For [pairing](host.md#connect-a-remote-host-over-https), run `mise run test tests.test_pairing tests.test_host_bundle` and `mise run check pairing`. The [browser case](../tests/pairing_e2e.py) uses a private CA and two disposable execution hosts. It verifies desktop keyboard and paste handling, a real terminal, reload with input enabled, phone access, disabling and re-enabling the same host and revoking the grant. The [bundle case](../tests/test_host_bundle.py) extracts the archive into an empty directory and checks that a grant survives a host restart. The CLI checks simulate the Tailscale commands and leave the system service manager alone.

For a remote smoke test, use a disposable account or private state directory, a dedicated core, a [private HTTPS endpoint](host.md#connect-a-remote-host-over-https) and an isolated gateway. Close the installation shell and check that the gateway can still reach the host. Interrupt only the test connection while a delayed command writes a unique marker. Restore it and check that the same terminal reattaches using the page switch with the marker present once. End only temporary terminals and remove the test endpoint before stopping the test host and its core.

To reproduce the [earlier ARM64 interruption test](results.md#remote-and-restart-checks), a temporary SSH forward of the test host's `host.sock` can simulate link loss. This checks recovery only. It does not exercise TLS, bearer authentication or WebSocket upgrades through the HTTPS proxy.

### Broader checks

- Use `mise run check-local` for a broad integration change or a release. It includes the editor build, Ruff, all unit tests and all local scenarios. The optional `tui` check requires both `vi` backed by Vim and `tmux`.
- For engine-specific layout issues, run the affected cases in an installed engine, for example `mise exec -- python -m tests.arrange_e2e --browser firefox drag keyboard`. WebKit uses `--browser webkit`.
- Run `mise exec -- python -m tests.tools_e2e --browser webkit ghostty links` for the default terminal and wrapped file paths in WebKit. Use `--browser firefox` for Firefox. These checks need the corresponding Playwright browser installed.
- The `idle` scenario advances the browser clock to simulate sleep. It checks the first returning key, locked splits, lock and draft recovery across tabs, and isolation from another login. `tests.test_passwords` covers service-side expiration with a live stream.
- The `agent-recovery` scenario uses a model-free stdio fixture to exercise explicit history lookup, pagination, cancellation, stale results, active-session exclusion and continuing a restored conversation.
- Use `attention` to check grouped incidents, snooze and cycling between blocked panes. Use `check-peek` to inspect a failure from a second host and add a summary to a terminal or conversation draft. It also checks late capture responses, read-only input, PTY size and the run count.
- The `reports` scenario sends a review to a disposable collaborator in a separate Git checkout, opens the current diff and verifies that only an explicit summary starts a turn on the lead.
- The `parallel-reports` scenario dispatches distinct questions to three offline reviewers. It covers partial cancellation, out-of-order results, one selective summary and a stale selection in another browser.
- The `review-issue` scenario inspects an oversized response through the inbox, preserves both drafts and acknowledges the issue after the lead ends.
- The `fixed-review` scenario checks separate worktrees, exact revisions, partial delivery and lost acknowledgements with model-free reviewers.
- The [review-updates scenario](../tests/review_updates_e2e.py) separates committed corrections from later edits, switches ranges during a slow response and sends a follow-up after a stale confirmation. It also rejects a changed revision before checkout and creates a fresh reviewer without sending a prompt, changing the selection or losing either draft.
- The [report-locations scenario](../tests/report_locations_e2e.py) follows a citation after the author advances and the reviewer leaves. It checks line numbers on both sides of an insertion, delayed and stale responses, unlisted paths and returning to one of two reports. It adds both kinds of citation to a draft and advances the recipient from another client before sending.
- Run `mise run test tests.test_review_checkout tests.test_review_checks` for worktree identity, dispatch and recovery. The desktop [review-checks scenario](../tests/review_checks_e2e.py) advances the author after review, checks the requested commit twice and selects the earlier failure for a summary. It interrupts a launch response and recovers the original terminal. It also rejects a summary, loses the next acknowledgement and automatic lookup, then verifies that a manual receipt check leaves exactly one lead turn.
- The [review-record scenario](../tests/review_record_e2e.py) restarts a private ADE host, verifies a dirty check directory, interrupts navigation and moves both recorded worktrees. It checks the original two commits, fallback to the check folder and rejection of an unrelated repository at the old path.
- The `report-handoff` scenario checks an editable quotation between two private hosts. It verifies the combined draft, no prompt on confirmation, explicit sending and stale source and target handling.
- [Prompt receipts](../tests/prompt_receipt_e2e.py) drops acknowledgements for a grant, a permission answer and an ordinary prompt. It checks repeated read-only lookups, missing requests, identical edits and task switches while a reply is in flight.
- [In-place permission review](../tests/permission_peek_e2e.py) checks a competing browser, a child request, lost acknowledgements and an incomplete proposal. It returns to an inline comment selection without writing the shared layout, resizing either PTY or sending input.
- [Quote return](../tests/quote_return_e2e.py) changes the receiving conversation after the excerpt reaches the draft and again during review. It covers one-time delegation, reconnection and exact message delivery.
- The `task-agent` scenario starts ACP from the task form, verifies the checkout and two independent unsent drafts, and closes the dialog while a response is still pending.
- The `prompts` scenario checks Ghostty result numbering, split and cancelled OSC 133 sequences, read-only navigation, full-screen application keys and marker loss after reconnection on a private PTY.
- The `stall` scenario drops frames on one independent terminal WebSocket without closing it. It covers a stalled first paint, delayed probes during output and sleep, recovery under the page input setting, draft retention and continued keyboard focus in the other pane.
- The `terminal-missing` scenario restarts a host with its original core and then an empty core while another host remains active. It checks the retained frame, input isolation, draft recovery and retrying the original address.
- The [host-return scenario](../tests/host_return_e2e.py) parks and evicts terminal views on two private hosts. It checks a verified outage, a failed refresh, a restart missed while the page is hidden and draft focus and immediate typing after recovery.
- [Parallel input](../tests/parallel_input_e2e.py) checks simultaneous typing, independent size control and rapid warm returns without new sockets or access requests. It also delays legacy access replies while switching. The `mixed` check toggles both transports with socket sends intercepted and verifies the local lock across reload.
- The `reconnect` scenario cuts aiohttp's underlying test transport. Recheck that fault injection on aiohttp upgrades. The `notifications` scenario simulates permission and tab visibility.
- To compare attach plus data connect against bootstrap, run `mise exec -- python -m tests.bootstrap_probe`. See [the benchmark results](results.md#terminal-connection-setup--2026-12-21) for the workload and limits.

### Terminal focus and IME

Use `mise run check input host`. The input scenario checks cursor visibility, blink scheduling, synchronized frames, focus report bytes and the textarea position at double pixel density. The host scenario uses two live shells. It switches via the title, margin and canvas, drags the divider, types a command and checks search, lock and reconnect.

For native validation, open a disposable shell, run a full-screen TUI such as Pi or Codex and start Chinese composition near the bottom. Move the insertion point horizontally, resize the pane and repeat. The underlined pinyin should update as you type and stay visible near the right edge. The candidate window should follow the insertion point even if the TUI hides the hardware cursor. Cancel once, commit once and check for missing or duplicated text. Simulated composition cannot verify a particular operating system's candidate popup.

To diagnose a native IME, open a writable pane and run `traceTerminalIME()` in the browser console. Focus the terminal and reproduce the issue within 30 seconds. The local `[IME]` log shows elapsed milliseconds, event types, data lengths, textarea length and selection offsets. It omits text and key values. An `onData` entry shows engine output. Ghostty filters device replies before this event. Check the child process separately to confirm which bytes reached the PTY.

## Integration tests with Rex

- `mise run check https` uses a private Rex daemon, a test CA and a loopback mutual TLS bridge. It covers host management, reconnects, login expiry, directory operations, screenshot paste and transfers. The image test simulates the foreground process and checks the actual PNG file and the terminal receiving its path. Use `native-files` to exercise the byte protocol alone.
- `mise run check files write` uses disposable local directories. It needs no running terminal. `mise run check clipboard` covers Web versus application selections and mouse reporting. `mise run check tui` exercises actual Vim and tmux.
- `mise run latency` measures key-to-pixel time with a private local Rex instance. The old remote comparison is historical.
- The short tasks `machines-test`, `workspace-test`, `mobile-test` and `e2e` select isolated scenarios. Prefer `mise run check` followed by a scenario name. Direct module invocations that accept `REX_TEST_SOCKET` should only use a dedicated daemon.

## Live HTTPS

Run the following as the Web service user on the Web host. Replace `HOST_ID` with the ID at the start of a line from the first command.

```sh
mise run doctor
mise run https-live-test HOST_ID
```

The target must be an enabled HTTPS host on the allowlist. The official Rex CLI starts a temporary Python 3 session on the target and creates a private directory in `/var/tmp`. An isolated Web instance connects over real HTTPS/WSS. Chromium checks echo, recovery under the page input setting after disconnection, filename conflicts and downloaded bytes.

The test removes the directory and checks that the session exited. If the network fails during cleanup, check the full session ID printed by the test. It does not change production host settings or verify authorization for other devices. On Linux, the browser helper can use preinstalled user libraries in `~/.local/share/rex-web/playwright/lib` and a sibling `fonts.conf`.

## Optional live model test

`mise run codex-test` sends an actual model message. Use a dedicated, already running test session labeled `rwcodex-*`, `rwpi-*` or `rwagy-*`. Set `CODEX_TEST_SESSION` to its full ID, `REX_TEST_AGENT` to the matching program and `REX_TEST_HOST` to a configured host ID (default local). Check the target first and clean up the test session and uploaded images afterwards. This test is excluded from the local checks.

### Comparing terminal engines

Use `mise run check ghostty display input clipboard tui` for the current engine. The `display` scenario compares native and optimized canvas pixels, split redraws, search across screen changes, touch scroll and Kitty images. Use `mise run check rendering` for [key-to-pixel timings](results.md#ghostty-default--2026-12-23) and a mixed-language log on a fixed 123 × 32 grid. Run timings on an otherwise idle machine.

The following probe reproduces the initial package comparison. It predates the current Ghostty adapter. Run `mise exec -- .venv/bin/python -m tests.terminal_comparison` for the historical baseline. The optional variants use extracted npm packages outside the worktree. The probe only measures browser behavior and never connects to a PTY. See [results](results.md#terminal-engine-comparison).

```sh
tmp=$(mktemp -d)
mkdir "$tmp/ghostty" "$tmp/graphemes"
mise exec -- npm pack --ignore-scripts --pack-destination "$tmp" ghostty-web@0.4.0 @xterm/addon-unicode-graphemes@0.4.0
tar -xzf "$tmp/ghostty-web-0.4.0.tgz" --strip-components=1 -C "$tmp/ghostty"
tar -xzf "$tmp/xterm-addon-unicode-graphemes-0.4.0.tgz" --strip-components=1 -C "$tmp/graphemes"
mise exec -- .venv/bin/python -m tests.terminal_comparison --ghostty "$tmp/ghostty" --graphemes "$tmp/graphemes"
```
