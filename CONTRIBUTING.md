# Contributing to Portico

Read the [product direction](docs/direction.md) for the agreed priorities and open questions. Follow the [setup guide](docs/setup.md) to install the pinned tools with mise. Run commands from the project root.

## Where to make changes

| Location | Responsibility |
| --- | --- |
| `browser_assets.py`, `ade/responses.py` | Static asset versions, cache policy and negotiated transfer compression |
| `server.py`, `browser_session.py`, `passwords.py`, `static/idle.js` | HTTP, WebSockets, sign-in, idle locking and session permissions |
| `machines.py`, `terminal_routes.py`, `activity.py`, `session_ops.py` | Host registry, event subscriptions and session actions |
| `ade/endpoint.py`, `ade/selection.py`, `ade/gateway.py`, `ade/agents.py`, `ade/link.py`, `ade/tailnet.py` | Private host connections, browser API translation, pairing and peer selection |
| `server/cmd/ade-server`, `server/internal/host`, `deploy`, `access` | Go server, lifecycle, private listeners, enrollment and revocation |
| `server/internal/terminal` | herdr-core protocol, launch registry, observer and writer lifetime, screenshot paste |
| `server/internal/disk` | Linux file operations, Git, worktrees and reviewed checks |
| `server/internal/agent` | ACP processes, conversation recovery, permissions and delegation |
| `static/agents-store.js`, `agent-dialog.js`, `agent-plan.js`, `agents.js` | Agent actions, launch and recovery, plan progress and conversation |
| `static/agent-reports.js`, `agent-fixed-review.js`, `agent-review-updates.js`, `agent-handoff.js` | Parallel reviews, follow-up comparisons, selected summaries and quoted drafts |
| `static/views.js`, `resources.js` | Host-bound tree, preview and Git panes |
| `files.py`, `resource_paths.py`, `ade/proxy.py`, `ade/relay.py` | File and Git routes, bounded response forwarding and upload acknowledgements |
| `terminal_tools.py` | Terminal directory reads and passive output capture |
| `static/app.js`, `terminal-cache.js`, `workspace.js`, `sessions.js` | Terminal connection, splits, session actions and undo |
| `static/engines.js`, `ghostty-engine.js`, `images.js` | Per-pane terminal lifecycle, Ghostty adapter and Kitty images |
| `scripts/vendor_ghostty.py` | Rebuild the [pinned browser module and WASM](docs/architecture.md#sources-and-dependencies) |
| `static/changes.js`, `git-status.js` | Git status, task comparisons, per-terminal review comments and file checkpoints |
| `tasks.py`, `shared_state.py`, `state_file.py`, `static/task-store.js` | Task records, isolated launches, atomic JSON storage and shared document notifications |
| `static/source-preview.js`, `static/reference-reader.js`, `static/task-references.js` | Quick Look and explicit links to live files, patches and terminal excerpts from a task |
| `task_checks.py`, `static/task-checks.js`, `check-peek.js` | Explicit commands, retained check terminals and multi-host verification |
| `static/tasks.js`, `task-form.js`, `task-panes.js`, `tasks.css` | Task board, inbox, terminal context and launch form |
| `workspaces.py`, `static/layout-sync.js` | Shared layout persistence, migration and synchronization |
| `static/tabs.js`, `workspaces.js`, `arrange.js` | Layout storage, tab switching, workspace membership, pane moves and tab merges |
| `static/commands.js`, `file-finder.js`, `paths.js`, `terminal-tools.js`, `triage.js`, `overview.js` | Quick switch, Git file search, remote paths, terminal details, attention triage and activity |
| `static/page-input.js`, `terminal.js`, `draft-target.js` | Page input switch, terminal transport readiness, drafts and context insertion |
| `static/links.js`, `history.js` | Terminal path links, search, scrollback and touch navigation |
| `static/files.js`, `changes.js`, `transfers.js`, `editor.js`, `markdown.js` | File browser, Git changes/diff review, transfer queue and editor entry point |
| `tests/test_*.py`, `tests/web_client.py` | Python unit tests and an authenticated HTTP client fixture |
| `tests/local_checks.py`, `tests/ui.py`, `tests/isolated.py` | Selectable checks, shared browser interactions and disposable ADE fixtures |
| `tests/hc_fixture.py`, `ade_fixture.py`, `fake_acp.py`, `fake_acp_history.py`, `fake_acp_provider.py` | Disposable independent hosts, model-free agents and adapter probes |
| `tests/*_e2e.py`, `tests/tab_checks.py`, `tests/draft_checks.py` | Browser scenarios and integration checks |
| `deploy/` | Example systemd user services |
| `docs/` | [Architecture](docs/architecture.md), [protocol notes](docs/protocol.md) and [test results](docs/results.md) |

## Before submitting a change

Run `git diff --check` and choose the [local checks](docs/testing.md#local-checks) for the behavior you changed.

- For Go server changes, run `mise exec -- go -C server test ./internal/disk` or the relevant package. Rebuild with `mise run ade-setup` before exercising the new binary through the gateway.
- For Python, run Ruff on the touched files and select a test module or method, for example `mise run test tests.test_files`.
- For browser work, `mise run check` lists the scenarios. Use `mise run check tabs drag` for tab movement or `mise run check reply` for phone replies. Rebuild with `mise run build` when the editor source or its dependencies change.
- For Ghostty changes, use `mise run check host ghostty`. Add `input`, `clipboard` or `tui` for input handling and `display`, `image`, `links` or `rendering` for output.
- For broad integration or release checks, `mise run check-local` already includes the build, ESLint, Ruff, all unit tests and the local browser and protocol suites.

Write documentation in English. Keep English and Simplified Chinese UI strings in sync. Check the affected desktop and phone interactions. For changes to terminal input or reconnection, cover page input settings, recovery in both modes and isolation between sessions. Send input only to disposable test sessions and clean them up afterwards.

When reporting a problem, include the browser, server and core versions, architecture, protocol version, connection method and shortest steps to reproduce it. Replace hostnames, private addresses, usernames and terminal output with examples. Keep personal configuration, keys, login codes, cookies and state files out of reports and commits.
