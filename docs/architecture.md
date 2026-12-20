# Architecture and compatibility

[Home](../README.md) · [Protocol notes](protocol.md) · [Test results](results.md)

The browser connects only to Rex Web. Each pane maps to a host, session and block ID. Rex Web authenticates the user, checks the request origin, selects the target and relays traffic. The official Rex Server on each host owns its sessions and PTYs.

| Connection | Terminal and status | Files |
| --- | --- | --- |
| Local Unix socket | Rex | Local filesystem |
| HTTPS / WSS | Rex | Native single-file transfers, optional SSH for directory access |
| Unix socket forwarded over SSH | Rex | SSH and remote Python 3 |

## Control and rendering

Python and aiohttp handle HTTP and WebSockets over Unix sockets and HTTPS. `rexapi.py` negotiates revision 31 only. Control requests and terminal output travel over separate connections. The CLI is used for checks and temporary resources. It does not capture terminal screens.

The browser receives the dimensions and a `GHOSTSNP` snapshot, decodes the snapshot to VT with Ghostty WebAssembly, then writes incremental bytes to xterm.js in order. Both come from the same stream, avoiding a race between a separate screen request and live output.

Each reconnect attaches again, gets a fresh ticket and rebuilds the terminal. Rex Web does not implement byte-level `RESUME`. Full scrollback, theme fidelity and complex graphics may be incomplete. Limits are 32 MiB for the snapshot buffer, 16 MiB per Rex WebSocket message and 8 MiB per formatted screen. For an alternate-screen snapshot, the isolated decoder formats the active grid first, then switches its own copy to the primary screen. The browser writes primary output before the saved alternate grid. A primary formatting failure falls back to the active screen.

xterm handles synchronized output (DEC 2026). For unsynchronized full clears, the renderer holds an empty paint for up to 40 ms to give the next write a chance to fill it. Parsing and input continue. On the DOM path, eligible rows of true-color block glyphs use two pixel rows in a reusable canvas. Text, cursor rows, selections and mixed styles use the ordinary renderer. This optimization depends on xterm 6 internals. Run `mise run display-test` after renderer or decoder changes.

## Sources and dependencies

The adapter follows the [official API](https://www.superlogical.com/rex/docs/reference/api) and the server's own `GET /llms.txt` and API descriptions. [Rex Rune](https://github.com/shuv1337/rex-rune) informed the SSH lifecycle and [Chompy](https://github.com/jeffarese/chompy) informed snapshot handling. The project uses its own adapter without copying either client or depending on a third-party Rex SDK.

[Ghostty's tip release](https://github.com/ghostty-org/ghostty/releases/tag/tip) supplied `ghostty-vt-small.wasm`. The repository pins it as [static/ghostty.wasm](../static/ghostty.wasm) with the [upstream license](../static/ghostty.LICENSE).

- Release target commit — `18a63623ef8699cfe2c98e1c001935613c9d362d`
- SHA-256 — `1ffc6ea66cf61cc230ffd5a5454555ce6334b3c0604787f8e5b820db2f89793d`

The tip release changes over time. Verify the snapshot ABI and protocol schema and repeat the multi-host tests before updating the binary.
