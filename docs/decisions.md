# Design decisions

[Documentation](README.md) · [Product direction](direction.md) · [Architecture](architecture.md) · [Measurements](results.md)

These are the choices that shape more than one subsystem. The [product direction](direction.md) explains what to prioritize. The [architecture](architecture.md) describes how the current implementation works. Use this page to decide whether a proposed change still serves the original constraint.

## Keep execution close to the work

A browser can close, a laptop can sleep and a gateway can restart while a build runs. The execution machine owns its processes, files and agent programs. The gateway gives one trusted user a single address, authentication and shared workspace state. The browser renders views. Losing a view does not by itself end the process.

This costs a second service even on a single machine. Local Unix sockets keep that case small. On other machines use a private HTTPS connection or an existing SSH connection. A new installation method should preserve independent lifetimes and make the target account clear. Hosting mutually untrusted users would require a separate isolation design.

See [host lifecycle](host.md#lifecycle-and-recovery), [gateway relay](../server/internal/web/relay.go) and [host reconnection scenario](../tests/host_return_e2e.py).

## Share the arrangement, keep intent local

A workspace describes where to find work. A browser page decides what has focus and whether to accept terminal input. Sharing the latter would let a phone unlock a desktop or a second window redirect the next keystroke. Desktop pages start with input enabled and phones start locked. Reconnecting a pane follows the page setting. Changing focus does not transfer a draft to a different host.

Revision conflicts can require a choice between local and shared changes. Prefer that friction to silently replacing a layout. A saved template may suggest a new launch. Returning to an existing target requires its identity, even if several terminals have the same label and working directory. Revisit shared selection only for an explicit follow mode with a visible way to leave it.

See [layout synchronization](../frontend/workspace/sync.ts), [template tests](../frontend/workspace/templates.test.ts) and [page input](../frontend/app/page-input.ts).

## Restore the view without replaying the user's actions

A dropped connection can hide the result of a command that already ran. Retrying the connection is useful. Resending keystrokes can run the command twice, possibly at a different prompt. Keep terminal output ordered, disable input during recovery and wait for the live program to echo. A failed or uncertain operation must remain tied to its original target.

For file transfers, a stream ending and a destination committing the file are separate events. For agent requests, a missing response is not proof of failure. Automate a retry only when the end-to-end protocol can identify the same operation and recover its outcome. Never apply that shortcut to arbitrary PTY bytes.

See [reconnect timer](../frontend/transport/reconnect.ts), [cross-host copy](../server/internal/web/copy.go), [protocol](protocol.md) and [agent receipts](internals/agents.md).

## Spend bandwidth on interactive work first

A busy transfer and a keystroke can share the same slow uplink. Observe sustained pressure, pace background traffic and measure how quickly correct terminal output becomes visible. Scope pressure to the affected host. A lower peak transfer rate is acceptable if it keeps the shell usable. Compare upload duration, interactive latency and recovery under the same load before changing that balance.

Ghostty already uses WebAssembly for terminal rendering. Moving more browser logic into WebAssembly would add another build and debugging path. It would not shorten a network round trip. Revisit it when profiling identifies a specific local CPU bottleneck and a comparable experiment improves the full interaction, including cold startup.

See [network policy](../frontend/terminal/network.ts), [upload pacing](../frontend/transport/upload.ts) and [measurements and limitations](results.md).

## Maintain one terminal behavior

Ghostty is the sole browser terminal. A second engine would require two sets of assumptions about IME events, selection, escape sequences and restoration. A WebAssembly failure therefore leaves input disabled and offers a retry. Keep renderer-specific workarounds close to their reproducers.

The host currently uses herdr-core for PTYs. A replacement must solve a reproducible restoration, input, isolation or throughput problem that cannot reasonably be fixed upstream or at the host boundary. Account for existing terminals and compare the same workload before changing runtimes.

See [terminal internals](internals/terminal.md), [Ghostty adapter](../static/ghostty-engine.ts) and [isolated input checks](../tests/terminal_input_e2e.py).

## Let the focused tool own its keys

Portico often runs inside another keyboard-driven application, the browser, while hosting yet another, such as Vim. Defaulting to many workspace bindings makes terminal and editor behavior unpredictable. Give Quick switch one configurable shortcut and a visible button, including with the sidebar hidden. The search field makes the second step explicit. There is no invisible prefix timer or delayed replay.

Additional direct bindings trade fewer keystrokes for potential conflicts. Once a key belongs to a workspace action in the current context, an unavailable action must not leak it to the foreground process. Disabling a binding only releases Portico's claim. The operating system or browser may still handle it. Consider another default only after measuring repeated navigation and checking the intended platforms and affected programs.

See [binding policy](../frontend/keyboard/bindings.ts), [command dispatch](../frontend/app/commands.ts), [PTY assertions](../tests/terminal_history_e2e.py) and [editor protection](../tests/file_e2e.py).

## Keep installation and maintenance small

The two Go executables deploy independently. The gateway embeds the matching web client. TypeScript modules own browser behavior and build-time asset preparation. Python is confined to test clients, simulated peers and measurements. A production build can run without the test environment. The editor and its language support load on demand.

Updating the gateway can require a browser reload. This is cheaper to maintain than keeping parallel browser contracts indefinitely. Preserve user data with explicit, bounded imports where needed. Treat the independently deployed host protocol as a separate compatibility boundary. Revisit bundling or dependency choices with cold-load measurements and a concrete operational need.

See [build tasks](../mise.toml), [browser packaging](internals/browser.md), [local data import](../frontend/workspace/storage.ts) and [host protocol](protocol.md).

## Recording the next decision

When a real workflow changes, update the relevant section in the same change. State the user constraint, what was chosen, the cost someone pays and the evidence that would justify reconsideration. Link the implementation and a test or measurement. Put a decision affecting only one subsystem in its own design note. Keep proposed work in [direction](direction.md) and superseded implementation details in Git.
