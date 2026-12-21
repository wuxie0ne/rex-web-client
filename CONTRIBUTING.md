# Contributing to Rex Web

Follow the [setup guide](docs/setup.md) to install the pinned tools with mise. Run commands from the project root.

## Where to make changes

| Location | Responsibility |
| --- | --- |
| `server.py`, `passwords.py` | HTTP, WebSockets, sign-in and session permissions |
| `machines.py`, `rexapi.py`, `session_ops.py` | Host registry, Rex control and data connections, session management |
| `pane_control.py`, `activity.py` | Per-connection input grants and size ownership, shared host events |
| `terminal_tools.py` | Terminal directory reads, output capture and port metadata |
| `files.py`, `remote_read.py`, `native_files.py`, `attachments.py` | Filesystem operations, native transfers and screenshots |
| `static/app.js`, `workspace.js`, `sessions.js` | Terminal connection, splits, session actions and undo |
| `static/tabs.js`, `workspaces.js`, `arrange.js` | Layout storage, tab switching, workspace membership, pane moves and tab merges |
| `static/commands.js`, `paths.js`, `terminal-tools.js`, `overview.js` | Quick switch, remote paths, terminal details and activity |
| `static/terminal.js`, `history.js` | Native draft and input, search, scrollback and touch navigation |
| `static/files.js`, `transfers.js`, `editor.js` | File browser, transfer queue and editor entry point |
| `tests/` | Unit tests, browser checks and integration probes |
| `deploy/` | Example systemd user services |
| `docs/` | [Architecture](docs/architecture.md), [protocol notes](docs/protocol.md) and [test results](docs/results.md) |

## Before submitting a change

```sh
mise run build
mise exec -- ruff check .
mise run test
git diff --check
```

For a full local run with disposable Rex daemons and Chromium, use `mise run check-local`. It includes the build, Ruff and unit checks above. See [local checks](docs/testing.md#local-checks) for the prerequisites.

Write documentation in English. For UI changes, keep the English and Simplified Chinese strings in sync and check both narrow and desktop layouts. For terminal changes, test the first screen, input, read-only reconnection and isolation between sessions. Choose the relevant checks from the [testing guide](docs/testing.md). Send input only to disposable test sessions and clean them up afterwards.

When reporting a problem, include the browser, Rex version, API revision, connection method and shortest steps to reproduce it. Replace hostnames, private addresses, usernames and terminal output with examples. Keep personal configuration, keys, login codes, cookies and state files out of reports and commits.
