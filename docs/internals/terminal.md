# Terminal lifecycle and rendering

[Architecture](../architecture.md) · [Protocol](../protocol.md) · [Testing](../testing.md)

The execution server owns terminal identity and coordinates viewers. The core holds the PTY. Ghostty reconstructs a screen for each attached browser. Follow [the stream contract](../protocol.md#terminals) when changing frame handling.

## Attach and grid ownership

Each browser observes the PTY independently. A host-side [hub](../../server/internal/terminal/stream.go) serializes authorized input through a single lazily attached writer. This separates the right to type from resizing, so a phone reply can leave the desktop grid intact. The [pinned core](../../server/cmd/build/main.go) is 0.1.23. On 0.1.20 a first observer could resize a detached terminal. Rerun the observer and handoff cases in [the stream checks](../../server/internal/terminal/terminals_test.go) on upgrades.

On the released 0.1.23 core the last typing viewer leaving resets a terminal to the headless grid, usually 200 × 120. The host drops the departing viewer and releases its size ownership immediately but keeps an existing healthy writer for up to six seconds with no Web viewers. This spans the first two reconnect delays. It still drains output and never sends input or a resize during this window. A native viewer can take over. After expiry the core can reflow output. A host restart also discards the writer. Remove the timer and its tests once all supported cores include the [upstream fix](https://github.com/herdrdev/herdr-core/commit/659a754703124dea701df9d4a2b9b3852006723f).

An observer uses [ordered size control](https://github.com/herdrdev/herdr-core/blob/b7a5ad18f4c96ed49d1242d7aa43dc07abfde70e/schema/README.md#L89-L135) when both `hello.features` and its attach reply confirm `size_control`. The core then preserves soft wraps in its initial paint and retains the grid when the writer detaches. The hub closes immediately when empty. A size notice precedes the output it applies to. Its leader flag never changes Web permissions. The separate writer keeps the existing automatic reply protocol. Legacy observers use `resize_notifications` and the grace period. Version strings alone cannot distinguish these builds. Never guess where a line wrapped by counting columns. Two identical grids can have different logical breaks.

An attachment requests 1,000 history lines followed by a VT screen paint and live output. Ghostty suppresses replies during restore and one eligible viewer can answer live device queries through a channel separate from user input. Reconnection follows the current page input setting. Finished check output is a bounded plain-text capture, with control characters filtered before replay. A single Ghostty renderer keeps input, snapshots and resizing on the same path. WebAssembly is required. A failed load disconnects the viewer and offers a manual retry with input disabled. Revisit a second engine only for a demonstrated deployment need that outweighs maintaining two input and rendering paths.

## Passive reads

An independent host must be able to show an excerpt without sending input. With [hc 0.1.23](https://github.com/herdrdev/herdr-core/blob/v0.1.23/crates/herdr-core/src/api.rs#L394-L446), any positive history limit can [scroll a full-screen program](https://github.com/herdrdev/herdr-core/blob/v0.1.23/crates/herdr-core/src/stitch.rs#L168-L209). An application can switch screens between a mode check and a read. Use `terminal.read(lines=0)` for live IDs and mark the screen sample incomplete. Request history only for a terminal already marked `finished` on the same core connection. The host asks for 2,000 extra lines and this core caps the result at 1,000.

The gateway always uses the passive [snapshot route](../../server/internal/terminal/terminals.go). Revisit live history when the core offers an atomic, passive read. Verify mouse-tracking applications and alternate screens with `mise run check prompts tui` after each core upgrade.

## Input and focus

One local switch gates keyboard, paste and draft submission across the page. The page stores this preference in session storage. Per-terminal overrides made navigation depend on how a terminal was opened and added an extra unlock after recovery. The page owns a single control in the desktop tab bar or the phone navigation and reply bars. Keeping it outside the terminal grid avoids a resize when locking. The transport separately tracks when a connection can accept input. Only the focused pane accepts user input. Losing focus invalidates asynchronous clipboard operations. No keystrokes queue for later delivery.

The gateway derives the stream’s required `local_input` selector from the terminal ID. A ready stream permits typing on the focused pane if the page switch is on. Switching tabs or locking a page does not send an access request. A disconnected stream can never hold input for a replacement connection.

Parking a viewer sends a one-way visibility update. The hidden viewer releases size control and stops answering device queries. Returning does not wait for a response. Multiple active clients may type concurrently, so user input can interleave. A single renderer answers automatic terminal queries. Revisit coordination if the product adds shared operator roles or exclusive writers.

With latency display enabled, two high RTT samples or a persistent send queue highlight local drafting. A short underline marks local input dispatch. Traffic and pongs can come from unrelated output, so the mark expires on a timer and conveys no delivery guarantee. Mobile quick choices briefly disable only the tapped button. Interrupts, Escape and physical keys remain repeatable.

The composer (`.terminalDraft`) is a non-modal docked panel inside each pane on desktop (resizable via drag handle) and a bottom sheet on phones. It supports inline `@` remote path autocomplete and keeps terminal output visible and scrollable while drafting. Confirmations use non-blocking popovers so background terminal streams keep rendering.

Parking a viewer also remembers whether the user was editing a draft. Otherwise a return can route the next edit into the program. The draft focus preference survives cache eviction independently of the page switch. A background pane defers editor focus until the user returns. A direct click on the program always wins.

## Transfer and rendering pressure

A key echo shares the ordered output stream with logs and full-screen redraws. ADE negotiates WebSocket permessage-deflate independently on the browser and remote HTTPS host connections to reduce time queued behind bulky output. Local Unix sockets skip compression. Older peers can decline it without changing the terminal protocol. Compression costs memory per connection and CPU for incompressible data. Revisit it with the [limited link probe](../results.md#limited-link-echo) if these costs dominate. The client still waits for PTY output because a program can transform or suppress input, including passwords.

Keep Ghostty's existing WebAssembly module. The [limited link experiment](../results.md#limited-link-echo) shows that a key can spend hundreds of milliseconds behind output before a browser could paint it. Measure transport and browser work separately. Consider another lazily loaded WebAssembly module only if a specific computation dominates interactive delay and a prototype improves end-to-end latency including loading and data transfer costs.

Two visible-terminal RTT samples at or above 120 ms on one connection constrain work on that host. A sample below 90 ms, expiry after 24 seconds without a fresh sample, hiding the pane or disposing its connection releases that observation. The badge setting only changes presentation. This heuristic responds to sustained latency. It can also throttle a distant host with spare capacity, and brief dips can pass between probes. Revisit the thresholds with [competing traffic measurements](../results.md#foreground-and-background-traffic) before adding protocol changes.

Each tab stores a split tree, local focus and an optional shared name. The selected tree alone owns the mounted panes. Keeping every tab mounted would tie the number of renderers and live connections to the number of open tasks. A small [read-only cache](../../frontend/app/terminal-cache.ts) allows warm returns without requiring a terminal to stay connected for its layout to survive. Evict a parked ADE viewer after 128 KiB of alternate-screen output or 512 KiB of ordinary logs to bound background work. Under sustained latency those thresholds drop to 32 KiB and 128 KiB respectively. Count decoded bytes separately so a burst of logs cannot immediately evict a newly opened full-screen program. The PTY continues running and a return uses the normal fresh snapshot and access checks. Skip traffic-based eviction for active scrollback, search and selections because reattachment only requests 1,000 recent rows. Revisit this budget if the core offers a cheaper lossless resume.

Eviction of an ADE viewer for traffic or capacity may leave a copy of the Ghostty text canvas for 90 seconds, keyed by the original target object. Limit each copy to one megapixel and keep at most four on desktop or one on narrow screens. A returning pane marks the pixels as the last known screen while awaiting a fresh paint. Nothing is replayed into the terminal. Authentication changes clear the cache.

## Browser connection recovery

A broken network path can leave the browser's WebSocket open. Each visible pane checks for inbound traffic every 12 seconds, even with the latency badge hidden. It waits for the initial screen before sending pings. Any frame counts as activity on arrival, so a busy renderer or a delayed pong cannot interrupt flowing output. Hiding a pane or suspending the browser's timers resets the count.

After a user edit with no inbound traffic for one second, a visible pane with an empty browser send queue probes every four seconds. This covers silent full-screen applications without predicting their response or replaying edits. Any incoming frame restores normal probing. Focus reports alone never accelerate probing.

If the browser still has outgoing data queued one second after editing, [feedback](../../frontend/app/feedback.ts) samples the queue once per second until it drains. A ping would wait behind the same bytes, so ordinary liveness checks continue. The faster schedule resumes after draining only if the pane has remained silent. While bytes remain queued, the [network policy](../../frontend/terminal/network.ts) limits uploads and parked terminal output on the same host. This signal expires after four seconds without a sample. A fast pong can coexist with queued uploads, so each signal clears independently. These observations do not estimate available bandwidth.

Terminal details has a collapsed network section. Opening it refreshes local counters once per second without extra network probes. RTT covers the gateway and target host. Sent and received bytes count uncompressed WebSocket message payloads, including control messages. Queued output counts pending terminal deltas until the writer completes. Successful automatic recovery counts and elapsed time survive redials of the same pane and target, including failed attempts. The counters retain no payloads and stay in memory. The [browser measurements](../results.md#terminal-uplink-pressure-and-diagnostics--2026-12-26) distinguish key echo and rendering from round-trip time.

After three silent intervals the pane replaces its connection without waiting for the old socket to close. The old connection loses input immediately. The new one restores the same target under the page input setting, preserves its draft and warns about uncertain input without buffering or replaying keystrokes. A single latency timeout only clears the badge.

On independent hosts, a stream handshake returning HTTP 404 or 410 triggers a separate terminal listing. A proxy can fail a single route while the PTY is live. A failed listing or a listed live terminal lets the browser retry. A completed terminal uses the host's read-only capture. A confirmed missing identity stops automatic retries and keeps the target in the layout until the user closes it. During redial the pane retains its last renderer outside the input and resize paths, releasing it on the next snapshot or disposal. The retained frame is local and cannot reconstruct a process after a core restart.

## Ghostty rendering and input

A duplicate device response can become an editor command. [The Ghostty adapter](../../static/ghostty-engine.ts) separates typed `reply` events before ghostty-web combines them with input. The host accepts replies from one eligible renderer. Filtering escape sequences would discard real keystrokes with identical bytes. Replace the `takeHostEvents` interception when the upstream API separates replies. Run `mise run check ghostty input clipboard tui` to verify the bytes received by a disposable PTY, including input after reconnect, bracketed paste, repeated IME commits and Vim commands.

The browser's keyboard focus, the page input switch and the application's cursor mode are independent. Ghostty schedules blinks on every visible cursor, even in unfocused splits. The adapter hides the cursor only in the renderer's live and synchronized frames when focus or input is lost. This stops blink wakeups without changing the program's VT state or emitting synthetic input. Retire the override once the unmodified renderer passes `mise run check cursor` for unfocused and locked panes.

Native IME candidates follow the browser textarea. Ghostty leaves that element at the origin. The adapter follows the cursor in CSS pixels on focus, composition start and render, including horizontal moves and hidden cursors. It leaves the native context menu in control while open. On upstream changes, remove each workaround in turn and run [the focus and IME checks](../testing.md#terminal-focus-and-ime). Retire the workaround when those cases pass without it.

The adapter also limits ghostty-web’s 100 ms composition duplicate check to the commit task. A repeated character in the next task can be intentional. On upgrades, run `mise run check input` with that private field access removed first. Both native paste and `beforeinput` with `insertFromPaste` go through the same multiline confirmation and page input check.

In legacy keyboard mode, the adapter preserves Ctrl+I and Ctrl+M as Tab and Return. Applications that enable the Kitty keyboard protocol keep native encoding. Remove the aliases once the unmodified engine passes the Ctrl+A through Ctrl+Z checks in `input`. Ghostty also focuses its hidden textarea on canvas touchend. The history controller intercepts swipes and read-only taps. Recheck that interception with `mise run check resize display` when upstream distinguishes a tap from a pan.

Ghostty handles synchronized output (DEC 2026). For an unsynchronized output chunk ending with a full screen clear (`CSI 2 J`), wait up to 40 ms for the next message to avoid drawing an empty frame. A control record ends the batch. Kitty PNGs use native APC parser stops to locate image commands across writes. Unsupported images can be omitted without interrupting terminal text.

Ghostty paints cell backgrounds, selection, cursor and decorations separately from text. The adapter skips drawing plain space glyphs on the pane's own canvas to reduce the cost of TUI repaints. On upgrades, try `mise run check display rendering` without the override and remove it if it no longer improves latency. The display check compares pixels with native Canvas drawing, including decorated and selected spaces.

Terminal file links use the active buffer's cells. The adapter converts Ghostty's zero-based link ranges at the boundary. JavaScript string offsets count UTF-16 units, while the terminal counts cells. Map both ends through the cell widths and resolve relative paths against the original block’s absolute directory. A display path such as `~/src` can refer to a different home on each host. The `links` check covers a wrapped diagnostic with wide characters and an exact line jump.

## Clipboard and image paste

The terminal engine owns the Web selection. Programs may draw their own selection and request mouse reports. The client reserves right-clicks on a Web selection or with Alt before they can reach the PTY. Ordinary Ctrl+C must remain usable as an interrupt. System paste and menu paste use the program's bracketed paste mode. Only the active, focused, writable pane can accept OSC 52 writes. Clipboard reads requested by programs are ignored.

For [image paste](../terminal.md#paste-screenshots), the execution server validates the PNG and foreground process before inserting a path. Staged images can survive cancellation. A later paste cleans up old files in the server’s private attachments directory.
