# Architecture and compatibility

[Home](../README.md) · [Protocol notes](protocol.md) · [Test results](results.md)

The browser connects only to Rex Web. Each pane maps to a host, session and block ID. Rex Web authenticates the user, checks the request origin, selects the target and relays traffic. The official Rex Server on each host owns its sessions and PTYs.

| Connection | Terminal and status | Files |
| --- | --- | --- |
| Local Unix socket | Rex | Local filesystem |
| HTTPS / WSS | Rex | Terminal directory listings and previews, FS transfers and new directories |

Remote operations use the same authorized Rex endpoint as the terminal. A second transport required a second host identity and file permission model. A retired alias has no verified mapping to an HTTPS origin, so only existing URL records retain their identity during [migration](setup.md#upgrade-from-ssh).

## Control and rendering

Python and aiohttp handle HTTP and WebSockets over Unix sockets and HTTPS. `rexapi.py` negotiates revision 31 only. Control requests and terminal output travel over separate connections. The CLI is used for checks and temporary resources. It does not capture terminal screens.

The browser receives the dimensions and a `GHOSTSNP` snapshot, decodes the snapshot to VT with Ghostty WebAssembly, then writes incremental bytes to xterm.js in order. Both come from the same stream, avoiding a race between a separate screen request and live output.

For a new pane, `session.bootstrap` can attach and issue a data ticket in one control call. Older implementations fall back to separate calls. Only a data interruption between the adapter and Rex can use byte-level `RESUME`. This keeps the parser, snapshot and browser state together. Losing either browser or control connection requires a fresh stream. Revisit cross-browser resumption only with acknowledgements for bytes actually applied to the same terminal state. See [protocol recovery](protocol.md#recovery-in-rex-web) for token lifetime and fallback behavior.

Full scrollback, theme fidelity and complex graphics may be incomplete. Limits are 32 MiB for the snapshot buffer, 16 MiB per Rex WebSocket message and 8 MiB per formatted screen. For an alternate-screen snapshot, the isolated decoder formats the active grid first, then switches its own copy to the primary screen. The browser writes primary output before the saved alternate grid. A primary formatting failure falls back to the active screen.

xterm handles synchronized output (DEC 2026). For unsynchronized full clears, the renderer holds an empty paint for up to 40 ms to give the next write a chance to fill it. Parsing and input continue. On the DOM path, eligible rows of true-color block glyphs use two pixel rows in a reusable canvas. Text, cursor rows, selections and mixed styles use the ordinary renderer. This optimization depends on xterm 6 internals. Run `mise run check display` after renderer or decoder changes.

## Interaction boundaries

Idle input locking is a browser convenience. It clears remembered input intent and releases the current pane grants. The screen timeout is enforced by the service per login, including open streams. A browser reports elapsed time since trusted interaction in batches, without sending key or pointer data. Monitoring requests and terminal traffic never renew the login. A public login marker prevents delayed activity or lock requests from affecting a replacement cookie. The absolute eight-hour limit remains independent. The browser also checks deadlines on wake before processing input because background timers can be suspended. Use OS screen locking to protect the device itself, including browser memory and local drafts.

- A workspace owns sessions by host and session ID. The browser tracks membership independently of open tabs so closing a view keeps its project association. Unassigned is the fallback workspace. Moving a session partitions affected split trees by session, including every block, and leaves Rex session order alone. Removing a workspace transfers open layouts to Unassigned. Membership spans hosts, so the single Rex Web instance owns the shared document for all its logins. Stable workspace and tab IDs let clients keep selection, focus and collapsed state locally through reorders.
- The service validates the complete layout, compares its revision and atomically replaces `workspaces.json` in one event-loop turn. A single revision keeps split transfers and membership changes together. A stale save is rejected even when two edits affect different tabs. Clients keep a conflict copy and load the accepted layout. Consider finer-grained merging if simultaneous structural edits become common. A WebSocket reports the current revision on connect and after writes so reconnecting clients can catch up without polling.
- Each terminal tab stores a split tree, local focus and an optional shared name. The selected tree alone owns the mounted panes. Keeping every tab mounted would tie the number of renderers and live connections to the number of open tasks. A small read-only cache allows warm returns without requiring a terminal to stay connected for its layout to survive. Revisit this if tabs need continuous background streaming. Session actions also update unmounted trees. A legacy single tree loads as the first tab. Storage contains no input grants. When parking a writable pane, the browser releases input and remembers the intent in memory against that exact target object. Returning via the tab or workspace requests fresh access even after deliberate cache eviction. A lock, transport failure, authentication boundary or reload clears the intent. No keystrokes are queued for a pending grant.
- The host, session and block identify one terminal in the browser's layout. A second view into that block could compete for PTY size and make input ownership ambiguous. Mirroring would need an explicit follower role and rules for handing off control. Moving a view preserves its terminal, draft and current grant while it remains visible. A split or merge first computes the proposed trees and checks the four-pane limit. Only a successful placement updates membership and removes empty branches. Both drag and menu actions use this path.
- Desktop browsers expose the full layout controls. Phones show one focused terminal and use the session list to navigate the same layout. This keeps project organization and split ratios intact without requiring precise drags or small tab targets. Checking progress should leave the keyboard closed and the remote grid unchanged. The user can explicitly start a draft, open terminal keys or request a resize. Revisit phone layout editing if organizing terminals becomes a common touch workflow.
- The switcher indexes the displayed sessions and the existing activity cache. A command binds its target before starting work. A late shell creation can update the list without replacing a different pane. New shells use a structured `cwd` option. If Rex falls back to another directory, the new pane starts read-only.
- `PaneControl` separates the browser's input grant from Rex size ownership. Only a writable size owner can sync a theme. Both a change of owner and a change of preferences can require a new palette. An ordinary fit leaves the queue if another client owns the size.
- A shared host watcher turns program and terminal events into pane metadata. A progress, bell or port event can reuse the current tree. Only the overview sorts by attention level. Session order comes from Rex. Background notifications require opt-in and contain generic state labels.
- Closing a view records its target and nearby split in tab memory. The draft moves to a separate in-memory list when the pane is disposed and moves back on the next connection to that exact host, session and block. This preserves unsent work across terminal eviction and prevents an old undo action from reviving a submitted draft. The list holds at most 16 detached drafts, limiting retained file references. An undoable session close holds a dedicated Rex control connection for up to 50 seconds because `client.undo_close` applies to that client. A permanent delete has no undo lease. An uncertain response requires checking the session list before another action.

## Files and output

A remote path stays associated with its machine. Relative paths are computed against a verified working directory. Native drafts stage local files until confirmation, then use the existing transfer queue. The terminal upload API can paste a path on completion, so it cannot provide the all-files-ready behavior needed here. If uploads succeed and the target changes, completed files can remain on disk. No text is automatically sent to another pane.

The local worker checks file identity and versions and prepares atomic saves. On HTTPS, a live terminal block provides directory listings and preview bytes. A disposable FS block provides path-based transfers even without a terminal. Rex Web creates new directories with a single directory entry in the same archive protocol. It serializes competing uploads to one literal destination within the process. The preflight check cannot exclude other writers. Keep remote edits, rename and deletion unavailable until Rex can supply equivalent conflict detection and safe mutations.

The Web selection belongs to xterm. Programs may draw their own selection and request mouse reports. The client reserves a right-click on a Web selection or with Alt before xterm can send the press to the PTY. Ordinary Ctrl+C must remain usable as an interrupt. System paste and menu paste share one multiline check and use xterm's bracketed paste handling. The active, focused, writable pane can accept OSC 52 writes. Clipboard reads requested by programs are ignored.

For PNG paste, the FS upload keeps the app, process ID and input grant check separate from inserting the path. Terminal uploads can type a path automatically before these checks. A remote file may remain after cancellation because the native FS API has no deletion operation. Local clipboard images expire on a later paste. See the [clipboard guide](guide.md#paste-screenshots) for locations.

Exported terminal history is bounded separately from browser scrollback. Ports are host metadata. A port on a remote loopback interface has no implicit route from the browser.

## Sources and dependencies

The adapter follows the [official API](https://www.superlogical.com/rex/docs/reference/api) and the server's own `GET /llms.txt` and API descriptions. [Chompy](https://github.com/jeffarese/chompy) informed snapshot handling. The project uses its own adapter without copying either client or depending on a third-party Rex SDK.

[Ghostty's tip release](https://github.com/ghostty-org/ghostty/releases/tag/tip) supplied `ghostty-vt-small.wasm`. The repository pins it as [static/ghostty.wasm](../static/ghostty.wasm) with the [upstream license](../static/ghostty.LICENSE).

- Release target commit — `18a63623ef8699cfe2c98e1c001935613c9d362d`
- SHA-256 — `1ffc6ea66cf61cc230ffd5a5454555ce6334b3c0604787f8e5b820db2f89793d`

The tip release changes over time. Verify the snapshot ABI and protocol schema and repeat the multi-host tests before updating the binary.
