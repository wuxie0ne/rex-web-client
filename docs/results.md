# Test results

[Home](../README.md) · [Reproduce the checks](testing.md) · [Protocol notes](protocol.md)

These spot checks cover several builds on Linux with Chromium unless stated otherwise. Mobile checks used browser viewports. Physical phones and Windows desktops were not tested. Older measurements describe the named engines and transports at the time of each experiment. See [architecture](architecture.md) for the current defaults. Historical Rex-only measurements refer to the source and tests preserved at commit `be7729a`.

## Terminal uplink pressure and diagnostics · 2026-12-26

Run `mise exec -- python -m tests.ade_weak_link --browser --slowdown` after the browser build. The [Chromium probe](../tests/ade_weak_link.py) used a disposable raw PTY, 60 ms propagation each way and 2 Mbit/s downstream. Each 4,096-line burst triggered 500 ms at 120 ms each way and 0.5 Mbit/s downstream. The browser timed keydown through the next animation frame after Ghostty rendered the expected line. This excludes physical display latency.

The same driver alternated the `76906a2` browser probe and that revision with the network changes in A–B–B–A order. Each run measured nine idle keys after warm-up, two log bursts and a forced TCP disconnect. The details panel stayed closed.

| Measurement | Baseline | With diagnostics |
| --- | ---: | ---: |
| Median of the two idle medians | 126.4 ms | 126.1 ms |
| Median echo behind a burst | 697 ms | 690 ms |
| Median Chromium main-thread task time per burst | 247 ms | 266 ms |
| Median downstream bytes per burst at the proxy | 32,426 | 32,809 |
| Disconnect through first successful echo | 1.74–2.13 s | 1.74–1.91 s |

The new counters recorded peak queued terminal deltas of 32,760 and 59,900 bytes and 1.57–1.75 s from detected disconnect to the next ready frame. The queue measures decoded bytes waiting for the terminal writer. The proxy counts compressed traffic. Reconnect backoff has random jitter, other checks shared the machine and the task time ranges overlapped. This sample is too small to establish a speed or CPU improvement.

A separate [silent connection scenario](../tests/terminal_recovery_e2e.py) used a controlled clock and overrode the socket's reported send queue for 4.5 seconds. After it drained without an inbound frame, interactive probes replaced the socket within 14 seconds and never repeated the interrupted input. This exercises the browser's queue signal and recovery logic. It does not emulate real TCP congestion or device radio behavior.

## Application module startup · 2026-12-26

[Startup check](../tests/ade_startup.py) with authenticated Chromium, a disposable read-only Ghostty terminal, 120 ms simulated latency and 250,000 bytes/s each way. The same driver alternated embedded production gateways in A–B–B–A order, with two fresh pages and a reload of each per run. Medians of four observations per build follow.

| Measurement | Shared scripts at `0de8b06` | ES module entry |
| --- | ---: | ---: |
| Cold non-API resources, excluding navigation | 14 | 10 |
| Cold transferred bytes, including navigation | 1,669,398 | 1,597,997 |
| Cold DOMContentLoaded | 1,631 ms | 1,388 ms |
| Cold restored terminal | 3,669 ms | 3,419 ms |
| Cold fonts ready | 7,645 ms | 7,386 ms |
| Reload restored terminal | 705 ms | 686 ms |
| Reload transferred bytes | 300 | 300 |

Restoration measures the next animation frame after the focused terminal reports a connection sample, the expected session is selected and page input is off. Resource totals exclude API calls and WebSocket traffic. Other tests ran on the machine during sampling. This small comparison measures startup under fixed shaping. It does not establish a difference in key echo, jitter tolerance or browser CPU use.

## Gateway test setup · 2026-12-26

On Linux ARM64, run the following from a built checkout. These are single runs with the Go build cache populated. The comparison keeps all 40 original cases at `bc79201` and changes only the HTTPS fixture. Times cover the selected Python suite. CPU includes child processes.

```sh
mise exec -- python -m unittest --durations 12 tests.test_assets tests.test_workspaces tests.test_probe tests.test_machines tests.test_pairing tests.test_ade_host
```

| Test setup | Suite time | User + system CPU |
| --- | --- | --- |
| Compile the DNS fixture for each TLS case | 13.69 s | 14.58 s |
| Reuse the binary within the runner | 10.58 s | 9.17 s |
| Also issue a fresh P-256 certificate per test in place of RSA-2048 | 6.54 s | 5.12 s |

After moving validation cases to Go and consolidating overlapping HTTP checks, this selection contains 34 cases. Compare future changes on matching selections. The numbers above exclude browser scenarios and say nothing about production TLS performance.

## Gateway migration · 2026-12-26

The migration regression at commit `7933fd4` kept a disposable execution server and terminal core running on Linux ARM64. The Python gateway created a terminal, layout and task. The Go gateway reconnected to the same session and working directory and updated both documents. Python read back both revisions after rollback. The current [restart regression](../tests/test_gateway_restart.py) repeats the continuity checks across Go processes.

The [terminal probe](../tests/ade_latency.py) alternated direct and relayed traffic with the same host binary and UI revision. Each invocation measured 1,800 single-byte echoes per path and nine 1 MiB bursts. These ranges cover two Python invocations interleaved with three Go invocations and two intermediate Go builds. Direct echo medians were 0.149–0.153 ms. CPU seconds include the Python driver and all waited-for children across the entire invocation (sum of user and system time from `getrusage`). The script's Python-only CPU column misses the separate Go process.

| Gateway | Relay p50 | Relay p95 | Median burst | Total CPU |
| --- | --- | --- | --- | --- |
| Python reference | 0.400–0.411 ms | 0.556–0.569 ms | 38.31–39.46 MiB/s | 3.49–3.53 s |
| Go | 0.383–0.390 ms | 0.517–0.558 ms | 35.67–38.68 MiB/s | 3.55–3.62 s |

Echo times were slightly lower with Go. Bursts generally moved less data per second and the whole run consumed slightly more CPU. Reusing a bounded buffer per relay direction gave a small improvement over the intermediate Go build (0.390–0.393 ms median, 34.32–37.87 MiB/s). The ranges overlap. These loopback samples say little about distant hosts or sustained load.

The [Chromium startup check](../tests/ade_startup.py) used two fresh contexts per build, 120 ms latency and 250,000 bytes/s in each direction. The gateway was warm. The cold column measures navigation to a ready read-only Ghostty pane. Transfer totals include the document and non-API resources.

| Gateway | Cold | Reload | Cold bytes |
| --- | --- | --- | --- |
| Python | 3,732–3,756 ms | 658–714 ms | 1,700,824 |
| Go with gzip | 3,848–3,850 ms | 660–676 ms | 1,729,630 |
| Go with precompressed Ghostty JS and WASM | 3,613–3,615 ms | 653–658 ms | 1,669,863 |

The two Brotli representations cost 336,007 additional bytes in the executable and saved 59,767 bytes per cold load relative to the gzip-only Go build. All three builds transferred 300 bytes on reload. These measurements exclude native phones, TLS proxies, physical amd64 machines and real systemd activation.

## Cold text editor · 2026-12-26

Chromium loaded the entry page of a disposable gateway on loopback in five fresh browser contexts per build. The timer ran from importing the editor to constructing a detached CodeMirror view containing `hello` for `example.txt`. Resource Timing totals cover editor scripts only. The [file check](../tests/file_e2e.py) also exercises loading Python after text and following a Markdown link.

| Version | Requests | Encoded bytes | Decoded bytes | Median time (range) |
| --- | ---: | ---: | ---: | ---: |
| Single bundle at `809ebd5` | 1 | 371,497 | 1,047,380 | 122 ms (120–143) |
| Lazy modes and Markdown | 4 | 138,847 | 420,039 | 73 ms (69–76) |

These times exclude file reads, painting and typing. Additional module round trips can cost more on a distant gateway. Opening a new language incurs its own first load.

## Module boundaries and interactive cost · 2026-12-26

The baseline was `7e79d6f` on Linux arm64. These are isolated comparisons of specific workloads during integration. They do not predict a whole-session speedup. No test used a live account or model.

| Workload | Before | After |
| --- | ---: | ---: |
| Click to writable after renaming a hidden terminal, median | 80.05 ms | 11.10 ms |
| Extra terminal connections across 12 rename and return cycles | 12 | 0 |
| Title event handler, no filter / active filter | 1.50 / 1.58 ms | 0.91 / 0.91 ms |
| Workspace render, 96 resources, p50 / p95 | 15.90 / 24.0 ms | 5.05 / 7.4 ms |
| Workspace switch to second frame callback | 49.95 ms | 33.35 ms |
| Gateway commit with a 50 ms notification delay, median | 50.71 ms | 0.31 ms |
| Local agent list over Unix, p50 / p95 | 659 / 850 µs | 380 / 530 µs |
| Sidebar projection with 64 terminals | 260.4 µs | 38.8 µs |
| Agent list with 16 conversations, one changed | 217.2 µs | 37.8 µs |
| Gzip response with 8,449 bytes of repetitive JSON | 168.5 µs | 13.3 µs |

**Browser.** Chromium ran at 1440 × 900. The [rename case](../tests/parallel_input_e2e.py) used two already mounted disposable PTYs running full-screen programs. The 12-click sample includes readiness polling. Chromium task time for renaming and returning fell from 1.005 to 0.422 seconds. The [title case](../tests/ade_host_e2e.py) replayed the last title change from a six-PTY snapshot 80 times per round, forcing a layout read. The table gives the median of five round averages. There were 80 tab renders instead of 160. Neither network time nor final painting was included.

For workspace rendering, isolate the directory-index changes and populate 16 groups of six file previews. Warm up eight times and time 60 synchronous renders plus eight switches from host to workspace view. Three runs per version in ABBAAB order gave the medians above. Resource enumeration fell from 19 calls to one per render. Chromium task time over 60 renders fell from 1,150 to 379 ms. Heap after collection stayed near 3.11 MB. This synthetic layout excludes network and PTY work. Frame callbacks approximate visual readiness.

**Gateway.** Twelve private JSON writes at one-millisecond intervals used a fake subscriber sleeping 50 ms per notification. The original test held a WebSocket sender open. The current [revision test](../server/internal/web/layout_test.go) checks catch-up after missed updates, and the [browser API tests](../tests/test_workspaces.py) verify persistence and WebSocket delivery. Eight alternating runs per transport with 20 warm-up and 200 serial reads of an empty agent list on the same local server gave the Unix figures. Python CPU fell from 626 to 363 µs per request, excluding Go. A separate synthetic tree with one child status per terminal used six alternating runs of 500 projections each. Peak traced Python allocation fell from 51,934 to 15,288 bytes. A combined activity event was essentially unchanged at 272 versus 271 µs.

Using identical baseline static files, a loopback client requested HTML and six concurrent gzip bundles 13 times per process. Discard the first round and compare three processes per version in ABBAAB order. Median wall time fell from 26.2 to 11.9 ms and process CPU from 54.0 to 13.0 ms. Bundle bytes stayed at 292,145. This measures warm gateway work for clients without cached bundles. It excludes browser rendering and first compression.

**Go server.** From `server/` in the mise environment run `go test -run '^$' -bench 'AgentList|CompressedJSON' -benchmem -cpu=2 -count=3 -benchtime=300ms -p=1 ./internal/agent ./internal/api`. Use the same benchmark harness on both versions. With 128 history entries per conversation and one changed revision, median allocations for 16 conversations fell from 38,568 to 10,295 B/op. At 32 conversations the request took 454.3 versus 64.3 µs. Compression allocations fell from 815,104 to 1,421 B/op. Pool entries can be reclaimed by GC. Allocated bytes per operation do not measure resident memory. These handler benchmarks exclude TLS, network and model work.

## Go execution server · 2026-12-26

On Linux arm64, the [relay probe](../tests/ade_latency.py) alternated nine direct and nine relayed trials per run with herdr-core 0.1.23. Each path measured 1,800 single-byte PTY echoes after warm-up and verified nine 1,048,564-byte bursts. Both implementations used local input on attachment. The gateway now selects this mode itself. Run `mise run ade-setup` and `mise exec -- python -m tests.ade_latency` to repeat the current implementation.

| Run | Direct p50 / p95 (ms) | Relay p50 / p95 (ms) | Direct / relay burst (MiB/s) | Relay Python CPU per burst (ms) |
| --- | ---: | ---: | ---: | ---: |
| Python host | 0.150 / 0.227 | 0.474 / 0.623 | 46.58 / 38.83 | 20.93 |
| Go host, initial port | 0.160 / 0.310 | 0.471 / 1.105 | 44.09 / 35.51 | 13.66 |
| Go host, gateway integration | 0.159 / 0.267 | 0.402 / 0.602 | 43.28 / 38.06 | 13.68 |

The initial port had higher tail latency. The integration run returned close to the Python p95 and burst rate. The direct control also varied, so these spot measurements do not establish a speedup. CPU covers the Python client and gateway, plus the host only in the baseline. The Go subprocess, core and PTY child are excluded. The CPU column cannot establish a reduction in total CPU.

With the [limited link probe](../tests/ade_weak_link.py) at 120 ms simulated round trip and 2 Mbit/s downstream, the Go integration reached grid ownership in 248–250 ms across eight compressed attaches. Idle echo took 121–123 ms. Behind 4,096 colored log lines it took 1,217–1,218 ms plain and 239–244 ms compressed. Reproduce with `mise exec -- python -m tests.ade_weak_link`. These probes omit browser rendering, real network jitter and TLS.

The Linux binaries built during integration measured 15,204,512 bytes on arm64 and 16,195,744 bytes on amd64, each including its compressed core. Only arm64 ran here. Across three starts of the arm64 distribution with both private listeners, a temporary home, a private state directory, no profiles and a running disposable core selected via `hc_socket`, the first successful local terminal listing took 5.6–31.1 ms from launch. After one second of settling, each three-second idle interval recorded zero additional user or system ticks in `/proc/PID/stat` and 11.66–11.69 MiB RSS in `smaps_rollup`. This measures the server process alone. It excludes installation, unpacking, service management, core startup and active workloads.

## Local input switching · 2026-12-26

With two warm disposable ADE terminals in Chromium, six sidebar switches and six tab clicks each produced six grants and six revocations per route before the change. Delaying just the browser delivery of access replies by 150 ms raised median click-to-writable time from 18 ms (sidebar) and 17 ms (tabs) to 170 ms for both. With local input the same delayed-reply probe saw zero access frames and 14 ms for both routes. This measures client readiness, excluding PTY echo. The delay isolates the cost of permission replies and does not model all network traffic.

A 50 ms return during a 300 ms reply delay previously opened one extra connection. It now opens zero. The [parallel input check](../tests/parallel_input_e2e.py) also alternates warm terminals five times in one browser task and verifies the first keys at the PTY while another client controls its grid.

## Sidebar switching · 2026-12-26

In [the host check](../tests/ade_host_e2e.py), one shell changes its title while the mouse is down on another session. Replacing the list lost the click. With stable buttons, releasing the mouse selects the requested terminal and focuses its input. A Chromium spot check with six disposable ADE sessions replayed 80 changes to the final title through `list`, reading the host section height after each update. Against `b9a5302`, removed session rows fell from 480 to zero and median synchronous refresh time fell from 2.7 to 1.3 ms. These figures exclude network and paint.

Cycling through six terminals exceeded the live cache on every switch. In four batches of 12 sidebar clicks with the capacity preview enabled, disabled, disabled and enabled, median time to the second animation callback was 26, 92, 91 and 28 ms. Median time to observe a writable pane was 110, 99, 98 and 107 ms. Showing the previous frame gives earlier visual feedback at a small cost to writable return on loopback. Animation callbacks are a proxy for display timing. All four batches opened 12 sockets each.

In a separate loopback check, a returning terminal connection was held for 11 seconds after capacity eviction. Chromium selected the tab immediately, kept the last screen marked as syncing, and reused the same connection on a second click. A key pressed before attachment reached none of the six PTYs. This simulated delay tests recovery behavior. It does not reproduce a spontaneous ten-second stall.

## Terminal delivery · 2026-12-25

For the [1 MiB relay burst](../tests/ade_latency.py), merging adjacent data already queued after the initial paint reduced median WebSocket binary messages from 171 to 116 across nine trials per variant. Local key echo p95 was 0.58 and 0.57 ms respectively. Throughput was 36.9 and 37.5 MiB/s and Python CPU time was 22.1 and 22.4 ms. On the [120 ms RTT, 2 Mbit/s link](../tests/ade_weak_link.py), the four compressed log bursts per variant took 241–242 ms before and 239–240 ms after, including the following key echo. Idle echo stayed near 123 ms. The useful difference here is fewer browser deliveries. Neither test measures browser paint.

In [two Chromium tabs within the ADE workspace](../tests/ade_parked.py), a hidden alternate screen issued 240 synchronized repaints of 4 KiB at roughly 60 Hz. Evicting the viewer at 128 KiB reduced decoded WebSocket payload from 987,872 to 131,713 bytes and browser task time from 259 to 118 ms. Foreground keyboard-to-file p95 was 4.3 and 4.6 ms. Returning to the hidden program took 49 and 110 ms respectively, including the Playwright click. These are single loopback samples, excluding compression from the byte count. A cold return costs more on a WAN. Both runs recovered the final screen and sent the correct application-mode arrow to the original PTY.

In the same probe with `--logs`, 15,360 lines of synthetic normal-screen logs produced 1,014,023 decoded bytes before the 512 KiB cutoff and 528,130 after. Chromium task time went from 176 to 121 ms and foreground keyboard-to-file p95 from 9.4 to 3.9 ms. Return to a writable pane rose from 53 to 232 ms. These single loopback runs exclude reattachment bytes from the background traffic counts. With `--history` the user scrolled up before switching away and the viewer stayed attached.

With the temporary preview enabled, a repeat recorded 528,135 decoded bytes, 136 ms of task time and 170 ms to return for logs. The full-screen run recorded 131,712 bytes, 104 ms and 131 ms respectively. In separate `--hold` checks the new connection waited while Chromium verified a nonuniform canvas and a syncing label. A key pressed during that wait never reached either PTY. The preview disappeared by the time the new screen was writable. The preview only covers the wait for fresh output. Input still requires the normal grant.

In the [offline ACP streaming probe](../tests/ade_agent_stream.py), Chromium received a 24,000-character reply followed by 24 short Chinese and emoji chunks at 100 ms intervals. With CDP set to 120 ms latency and 250,000 bytes/s each way, applying tail updates and counting request time toward the poll interval increased visible text updates from 8 to 15. Median time between DOM changes fell from 342 to 161 ms, completed agent GET transfers from 118,507 to 43,953 bytes. Python CPU time was 60 and 63 ms. This single comparison includes the final full refresh and excludes model latency and paint.

With the same probe and `--split`, two conversations streamed simultaneously on one host. Completed GET transfers fell from 153,007 to 69,765 bytes in one Chromium comparison. Both readers requested incremental updates and received exactly 24 final chunks each. The secondary read can advance beyond the list poll, so its next offset must come from its own response.

In two [startup runs](../tests/ade_startup.py) at the same CDP settings, dialing before font completion and importing the Ghostty adapter during the handshake reduced cold terminal readiness from 4.67–4.77 s to 4.57–4.58 s. Reload fell from 1.06–1.10 s to 0.82–0.83 s. Total static bytes stayed near 1.77 MB cold and 2,400 bytes on reload. These times end after the restored read-only terminal becomes usable.

Grouping the 70 initial style and script requests into six on the same setup reduced cold DOM readiness from 2.40–2.41 s to 1.58 s. Terminal readiness was 3.75 s cold and 0.78–0.79 s on reload in two runs. Cold static transfers fell to 1.71 MB, including fonts. Gateway and test harness CPU time through font completion went from 308–321 ms to 219–220 ms.

Reading the authenticated layout and machine list together reduced reload readiness to 0.64–0.68 s in two further runs. Cold readiness stayed at 3.75 s. Python CPU time through font completion was 215–218 ms cold and 36–37 ms on reload. This path includes no remote health probes.

In the [fixed comparison test](../tests/commit_pane_e2e.py) with Git 2.52, each patch read incurred 120 ms of injected delay. Selecting file A, then B, then A again went from three reads to two. The final keyboard selection through Playwright's content assertion took 219 ms before and 12 ms after in one run. The assertion itself polls the DOM. The deterministic result is the saved request. Explicit refresh issued a new read.

Fingerprinting the Ghostty modules, WASM and terminal fonts eliminated seven conditional requests on reload. Static transfer accounting dropped from 2,400 to 300 bytes and measured Python CPU from 36–38 to 26–27 ms. Readiness stayed near 0.65 s. Cold readiness was 3.76 s in both runs.

With the [limited link](../tests/ade_weak_link.py), an explicit writable open took 371–373 ms from dial through grid ownership using separate access, versus 249–250 ms with the grant in the initial ready message. Two ABBA sequences used a small existing terminal, compressed WebSockets and the same fit size. Downstream traffic was 568 and 552 bytes respectively. The probe excludes browser rendering, shell creation and restored read-only tabs.

In two [four-pane Chromium comparisons](../tests/ade_panes.py) against `dfc1bae`, the median delay from a writable ready frame to sending the first fit fell from 144–148 ms to 45–46 ms. These times include mounting and exclude the fit round trip. With 32 additional empty tabs, 48 synchronous keyboard focus switches took 3.0–3.2 ms median before and 2.3–2.5 ms after, excluding paint. With only one tab the median was about 2.5 ms in both cases. A visit to another terminal and back reopened one of the four sockets before and zero after. The last focused PTY received both test keys.

## Desktop continuity and review · 2026-12-24

In the [empty split check](../tests/pane_start_e2e.py), Enter started the first shell, then a sibling at the original directory. The first socket survived hiding the second terminal and closing both Git and file views. Changing panes during a delayed directory lookup created no session. Changing directory after splitting required a second choice. The agent dialog displayed the original host and directory before launch.

The [working diff check](../tests/review_passage_e2e.py) used two full-screen programs and a file with eight inserted lines. Previously clicking a deletion opened an unrelated line in the working file. Now the deletion stays in the review and the unchanged old line 117 opens at new line 125. Neither PTY received input or a resize during the check.

A packaged ADE host ran on a disposable Linux ARM64 machine with Python 3.14.10 and herdr-core 0.1.23. A 1480 × 880 Chromium desktop used a temporary gateway and SSH Unix socket forwarding. After a roughly 2.2-second interruption, the original PTY came back read-only and its delayed marker appeared once on screen and on disk. Restarting only the host, with the private core still running, again restored the same PTY read-only. The test removed the terminal and verified an empty list before cleanup. HTTPS pairing was a separate experiment below.

With the model-free [history fixture](../tests/fake_acp_history.py), the browser paged through saved conversations and loaded one session. The adapter recorded one load and zero prompts. No old permission reappeared. A manual message started one turn. Asking a worker for a report, reading the remote Git diff and marking the report reviewed kept the lead at one turn. Choosing **Summarize in new turn** advanced the lead to two and preserved the draft. This exercises delivery and routing. Provider retention and actual model output depend on the configured adapter.

In a separate local Chromium test, an open WebSocket stopped delivering frames. Simulated timers triggered read-only recovery, including a second interruption during the initial screen. The browser neither repeated the uncertain input nor moved the keyboard away from the working split. A live PTY with OSC 133 markers supported prompt jumps until reconnect. The current core snapshot omitted old prompt locations, so the browser waited for fresh markers.

The [desktop journey](../tests/terminal_journey_e2e.py) sent a multi-frame UTF-8 paste and an arrow key to one of two full-screen PTYs, moved the pane to a tab and back, then broke its connection with the sibling focused. Before the change the original 60 × 44 PTY jumped to 200 × 120 and resized again on enabling input. With a six-second writer grace period both PTYs kept their grids across the brief interruption. The first pane returned read-only. Only the intended input reached each program, with bracketed paste and application cursor keys intact. The [stream checks](../tests/test_hc_stream.py) also exercised native resizing during the gap, expiry and shutdown.

The [missing-terminal scenario](../tests/terminal_missing_e2e.py) shut down one of two private hosts and let an automatic redial fail. The pane retained nonblank pixels while the other host kept keyboard focus and accepted input. The original core restored the terminal read-only. An empty replacement core left the address and draft available without creating a new shell. Closing and undoing the view recovered its draft. A separate process exited with code 17 and kept unsent text and a file available for copying and downloading.

With two nested splits at 70∶30, maximizing the smaller child previously used 602 × 445 of the available 1004 × 742 CSS pixels at 1280 × 800. Filling each level during zoom raised the usable terminal grid from 64 × 21 to 108 × 38. At 1440 × 900 the same grid went from 73 × 25 to 124 × 44. The [desktop journey](../tests/terminal_journey_e2e.py) checks the pane bounds, Ghostty and the PTY after zoom, then restores the original three grids and input focus.

### Finding a working file

The [file finder scenario](../tests/file_finder_e2e.py) ran two live Ghostty TUIs at 1280 × 800 on separate disposable hosts sharing a filesystem. Rewriting the same absolute file between searches distinguished the two hosts' tabs. A search for `#auth/token:42` made one Git listing request. The file was read only on selection. Opening the floating inspector and returning left both grids intact. Each next key reached its original PTY. Changing pane before a delayed response arrived left no selectable file. Only keeping a file in its own pane changed the layout.

A local Chromium run used the same two TUIs and a Git index with 20,000 generated mixed Chinese and ASCII paths. Five openings each ran the same twelve input events, one per animation frame. The events extended `p` into `plugin_099`, replaced it with two fragment searches and ended at `plugin_09911.py:42`. Reusing matches when the query grew and avoiding a forced scroll on replacement reduced median synchronous input time from 9.1 to 4.5 ms. The 95th percentile fell from 16.4 to 10.4 ms. The longest event took 20.4 ms before and 25.2 ms afterwards. Neither pass recorded a browser task of at least 50 ms. JS heap use after the five searches was about 14 MiB in both runs, without forcing collection. Opening the list took 252–365 ms including test driver overhead. These figures exclude a real remote network and do not measure time to paint.

### Passive terminal snapshots

After read-only reconnection at 124 × 43, a full-screen PTY enabled alternate screen and SGR mouse reporting. Copying history with hc 0.1.23 produced 13 wheel reports totaling 156 bytes at the PTY. The browser terminal emitted no input. With the host requesting a screen sample, the same capture returned the expected text and the PTY received zero bytes. The [host regression](../tests/test_ade_host.py) also checks a legacy gateway and retrieves the first result of a 300-line log after exit.

The [desktop copy scenario](../tests/details_target_e2e.py) reads the loaded Ghostty buffer. In one 1440 × 900 Chromium window the terminal had 124 columns and 43 rows. Each of six copies included 2,000 history rows and the active screen, totaling 157,238 UTF-16 code units of mixed Chinese and English text. A synchronous pass over the same rows took 98–167 ms with one main-thread task of at least 94 ms each time. Yielding at roughly 5 ms intervals took 107–165 ms overall. Across 126 measured slices the median was 5 ms, p95 was 5.9 ms and the longest was 11.5 ms. The browser recorded no long tasks of at least 50 ms in those six runs. Clipboard writes stayed inside the fixture.

In a 124-column pane, two strings filled column 124 exactly before the same suffix. Only the second included a real newline. A live selection copied the first as a single line and the second as two. After reloading into the same grid, the released hc 0.1.23 sent CRLF in both initial paints, with or without scrollback. Guessing from column width would merge intentional lines.

### Copy after reconnect

With the [candidate core](https://github.com/herdrdev/herdr-core/tree/b7a5ad18f4c96ed49d1242d7aa43dc07abfde70e) and `size_control` negotiated, [selection and copy](../tests/terminal_reflow_e2e.py) retained both breaks and a space before Chinese text. An additional Chromium run covered a fresh browser, socket loss, a parked tab, eviction and reload. Swapping the two line breaks in the background produced identical visible rows but reversed the number of copied line breaks from 0 and 1 to 1 and 0. No copy sent bytes to the PTY. In a two-browser test of mode 2048, one resize from 120 × 39 to 97 × 33 sent one geometry reply. The released core sent two. Reloading the observer generated no further replies on either build. The [desktop journey](../tests/terminal_journey_e2e.py) also passed with immediate writer detach on the candidate.

The following comparison alternated the two observer protocols on the **same x86-64 development build**. Each trial loaded 560 lines of 145 ASCII characters plus a numbered prefix and Chinese text. An observer requested 1,000 history rows, then a writer alternated between 100 and 120 columns at 40 rows and typed one character. A raw PTY emitted a six-byte echo. Each protocol had six trials of 20 measured resizes after two warmups. Latency stops when the Python observer has received the size and the echo. Data bytes exclude control frames.

| Observer | Median first paint | Median data per resize | Resize and echo p50 / p95 | Median Python CPU per resize |
| --- | --- | --- | --- | --- |
| Legacy repaint | 4.66 ms | 3,437 bytes | 2.06 / 4.97 ms | 0.30 ms |
| Ordered size | 3.39 ms | 6 bytes | 1.25 / 3.47 ms | 0.27 ms |

These are local protocol measurements. They exclude WebSocket latency and browser painting. The pinned package remains unchanged. Very long lines crossing the scrollback boundary can exceed the candidate's [backtracking limit](https://github.com/herdrdev/herdr-core/blob/b7a5ad18f4c96ed49d1242d7aa43dc07abfde70e/crates/ghostty-vt/src/lib.rs#L773-L822).

### Returning to a desktop tab

In the [two-browser navigation check](../tests/pane_history_e2e.py), one user read a fixed comparison, selected draft text in another workspace, then visited a read-only terminal on a second host. The peer reordered the tabs. Two steps back restored the comparison at the same 1,240 px scroll position. Forward restored the draft's backward selection at offsets 2–7. Previously it collapsed to offset 13. Editing replaced only the selection. The navigation made no shared layout writes and the locked terminal received no input. Hiding the terminal on the peer removed it from forward history without stopping it.

The [tab preview](../tests/tab_preview_e2e.py) used four disposable PTYs. Hover and keyboard preview preserved the foreground program and the layout. After editing a draft and switching away, the first character typed on return previously reached the raw PTY. With editor focus restored it reached the draft and the PTY received zero bytes. A click in the terminal still returned input to the program.

In [two browsers](../tests/parallel_input_e2e.py), B could type after relinquishing size control. A returning tab in the first browser previously joined that input silently. With the host checking other writers, it stayed read-only after both a warm return and cache eviction. The grid was unchanged and only B's input arrived until A explicitly enabled input.

The [two-host return scenario](../tests/host_return_e2e.py) also simulated a hidden page missing an entire host restart. The private core and PTY survived. Before the instance check the evicted view requested input. Afterwards the returning tab sent zero access, resize, takeover or input requests. The draft survived. Tabs on the other machine retained input. This exercised visibility events in Chromium. Physical sleep and resume were outside the experiment.

### Direct private HTTPS and WSS on ARM64

A 1510 × 915 Chromium desktop paired a temporary gateway with a packaged ARM64 host using a one-use invitation. The listener bound to the private network interface, accepted one test peer and used a temporary certificate verified against the host name. SSH started and stopped the fixture. Browser traffic from the gateway to the host went over HTTPS and WSS. Anonymous access returned 401.

Restarting the host with a 2.45-second pause left the private core running. The same terminal reconnected read-only, a marker appeared once on disk and its unsent draft survived. The local sibling kept its socket and keyboard focus. The test ended the remote terminal and verified an empty list.

On the same repository, Git 2.34.1 showed a working change to 8 and rejected a fixed comparison with 501. With [a private Git](host.md#install-an-execution-host) 2.47.3 selected for the host, the fixed comparison showed the committed change to 2. The shell still reported 2.34.1. With the [offline ACP fixture](../tests/fake_acp.py), three conversations opened in separate worktrees. The browser dropped one accepted review response and recovered its receipt. Both reviewers ended on turn one. An explicit summary advanced the author from zero to one. Revocation removed the gateway grant and a subsequent request returned 401. No model account, permanent service, production reverse proxy or public certificate was involved.

In a second run the author committed a newer version and edited it again after the reviews. The picker rejected the changed directory. A detached worktree contained the requested version and returned exit code 17. Dropping the launch response after host acceptance produced one run followed by one lookup from the picker. The summary included the selected failure and edited note. It excluded the terminal output. Losing the summary response also triggered one lookup, leaving all three programs on turn one. Closing the check output left zero terminals. Revoking the grant paused the remote connection while the browser remained signed in and the local pane stayed usable.

In another run the author compared a summarized report with a newer commit. The diff excluded later uncommitted edits. Once the checkout was clean, the browser launched a fourth conversation in a new worktree at the selected revision. Its turn counter stayed at zero through preview. The ARM64 fixture then aborted two HTTPS responses after processing the review request and the first receipt lookup. The user initiated a second lookup and switched conversations during a 1.8 second response delay. The host saw the same key and payload on both lookups and one accepted request. Only the new reviewer advanced a turn. Both drafts and the second conversation’s keyboard focus survived. The test revoked the grant and removed the private listener, core and test directories.

In the corresponding [1280 × 800 desktop scenario](../tests/review_checks_e2e.py) a second command passed in the same detached directory. Selecting the earlier failure kept the two results distinct. Only an explicitly chosen excerpt reached the lead. A separate interrupted launch recovered through the task and returned to an unchanged draft.

### Configured actions on official Rex

The action scenario (`tests/rex_actions_e2e.py`) used a private Linux Rex 1.0.1 server negotiating API 31. A named Lua action increased one session from one terminal to two. The sibling session kept one terminal and the original Web stream stayed connected. A script that threw after opening another window left three terminals. Losing a subsequent browser response left four, with exactly one run request. Both uncertain results blocked resubmission from that chooser. Separate gateway checks (`tests/test_rex_actions.py`) exercised changed definitions, repeated tickets, expiration, login revocation and client commands. This checks configured actions over a local Unix socket. Remote Rex origins were covered by registry and routing tests.

### Structured work without a model account

In the [follow-up scenario](../tests/review_updates_e2e.py), two reviewers received the same original commits. The author advanced from value 3 to 4, then edited the file to 5. The two comparisons showed 3 → 4 and 1 → 4, even when a delayed response arrived after switching. Moving HEAD by an empty commit invalidated the send. With the intended revision restored, losing the acknowledgement produced one receipt lookup. One reviewer reached turn two, the other stayed on turn one, and the author stayed on turn zero with the original draft and both reports. A further local comparison after another commit still used the first base. The [host tests](../tests/test_acp_review.py) also cover rewritten histories, directory replacement, authorization changes and a summarized report.

In the [task launch scenario](../tests/task_agent_e2e.py), a writer started on the inspected commit while the source checkout kept its uncommitted edit. A reviewer sharing the new checkout returned a report. After a commit, a plain Git pane showed no pending edits while the task comparison still showed the change, including after reload. Losing the host's create response led to one read-only lookup, one conversation and no prompt.

The [parallel review scenario](../tests/parallel_reports_e2e.py) exercised separate questions, a stopped collaborator, out-of-order results and a selection that became stale on a second browser. A single summary used the chosen reports. The [handoff scenario](../tests/report_handoff_e2e.py) appended an edited excerpt to an existing draft on another disposable host. It checked that the receiving agent saw no prompt until a separate send. The programs use scripted responses on loopback. These checks cannot establish the quality of a model's review or its compliance with an instruction.

The [directory identity regression](../tests/test_acp_review.py) moved a reviewer's worktree between preview and confirmation. An identical clean worktree at the old path contained `value = 3`. The original process could still read `value = 99` in its moved directory. Before the change the review was accepted and the report was labelled with the requested range. With the directory check the browser kept the request open, all three programs stayed on turn zero and no report appeared. A fresh program could use the new directory. Separate tests exercised pending permissions, summary consumption, review commands and history selections across moves.

The [historical review](../tests/review_record_e2e.py) reopened the requested diff after losing the agent processes. An advanced author checkout and later working edits stayed separate from the recorded range. The task retained the original check, including when its working directory could no longer be verified.

In the [quote return scenario](../tests/quote_return_e2e.py) another client advanced the recipient after the excerpt was added. Pressing Enter previously started turn two. With a second preview it left the conversation on turn one and kept all edits. A further message disabled the old confirmation. After a reconnection the explicit confirmation sent the edited body once with no provenance fields.

In a disposable ACP run, a lost response to a message with a one-time delegation grant followed by a permission decision previously made a second grant possible on Enter. The [receipt scenario](../tests/prompt_receipt_e2e.py) withheld both the prompt response and the first receipt. The permission answer, task switches and Enter left the prompt count at one. A later lookup preserved edits even when the text was identical again. Separate requests dropped before reaching the host returned no receipt and required a manual check.

### Keyboard focus during review

With two live terminal programs, two agent permission requests and a failed check, the [check preview](../tests/check_peek_e2e.py) originally returned focus to the right PTY after Escape or acknowledgement. Three characters meant for a Git comment reached that program. Repeating the exercise after restoring the original input and selection delivered zero bytes to either PTY. In the [permission scenario](../tests/permission_peek_e2e.py), a lost acknowledgement and first receipt lookup left an attention entry only on the affected page. Opening it focused the notice. The manual lookup left the draft intact.

In a 1440 × 900 Chromium split with a real PTY, switching between a task terminal and a Git pane originally changed the grid from 68 × 44 to 68 × 42 and back. A stable task strip kept it at 68 × 42 with no extra resize signals in the [focus scenario](../tests/task_focus_e2e.py). The arrow key pressed after opening the inspector stopped reaching the program. Closing the inspector returned the next typed character to the intended terminal. Switching to Git during a simulated pending image read left the original terminal connection intact.

On returning to a terminal with an open draft, Enter once reached the PTY while the text selection was still visible in the draft. In the [desktop journey](../tests/terminal_journey_e2e.py), returning with Alt+Backquote now preserved the selection, Enter replaced it with a newline and the next character after dragging the title went to the draft. Clicking the canvas or its margin put focus back in the TUI. The two PTYs received only the intended bytes. The draft survived a read-only reconnect.

With two Vim instances, opening a file tree from the right and then closing it used to send the next `j` to the left. At 1280 × 800 and 1440 × 900 the right program now received that key. The [pane return scenario](../tests/pane_return_e2e.py) checks the recipient using a shell marker. It also covers a read-only opener after a swap, an absent opener and a background removal in a nested split.

At 1280 × 800, [browsing ten files](../tests/tree_preview_e2e.py) inside a tree kept a four-pane tab, the Git patch, a terminal draft and an ACP draft in place. The browser issued no workspace writes. The TUI recorded no resizes and received its own Escape key. In an earlier design, the first click shrank the tree and the second could zoom an image. Reserving the preview area up front kept double-click on the intended file. At 1570 × 850, switching tabs before a scroll event arrived restored the view at 190 pixels with updated content. Without a synchronous position check it returned to zero.

### Inspecting a file beside two live terminals

In two equal Ghostty panes with the sidebar visible, the same Chromium workflow opened Files, selected a Python file, viewed its Git patch, returned to Files and closed the reader and inspector. Each program recorded its grid after each resize signal. Reader widths are the CSS width of the editor container, including its gutter.

| Window | Columns per PTY with automatic docking | Columns per PTY with floating inspection | Editor width before → after | Resize signals per PTY before → after |
| --- | --- | --- | --- | --- |
| 1280 × 800 | 52 → 34 → 30 → 34 → 52 | 52 | 198 → 499 px | 4 → 0 |
| 1920 × 1080 | 85 → 60 → 41 → 60 → 85 | 85 | 492 → 494 px | 4 → 0 |

The [inspector scenario](../tests/inspector_e2e.py) checked both orientations of the source, zero workspace writes during inspection and the next key after Escape. With four live PTYs and two unsent drafts, an open non-modal terminal draft originally prevented Escape from closing the inspector. Once fixed, the next key replaced the selection in the draft, the disk file stayed unchanged and the unsaved edit survived docking. The [docked workflow](../tests/workspace_e2e.py) covered resizing and the four sidebar placements. Docking deliberately changes the space available to the terminal.

The [details scenario](../tests/details_target_e2e.py) switched from a live terminal to an ACP view on another host. Before the change the previous terminal's size control and screen copy still worked. The inspector now cleared both actions and discarded a delayed history response. Returning to the original terminal restored its controls.

### Slow viewer and host shutdown

The [slow viewer test](../tests/test_ade_slow_viewer.py) stops reading one TCP WebSocket after it acquires a 100 × 30 grid. It limits the receive buffer and keeps a second client active through eight bursts totaling 8,388,512 bytes. Before the fix, the healthy client received the bytes in order but host cleanup exceeded three seconds or was cancelled while waiting for the slow socket to drain. Skipping that drain during shutdown let the same test finish in four consecutive runs. Another connection started read-only, the grid did not change and restarting the host restored the same live PTY read-only.

This measures the gateway, host and real core on loopback. It does not include browser rendering. The slow client can receive a fresh screen that skips intermediate output. Use an explicit log when every line matters.

## Remote ADE pairing · 2026-12-24

The [pairing scenario](testing.md#local-checks) ran with an English desktop and a 360-pixel Chinese touch viewport in Chromium. A single paste filled the address and code. An incorrect invitation failed before registration. A successful pairing opened a shell, wrote a marker once and restored it read-only after reload. Disabling the host from the phone detached the desktop. Enabling it brought back the same terminal. Removing it revoked the gateway credential. Separate checks covered concurrent redemption, replacement, expiry, save failure, login expiry and revocation with an open stream.

A second gateway connected directly to a disposable Linux ARM64 machine on the tailnet. The machine ran the packaged host sources with herdr-core 0.1.23 under a temporary user service. Setup SSH connections closed before the browser paired. HTTPS and WSS ran through a temporary mutually authenticated TLS proxy bound to the private network. The gateway recognized the peer, opened a Ghostty shell, wrote and read a test file, listed the Echo profile, reloaded read-only and found the same shell after reloading the registry. Revocation and cleanup succeeded. This exercise left the actual Tailscale Serve configuration and permanent user units untouched.

## Independent ADE host · 2026-12-23

The [independent checks](testing.md#local-checks) exercised herdr-core 0.1.23 on Linux x86-64 and Ghostty in desktop and touch Chromium. A Vim Ctrl+V block selection removed the expected first column despite text on the clipboard. A phone could type without resizing the desktop grid. Reconnecting the desktop left it read-only and the prior write occurred once. Hiding a terminal preserved its process. Confirming the close removed only the chosen terminal. In a separate mixed split, both the Rex and independent shells restored read-only. Ending one left the other shell's environment intact.

Two browsers changed one shared layout while a user selected text in an agent draft. Selection direction and caret position survived adding and removing another pane. Another pair of hosts had repositories at the same absolute path. Review markers, change lists and draft replies stayed with the selected host. Read-only file views restored in the viewer's language. Applying a layout preset recreated the directories and split geometry without starting any agents.

### Remote and restart checks

A desktop gateway reached a temporary Linux ARM64 execution host over SSH Unix socket forwarding. The browser created and ended a real shell, edited a file, loaded the file tree and diff, transferred binary data in both directions, created a branch and worktree and collected the exit result from a retained check. An interruption of the SSH forward for 2.5 seconds during a command preserved the terminal ID, output and read-only recovery. The command ran once. The host, core, tunnel and temporary files were removed after the exercise.

Stopping a local host with an idle event stream initially took about eight seconds. Explicitly closing the sockets brought it down to about 0.05 seconds in a responsive loopback test. The [regression check](../tests/test_ade_host.py) also verifies that an uncommitted upload disappears. Restarting the execution host with the same private core and registry preserved the PTY and process identity. A separate startup check ran the independent gateway without Rex in its environment.

An Echo permission request was answered from a Chinese phone viewport, including over the remote connection. A one-use delegation produced one report and one follow-up. See [the adapter probes](agents.md#adapter-interoperability) for results with OpenCode, Codex ACP and the official Python SDK. These checks used synthetic agent responses and no personal accounts.

### Relay cost

Run `mise exec -- python -m tests.ade_latency` after installing the pinned core and development dependencies. The [probe](../tests/ade_latency.py) alternates direct connections to the core and loopback WebSocket connections through the gateway and host. A raw 100 × 30 PTY echoes one byte at a time. Nine trials per path each discard 20 warm-ups and measure 200 round trips. Each trial also verifies the contents of a 1,048,564-byte burst. Python 3.14.10 on Linux x86-64 produced these results.

| Path | Echo p50 / p95 (ms) | Median burst (MiB/s) | Median Python CPU per burst (ms) |
| --- | ---: | ---: | ---: |
| Direct Unix socket | 0.188 / 0.257 | 24.25 | 12.24 |
| Gateway and host | 0.435 / 0.696 | 20.40 | 23.40 |

A second run gave 0.189 / 0.248 ms direct and 0.438 / 0.671 ms through the gateway, with 24.57 and 20.43 MiB/s respectively. The Python process includes the measurement client and, on the relayed path, the Web gateway and host. CPU excludes the core and child process. The test excludes browser paint, WAN latency and SSH. Use it to track relay changes under the same workload. The Rex rendering results below use a different measurement.

### Restoring a terminal on a limited link

Run `mise exec -- python -m tests.ade_startup` for a signed-in Chromium client that restores one shared, read-only ADE terminal from a private host. Each of two fresh browser contexts opens the page and then reloads it. CDP sets 120 ms latency and 250,000 bytes/s in each direction for HTTP. These are two-run means on loopback, without a real mobile network, TLS or simulated WebSocket packet loss.

| Stage | Cold ready | Reload ready | Cold / reload static bytes | Cold / reload Python CPU |
| --- | ---: | ---: | ---: | ---: |
| Uncompressed, no storage (`dd7a0a4`) | 14.20 s | 14.24 s | 3,337,130 / 3,337,130 | 364 / 355 ms |
| Gzip and revalidation | 6.09 s | 2.56 s | 1,769,169 / 23,400 | 376 / 126 ms |
| Start WASM at dial, load icons after mount | 4.75 s | 2.54 s | 1,769,338 / 23,400 | 360 / 126 ms |
| Content hashes for initial JS and CSS | 4.68 s | 1.06 s | 1,771,336 / 2,400 | 309 / 50 ms |

The content hash run includes subsequent changes to transfers and agent polling. All 70 initial JS and CSS transfers came from cache on reload. The icon font finished at 8.70 s on a cold page after deferral, compared with 8.59 s when it competed with the engine download. Ready includes the next animation frame after Ghostty is attached. Resource Timing transfer sizes include the page, scripts, styles, WASM and fonts through font completion, with estimated headers. They exclude API and terminal data. Python CPU covers the test client, gateway and host through font completion and excludes Chromium and the terminal core.

### Repeated remote host reads

A private TLS bridge (`tests.https_e2e.tls_fixture`) forwarded nine sequential empty agent listings through the `tests.ade_weak_link.Link` proxy to a disposable host. TCP opens on loopback, then TLS records and HTTP traverse the simulated 120 ms round trip at 2 Mbit/s down. The first request took about 278 ms both ways. Across the next eight reads, median elapsed time fell from 276 to 125 ms and Python CPU per read from 13.3 to 1.9 ms. Downstream bytes for all nine requests fell from 46,926 to 9,542. This single run includes both sides and the proxy in Python CPU and excludes WAN connection setup, DNS and loss.

### Agent conversation updates

A Chromium probe sent six short prompts to the disposable Echo profile in one open conversation and waited for each response in the DOM. A second series started with 9,000 Chinese characters echoed by the fixture, then sent five short prompts. The client waited 280 ms between prompts with CDP set to 120 ms latency and 250,000 bytes/s both ways. Medians exclude the first turn in each series. Resource Timing counts completed agent GET transfers, including overlapping polls. Python CPU excludes the browser and the child.

| Poll strategy | Short / long history echo | Short / long GET bytes | Short / long Python CPU |
| --- | ---: | ---: | ---: |
| List then detail | 406 / 839 ms | 3,159 / 111,628 | 12.9 / 26.0 ms |
| Conditional detail in list | 275 / 716 ms | 2,668 / 110,121 | 8.3 / 22.9 ms |
| Conditional detail and gzip | 274 / 273 ms | 2,019 / 2,484 | 8.5 / 11.6 ms |

The deliberately repetitive Chinese history compresses especially well. The host used a Unix socket. This measures the network and UI path with an immediate fake reply. It excludes model inference.

### Uploads over a delayed ADE connection

Run `mise exec -- python -m tests.ade_upload_latency` with OpenSSL and Chromium. The browser uploads 10 MiB to a private host over a gateway. The gateway-to-host TLS leg adds 60 ms each way and caps downstream acknowledgements at 2 Mbit/s. The upload direction and the local browser link are unthrottled. Each of 40 chunks has a distinct byte pattern and the probe verifies the final file.

Two stop-and-wait transfers took 5.77 and 5.77 s (1.73 MiB/s), using 0.31 and 0.28 s of Python CPU. A four-chunk window took 1.96 and 1.93 s (5.10 and 5.18 MiB/s), using 0.28 and 0.26 s. CPU includes the proxy, gateway and host, excluding the file worker and browser. A saturated uplink will see less improvement.

### Limited link echo

Run `mise exec -- python -m tests.ade_weak_link` for a private raw PTY behind the ADE gateway and a loopback TCP proxy. The proxy schedules 60 ms each way and limits downstream traffic to 2 Mbit/s. Two connections per setting in ABBA order each skip one warm-up, measure nine idle echoes and twice send a key immediately after triggering 4,096 colored log lines (273,581 bytes). The table gives medians of connection medians for idle and of four samples for the busy case.

| Browser leg | Idle echo | Echo behind logs | Downstream bytes per burst | Python CPU per burst |
| --- | ---: | ---: | ---: | ---: |
| Plain | 122.0 ms | 1,218 ms | 273,892 | 23.4 ms |
| permessage-deflate | 122.5 ms | 241 ms | 29,680 | 16.6 ms |

CPU covers the Python client, proxy, gateway and host together. The proxy handles fewer chunks with compression, so these numbers cannot isolate server CPU. This run used the local Unix host link and an aiohttp client. It excludes browser paint, packet loss, TLS and jitter. Repeated log text compresses well. Expect smaller gains for images and little change for an idle terminal.

#### Temporary slowdown · 2026-12-26

Repeating the same ABBA workload against the Go gateway gave median busy echoes of 1,218 ms plain and 257 ms compressed. Idle echoes were about 121 ms either way. With `--slowdown`, the first 500 ms from each burst trigger doubled each direction's propagation delay to 120 ms and reduced downstream capacity to 0.5 Mbit/s. The proxy accounted for capacity changes during queued transfers and preserved delivery order. Median busy echoes rose to 1,621 ms plain and 662 ms compressed.

Each busy median covers four samples. The Python client and proxy already see the delay without running a browser. This isolates a transport cost for compressible logs. It does not measure WebAssembly performance, visible echo, competing connections or the remote host leg.

#### Foreground and background traffic

Compare `b6eed5b` and the TypeScript migration on Linux arm64. Use the same disposable PTY workload and Chromium. Run `mise exec -- python -m tests.ade_weak_link --browser` twice with a fixed profile and twice with `--slowdown`, in fixed, slow, slow, fixed order for each version. Only the terminal WebSocket takes the delayed path. Time from DOM keydown through the first animation frame after Ghostty reports the expected cursor line. This approximates a paint opportunity and excludes display scanout.

| Measurement | Before | After |
| --- | ---: | ---: |
| Idle per-run median after warm-up | 125–126 ms | 125–128 ms |
| Fixed profile, median of four bursts | 299 ms | 278 ms |
| Slowdown, median of four bursts | 684 ms | 686 ms |
| Forced TCP close to fresh key echo, four runs | 1.62–1.88 s | 1.61–1.82 s |

The disconnect follows the slowdown. Results include randomized reconnect delay and browser automation. The small sample, concurrent checks and absence of competing traffic do not support a claim of lower foreground latency.

With `mise exec -- python -m tests.ade_parked --slow-probes`, delaying only the foreground ping by 160 ms reduced hidden alternate-screen traffic from 131,712 to 32,928 decoded bytes. Chromium task time was 165 and 125 ms respectively. Foreground key-to-file p95 was 14.0 and 8.8 ms. Returning took 219 and 110 ms. These are single loopback runs. The budget reduced background bytes by 75%. The normal profile still allowed 131,718 bytes and a scrolled history viewer retained 1,014,017 bytes. The probe does not measure shared WAN bandwidth.

Without a competing terminal, the [upload probe](../tests/ade_upload_latency.py) verified two 10 MiB files in 2.08 and 1.94 s before, and 2.06 and 1.87 s after. Python CPU was about 0.20 s per transfer. The probe exercises the normal four-frame window. The smaller window deliberately trades throughput for fewer queued bytes.

## Ghostty default · 2026-12-23

The [Ghostty adapter](architecture.md#control-and-rendering) restored a live Rex snapshot with the title, application cursor keys and bracketed paste intact. Writing `✅C` and overwriting column three produced `✅X` after reconnect. Chromium, WebKit and Firefox on Linux passed the same checks for a delayed engine import, isolated PTY input, read-only recovery, split panes and wrapped file links. The default connection fetched no legacy engine assets.

Vim saved the expected block edit after Ctrl+V and a Chinese paste. tmux accepted window, split, copy mode and detach commands. A separate offline Pi session retained an unsent draft containing Latin text, Chinese and `✅C` across reload and allowed editing after enabling input again. An unauthenticated Codex session restored its alternate-screen startup view. The checks used disposable homes without sending model requests. Mobile touch, IME and clipboard event simulations still need confirmation on physical devices, including macOS.

### Split focus and Chinese input

With two idle shells in a 1400 × 860 Chromium window, both Ghostty renderers originally scheduled blinks. Counting renderer calls that produced a paint over 2.4 seconds gave four per pane. The same probe with [focus handling](architecture.md#ghostty-rendering-and-input) enabled gave four on the focused side and zero on the other. Opening search or dispatching a window blur produced zero paints on either side during the next sample. This measures idle cursor work only. A raw PTY requesting focus reports received one notification per transition and only the keystrokes addressed to it.

The [split scenario](../tests/ade_host_e2e.py) also passed in Linux Firefox and WebKit, including title and margin clicks, resizing, typing, search and input locking. Both engines tracked horizontal cursor moves with the hardware cursor hidden.

In disposable offline Pi and Codex TUIs, the input textarea originally stayed at the top left. In Chromium it now followed the prompt during simulated Chinese composition, movement on the same row, resize and cancellation. A raw PTY received no preedit text and one UTF-8 commit. In a separate headful Chrome run on a headless Wayland compositor, the native input protocol reported the expected cursor rectangles after horizontal and vertical movement. The [native checks](testing.md#terminal-focus-and-ime) still need confirmation with a physical macOS input method.

### Typing and redraws

[The rendering check](testing.md#local-checks) used a disposable Rex terminal in headless Chromium, a 1440 × 900 viewport and the same 123 × 32 PTY grid. It printed 10,000 mixed-language lines, redrew 20 rows 180 times at a target of 60 Hz and timed 16 keys at idle and 12 during a second continuous redraw. Timings include capture of the PTY-generated pixel pattern. Each cell in the last two columns gives p50 / p95 in milliseconds.

| Build | Log (s) | 180 redraws (s) | Idle key (ms) | Loaded key (ms) |
| --- | ---: | ---: | ---: | ---: |
| Pre-migration default, automatic DOM | 0.450 | 3.048 | 33.2 / 44.9 | 49.0 / 108.4 |
| Ghostty, before skipping space glyphs | 0.415 | 3.124 | 34.1 / 64.9 | 119.1 / 202.5 |
| Ghostty, full suite | 0.364 | 3.098 | 32.9 / 36.1 | 75.4 / 121.3 |
| Ghostty, standalone repeat | 0.331 | 3.084 | 32.9 / 47.2 | 67.2 / 111.3 |

In a separate paired experiment, skipping plain space glyphs lowered loaded p50 from 119.1 and 118.7 ms to 69.0 and 81.7 ms. Chromium main-thread task time fell from 6.06 and 6.03 s to 4.54 and 4.66 s. The display test compared the same frame pixel for pixel with native Canvas drawing, including the cursor, selection, background, underline and strike on spaces. The full suite saw zero blank frames in both fragmented-clear and colored-block scenes.

The final two runs used 4.37 and 4.58 MiB of JS heap after collection and 1.22 MiB of backing storage reported by CDP. These figures exclude other browser processes and do not measure total WASM, font or GPU memory. Idle latency was similar to the previous default and sustained redraws still cost more per key. Samples are short, especially for p95. Repeat on a physical desktop before extrapolating to hardware acceleration or network latency.

## Terminal engine comparison

On 2026-12-23, a disposable Rex session wrote `✅C`, moved to column three with `CSI 3 G` and wrote `X`. Its restored snapshot showed `✅X`. The [isolated browser probe](testing.md#local-checks) produced these results in Chromium. The replies are raw renderer events before Rex Web filters input.

| Probe | xterm.js 6.0.0 | With Unicode Graphemes 0.4.0 | ghostty-web 0.4.0 |
| --- | --- | --- | --- |
| Columns for ✅ | 1 | 2 | 2 |
| After column overwrite | ✅CX | ✅X | ✅X |
| Cursor position query replies via onData, locked / writable | 0 / 1 | 0 / 1 | 1 / 1 |
| Current Ctrl+V handler's input call emits 0x16 | Yes | Yes | No |
| OSC 2 title event from Uint8Array output | Yes | Yes | No |

The initial full application substitution stopped at `bindTerminalInput`, which depended on a private xterm service. The [pinned upstream implementation](https://github.com/coder/ghostty-web/blob/d38d376527b766581c06144abb3a262e23bb1bf1/lib/termio/termio.ts#L75-L76) checks input permission and sends device replies over a [shared data channel](https://github.com/coder/ghostty-web/blob/d38d376527b766581c06144abb3a262e23bb1bf1/lib/terminal.ts#L552-L555). The new adapter separates replies before that point. A raw PTY check receives a user-entered cursor report byte for byte while browser-generated replies stay local.

With Noto Color Emoji, a following letter overlapped the one-column icon in both xterm DOM and WebGL. The two-column variants avoided the overlap. Explicit SGR 9 drew a horizontal strike in all three engines. The intermittent stripe on plain output remains unconfirmed. The current Ghostty adapter displayed plain and bold `✅C`, `⌘C`, Powerline and Nerd Fonts icons without overlap in the same font environment.

## Terminal symbols · 2026-12-23

In Chromium at 15 px with the default text face, a cell measured 9 px. Before adding the symbol fallback, ⌘, ⇧, ⌥ and ⌫ measured 15, 13, 17 and 21 px respectively. Afterward each measured 9 px. The [display check](testing.md#local-checks) compares widths and distinct glyph images at regular and bold weights. A separate manual browser check delayed the icon request until after drawing the first row. DOM and WebGL both replaced missing glyphs in that row when the font arrived. These checks used Linux, without testing native macOS fonts.

## ADE preview · 2026-12-22

The [ADE checks](testing.md#local-checks) used two disposable Rex servers, one over a Unix socket and the other through loopback HTTPS. A single task launched programs on both hosts. Opening them together kept the input, drafts and terminal sizes separate. A phone reply reached only its intended terminal. The local Git checks covered review of a commit made after worktree creation and comparison of an edit with the last viewed text.

Two verification commands printed the same success message but returned 0 and 17. The task reported one pass and one failure. A phone reran only the failed destination. A separate command returned 23 after the browser left the page and the result was recovered on reconnect. These checks used fixture programs and a shared local filesystem. They do not measure a WAN or a live model.

`mise run latency` measured 40 keystrokes per build after three warm-ups in a 1500 × 900 Chromium viewport. Each sample waited for a new PTY-generated pattern in the captured pixels. At the terminal UI baseline (`9bea289`), p50 and p95 were 33.4 and 50.1 ms. With tasks and checks available (`a707842`), they were 33.1 and 46.3 ms. These short runs include screenshot overhead and give no clear evidence of a change in typing latency.

`mise run check rendering` also sampled 12 keystrokes during continuous 20-row redraws. Automatic rendering chose xterm.js DOM (p50 48.5 ms, p95 52.3 ms). Forced WebGL measured 214.3 and 402.1 ms. The 10,000-line mixed-language log took 0.38 and 1.19 seconds respectively. This measurement predates the Ghostty default. Retest on a hardware-accelerated desktop before drawing conclusions about other GPUs. The checks did not measure memory use.

## Checking progress from a phone · 2026-12-21

Two Chromium pages shared a disposable terminal on a private Rex daemon. The desktop controlled the 128 × 45 grid. In a 390 × 840 viewport, the last line initially fell 226 CSS pixels below the visible area when opening a writable session. After the change, the line was visible at open, after locking and unlocking input, and with the extra keys expanded. A short touch scroll held the same buffer line while two more lines arrived. The down arrow returned to live output. The desktop retained the same grid throughout.

The touch workflow in `mise run workspace-local` also checked a draft across two hosts, explicit submission, sizing and read-only recovery. In `mise run arrange-test`, the phone view of a four-pane tab sent text to one echo terminal. Its three siblings received no input and the desktop layout returned intact. The simulated keyboard and touch events do not cover a physical phone's browser or native input method.

Playwright WebKit 27.2 also ran a touch workflow at 390 × 844 and 844 × 390. Switching from an unsent draft to a task at 67% left the keyboard focus outside the terminal. Returning to the draft and submitting Chinese text reached the intended echo terminal. The other terminal received no input. Reloading restored the input lock.

## Arranging terminals across browsers · 2026-12-21

The [layout checks](testing.md#local-checks) also passed on Playwright Firefox 162.0.1 and WebKit 27.2. In WebKit, covering a pane title at drag start caused an immediate drag end. The drag now leaves the header exposed while keeping the terminal area stable during repaints.

Both engines delivered Shift+F10 without opening the menu in the original test. The tab now handles the keystroke directly. In WebKit, opening the command palette initially placed the caret before the `>` prefix. The keyboard check types **Focus tab bar** from the terminal, verifies the prefix stays first, moves focus to a background tab, dismisses and reopens its menu, then merges into the original tab.

## Switching between split tabs · 2026-12-21

The comparison used the workspace and tab implementation before and after adding pane moves and the shared layout toolbar. Both versions ran against four disposable local Rex terminals with the same dependencies. Each of eight fresh Chromium runs used a 1340 × 840 viewport, the DOM renderer and two tabs with two 54 × 30 panes each. The run order was ABBA twice. After six warm-ups per run, each version contributed 160 switches.

| Time from starting a switch, median / p95 in ms | Before | After |
| --- | ---: | ---: |
| Synchronous tab change | 11.85 / 17.9 | 10.3 / 14.8 |
| Both visible panes writable and both hidden panes locked | 26.0 / 33.6 | 24.65 / 32.6 |
| First character echoed into the active terminal buffer | 33.85 / 43.0 | 31.75 / 41.8 |

The probe called `cycleTab(1)` once per iteration, waited for the four access states, then sent one character through xterm to a noncanonical `cat` session with PTY echo disabled. It polled for cursor movement and waited for the next animation frame before switching again. All four sockets stayed open. Median Chromium JavaScript heap after garbage collection was 5.54 MiB before and 5.52 MiB after. Small differences can reflect scheduling noise. These timings include polling overhead and exclude physical display latency, remote network delays and cold connections.

## Terminal connection setup · 2026-12-21

`mise exec -- python -m tests.bootstrap_probe` compared both attachment paths in the same adapter on a private Linux Rex 1.0.1 server (API 31). The probe alternated the order over four warm-up pairs and 40 measured pairs. Both paths opened fresh control and data connections to the same single-block terminal. A raw-mode child replied to a key without PTY echo. Times are medians and 95th percentiles, in milliseconds.

| Per-RPC delay | Attach path | Control calls before snapshot | Snapshot p50 / p95 | First key to reply p50 / p95 |
| --- | --- | ---: | ---: | ---: |
| Local socket | Attach and connect | 2 | 3.31 / 5.47 | 0.67 / 0.81 |
| Local socket | Bootstrap | 1 | 2.83 / 5.10 | 0.73 / 1.08 |
| 30 ms injected | Attach and connect | 2 | 64.48 / 67.38 | 31.07 / 31.75 |
| 30 ms injected | Bootstrap | 1 | 33.83 / 36.57 | 31.09 / 31.98 |

The extra 30 ms came from a timer before each RPC, including the write. The combined call saved about one round trip in that setup. A separate 12 samples per path showed a median peak of 305.0 KiB and 312.9 KiB of traced Python allocations respectively. The probe measures from opening the control connection until the snapshot reaches the adapter. It excludes browser rendering, network throughput, TLS, the activity feed, port discovery, native memory and the server's own memory. A session with many visible blocks can return a larger bootstrap response.

## Workspace interaction · 2026-12-21

The comparison used the workspace at `4538128` with session ordering and Harness titles already applied, then the same workspace with the new terminal tools. Both used the same dependencies and a private Rex 1.0.1 daemon. Each run opened a fresh headless Chromium with the DOM renderer, a single local PTY and a 123 × 34 grid. Four runs per build alternated in ABBA order twice.

| Workload | Before | With terminal tools |
| --- | ---: | ---: |
| 10,000 colored log lines, median time to end marker | 412 ms | 386 ms |
| 180 updates paced at 60 Hz, median time to end marker | 3.049 s | 3.048 s |
| Key to pixels, idle, p50 / p95 | 33.35 / 45.1 ms | 34.00 / 48.0 ms |
| Key to pixels during redraw, p50 / p95 | 49.25 / 56.4 ms | 49.35 / 54.1 ms |
| JavaScript heap after collection, median | 6.06 MiB | 6.22 MiB |
| Peak resident memory of the Python test process, median | 56.69 MiB | 56.74 MiB |

The workload uses `tests.rendering_e2e.exercise` and `tests.latency.measure`. The key test waits for new random pixels from the PTY, including screenshot overhead. Results pool 64 idle samples and 48 busy samples per build after three warm-ups per phase. Small differences are within the variation of this setup. Chromium heap measurements use `Runtime.getHeapUsage` after garbage collection during the busy phase. Python memory includes the test driver and web server in one process. These figures exclude remote network latency, the Rex daemon's memory and GPU usage.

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

These results describe an earlier version. SSH support has since been retired. See the [current connection model](architecture.md).

- Official Rex 1.0.1 with API revision 31 worked over a local Unix socket, SSH forwarding and HTTPS/WSS. Existing panes were opened read-only. Temporary processes exercised echo, resizing and session management. Interrupting the test tunnel left the local terminal usable. Restoring it allowed the remote pane to reconnect.
- Direct HTTPS checks covered the first screen, echo, read-only reconnection, name conflicts, cancellation and download contents. A 390-pixel viewport downloaded 825,354 random bytes without SSH and matched the original. An isolated TLS test covered linking optional SSH, switching to the directory tree and unlinking SSH.
- File tests included folder operations, canceled uploads, image preview, edit conflicts and deletion. Atomic replacement still allows a race with an external writer after the last version check.
- Chromium attached to an already running Codex instance. A pasted PNG appeared as a removable attachment. After manual submission the model read a random marker. Pi read a file path and agy showed a media attachment. These findings apply to the application versions tested.

## Connection recovery · 2026-12-21

On a private Rex daemon, `tests.tools_e2e` interrupted the upstream data connection twice. Both attempts resumed on the same control connection. The browser kept the same pane, received each marker once and returned read-only. A separate control interruption included a failed first dial. The next dial recovered the Rex client ID and fetched a fresh snapshot. The draft remained unsent. The browser asked the user to check earlier input only after actual input.

Two additional Chromium runs each dropped the adapter's upstream data socket 40 times, leaving the control connection open. One run used a steady terminal size. The other requested a fit before every third interruption. Rex resumed the existing stream in 78 cases. It declined two attempts during the fit run, and the browser automatically requested fresh snapshots. Every recovery returned read-only. An independent Rex client wrote a distinct marker after each recovery. Each marker appeared exactly once in the final terminal buffer.

Unit tests split an APC record across a resume and rejected a changed nonce, incomplete snapshot, unexpected frame and stale input grant. These were local transport faults. They do not establish uninterrupted output across retention expiry, a browser reload or a daemon restart. A key sent just before an interruption may or may not have reached the terminal.

## Earlier snapshot-only reconnection checks

The tested client **attached again, obtained a fresh ticket and loaded a new snapshot**. It opened new WebSocket and control connections, called `session.attach` and `data.connect` and sent `0x01 HELLO`. It used the new nonce to separate control records from terminal bytes after the snapshot.

A short numbered sequence appeared complete after reconnecting. Keys typed offline were not queued. The test did not establish byte-for-byte recovery, complete scrollback or presentation of every intermediate frame. It did not exercise `0x02 RESUME`, control reconnect tokens or persisted byte counts. See the [protocol notes](protocol.md) for documented behavior.

## Historical latency samples

An early 17 ms reading measured PTY echo reaching the terminal buffer. The follow-up disabled echo and generated an unpredictable marker on the remote host after each key arrived. Timing stopped when the marker could be recognized in a browser screenshot. Headless Chromium ran on the Web host. Each path had three warm-ups and 40 measured samples.

| Path | p50 | p95 |
| --- | ---: | ---: |
| Browser through Rex Web to the remote host | 33.2 ms | 36.8 ms |
| Browser through a Playwright PTY bridge to remote Herdr 0.9.5 | 55.2 ms | 75.0 ms |

The bridges and layouts differed. These measurements exclude the network between a user's device and the Web host and cannot predict performance on another network.
