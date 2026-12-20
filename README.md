# Rex Web

Open existing [Rex](https://www.superlogical.com/rex/docs/reference/api) terminals across multiple hosts in one browser. Close the tab, leave a build running, and pick up the same pane from your phone.

[Setup](docs/setup.md) · [User guide](docs/guide.md) · [Architecture](docs/architecture.md) · [Contributing](CONTRIBUTING.md) · [MIT](LICENSE)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/workspace-dark.png">
  <img src="docs/assets/workspace.png" alt="Rex Web showing a frontend build and live API logs side by side on separate hosts">
</picture>

*The desktop workspace with sample hosts and terminal output.*

- **Split terminals** across hosts on desktop. On mobile, tap a task in Overview to return to its pane.
- **Reconnect read-only** with a fresh screen snapshot. Rex Web never replays keystrokes. Recovery after a server restart depends on Rex.
- **Transfer files** over Rex HTTPS. Browse folders, edit files, and paste screenshots locally or on hosts with SSH enabled.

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
