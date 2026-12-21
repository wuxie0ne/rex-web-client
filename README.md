# Rex Web

Open existing [Rex](https://www.superlogical.com/rex/docs/reference/api) terminals across multiple hosts in one browser. Close the tab, leave a build running, and pick up the same pane from your phone.

[Setup](docs/setup.md) · [User guide](docs/guide.md) · [Architecture](docs/architecture.md) · [Test results](docs/results.md) · [Contributing](CONTRIBUTING.md) · [MIT](LICENSE)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/workspace-dark.png">
  <img src="docs/assets/workspace.png" alt="Rex Web showing a frontend build and live API logs side by side on separate hosts">
</picture>

*The desktop workspace with sample hosts and terminal output.*

- **Switch sessions** by name, host, conversation title, directory or program. Use **Ctrl+Shift+K** to search and **Ctrl+Shift+P** for commands. On macOS, use Command in place of Ctrl.
- **Organize sessions by project** in [workspaces](docs/guide.md#organize-sessions-in-workspaces). Each workspace remembers its own tabs and splits. Switch tabs with **Alt+PageUp/PageDown**. Closing a tab leaves its sessions running.
- **Arrange panes** by dragging a session or another tab onto a pane edge. Keep builds and logs together across hosts. The [layout guide](docs/guide.md#arrange-tabs-and-panes) covers menu and keyboard controls.
- **[Check progress and reply on a phone](docs/guide.md#check-progress-and-reply-on-a-phone)**. See which tasks need attention, open one terminal at a time and tap **Write a message** to reply.
- **Reconnect read-only** with a resumed output stream or a new snapshot. Rex Web never replays keystrokes. Recovery after a server restart depends on Rex.
- **Compose in a native text box**, add local files or remote paths and review the draft before sending. Browse, preview, upload, download and create folders through Rex HTTPS. Edit files on the local host. See [clipboard controls](docs/guide.md#keyboard-mouse-and-clipboard) for shells, full-screen programs and phones.
- **Inspect a terminal** to see listening ports, manage its size across devices, copy output or export history.

## Quick start

Use Linux with [mise](https://mise.jdx.dev/) and the official Rex Server running under your account (API revision 31). Review [mise.toml](mise.toml), then run these commands from the project root.

```sh
mise trust ./mise.toml
mise install
mise run setup
mise run doctor
mise run serve
```

Open [Rex Web](http://127.0.0.1:17832) and enter a one-time code from the terminal. In Settings you can add hosts, set a login password, or switch between English and Simplified Chinese.

**For private, single-user access only.** Anyone signed in can run commands and permanently delete files. Set up a [private HTTPS endpoint](docs/setup.md#private-https-access) before connecting from another device. Keep the service off the public internet.
