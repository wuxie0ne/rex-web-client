# Product direction

[Home](../README.md) · [User guide](guide.md) · [Architecture](architecture.md) · [Verification](testing.md)

Portico is a terminal-first **Agentic Development Environment** for one person working across machines. Opening a shell should be useful on its own. A repository, a task and an agent are all optional. The same workspace should take someone from that shell to reviewing a change, answering an agent and returning to the original prompt.

The current development target is **desktop browsers**. Prioritize keyboard workflows, simultaneous panes, terminal continuity and review. Phones support basic work on one target at a time. Keep progress checks, session switching, short replies and permission decisions easy to reach. Use shared controls where they fit. Leave precise editing, complex review and layout management to desktop. Avoid parallel mobile implementations or a requirement for feature parity.

## What takes priority

1. **Trust the terminal.** Typing, composing text, selecting, copying and pasting must work in a shell and in full-screen programs. Only the focused writable surface can show a blinking cursor. Switching panes must leave the program's own cursor and input modes intact. Use one local terminal input switch per browser page. Desktop starts enabled and phones start locked. Multiple clients may type independently while a single client controls the terminal grid. Every terminal follows the same page switch through creation, navigation and recovery. Never replay uncertain input.
2. **Arrange the work freely.** Users can put a directory tree, Git changes, a file preview or an agent conversation beside any terminal. Moving, resizing or maximizing a view should preserve the running work, its target and any draft. A workflow that requires a particular sidebar, repository or agent to open a terminal breaks this priority.
3. **Make pending decisions easy to find.** Surface a question, a permission request, a failed check or a review without taking keyboard focus. On a phone, show one target clearly enough to read, decide and reply. Returning to the desktop should preserve its splits and terminal size.
4. **Make delegation inspectable.** Show the host, directory, recipient, requested action and result. The user must be able to review changes, stop work and distinguish a failed action from one whose result is unknown.

Keep local navigation and drafting responsive when a live link slows down. Prioritize the focused terminal during competing transfers. Measure time to correct visible echo and time to resume work after a stall. Preserve ordered terminal output and never guess what a remote program will echo.

## How the workspace fits together

| Concept | What the user controls |
| --- | --- |
| Host | Where a process runs and where a path resolves. Two identical paths on different hosts identify different resources. |
| Workspace | A group of related sessions and tabs. It can span hosts and repositories. A user can also stay in **Unassigned**. |
| Tab | A saved arrangement of panes. The preview supports up to four panes per tab. A browser keeps its own selected tab and keyboard focus. |
| Pane | A view of a terminal, an ACP conversation, a file tree, Git changes or a preview. The same split, move, swap and maximize controls apply across kinds. Each kind owns its input and lifecycle. |
| Inspector | A place to glance at **Files**, **Changes** or **Details** without resizing the terminal on every switch. Open a resource as a pane to keep its host and path in view while working elsewhere. |
| Task | An optional goal linking terminals or conversations, a worktree, checks and review. A layout change must never implicitly launch a program, approve a tool or complete a task. |

The sidebar helps find hosts, workspaces and pending work. The center belongs to the current tab. Keep titles short, show enough host and directory context to prevent a mistake, and reserve space for output. Make common actions available by keyboard as well as by pointer. See the [four-pane example](assets/ade-host.png) and the [phone approval example](assets/ade-agent-phone.png).

Keep [Quick switch](guide.md#switch-sessions-and-run-commands) reachable with the sidebar hidden. Give it the only default workspace shortcut. Let people assign other actions in their own browser and turn off workspace shortcuts while a terminal has focus. Keep editing, clipboard and navigation keys local to the focused control. Every essential action needs a visible route when the system, browser or foreground program uses the same key.

## Closing, hiding and returning

On an independent host, **×** on a terminal asks to end it and release its output. **−** hides it and keeps it running. This makes short-lived shells cheap to discard and long-running work easy to recover. A single-terminal tab follows the same rule. Closing a split tab removes the views together and keeps the processes running. Closing the browser also leaves the processes running.

Closing a resource releases the view. Closing an agent pane hides the conversation. **End agent** and **Delete conversation** are separate actions.

## Execution and compatibility

- **Ghostty** is the only terminal engine. A browser needs WebAssembly to attach. A failed load leaves input disabled until a successful retry.
- **Independent execution** is the primary path. The browser uses a Web gateway. A private [ADE host](host.md) manages its own terminals through herdr-core and runs ACP clients near the checkout. The terminal runtime can change behind this boundary.
- **Remote access** uses a [private HTTPS address](host.md#connect-a-remote-host-over-https) per execution host. The user pastes a one-use invitation into **Settings → Hosts**. Adding a machine preserves Studio and the current workspace without restarting the gateway. Closing the installation shell must leave the host reachable. Tailscale Serve is optional. An [OpenSSH socket forward](ssh.md) can carry the same API through an existing SSH alias.
- **Agents** have two paths. Run a harness directly in a terminal for its native interface, or opt into a configured [ACP profile](agents.md) for structured conversations, plans, tools and approvals. Users can request independent reviews from up to three named collaborators on one host, then choose reports for a single summary. Automatic delegation stays single-recipient. A cross-host handoff is an edited quotation in a local draft. A new agent, send, permission or retry requires a deliberate action.
- **Independent Go services** let users install the [Web gateway](gateway.md) and [execution server](host.md) separately on Linux arm64 or amd64. Embed the UI in the gateway and ship herdr-core with the execution server. Keep product source and build tools in TypeScript and Go. Python remains confined to the test suite. Ship the current browser contract with the gateway and reload open pages after updating. Preserve the standalone gateway's origin, registration IDs, tasks and workspaces across [gateway updates](gateway.md#update-and-roll-back). Use the same Go executables in development and deployment.

## Delivery plan

Keep each increment usable on a machine without a model account or a second host. Start with the independent gateway. Use disposable independent hosts for shared behavior. The [verification notes](results.md#desktop-continuity-and-review--2026-12-24) record what has already worked and the limits of those experiments.

| Workstream | Working today | Next evidence to collect |
| --- | --- | --- |
| Terminal continuity | Ghostty prompt jumps, passive previews and local history copy. Newer cores can [preserve wraps on reconnect](results.md#copy-after-reconnect). | Verify a released build on both CPU architectures before upgrading the pinned core. Its current repaint still loses soft wraps. |
| Pane navigation | Terminal-first launch, same-directory splits, back and forward history, tab previews, path and line lookup, Quick Look and Git reading positions | Check passage recovery when the file changes during review. |
| Attention and review | A waiting target counts once. Inspect a check or answer permission requests without leaving a patch or losing the comment selection. | Inspect pending work across tabs while keeping multiple relevant panes visible. |
| Collaboration | Parallel ACP reviews, [checks on the reviewed revision](agents.md#verify-a-reviewed-commit), selective summaries and [follow-up reviews](agents.md#review-a-correction) with a fresh or returning reviewer | Verify that a review can finish cleanly when collaborators work at different speeds or one stops early. |
| Recovery | Resume the page input setting after host restart or transport interruption. Unconfirmed deliveries stay in the local inbox. Historical comparisons survive losing agent processes. | Check recovery of pending decisions when the original conversation disappears. |
| Multiple machines | Private HTTPS pairing, host-specific file lookup, model-free ARM64 review and follow-up through a broken connection, revalidation of quoted excerpts | Confirm that a new process on a returning host cannot inherit pending actions addressed to the old one. |

Keep herdr-core as the first terminal runtime. Reconsider a native PTY service using libghostty-vt if a repeatable input, restoration, isolation or throughput problem cannot be fixed at the host boundary or upstream. Compare the same workload and account for the cost of maintaining a second runtime. Existing terminals stay with the service that created them.

Record a change in priorities here when there is a product decision. Keep implementation constraints in [architecture](architecture.md), reproducible checks in [testing](testing.md), and measurements in [results](results.md). The signed commit history identifies completed increments.

## Desktop workflows to preserve

- With one terminal running a full-screen program, locate a passage in a second pane, inspect the [working diff](../tests/review_passage_e2e.py), quote the range and return. Recheck the host, working copy and new-side coordinates. A stale snapshot must never produce a plausible but incorrect line reference.
- Use a local template to recreate a multi-tab workspace. Offer a separate route back to the exact previous launch. Never infer which existing session to reuse from a matching label or directory.
- Keep the focused terminal responsive when a host is busy. Compare echo and recovery during simultaneous file copies and log bursts. A stalled upload can indicate pressure even when output is arriving.
- Keep precision controls on desktop. Focus mode and an installed window use the same online workspace, authentication and input rules as the ordinary browser page.

## What remains open

The [OpenSSH connector](ssh.md) uses an existing trusted SSH alias, noninteractive authentication and a user service for reconnection. Interactive host-key prompts and credential storage remain outside the gateway. A persistent ADE transcript store and autonomous delegation across hosts each need a decision about retention, permissions and recovery. None of these is a prerequisite for working in a terminal.

When evaluating a change, start with a real workflow. Split a shell running a TUI, inspect a diff, move focus while output continues, answer a pending request and reconnect. Check where the next keystroke goes, what remains visible and which processes are still running. Use [isolated scenarios](testing.md#local-checks) to pin down any regressions.
