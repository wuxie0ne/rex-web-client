# Test results

[Documentation](README.md) · [Testing guide](testing.md) · [Performance probes](testing.md#performance-probes) · [Terminal internals](internals/terminal.md#ghostty-rendering-and-input)

These comparisons document decisions on particular builds. Rerun the same workload on a matched baseline before attributing a change to a new build. Earlier experiments, including retired gateways, installation checks and renderer prototypes, are archived in `git show 6d41c73:docs/results.md`.

| Question | Compare |
| --- | --- |
| Can I type while output or uploads compete for the link? | [Limited links](#limited-network-links) and [uplink pressure](#terminal-uplink-pressure-and-diagnostics--2026-12-26) |
| What delays the first usable screen? | [Startup](#application-module-startup--2026-12-26) and [first edit](#cold-text-editor--2026-12-26) |
| What survives a switch or reconnect? | [Input switching](#local-input-switching--2026-12-26) and [copy after reconnect](#copy-after-reconnect) |
| Why did the runtime and renderer change? | [Gateway migration](#gateway-migration--2026-12-26) and [terminal engine comparison](#terminal-engine-comparison) |

## Limited network links

### Limited link echo

Measured on `7294a6b` on 2026-12-27. After [test setup](setup.md#prepare-the-checkout), run the [isolated terminal probe](../tests/ade_weak_link.py) from the checkout root.

```sh
mise run browser-build
mise exec -- python -m tests.ade_weak_link
mise exec -- python -m tests.ade_weak_link --slowdown
mise exec -- python -m tests.ade_weak_link --browser --slowdown
```

A loopback proxy between the client and gateway adds 60 ms each way and limits downstream traffic to 2 Mbit/s. With `--slowdown`, each burst starts with 500 ms at 120 ms each way and 0.5 Mbit/s downstream. The execution host runs locally.

The Python client alternates plain and compressed WebSocket connections in A–B–B–A order. Each connection skips a warm-up, measures nine idle echoes and triggers two bursts of 4,096 colored log lines (273,581 bytes) in a private raw PTY. The client sends a key immediately after triggering each burst and times its return. Each burst median below covers four samples.

| Measurement | Plain | WebSocket deflate |
| --- | ---: | ---: |
| Idle echo on the fixed link | 121 ms | 121 ms |
| Echo behind logs on the fixed link | 1,217 ms | 256 ms |
| Downstream bytes per burst on the fixed link | 273,797 | 33,422 |
| Echo behind logs with slowdown | 1,621 ms | 660 ms |

The repeated lines compress well. The 88% reduction in downstream bytes describes this workload. It excludes other connections and any additional delay between the gateway and a remote execution host.

**Browser check.** One separate Chromium run with compression and slowdown measured 125 ms median idle echo and 709 ms and 689 ms behind the two bursts. Timing starts at keydown and ends at the first animation frame after Ghostty reports the expected line. It excludes display scanout. After a forced TCP disconnect, a fresh key echoed after 1.91 s including reconnect jitter. This run checks the browser path without comparing compression settings.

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

#### Uploads with delayed acknowledgements

The [upload probe](../tests/ade_upload_latency.py) sends 40 distinct chunks per file over a private TLS connection and verifies the final contents. The gateway-to-host leg adds 60 ms each way and caps returning acknowledgements at 2 Mbit/s. The upload direction and browser link are unthrottled. On the earlier gateway, two stop-and-wait transfers took 5.77 s each. A four-chunk window took 1.96 and 1.93 s. A saturated uplink may see less improvement.

In the TypeScript comparison without a competing terminal, the probe verified two 10 MiB files in 2.08 and 1.94 s before, and 2.06 and 1.87 s after. Python CPU was about 0.20 s per transfer. The probe exercises the normal four-frame window. It leaves the smaller window used during contention unmeasured.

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

### Restoring a terminal on a limited link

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
| Agent list with 16 conversations, one changed | 217.2 µs | 37.8 µs |
| Gzip response with 8,449 bytes of repetitive JSON | 168.5 µs | 13.3 µs |

**Browser.** Chromium ran at 1440 × 900. The [rename case](../tests/parallel_input_e2e.py) used two already mounted disposable PTYs running full-screen programs. The 12-click sample includes readiness polling. Chromium task time for renaming and returning fell from 1.005 to 0.422 seconds. The [title case](../tests/ade_host_e2e.py) replayed the last title change from a six-PTY snapshot 80 times per round, forcing a layout read. The table gives the median of five round averages. There were 80 tab renders instead of 160. Neither network time nor final painting was included.

For workspace rendering, isolate the directory-index changes and populate 16 groups of six file previews. Warm up eight times and time 60 synchronous renders plus eight switches from host to workspace view. Three runs per version in ABBAAB order gave the medians above. Resource enumeration fell from 19 calls to one per render. Chromium task time over 60 renders fell from 1,150 to 379 ms. Heap after collection stayed near 3.11 MB. This synthetic layout excludes network and PTY work. Frame callbacks approximate visual readiness.

**Go server.** Run `mise exec -- go -C server test -run '^$' -bench 'AgentList|CompressedJSON' -benchmem -cpu=2 -count=3 -benchtime=300ms -p=1 ./internal/agent ./internal/api`. Use the same benchmark harness on both versions. With 128 history entries per conversation and one changed revision, median allocations for 16 conversations fell from 38,568 to 10,295 B/op. At 32 conversations the request took 454.3 versus 64.3 µs. Compression allocations fell from 815,104 to 1,421 B/op. Pool entries can be reclaimed by GC. Allocated bytes per operation do not measure resident memory. These handler benchmarks exclude TLS, network and model work.

## Local input switching · 2026-12-26

With two warm disposable ADE terminals in Chromium, six sidebar switches and six tab clicks each produced six grants and six revocations per route before the change. Delaying just the browser delivery of access replies by 150 ms raised median click-to-writable time from 18 ms (sidebar) and 17 ms (tabs) to 170 ms for both. With local input the same delayed-reply probe saw zero access frames and 14 ms for both routes. This measures client readiness, excluding PTY echo. The delay isolates the cost of permission replies and does not model all network traffic.

A 50 ms return during a 300 ms reply delay previously opened one extra connection. It now opens zero. The [parallel input check](../tests/parallel_input_e2e.py) also alternates warm terminals five times in one browser task and verifies the first keys at the PTY while another client controls its grid.

## Sidebar switching · 2026-12-26

In [the host check](../tests/ade_host_e2e.py), one shell changes its title while the mouse is down on another session. Replacing the list lost the click. With stable buttons, releasing the mouse selects the requested terminal and focuses its input. A Chromium spot check with six disposable ADE sessions replayed 80 changes to the final title through `list`, reading the host section height after each update. Against `b9a5302`, removed session rows fell from 480 to zero and median synchronous refresh time fell from 2.7 to 1.3 ms. These figures exclude network and paint.

Cycling through six terminals exceeded the live cache on every switch. In four batches of 12 sidebar clicks with the capacity preview enabled, disabled, disabled and enabled, median time to the second animation callback was 26, 92, 91 and 28 ms. Median time to observe a writable pane was 110, 99, 98 and 107 ms. Showing the previous frame gives earlier visual feedback at a small cost to writable return on loopback. Animation callbacks are a proxy for display timing. All four batches opened 12 sockets each.

In a separate loopback check, a returning terminal connection was held for 11 seconds after capacity eviction. Chromium selected the tab immediately, kept the last screen marked as syncing, and reused the same connection on a second click. A key pressed before attachment reached none of the six PTYs. This simulated delay tests recovery behavior. It does not reproduce a spontaneous ten-second stall.

## Terminal delivery · 2026-12-25

For the [1 MiB relay burst](../tests/ade_latency.py), merging adjacent data already queued after the initial paint reduced median WebSocket binary messages from 171 to 116 across nine trials per variant. Local key echo p95 was 0.58 and 0.57 ms respectively. Throughput was 36.9 and 37.5 MiB/s and Python CPU time was 22.1 and 22.4 ms. On the [120 ms RTT, 2 Mbit/s link](../tests/ade_weak_link.py), the four compressed log bursts per variant took 241–242 ms before and 239–240 ms after, including the following key echo. Idle echo stayed near 123 ms. The useful difference here is fewer browser deliveries. Neither test measures browser paint.

In the [offline ACP streaming probe](../tests/ade_agent_stream.py), Chromium received a 24,000-character reply followed by 24 short Chinese and emoji chunks at 100 ms intervals. With CDP set to 120 ms latency and 250,000 bytes/s each way, applying tail updates and counting request time toward the poll interval increased visible text updates from 8 to 15. Median time between DOM changes fell from 342 to 161 ms, completed agent GET transfers from 118,507 to 43,953 bytes. Python CPU time was 60 and 63 ms. This single comparison includes the final full refresh and excludes model latency and paint.

With the same probe and `--split`, two conversations streamed simultaneously on one host. Completed GET transfers fell from 153,007 to 69,765 bytes in one Chromium comparison. Both readers requested incremental updates and received exactly 24 final chunks each. The secondary read can advance beyond the list poll, so its next offset must come from its own response.

In two [four-pane Chromium comparisons](../tests/ade_panes.py) against `dfc1bae`, the median delay from a writable ready frame to sending the first fit fell from 144–148 ms to 45–46 ms. These times include mounting and exclude the fit round trip. With 32 additional empty tabs, 48 synchronous keyboard focus switches took 3.0–3.2 ms median before and 2.3–2.5 ms after, excluding paint. With only one tab the median was about 2.5 ms in both cases. A visit to another terminal and back reopened one of the four sockets before and zero after. The last focused PTY received both test keys.

## Desktop continuity and review · 2026-12-24

In the [empty split check](../tests/pane_start_e2e.py), Enter started the first shell, then a sibling at the original directory. The first socket survived hiding the second terminal and closing both Git and file views. Changing panes during a delayed directory lookup created no session. Changing directory after splitting required a second choice. The agent dialog displayed the original host and directory before launch.

The [working diff check](../tests/review_passage_e2e.py) used two full-screen programs and a file with eight inserted lines. Previously clicking a deletion opened an unrelated line in the working file. Now the deletion stays in the review and the unchanged old line 117 opens at new line 125. Neither PTY received input or a resize during the check.

### Finding a working file

The [file finder scenario](../tests/file_finder_e2e.py) ran two live Ghostty TUIs at 1280 × 800 on separate disposable hosts sharing a filesystem. Rewriting the same absolute file between searches distinguished the two hosts' tabs. A search for `#auth/token:42` made one Git listing request. The file was read only on selection. Opening the floating inspector and returning left both grids intact. Each next key reached its original PTY. Changing pane before a delayed response arrived left no selectable file. Only keeping a file in its own pane changed the layout.

A local Chromium run used the same two TUIs and a Git index with 20,000 generated mixed Chinese and ASCII paths. Five openings each ran the same twelve input events, one per animation frame. The events extended `p` into `plugin_099`, replaced it with two fragment searches and ended at `plugin_09911.py:42`. Reusing matches when the query grew and avoiding a forced scroll on replacement reduced median synchronous input time from 9.1 to 4.5 ms. The 95th percentile fell from 16.4 to 10.4 ms. The longest event took 20.4 ms before and 25.2 ms afterwards. Neither pass recorded a browser task of at least 50 ms. JS heap use after the five searches was about 14 MiB in both runs, without forcing collection. Opening the list took 252–365 ms including test driver overhead. These figures exclude a real remote network and do not measure time to paint.

### Copy after reconnect

With the [candidate core](https://github.com/herdrdev/herdr-core/tree/b7a5ad18f4c96ed49d1242d7aa43dc07abfde70e) and `size_control` negotiated, [selection and copy](../tests/terminal_reflow_e2e.py) retained both breaks and a space before Chinese text. An additional Chromium run covered a fresh browser, socket loss, a parked tab, eviction and reload. Swapping the two line breaks in the background produced identical visible rows but reversed the number of copied line breaks from 0 and 1 to 1 and 0. No copy sent bytes to the PTY. In a two-browser test of mode 2048, one resize from 120 × 39 to 97 × 33 sent one geometry reply. The released core sent two. Reloading the observer generated no further replies on either build. The [desktop journey](../tests/terminal_journey_e2e.py) also passed with immediate writer detach on the candidate.

The following comparison alternated the two observer protocols on the **same x86-64 development build**. Each trial loaded 560 lines of 145 ASCII characters plus a numbered prefix and Chinese text. An observer requested 1,000 history rows, then a writer alternated between 100 and 120 columns at 40 rows and typed one character. A raw PTY emitted a six-byte echo. Each protocol had six trials of 20 measured resizes after two warmups. Latency stops when the Python observer has received the size and the echo. Data bytes exclude control frames.

| Observer | Median first paint | Median data per resize | Resize and echo p50 / p95 | Median Python CPU per resize |
| --- | --- | --- | --- | --- |
| Legacy repaint | 4.66 ms | 3,437 bytes | 2.06 / 4.97 ms | 0.30 ms |
| Ordered size | 3.39 ms | 6 bytes | 1.25 / 3.47 ms | 0.27 ms |

These are local protocol measurements. They exclude WebSocket latency and browser painting. Very long lines crossing the scrollback boundary can exceed the candidate's [backtracking limit](https://github.com/herdrdev/herdr-core/blob/b7a5ad18f4c96ed49d1242d7aa43dc07abfde70e/crates/ghostty-vt/src/lib.rs#L773-L822).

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

## Gateway test setup · 2026-12-26

Single runs on Linux ARM64 used a populated Go build cache and the same 40 cases at `bc79201`. CPU includes child processes. Only the private HTTPS test fixture changed.

| Test setup | Suite time | User + system CPU |
| --- | --- | --- |
| Compile the DNS fixture for each TLS case | 13.69 s | 14.58 s |
| Reuse the binary within the runner | 10.58 s | 9.17 s |
| Also issue a fresh P-256 certificate per test in place of RSA-2048 | 6.54 s | 5.12 s |

The cases have since been consolidated. Match selections across builds. These timings exclude browsers and say nothing about production TLS performance.

## Terminal engine comparison

On 2026-12-23 a disposable terminal wrote `✅C`, moved to column three with `CSI 3 G` and wrote `X`. Its restored snapshot showed `✅X`. The historical Chromium comparison below measured raw events before the application filtered input. For current behavior see [Ghostty rendering and input](internals/terminal.md#ghostty-rendering-and-input).

| Probe | xterm.js 6.0.0 | With Unicode Graphemes 0.4.0 | ghostty-web 0.4.0 |
| --- | --- | --- | --- |
| Columns for ✅ | 1 | 2 | 2 |
| After column overwrite | ✅CX | ✅X | ✅X |
| Cursor position query replies via onData, locked / writable | 0 / 1 | 0 / 1 | 1 / 1 |
| Original Ctrl+V handler's input call emits 0x16 | Yes | Yes | No |
| OSC 2 title event from Uint8Array output | Yes | Yes | No |

### Split focus and Chinese input

With two idle shells in a 1400 × 860 Chromium window, both Ghostty renderers originally scheduled blinks. Counting renderer calls that produced a paint over 2.4 seconds gave four per pane. The same probe with [focus handling](internals/terminal.md#ghostty-rendering-and-input) enabled gave four on the focused side and zero on the other. Opening search or dispatching a window blur produced zero paints on either side during the next sample. This measures idle cursor work only. A raw PTY requesting focus reports received one notification per transition and only the keystrokes addressed to it.

The [split scenario](../tests/ade_host_e2e.py) also passed in Linux Firefox and WebKit, including title and margin clicks, resizing, typing, search and input locking. Both engines tracked horizontal cursor moves with the hardware cursor hidden.

In disposable offline Pi and Codex TUIs, the input textarea originally stayed at the top left. In Chromium it now followed the prompt during simulated Chinese composition, movement on the same row, resize and cancellation. A raw PTY received no preedit text and one UTF-8 commit. In a separate headful Chrome run on a headless Wayland compositor, the native input protocol reported the expected cursor rectangles after horizontal and vertical movement. The [native checks](testing.md#terminal-focus-and-ime) still need confirmation with a physical macOS input method.
