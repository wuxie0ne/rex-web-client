# Contributing to Rex Web

Read the [product direction](docs/direction.md) for the agreed priorities and open questions. Follow the [setup guide](docs/setup.md) to install the pinned tools with mise. Run commands from the project root.

## Where to make changes

| Location | Responsibility |
| --- | --- |
| `browser_assets.py`, `ade/responses.py` | Static asset versions, cache policy and negotiated transfer compression |
| `server.py`, `passwords.py`, `static/idle.js` | HTTP, WebSockets, sign-in, idle locking and session permissions |
| `machines.py`, `rexapi.py`, `session_ops.py` | Host registry, Rex control and data connections, session management |
| `ade/host.py`, `settings.py`, `endpoint.py`, `gateway.py` | Private execution host, operator configuration, transport and browser API mapping |
| `ade/pairing.py`, `link.py`, `remote.py`, `tailnet.py`, `scripts/package_host.py` | One-use invitations, gateway credentials, remote startup, trusted peers and host bundle |
| `ade/hc.py`, `terminals.py`, `stream.py`, `hc_images.py` | herdr-core protocol, launch registry, observer and writer lifetime, screenshot paste |
| `ade/disk.py`, `proxy.py`, `worktrees.py` | Remote file operations, authenticated streaming and Git worktree creation |
| `ade/agents.py`, `acp.py`, `acp_history.py`, `acp_recovery.py`, `acp_delegate.py` | Agent lifecycle, ACP stdio, permissions and delegated work |
| `static/agents-store.js`, `agent-dialog.js`, `agent-plan.js`, `agents.js` | Agent actions, launch and recovery, plan progress and conversation |
| `static/agent-reports.js`, `agent-fixed-review.js`, `agent-review-updates.js`, `agent-handoff.js` | Parallel reviews, follow-up comparisons, selected summaries and quoted drafts |
| `static/views.js`, `resources.js` | Host-bound tree, preview and Git panes |
| `pane_control.py`, `activity.py` | Per-connection input grants and size ownership, shared host events |
| `terminal_tools.py` | Terminal directory reads, output capture and port metadata |
| `files.py`, `file_worker.py`, `native_files.py`, `attachments.py` | Local file worker, native Rex transfers and screenshots |
| `static/app.js`, `workspace.js`, `sessions.js` | Terminal connection, splits, session actions and undo |
| `static/engines.js`, `ghostty-engine.js`, `images.js` | Per-pane terminal lifecycle, Ghostty adapter and Kitty images |
| `scripts/vendor_ghostty.py` | Rebuild the [pinned browser module and WASM](docs/architecture.md#sources-and-dependencies) |
| `git_review.py`, `static/changes.js` | Git status, task comparisons, per-terminal review comments and file checkpoints |
| `tasks.py`, `shared_state.py`, `state_file.py`, `static/task-store.js` | Task records, isolated launches, atomic JSON storage and shared document notifications |
| `static/source-preview.js`, `static/reference-reader.js`, `static/task-references.js` | Quick Look and explicit links to live files, patches and terminal excerpts from a task |
| `task_checks.py`, `static/task-checks.js`, `check-peek.js` | Explicit commands, retained check terminals and multi-host verification |
| `static/tasks.js`, `task-form.js`, `task-panes.js`, `tasks.css` | Task board, inbox, terminal context and launch form |
| `workspaces.py`, `static/layout-sync.js` | Shared layout persistence, migration and synchronization |
| `static/tabs.js`, `workspaces.js`, `arrange.js` | Layout storage, tab switching, workspace membership, pane moves and tab merges |
| `static/commands.js`, `file-finder.js`, `paths.js`, `terminal-tools.js`, `triage.js`, `overview.js` | Quick switch, Git file search, remote paths, terminal details, attention triage and activity |
| `static/page-input.js`, `terminal.js`, `draft-target.js` | Page input switch, terminal transport readiness, drafts and context insertion |
| `static/links.js`, `history.js` | Terminal path links, search, scrollback and touch navigation |
| `static/files.js`, `changes.js`, `transfers.js`, `editor.js` | File browser, Git changes/diff review, transfer queue and editor entry point |
| `tests/test_*.py`, `tests/web_client.py` | Python unit tests and an authenticated HTTP client fixture |
| `tests/local_checks.py`, `tests/ui.py`, `tests/isolated.py` | Selectable checks, shared browser interactions and disposable Rex fixtures |
| `tests/hc_fixture.py`, `ade_fixture.py`, `fake_acp.py`, `fake_acp_history.py`, `fake_acp_provider.py` | Disposable independent hosts, model-free agents and adapter probes |
| `tests/*_e2e.py`, `tests/tab_checks.py`, `tests/draft_checks.py` | Browser scenarios and integration checks |
| `deploy/` | Example systemd user services |
| `docs/` | [Architecture](docs/architecture.md), [protocol notes](docs/protocol.md) and [test results](docs/results.md) |

## Before submitting a change

Run `git diff --check` and choose the [local checks](docs/testing.md#local-checks) for the behavior you changed.

- For Python, run Ruff on the touched files and select a test module or method, for example `mise run test tests.test_sessions`.
- For browser work, `mise run check` lists the scenarios. Use `mise run check tabs drag` for tab movement or `mise run check reply` for phone replies. Rebuild with `mise run build` when the editor source or its dependencies change.
- For Ghostty changes, use `mise run check host` for independent hosts and `mise run check ghostty` for the Rex adapter. Add `input`, `clipboard` or `tui` for input handling and `display`, `image`, `links` or `rendering` for output.
- For broad integration or release checks, `mise run check-local` already includes the build, Ruff, all unit tests and the local browser and protocol suites.

Write documentation in English. Keep English and Simplified Chinese UI strings in sync. Check the affected desktop and phone interactions. For changes to terminal input or reconnection, cover page input settings, recovery in both modes and isolation between sessions. Send input only to disposable test sessions and clean them up afterwards.

When reporting a problem, include the browser, gateway profile, host type, connection method and shortest steps to reproduce it. Include the core version on an independent host or the server version and API revision on a Rex host. Replace hostnames, private addresses, usernames and terminal output with examples. Keep personal configuration, keys, login codes, cookies and state files out of reports and commits.
