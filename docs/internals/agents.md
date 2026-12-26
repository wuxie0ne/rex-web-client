# Agent execution and review evidence

[Architecture](../architecture.md) · [Protocol](../protocol.md) · [Testing](../testing.md)

An ACP conversation belongs to one execution server and a specific running provider session. A task can survive the provider process. A grant cannot. See [agent workflows](../agents.md) for the user-facing sequence.

## Process and directory identity

[ACP](../agents.md) runs on the execution host, close to the checkout. Its operator-defined profiles select trusted programs. An explicit permission names a conversation, request and option. Only the first valid decision wins. A lead can receive a single-turn delegation grant for one same-host collaborator. The host validates both turns and returns a bounded result marked as untrusted. There is no recursive worker creation or background retry. Add durable transcripts or cross-host delegation only with explicit retention, recovery and permission boundaries.

An ACP process can keep its original working directory after a rename. A second worktree at the old path can even pass every Git check at the same commit. Each live client holds a Linux `O_PATH` descriptor and uses `/proc/self/fd` to start the program in that directory. The adapter receives the canonical path through ACP. Before a prompt, approval, delegation or summary the host compares the named directory with its open descriptor. History selections keep a descriptor for the lifetime of their page of results. Closing the client or dropping that page releases it.

These checks cover requests at dispatch and the directory of a returning reviewer. They cannot freeze files, prevent a later rename, or supervise every directory a tool chooses. Refusing a permission, cancelling work and reading a conversation stay possible. Revisit the launch method if the execution host supports a platform without Linux procfs.

A task can launch an ACP profile directly. The gateway validates the profile on the chosen host before reserving the task version and creating an optional worktree. Creation sends the profile, path and request key. Only the initiating browser may offer the task goal in a fresh unsent draft. Acknowledgement records the conversation ID even when another browser already linked it elsewhere. The original claim wins. The conversation owns initialization and failure reporting.

## Conversation updates

The execution server publishes [immutable agent summaries](../../server/internal/agent/list.go) under the service lock. Mutations invalidate the affected conversation, including leads whose summary depends on a removed worker. The list can then be encoded outside the lock. Mutable transcript detail still needs a consistent snapshot. Each listener can reuse gzip writers, with a fresh compression stream and the previous response detached on every use.

An active conversation can request just the text appended since a known revision. The host retains the last 16 served offsets for the current message. Trimming history, switching speakers, changing permissions or any other non-append update invalidates all offsets. Unknown revisions and clients without explicit opt-in receive complete messages. Clients reconstruct the transcript against the exact requested revision before publishing a poll. Streaming polls count elapsed request time toward their minimum interval to avoid an extra delay on slow links.

The browser asks for one visible conversation in the host list poll, preferring a new view or a running turn. A host advertising `conditional_detail` compares `detail_since` with that agent's revision after waiting for host changes. This saves a round trip on changes without sending a transcript on idle polls or unrelated activity. Other visible agents share one read per changed conversation. Each read takes its tail revision from the summary in that same response. A second pane may have received more text than the earlier list poll saw.

The host advertises [ACP v1 plan support](https://agentclientprotocol.com/protocol/v1/agent-plan). An update replaces the snapshot for one plan within a parent or child session. The older anonymous checklist has its own slot. Keep at most four parent and four child plans with 32 steps of 256 characters each, or 8,192 characters of plain text per Markdown plan. Never follow a plan's path. Historical snapshots remain readable but stop contributing to live progress when the turn ends.

## Receipts and delegated work

The host advertises `action_receipts` for messages, grants, delegations, report requests and permission replies. A lookup reconstructs the exact original operation and checks its request key and digest in the existing 2,048-entry in-memory cache. It neither dispatches a turn nor consumes a slot. A match proves host acceptance. Completion and tool effects need separate evidence. Missing entries are inconclusive after eviction or a restart. The dedicated review-summary endpoint still verifies the check before returning a receipt.

The host distinguishes a request for a report from a delegation with an automatic summary at the action boundary. Manual reports carry the original task, a host-generated identifier and the worker's directory. The host consumes the report before starting a summary. Inspecting the worker's Git changes reads the live worktree and cannot attribute the edits to a particular actor.

The [OpenCode projection](https://github.com/anomalyco/opencode/blob/1b18877181a7c61336769ab1ee4e189403096872/packages/cli/src/acp/child.ts#L37-L67) places child events on the parent ACP session. Use its `opencode/child-session` marker to separate streams, scope tool references and label permission requests. A browser must acknowledge the child origin on approval, so clients predating this distinction can still decline safely. This provider-specific handling can be removed when the supported adapters consistently use standard [ACP subagent sessions](https://agentclientprotocol.com/protocol/v1/subagents) and the client implements their full lifecycle. [The regression fixture](../../tests/fake_acp.py) interleaves tools and child output with a parent's answer.

Multiple manual reviews use independent requests. The user can give each collaborator a different question and see which submission has an uncertain outcome. The host reserves space for the expected report before starting each turn, and keeps unresolved entries when trimming history. A combined summary validates every selected ID against the lead's own transcript, then consumes all selected reports before a single write. A partial failure or lost acknowledgement must never trigger a second submission.

## Cross-host handoff

For an explicit cross-host handoff, the browser edits an excerpt of a report and appends it to one existing message draft. Check the source report, task membership, target session, turn, mode and previous draft again before applying it. No handoff payload enters the shared layout or task. Only the user's subsequent ordinary send can deliver the quoted text. This keeps a peer's output from creating a cross-host command or approval.

An excerpt may wait in the composer across a new turn or a host outage. The browser remembers the first destination and the report sources in the draft's lifetime. It asks for a fresh preview if the conversation, linked task, selected mode or connection changed. Confirmation rechecks the displayed context. Only the edited message travels with the normal action. The execution host still checks the requested turns in case another client acted since the last update.

## Recovering an ACP conversation

An interrupted task launch can leave the conversation running. **Find and link conversation** checks the request key and the original create payload against the host's in-memory receipts. It can attach an existing conversation, preserving the checkout baseline, only while the task version, authorization, endpoint and target ownership still agree. A missing receipt is inconclusive. The lookup never retries creation or infers identity from a name or directory.

The trusted program may already retain history. Use ACP v1 [session listing](https://agentclientprotocol.com/protocol/v1/session-list) and [loading](https://agentclientprotocol.com/protocol/v1/session-setup) when the adapter advertises both, instead of creating a second persistent store. A lookup starts a temporary program only on request, scoped to one profile and an explicit directory. The host filters results again by exact directory. It keeps up to 16 pages of short-lived handles for five minutes, outside the general request cache. Cancelling a lookup disconnects the probe. A lost connection while starting a session has different semantics and does not cancel the start.

Loading opens a new ADE conversation with no surviving grants. The host reserves the provider session while it is starting and checks active sessions under aliases for the same command. It cannot see other clients or hosts, so users must check for another active writer. Replayed text and tool summaries become visible together after a successful load. Permission requests during replay get a cancelled outcome. Playback never performs an operation or submits a prompt. Revisit host-side retention if a required adapter cannot supply history and the user has chosen what to retain and how to delete it.

## Comparing independent reviews

An ordinary manual report refers to a live checkout. For a [committed review](../agents.md#review-the-same-commits-in-separate-worktrees), the author started from commit B and committed through H. A new reviewer created at H has its own checkout base H. Opening that reviewer's live diff alone can therefore show an empty patch. The report carries both commits and the two host-local paths. Its requested diff compares B to H, while its working diff compares H to the reviewer's current tree.

The browser requires the host's `fixed_review` capability. Each preview checks separate linked worktrees in one repository, equal HEADs, clean Git status including non-ignored untracked files, and ancestry. One preview establishes H for the group. The browser requires identical prompts and endpoints before offering confirmation. The host then rechecks turns, worktrees and the digest of the preview for each recipient. This is a point-in-time check. Another process can still write files during the review. Each request has its own receipt. `lookup_review` matches the original payload and key without dispatching again.

The [Git comparison reader](files.md#git-review) verifies the immutable endpoints and root before displaying a patch. Object availability still depends on Git retention.

With `review_followup`, the host resolves the previous report in the author's live history. As in [Gerrit's patch set comparisons](https://gerrit-review.googlesource.com/Documentation/user-review-ui.html), users can inspect the delta since H or the full change since B. The host reads the current author commit N, checks both ancestries independently and permits inspection with local edits. Only an explicit [new review request](../agents.md#review-a-correction) requires clean worktrees at N. Its receipt binds the original report ID, both endpoints, recipient, turns and exact question. The new report remembers B and its predecessor, so another follow-up can still show the full change. Git ancestry alone cannot establish that a finding is resolved.

An agent can cite an arbitrary location. Only a committed review supplies a trusted host, root and pair of revisions. The browser recognizes up to 64 locations in each such report as plain text buttons. On activation it checks the name in the verified comparison list before requesting that file's patch. Both file versions can contain the same line number, so the viewer tracks both counters in each hunk and highlights a complete range on one side. It never substitutes a file from disk. The selected side, line and return address belong to the local view. They stay out of the shared layout.

## Checking a reviewed revision

An ordinary task check follows the directory selected by its user. A reviewed check must refer to the same author, repository, base and head as the selected reports. The execution host reads those reports from its own history. A read-only inspection can help the user choose a directory. It never authorizes a later run. The dedicated [check route](../../server/internal/disk/review.go) revalidates both reports and checkout. It checks the agent turn again inside the terminal launch lock.

At launch the host checks a registered checkout at the requested head. The user can also explicitly create a detached sibling there. Preserve every existing directory, branch and index. Leave a new or partially created directory for inspection on failure. The check observes Git status before dispatch. Ignored files, local tools and concurrent changes can still affect the command. The recorded exit code describes that run alone.

The gateway reserves the run before asking the host to act. The host derives a terminal key from the run ID, conversation, reports, directory and requested commits. Its usual launch digest also covers the command. An explicit receipt lookup needs only the first set of fields. It can recover a matching terminal without retaining or resending an unsaved command. A missing receipt leaves delivery uncertain.

An attached result uses a separate summary route. The browser chooses a run ID and can add a note. The gateway resolves a completed run for this host and lead, then the host matches its revision against each selected report. The task record supplies the facts. A summary receipt can be checked without starting another turn. The command, output and conversation draft are outside this exchange.

Historical inspection has a different lifetime. A task can outlive the reporting processes, the author’s checkout and the check terminal. For `inspect_record` the gateway resolves both paths and full commit IDs from one stored check. The host observes each registered root independently and verifies the commit types and ancestry. If the author’s range is readable, a different check folder must also be linked to that repository. Otherwise a surviving check folder can establish that it contains the two commits, without establishing continuity of the original directory. This check takes no cross-directory lock. Keep the historical exit code separate from current Git status. Inspection neither starts a process for the user nor authorizes another run.

Keep the detached checkout when the terminal closes. Even a clean Git status can hide ignored files and a process still using that directory. Reuse requires another inspection and explicit launch. Revisit cleanup when the host can distinguish disposable directories, show their local data and account for running users of the path.
