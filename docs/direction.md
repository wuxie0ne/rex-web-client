# Product direction

[Home](../README.md) · [User guide](guide.md) · [Architecture](architecture.md) · [Verification](testing.md)

Rex Web ADE is a terminal-first **Agentic Development Environment** for one person working across machines. Opening a shell should be useful on its own. A repository, a task and an agent are all optional. The same workspace should take someone from that shell to reviewing a change, answering an agent and returning to the original prompt.

The current development target is **desktop browsers**. Prioritize keyboard workflows, simultaneous panes, terminal continuity and review. Keep the existing phone experience for quick progress checks, short replies and permission decisions. Full mobile editing, layout management and separate mobile workflows can wait.

## What takes priority

1. **Trust the terminal.** Typing, composing text, selecting, copying and pasting must work in a shell and in full-screen programs. Only the focused writable surface can show a blinking cursor. Switching panes must leave the program's own cursor and input modes intact. Reconnection starts read-only and never replays uncertain input.
2. **Arrange the work freely.** Users can put a directory tree, Git changes, a file preview or an agent conversation beside any terminal. Moving, resizing or maximizing a view should preserve the running work, its target and any draft. A workflow that requires a particular sidebar, repository or agent to open a terminal breaks this priority.
3. **Make pending decisions easy to find.** Surface a question, a permission request, a failed check or a review without taking keyboard focus. On a phone, show one target clearly enough to read, decide and reply. Returning to the desktop should preserve its splits and terminal size.
4. **Make delegation inspectable.** Show the host, directory, recipient, requested action and result. The user must be able to review changes, stop work and distinguish a failed action from one whose result is unknown.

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

## Closing, hiding and returning

On an independent host, **×** on a terminal asks to end it and release its output. **−** hides it and keeps it running. This makes short-lived shells cheap to discard and long-running work easy to recover. A single-terminal tab follows the same rule. Closing a split tab removes the views together and keeps the processes running. Closing the browser also leaves the processes running.

Closing a resource releases the view. Closing an agent pane hides the conversation. **End agent** and **Delete conversation** are separate actions. On official Rex hosts, preserve the distinction between [closing a block's view and ending an entire session](guide.md#open-a-terminal).

## Execution and compatibility

- **Ghostty** is the terminal engine for independent hosts and the default on Rex. New terminal work targets Ghostty. The existing Rex fallback is temporary.
- **Independent execution** is the primary path. The browser uses a Web gateway. A private [ADE host](host.md) manages its own terminals through herdr-core and runs ACP clients near the checkout. The terminal runtime can change behind this boundary.
- **Remote access** uses a [private HTTPS address](host.md#connect-a-remote-host-over-https) per execution host. The user pastes a one-use invitation into **Settings → Hosts**. Adding a machine preserves Studio and the current workspace without restarting the gateway. Closing the installation shell must leave the host reachable. SSH forwarding is limited to isolated transport experiments.
- **Agents** have two paths. Run a harness directly in a terminal for its native interface, or opt into a configured [ACP profile](agents.md) for structured conversations, plans, tools and approvals. Users can request independent reviews from up to three named collaborators on one host, then choose reports for a single summary. Automatic delegation stays single-recipient. A cross-host handoff is an edited quotation in a local draft. A new agent, send, permission or retry requires a deliberate action.
- **Rex interoperability** stays available through the [mixed gateway](setup.md#ade-preview) and official Rex Server. A [configured action](guide.md#run-a-rex-action) can run an existing, trusted, argument-free Lua action on an official server. The independent host does not implement the Rex wire protocol or load Rex plugins.

## Delivery plan

Keep each increment usable on a machine without Rex, a model account or a second host. Start with the independent gateway. Check the mixed gateway as well when changing shared behavior. The [verification notes](results.md#desktop-continuity-and-review--2026-12-24) record what has already worked and the limits of those experiments.

| Workstream | Working today | Next evidence to collect |
| --- | --- | --- |
| Terminal continuity | Ghostty prompt jumps, passive previews and local history copy. A floating inspector leaves two running TUIs at their original size. | Check multiline selection and copy after reattaching to a live shell. The current core can lose soft wrap information during repaint. |
| Pane navigation | Local back and forward history, tab previews, path and line lookup, Quick Look and Git reading positions | Preserve a passage when moving between a search result, a working diff and a review. |
| Attention and review | A waiting target counts once. Inspect a check or answer a permission request without leaving a patch. | Check how several decisions arriving during one review affect focus, unfinished comments and the next key. |
| Collaboration | Parallel ACP reviews, [checks on the reviewed revision](agents.md#verify-a-reviewed-commit), selective summaries and [follow-up reviews](agents.md#review-a-correction) with a fresh or returning reviewer | Verify that a review can finish cleanly when collaborators work at different speeds or one stops early. |
| Recovery | Read-only return after a restart or beside another writer. Per-recipient receipts survive switching panes. Historical comparisons survive losing agent processes. | Make uncertain decisions discoverable after closing a permission dialog or hiding the conversation. |
| Multiple machines | Private HTTPS pairing, host-specific file lookup, model-free ARM64 review and follow-up through a broken connection, revalidation of quoted excerpts | Confirm that a new process on a returning host cannot inherit pending actions addressed to the old one. |
| Rex interoperability | Explicitly allowed named actions on a verified official Rex block | Evaluate additional capabilities against a specific plugin and a repeatable workflow. |

Keep herdr-core as the first terminal runtime. Reconsider a native PTY service using libghostty-vt if a repeatable input, restoration, isolation or throughput problem cannot be fixed at the host boundary or upstream. Compare the same workload and account for the cost of maintaining a second runtime. Existing terminals stay with the service that created them.

Record a change in priorities here when there is a product decision. Keep implementation constraints in [architecture](architecture.md), reproducible checks in [testing](testing.md), and measurements in [results](results.md). The signed commit history identifies completed increments.

## What remains open

Broader plugin compatibility needs a named client or plugin, the operations it needs and a test against the official server. A compatible server subset is one possible implementation. A persistent ADE transcript store and autonomous delegation across hosts each need a decision about retention, permissions and recovery. None of these is a prerequisite for working in a terminal.

When evaluating a change, start with a real workflow. Split a shell running a TUI, inspect a diff, move focus while output continues, answer a pending request and reconnect. Check where the next keystroke goes, what remains visible and which processes are still running. Use [isolated scenarios](testing.md#local-checks) to pin down any regressions.
