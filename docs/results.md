# Test results

[Home](../README.md) · [Reproduce the checks](testing.md) · [Protocol notes](protocol.md)

These spot checks cover several builds using Chromium on Linux. Mobile checks used browser viewports. Physical phones and Windows desktops were not tested.

## Scrollback and redraws · 2026-12-20

The local display test runs a disposable Rex process at a target of 30 frames per second for 54 frames per scene. Chromium counts distinct frame labels and blank first rows at xterm render events. These are renderer observations, not physical display FPS.

| Synthetic scene | Before | After |
| --- | --- | --- |
| Full clears separated from the next draw by 10 ms | 52 blank renders in one run | 0 blank renders |
| 20 rows of 76 independently colored half-blocks, DOM renderer | 17 distinct labels in one run | 48–54 distinct labels across runs |

A separate forced software WebGL run showed 10 distinct color frames. In a diagnostic run that bypassed hardware detection to exercise automatic fallback, the pane switched to DOM and showed 37. Normal automatic selection avoids known software WebGL implementations. No physical GPU or personal Codex recap was tested.

The browser restored 5,000 lines after reloading inside the alternate screen, then exiting it. Separate checks covered same-ID PNG updates and deletion, navigation under incoming output, a 390-pixel touch viewport and persisted limits. Startup and read-only reload checks used isolated home directories with Codex 0.179.0 (default and inline), Pi 1.10.0 and agy 1.6.1. No prompts were submitted.

### Repeated PNGs during scrolling

An isolated Chromium check moved the same 1200 × 700 PNG across nine rows of an alternate screen. Each update included one short line and the full image (350,224 bytes of Kitty commands in 4,096-character chunks). Over 30 updates after three warmups, time from input to the terminal parser through `img.decode()` was 24.9 ms median and 64.4 ms p95 at `66db678`. With payload reuse and compact parser markers it was 4.3 ms median and 7.3 ms p95. These timings exclude transport, the TUI process and final screen presentation. They measure identical retransmissions, not changing animation frames.

`mise run display-test` checks movement without replacing the image URL, changed pixels under the same ID, fragmented input, cursor ordering, sharing and disposal. It does not enforce timing thresholds.

## Vim and tmux input · 2026-12-20

In a temporary local Rex session, xterm device replies reached Vim as keystrokes during startup. One mode report ended in `y`. Before the fix, typing `iHello World`, pressing Esc and entering `:wq` saved a blank line followed by ` World`. After the fix, the same steps saved `Hello World`. The input filter preserves focus reports and relies on xterm 6's internal `onUserInput` event. Retest it after xterm upgrades.

`mise run tui-test` checked that query replies stayed out of the input stream. It exercised Esc, `yyp`, Chinese text paste, Ctrl+[, save and exit, and checked the resulting file. With tmux 3.5a on a separate socket it covered the default Ctrl+B prefix followed by `c`, `p`, `n`, `%`, Left, `[`, `"` and `d`. It also checked `q` to leave copy mode, Ctrl+C to interrupt sleep and Ctrl+D to close a shell pane. All 55 unit tests passed. Remote terminals, physical keyboards and browser-reserved shortcuts were outside this run.

## Login password · 2026-12-20

All 55 unit tests passed. `mise run password-test` used isolated Chromium and temporary state to check setup, password changes and subsequent login. The live endpoint and password were untouched.

## Host appearance · 2026-12-20

The 52 unit tests at this stage covered automatic color assignment for 17 existing hosts, manual selection, validation, rollback and connection preservation. `mise run appearance-test` used temporary records and simulated events. It checked cancel and save, remote host styles, the session list, pane titles, Overview and persistence across browser contexts.

English desktop and Simplified Chinese mobile settings were exercised. Icon alignment and overflow were checked at widths of 320, 360, 390 and 410 pixels. This test used neither production endpoints nor physical phones or live transfers.

## Multiple hosts and transfers · 2026-12-19 to 2026-12-20

- Official Rex 1.0.1 with API revision 31 worked over a local Unix socket, SSH forwarding and HTTPS/WSS. Existing panes were opened read-only. Temporary processes exercised echo, resizing and session management. Interrupting the test tunnel left the local terminal usable. Restoring it allowed the remote pane to reconnect.
- Direct HTTPS checks covered the first screen, echo, read-only reconnection, name conflicts, cancellation and download contents. A 390-pixel viewport downloaded 825,354 random bytes without SSH and matched the original. An isolated TLS test covered linking optional SSH, switching to the directory tree and unlinking SSH.
- File tests included folder operations, canceled uploads, image preview, edit conflicts and deletion. Atomic replacement still allows a race with an external writer after the last version check.
- Chromium attached to an already running Codex instance. A pasted PNG appeared as a removable attachment. After manual submission the model read a random marker. Pi read a file path and agy showed a media attachment. These findings apply to the application versions tested.

## What reconnection proved

The tested client **attached again, obtained a fresh ticket and loaded a new snapshot**. It opened new WebSocket and control connections, called `session.attach` and `data.connect` and sent `0x01 HELLO`. It used the new nonce to separate control records from terminal bytes after the snapshot.

A short numbered sequence appeared complete after reconnecting. Keys typed offline were not queued. The test did not establish byte-for-byte recovery, complete scrollback or presentation of every intermediate frame. It did not exercise `0x02 RESUME`, control reconnect tokens or persisted byte counts. See the [protocol notes](protocol.md) for documented behavior.

## Historical latency samples

An early 17 ms reading measured PTY echo reaching the terminal buffer. The follow-up disabled echo and generated an unpredictable marker on the remote host after each key arrived. Timing stopped when the marker could be recognized in a browser screenshot. Headless Chromium ran on the Web host. Each path had three warm-ups and 40 measured samples.

| Path | p50 | p95 |
| --- | ---: | ---: |
| Browser through Rex Web to the remote host | 33.2 ms | 36.8 ms |
| Browser through a Playwright PTY bridge to remote Herdr 0.9.5 | 55.2 ms | 75.0 ms |

The bridges and layouts differed. These measurements exclude the network between a user's device and the Web host and cannot predict performance on another network.
