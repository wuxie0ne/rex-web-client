# Workspace state and tasks

[Architecture](../architecture.md) · [Protocol](../protocol.md) · [Testing](../testing.md)

Two browsers can share a split layout and task list while focusing different panes. The gateway persists structural changes. Each browser owns the selection and input state of its mounted views.

## Local storage

Login and lock notifications belong to one browser session. A [one-way import](../../frontend/workspace/storage.ts) moves existing preferences, review notes and workspace data into the Portico namespace. It excludes credentials and login timestamps. Controllers use one layout format for live views and pinned comparisons. Retire the import once installations using split browser storage have upgraded.

## Pane identity

A shared split tree contains typed leaves. A terminal, conversation or resource has a stable host, session and block identity. Independent targets use distinct `term:`, `agent:` and `view:` prefixes. Resources also store a validated kind and absolute path. A view stays on that path when another pane changes directory. Its title is localized on each device. The same layout operations work on all three, while only terminals open a PTY stream or request keyboard access. Unsaved text, focus, selections and grants stay on the device. A preset saves terminal directories, resources and split geometry, excluding agents and their work.

A workspace owns sessions by host and session ID. The browser tracks membership independently of open tabs so closing a view keeps its project association. Unassigned is the fallback workspace. Moving a session partitions affected split trees by session, leaving the host’s session order intact. Removing a workspace transfers open layouts to Unassigned. Membership spans hosts, so the single Portico instance owns the shared document for all its logins. Stable workspace and tab IDs let clients keep selection, focus and collapsed state locally through reorders.

The host, session and block identify one terminal in the browser's layout. A second view into that block could compete for PTY size and make input ownership ambiguous. Mirroring would need an explicit follower role and rules for handing off control. Moving a view preserves its terminal, draft and connection while it remains visible. A split or merge first computes the proposed trees and checks the four-pane limit. Only a successful placement updates membership and removes empty branches. Both drag and menu actions use this path.

## Revision conflicts

The [gateway](../../server/internal/web/layout.go) validates the complete layout before taking its document lock. Under the lock it rechecks the login, compares the revision, atomically replaces `workspaces.json` and publishes the new revision. One revision keeps split transfers and membership changes together. Revisit synchronous replacement if disk latency delays saves.

The [workspace journal](../../frontend/workspace/sync.ts) tracks three snapshots during a write. An acknowledgement advances the saved base to the payload sent. Any newer local edit remains pending.

| Incoming document | Browser action |
| --- | --- |
| Same as the latest local edit | Mark it saved. |
| Same as the saved base | Keep local edits and use the latest revision for the next write. |
| Changed remotely, no outstanding local edit | Adopt the new structure and restore selection by stable IDs. |
| Divergent local and remote changes | Keep a local conflict copy and adopt the server document. This applies even when edits concern different tabs. |

Consider finer-grained merging if simultaneous structural edits become common. [Revision notifications](../../server/internal/web/shared.go) let slow subscribers skip obsolete versions. Tasks and workspaces each open a [revision feed](../../frontend/transport/revisions.ts). A reconnect reports the current revision. A read older than the announced revision is retried. Changing logins cancels outstanding layout requests.

The embedded UI and gateway use one current document format. Both preserve fixed comparisons in layouts and task references. Reload open pages after an update before editing shared data.

## Closing and returning

Only the selected split tree owns mounted panes. See [parking and output budgets](terminal.md#transfer-and-rendering-pressure) for when a hidden viewer can keep its socket and when a return needs a fresh paint.

Closing a view records its target and nearby split in tab memory. The draft moves to a separate in-memory list when the pane is disposed and moves back on the next connection to that exact host, session and block. This preserves unsent work across terminal eviction and prevents an old undo action from reviving a submitted draft. The list holds at most 16 detached drafts, limiting retained file references.

A [tab preview](../../frontend/app/tab-preview.ts) uses the existing split tree and last known activity. A live preview would briefly mount background views, perform file reads and compete for terminal size. Instead the card is a non-modal group. Pointer hover leaves Escape and other shortcuts with the foreground program. Keyboard focus enters the group explicitly. A jump rechecks the exact tab, leaf and target before mounting the selected layout once with its existing input intent.

[Pane history](../../frontend/app/pane-history.ts) keeps up to 32 local visits in each direction. The last focused leaf is recorded after a layout change settles. An incoming shared layout can remove targets without recording a visit. A jump resolves the exact host, session, block and resource revision again, then selects an existing leaf. The session launcher could reopen a hidden process, fill a blank split or apply an explicit input setting. History leaves those decisions to the user. A conversation retains the selection in its local draft until that text changes.

## Sidebar updates

The [terminal cache](../../frontend/app/terminal-cache.ts) owns hidden viewers, expiry, output budgets and frame disposal. Evicting a viewer releases resources without saving a layout. A rename keeps the same terminal identity. A host activity event updates the model before painting the tree and badges once. Each sidebar render creates one membership and directory index. [Git status](../../frontend/app/git-status.ts) is scoped to a host and checkout, with at most 128 directory keys and a one-minute lifetime for passive reads. Explicit inspection requests fresh data. Late reads cannot repopulate an invalidated cache. Badge changes are grouped by animation frame.

A shared host watcher turns program and terminal events into pane metadata. Host rows retain their session and block identity through title updates. Replacing the pressed button before pointer release loses the click, even if the new button looks identical. A progress or bell event can reuse the current tree. The task inbox and overview prioritize interruptions. Each host maintains its own session order. Background notifications require opt-in and contain generic state labels. `frontend/app/triage.ts` owns the persistent **Next waiting pane** button, collapsible sidebar attention box (with inline terminal-tail peek), and waiting-pane cycling without changing host session order. Overview supports host, workspace and priority grouping plus desktop read-only snapshot preview.

The switcher indexes the displayed sessions and the existing activity cache. A command binds its target before starting work. A late shell creation can update the list without replacing a different pane. New shells use a structured `cwd` option. If the shell falls back to another directory, the page warns the user before typing.

## Task ownership and launch

[Tasks](../../server/internal/web/tasks.go) are shared by all signed-in devices. Keep their versioned metadata in `tasks.json` alongside the layout, independently of `workspaces.json`. A workspace move or a tab close must not invalidate another device's task edit. Each task has its own version, with a document revision for reconnecting listeners. The first linked host/session/block is the primary target. Existing managed agent conversations can also be linked. A block belongs to at most one unarchived task. Archiving releases that association without touching processes, files, or layouts. Task stages reflect human decisions. Live activity comes from host events.

Each [launch](../../server/internal/web/task_launch.go) reserves the task version on disk before creating a worktree or starting a process. The request key combines the task and reserved version. Additional terminals have their own launch records, so a change of primary terminal cannot change which block owns a worktree base. The worktree option checks the previewed HEAD, creates a sibling checkout on a new branch and never forces reuse. The launcher passes an explicit argument vector with a directory check to detect an unexpected fallback to the home directory. The custom program field uses POSIX quoting to split arguments. It never treats task text or terminal output as arguments. An interrupted launch keeps the intended directory, branch and session label for reconciliation. Restarting the service cannot repeat the request. Use a transactional store if task history grows enough to make whole-document writes affect interactive latency.

## Task references

A [reference](../../frontend/app/reference-reader.ts) records a typed address and a browser observation. The browser reuses the existing capture, preview or Git endpoint only when the user requests a read. It checks host identity and the returned comparison endpoints, then fingerprints the displayed text or image bytes with SHA-256. The partial flag scopes a match to the displayed sample. This helps someone spot changes while reviewing a task. A client-supplied fingerprint cannot prove what a host showed at an earlier time.

The gateway validates the allowed fields and serializes each add or removal against the task version. It never dereferences a submitted path. The same source can be recorded again after its fingerprint changes. Removal needs only the reference ID and the current task version, including after a host disappears. Keeping snapshots would require separate retention controls and a way to redact captured output.

## Task checks

Checks are explicit user commands. Each operation reserves a unique request ID and verifies the source block, task version and host before creating a separate retained terminal. The directory and the command are separate arguments, with a second directory check before the script starts. The shell uses the server process environment. A failure on one host cannot replay another host's command. The check revision advances the shared document independently of task edits.

The execution server retains an exited check in its core and reports its exit code with the next terminal snapshot. Only numeric exit codes determine success or failure. A missing terminal needs a fresh complete snapshot after registration before it can be marked unconfirmed. With no viewers, the result can remain pending until reconnection. A confirmed stop targets one terminal ID. Output stays on the host and is fetched on demand. Saving command text is opt-in per run.
