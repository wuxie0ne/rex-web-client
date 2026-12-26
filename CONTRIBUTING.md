# Contributing to Portico

Start with the [product direction](docs/direction.md) and [setup guide](docs/setup.md). Run commands from the repository root. The [documentation index](docs/README.md) connects user workflows to implementation notes.

## Where to make changes

The gateway and execution server share a Go module and deploy independently. Keep production and build code in Go and TypeScript. Python clients, simulated peers and benchmarks live in [tests](tests/).

| Area | Starting point |
| --- | --- |
| Browser | [Page startup](frontend/app/main.ts), [controllers](frontend/app/), [styles and terminal adapter](static/), [translations](frontend/i18n/messages.ts) |
| Browser state and policies | [Workspaces](frontend/workspace/), [shortcuts](frontend/keyboard/), [terminals](frontend/terminal/), [transport](frontend/transport/), [agents](frontend/agents/), [files](frontend/files/) |
| Gateway | [Command](server/cmd/portico/), [HTTP service and persistence](server/internal/web/), [embedded assets](server/internal/webassets/) |
| Execution server | [Command](server/cmd/ade-server/), [host](server/internal/host/), [terminals](server/internal/terminal/), [disk and Git](server/internal/disk/), [agents](server/internal/agent/) |
| Build and deployment | [Build commands](server/cmd/build/), [scripts](scripts/), [pinned browser dependencies](docs/internals/browser.md#sources-and-dependencies), [service examples](deploy/) |

Import TypeScript modules directly from their owners. Keep state transitions testable without a document and register page effects at startup. Keep English and Simplified Chinese UI strings in sync. Write project documentation in English.

For interactive edits, run `mise run serve` and `mise exec -- npm run watch:app` in separate shells. Rebuild with `mise run web-build` and restart after changing public filenames, editor sources or dependencies.

## Keeping documentation current

Use the [documentation map](docs/README.md) to choose a home for each change. Update the task guide when a workflow changes. Explain a new cross-cutting constraint in [design decisions](docs/decisions.md) and keep protocol and subsystem detail in [architecture](docs/architecture.md). Link to a single maintained procedure instead of copying it into several guides.

Run `mise run check-docs` after staging new files. It checks tracked Markdown, local links and images, heading fragments, referenced Python test modules and task names declared in `mise.toml`. It runs offline. Check the relevant command or UI flow separately, especially when a documented default changes.

## Before submitting a change

1. Reproduce the problem with disposable state. Add coverage at the [lowest layer that observes the failure](docs/testing.md#choosing-a-test-layer).
2. Choose [local checks](docs/testing.md#local-checks) for the affected paths. Check keyboard focus on desktop and touch controls on phones where relevant. Use only disposable sessions for terminal input.
3. Update affected guides. Run `mise run check-docs` for links, anchors and task names, then `git diff --check`. Describe what changed, what you verified and any remaining uncertainty. Include [comparable measurements](docs/results.md) for performance claims.

For reports, include the shortest reproduction, browser, server and core versions, architecture, protocol version and connection method. Replace hostnames, private addresses, usernames and terminal output with examples. Keep personal configuration, keys, login codes, cookies and state files out of reports and commits.
