# Contributing to Portico

Read the [product direction](docs/direction.md) for the agreed priorities and open questions. Follow the [setup guide](docs/setup.md) to install the pinned tools with mise. Run commands from the project root.

## Where to make changes

The [gateway](docs/gateway.md) and [execution host](docs/host.md) share a Go module and deploy independently. Browser controllers live under `frontend/app/`, styles under `static/` and editor sources at the root. Gateway filenames below are relative to `server/internal/web/` unless otherwise specified. The [protocol](docs/protocol.md) defines the boundary between the two processes. Build and release tools use Go and TypeScript. Python is confined to test clients, simulated peers and benchmarks.

| Location | Responsibility |
| --- | --- |
| `server/cmd/portico`, `server/internal/webdeploy`, `gateway.go` | Gateway commands, installation, configuration and HTTP service |
| `scripts/web-assets.ts`, `server/internal/webassets`, `server/internal/api/compress.go` | Embedded browser assets, cache policy and negotiated transfer compression |
| `auth.go`, `login.go`, `password.go`, `frontend/app/idle.ts` | Sign-in, idle locking and session permissions |
| `machines.go`, `endpoint.go`, `pairing.go`, `tailnet.go` | Host registry, private connections, pairing and peer selection |
| `routes.go`, `relay.go`, `terminal_activity.go`, `terminal_projection.go` | Browser API translation, streams, host events and session actions |
| `server/cmd/ade-server`, `server/internal/host`, `server/internal/deploy`, `server/internal/access` | Go server, lifecycle, private listeners, enrollment and revocation |
| `server/internal/userservice`, `server/internal/state` | Shared systemd user service management and atomic private file storage |
| `server/internal/terminal` | herdr-core protocol, launch registry, observer and writer lifetime, screenshot paste |
| `server/internal/disk` | Linux file operations, Git, worktrees and reviewed checks |
| `server/internal/agent` | ACP processes, conversation recovery, permissions and delegation |
| `frontend/app/main.ts`, `scripts/build-app.ts`, `scripts/lint.ts` | Page startup, ES module build and import checks |
| `frontend/i18n/messages.ts`, `frontend/app/i18n.ts` | Translation catalog, gateway codes and UI bindings |
| `frontend/workspace/` | Target identity, split planning, workspace membership, shared layouts and local selection |
| `frontend/terminal/`, `frontend/transport/` | Link sampling, background budgets, reconnects, revision feeds and transfers |
| `frontend/agents/`, `frontend/files/` | Transcripts, tasks, review state, paths, file search and patch coordinates |
| `frontend/app/agents-store.ts`, `agent-dialog.ts`, `agent-plan.ts`, `agents.ts` | Agent actions, launch and recovery, plan progress and conversation |
| `frontend/app/agent-reports.ts`, `agent-fixed-review.ts`, `agent-review-updates.ts`, `agent-handoff.ts` | Parallel reviews, follow-up comparisons, selected summaries and quoted drafts |
| `frontend/app/views.ts`, `resources.ts` | Host-bound tree, preview and Git panes |
| `files.go`, `resource.go` | File and Git routes, bounded response forwarding and upload acknowledgements |
| `terminal.go` | Terminal directory reads and passive output capture |
| `frontend/app/pane.ts`, `bootstrap.ts`, `session-list.ts`, `terminal-cache.ts`, `workspace.ts`, `sessions.ts` | Terminal connection, splits, session actions and undo |
| `frontend/app/engines.ts`, `static/ghostty-engine.ts`, `images.ts` | Per-pane terminal lifecycle, Ghostty adapter and Kitty images |
| `server/cmd/build/ghostty.go` | Rebuild the [pinned browser module and WASM](docs/architecture.md#sources-and-dependencies) |
| `frontend/app/changes.ts`, `git-status.ts` | Git status, task comparisons, per-terminal review comments and file checkpoints |
| `tasks.go`, `task_launch.go`, `shared.go`, `frontend/app/task-store.ts` | Task records, isolated launches, atomic JSON storage and shared document notifications |
| `frontend/app/source-preview.ts`, `frontend/app/reference-reader.ts`, `frontend/app/task-references.ts` | Quick Look and explicit links to live files, patches and terminal excerpts from a task |
| `task_checks.go`, `frontend/app/task-checks.ts`, `check-peek.ts` | Explicit commands, retained check terminals and multi-host verification |
| `frontend/app/tasks.ts`, `task-form.ts`, `task-panes.ts`, `tasks.css` | Task board, inbox, terminal context and launch form |
| `layout.go`, `frontend/app/layout-sync.ts` | Shared layout persistence and synchronization |
| `frontend/app/tabs.ts`, `workspaces.ts`, `layout-presets.ts`, `arrange.ts` | Layout storage, tab switching, workspace membership, pane moves and tab merges |
| `frontend/app/commands.ts`, `file-finder.ts`, `paths.ts`, `terminal-tools.ts`, `triage.ts`, `overview.ts` | Quick switch, Git file search, remote paths, terminal details, attention triage and activity |
| `frontend/app/page-input.ts`, `terminal.ts`, `draft-target.ts` | Page input switch, terminal transport readiness, drafts and context insertion |
| `frontend/app/links.ts`, `history.ts` | Terminal path links, search, scrollback and touch navigation |
| `frontend/app/files.ts`, `changes.ts`, `transfers.ts`, `editor.ts`, `markdown.ts` | File browser, Git changes/diff review, transfer queue and editor entry point |
| `tests/test_*.py`, `tests/web_client.py` | Integration cases and explicit browser credentials for a disposable Go gateway |
| `tests/host_client.py`, `tests/host_proxy.py`, `tests/task_fixture.py` | Direct Unix socket client, transport failures and controllable host replies |
| `tests/local_checks.py`, `tests/gateway.py`, `tests/ui.py`, `tests/isolated.py` | Selectable checks, shared browser interactions and disposable ADE fixtures |
| `tests/hc_fixture.py`, `ade_fixture.py`, `fake_acp.py`, `fake_acp_history.py`, `fake_acp_provider.py` | Disposable independent hosts, model-free agents and adapter probes |
| `tests/*_e2e.py`, `tests/tab_checks.py`, `tests/draft_checks.py` | Browser scenarios and integration checks |
| `deploy/`, `scripts/portico-ssh` | Example systemd user services and [OpenSSH connection helper](docs/ssh.md) |
| `docs/` | [Architecture](docs/architecture.md), [protocol notes](docs/protocol.md) and [test results](docs/results.md) |

## Before submitting a change

Run `git diff --check` and choose the [local checks](docs/testing.md#local-checks) for the behavior you changed.

- For gateway changes, run `mise run web-build` to stage the UI, then `mise exec -- go -C server test ./internal/web... ./cmd/portico`. Add regression tests beside the Go implementation.
- For execution server changes, run `mise exec -- go -C server test ./internal/disk` or the relevant package. Rebuild with `mise run ade-setup` before exercising the new binary through the gateway.
- For Python, run Ruff on the touched files and select a test module or method, for example `mise run test tests.test_files`.
- For frontend models, run `mise run check-ui`. Put a focused Node test next to the module. Import dependencies from their owner. Keep imports safe without a document. Register page effects from [the entry module](frontend/app/main.ts).
- For browser work, `mise run check` lists the scenarios. Use `mise run check tabs drag` for tab movement or `mise run check reply` for phone replies. Use `mise run serve` with `mise exec -- npm run watch:app` in a second shell for application edits. Rebuild with `mise run web-build` and restart when changing public filenames, editor source or dependencies.
- For Ghostty changes, use `mise run check host ghostty`. Add `input`, `clipboard` or `tui` for input handling and `display`, `image`, `links` or `rendering` for output.
- For broad integration or release checks, `mise run check-local` already includes the build, ESLint, Ruff, all unit tests and the local browser and protocol suites.

Write documentation in English. Keep English and Simplified Chinese UI strings in sync. Check the affected desktop and phone interactions. For changes to terminal input or reconnection, cover page input settings, recovery in both modes and isolation between sessions. Send input only to disposable test sessions and clean them up afterwards.

When reporting a problem, include the browser, server and core versions, architecture, protocol version, connection method and shortest steps to reproduce it. Replace hostnames, private addresses, usernames and terminal output with examples. Keep personal configuration, keys, login codes, cookies and state files out of reports and commits.
