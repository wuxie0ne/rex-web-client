# <img src="static/portico.svg" width="32" alt=""> Portico

Run a terminal, review a diff and respond to an agent from the same browser workspace. On a phone, open one pane at a time and keep the desktop layout intact. The **Agentic Development Environment** preview lives on `dev`.

[Product direction](docs/direction.md) · [Setup](docs/setup.md) · [User guide](docs/guide.md) · [Managed agents](docs/agents.md) · [Architecture](docs/architecture.md) · [Test results](docs/results.md) · [Contributing](CONTRIBUTING.md) · [MIT](LICENSE)

![Ghostty shell running tests, a pending approval and independent Git and file tree panes on one ADE host](docs/assets/ade-host.png)

*The session above uses a disposable repository and the [Echo test agent](docs/agents.md#try-without-a-model). The terminal and Git views show real command output. The approval is simulated.*

## Quick start

Portico ships as two standalone Linux executables for ARM64 and x86-64. Run both on one machine or connect the gateway to multiple hosts over private HTTPS or [OpenSSH](docs/ssh.md). A gateway restart leaves the execution hosts and their terminals running.

| Component | Install | Build from source |
| --- | --- | --- |
| Browser UI, authentication, workspaces and tasks | [`portico` gateway](docs/gateway.md) | `mise run web-bundle` |
| Terminals, files, Git and agent processes | [`ade-server` execution host](docs/host.md) | `mise run ade-bundle` |

Both executables include their runtime assets. The installed services run without a checkout or language toolchain.

### Run from a checkout

For a source build, use Linux x86-64 or ARM64 with [mise](https://mise.jdx.dev/), Git and curl. Review [mise.toml](mise.toml), then run the following in the checkout.

```sh
mise trust ./mise.toml
mise install
mise run setup
mise run ade-setup
mise run ade-host
```

Keep the host running. In a second terminal, start `mise run ade-web`. In a third, get a one-use code with `mise run ade-web-login`. Sign in at [http://127.0.0.1:17835](http://127.0.0.1:17835) within five minutes. For access from a phone or another computer, [configure a private HTTPS address](docs/setup.md#private-https-for-ade-web).

1. In an empty workspace, press **Enter** on **New terminal** or use **+** next to **Studio**. Change into a repository. Split the pane and press **Enter** to open another shell in the same directory.
2. From the pane menu, choose **Open Git changes in pane** or **Open file tree in pane**. Select a file for a separate preview. [Arrange panes](docs/guide.md#arrange-tabs-and-panes) by dragging their title bars. Open [Quick switch](docs/guide.md#switch-sessions-and-run-commands) with **Ctrl+Shift+.** (Windows/Linux) or **Control+Command+K** (macOS). Type a view name or start with `>` to search commands.
3. Use **−** to hide a running terminal. **×** asks before ending that terminal. Closing a browser tab leaves the host running.
4. [Configure an ACP program](docs/agents.md) on the host to start conversations, approve tool requests and delegate a review. Profiles start empty. Interactive CLIs also work directly in Ghostty.
5. [Link panes to a task](docs/guide.md#manage-development-tasks), [run checks](docs/guide.md#verify-a-task-on-one-or-more-hosts) on one or more hosts, and review the results before adding them to a draft. Open **Inbox** in the sidebar to see outstanding requests.

The independent host uses [herdr-core](https://github.com/herdrdev/herdr-core) for PTYs. The [host guide](docs/host.md#lifecycle-and-recovery) explains which state survives a restart.

**For a single trusted account.** Signed-in browsers can execute commands, approve tools and permanently delete files on connected hosts. Keep the Web service on loopback and the execution sockets private.

## Add a remote ADE host

Run `mise run ade-bundle` on the build machine. Transfer the executable and matching `.sha256` file from `dist/` to the execution machine through a trusted channel. Choose `ade-server-linux-amd64` for x86-64 or `ade-server-linux-arm64` for ARM64. Each executable includes its terminal runtime. The remote machine needs no checkout, Python or Go toolchain.

For example, on an x86-64 machine with a systemd user manager and a configured private Tailscale network, run the following as the account that should own the terminals.

```sh
sha256sum -c ade-server-linux-amd64.sha256
chmod +x ade-server-linux-amd64
./ade-server-linux-amd64 install --tailscale
```

Paste the invitation into **Settings → Hosts → Add ADE host**. The gateway checks the private endpoint and live stream before adding the host. No gateway restart is required. See [server deployment](docs/host.md) for private proxies, credentials, updates and recovery.
