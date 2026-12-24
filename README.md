# Rex Web ADE

Run a terminal, review a diff and respond to an agent from the same browser workspace. On a phone, open one pane at a time and keep the desktop layout intact. The **Agentic Development Environment** preview lives on `feature/ade`.

[Product direction](docs/direction.md) · [Setup](docs/setup.md) · [User guide](docs/guide.md) · [Managed agents](docs/agents.md) · [Architecture](docs/architecture.md) · [Test results](docs/results.md) · [Contributing](CONTRIBUTING.md) · [MIT](LICENSE)

![Ghostty shell running tests, a pending approval and independent Git and file tree panes on one ADE host](docs/assets/ade-host.png)

*The session above uses a disposable repository and the [Echo test agent](docs/agents.md#try-without-a-model). The terminal and Git views show real command output. The approval is simulated.*

## Start without Rex

Use Linux x86-64 or ARM64 with [mise](https://mise.jdx.dev/), Git and curl. Review [mise.toml](mise.toml), then run the following in the checkout.

```sh
mise trust ./mise.toml
mise install
mise run setup
mise run ade-setup
mise run ade-host
```

Keep the host running. In a second terminal, start `mise run ade-web`. In a third, get a one-use code with `mise run ade-web-login`. Sign in at [http://127.0.0.1:17835](http://127.0.0.1:17835) within five minutes. For access from a phone or another computer, [configure a private HTTPS address](docs/setup.md#private-https-for-ade-web).

1. In an empty workspace, press **Enter** on **New terminal** or use **+** next to **Studio**. Change into a repository. Split the pane and press **Enter** to open another shell in the same directory.
2. From the pane menu, choose **Open Git changes in pane** or **Open file tree in pane**. Select a file for a separate preview. [Arrange panes](docs/guide.md#arrange-tabs-and-panes) by dragging their title bars. **Ctrl+Shift+K** switches views and **Ctrl+Shift+P** opens commands. On macOS use Command in place of Ctrl.
3. Use **−** to hide a running terminal. **×** asks before ending that terminal. Closing a browser tab leaves the host running.
4. [Configure an ACP program](docs/agents.md) on the host to start conversations, approve tool requests and delegate a review. Profiles start empty. Interactive CLIs also work directly in Ghostty.
5. [Link panes to a task](docs/guide.md#manage-development-tasks), [run checks](docs/guide.md#verify-a-task-on-one-or-more-hosts) on one or more hosts, and review the results before adding them to a draft. **Alt+I** opens the inbox.

The independent host uses [herdr-core](https://github.com/herdrdev/herdr-core) for PTYs. The [host guide](docs/host.md#lifecycle-and-recovery) explains which state survives a restart.

Existing [Rex](https://www.superlogical.com/rex/docs/reference/api) sessions remain available in the [mixed preview](docs/setup.md#ade-preview) on port 17834. Use the official Rex Server for Rex clients and plugins.

**For a single trusted account.** Signed-in browsers can execute commands, approve tools and permanently delete files on connected hosts. Keep the Web service on loopback and the execution sockets private.

## Add a remote ADE host

On a [prepared Tailscale peer](docs/host.md#connect-a-remote-host-over-https), run `mise run ade-remote`. Copy the last line into **Settings → Hosts → Add ADE host** and select **Verify and add**. The gateway checks HTTPS and WSS, then adds the host without restarting. Use **New terminal** on its card.

To prepare a machine without a checkout, run `mise run ade-bundle` on the gateway and transfer `dist/ade-host.tar.gz`. The [installation guide](docs/host.md#prepare-the-remote-machine) covers the user service, Tailscale Serve and private proxy options.
