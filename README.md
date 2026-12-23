# Rex Web ADE

Open existing [Rex](https://www.superlogical.com/rex/docs/reference/api) terminals across multiple hosts in one browser. Close the tab, leave a build running, and pick up the same pane from your phone.

The **Agentic Development Environment** preview on `feature/ade` adds [tasks and an inbox](docs/guide.md#manage-development-tasks). Link shells, coding agents and logs to a task, [run checks on several hosts](docs/guide.md#verify-a-task-on-one-or-more-hosts) and [review local Git changes](docs/guide.md#review-a-task) across successive edits. Any interactive CLI can use the terminal.

[Setup](docs/setup.md) · [User guide](docs/guide.md) · [Architecture](docs/architecture.md) · [Test results](docs/results.md) · [Contributing](CONTRIBUTING.md) · [MIT](LICENSE)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/ade-dark.png">
  <img src="docs/assets/ade.png" alt="A task with two linked terminals and an independent check result for each host">
</picture>

*In this example the draft recovery check passed on Studio and failed on Build. Open the failed run to inspect its output or rerun it on that host.*

- **Switch sessions** by name, host, conversation title, directory or program. Use **Ctrl+Shift+K** to search and **Ctrl+Shift+P** for commands. On macOS, use Command in place of Ctrl.
- **Organize sessions by project** in [workspaces](docs/guide.md#organize-sessions-in-workspaces). Each workspace remembers its own tabs and splits. Switch tabs with **Alt+PageUp/PageDown**. Closing a tab leaves its sessions running.
- **Arrange panes** by dragging a session or another tab onto a pane edge. Keep builds and logs together across hosts. The [layout guide](docs/guide.md#arrange-tabs-and-panes) covers menu and keyboard controls.
- **[Check progress and reply on a phone](docs/guide.md#check-progress-and-reply-on-a-phone)**. See which tasks need attention, open one terminal at a time and tap **Write a message** to reply.
- **Reconnect read-only** with a resumed output stream or a new snapshot. Rex Web never replays keystrokes. Recovery after a server restart depends on Rex.
- **Compose in a native text box**, add local files or remote paths and review the draft before sending. Browse, preview, upload, download and create folders through Rex HTTPS. Edit files on the local host. See [clipboard controls](docs/guide.md#keyboard-mouse-and-clipboard) for shells, full-screen programs and phones.
- **Inspect a terminal** to see listening ports, manage its size across devices, copy output or export history. ADE uses Ghostty by default. See [terminal preferences](docs/guide.md#preferences) for fonts and engine selection.

## Quick start

Use Linux with [mise](https://mise.jdx.dev/) and the official Rex Server running under your account (API revision 31). Review [mise.toml](mise.toml), then run these commands from the project root.

```sh
mise trust ./mise.toml
mise install
mise run setup
mise run ade
```

In a second terminal in the same checkout, run `mise run ade-login`. Enter the one-use code at [Rex Web ADE](http://127.0.0.1:17834) within five minutes. Open **Tasks → New task**, link an existing terminal, then select **Run check**. A first command such as `pwd` lets you confirm the directory. Press **Alt+I** to open the inbox.

The [preview profile](docs/setup.md#ade-preview) keeps separate Web state. It still operates on the configured Rex sessions and files. In Settings you can add hosts, set a login password, or switch between English and Simplified Chinese.

**For private, single-user access only.** Anyone signed in can run commands and permanently delete files. Keep the preview on loopback. The standard profile supports a [private HTTPS endpoint](docs/setup.md#private-https-access) for other devices.
