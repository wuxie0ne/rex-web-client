# <img src="static/portico.svg" width="32" alt=""> Portico

Portico is a lightweight development environment for working across machines from a browser. Start a build on one host, watch logs on another and check progress from your phone. The terminals stay on their hosts when you close the browser. Come back to the same workspace from another device.

[Documentation](docs/README.md) · [Product direction](docs/direction.md) · [Contributing](CONTRIBUTING.md) · [MIT license](LICENSE)

![Two workspaces with a server and its logs side by side](docs/assets/workspaces.png)

## How it works

One **gateway** serves the UI, signs you in and stores the shared workspace. An **execution host** on each machine runs terminals and handles local files and Git. Start with both on one machine. Adding a second host keeps the same browser address.

- **At a desk**, organize sessions into tabs and split panes. Inspect files and diffs beside a terminal. Keep using your preferred editor and development tools on the host.
- **On a phone**, check progress, switch targets, reply or approve a request. Terminal input starts locked. The desktop keeps its layout.
- **With AI tools**, run a CLI in a terminal or configure [managed agent conversations](docs/agents.md). A model account, project and task are all optional.

Portico is for **one trusted user**. A signed-in browser can run commands and change files with the connected accounts' permissions. Keep the gateway on loopback or behind a private HTTPS endpoint. Use an online browser with WebAssembly support.

## Quick start

| Your goal | Start here |
| --- | --- |
| Try Portico from source | [Start the local host and gateway](docs/setup.md#start-locally) |
| Install standalone services | [Install the execution host](docs/host.md) and [install the gateway](docs/gateway.md) |
| Open the same workspace on a phone or laptop | [Give the gateway a private HTTPS address](docs/setup.md#private-https-for-ade-web) |
| Run commands on another machine | [Pair a remote host](docs/host.md#connect-a-remote-host-over-https) or [forward its socket with OpenSSH](docs/ssh.md) |

The two standalone Linux executables support x86-64 and ARM64. Installed services need no checkout or language toolchain. The development branch is `dev`.

## Try one round trip

1. Sign in and open **New terminal** on **Studio**, the default local host. Run a command and split the tab to open another shell.
2. Hide a terminal with **−**. Find it in **Quick switch** using **Ctrl+Shift+.** on Windows or Linux, or **Control+Command+K** on macOS. Type `>` to find commands.
3. Close the browser tab and reconnect. The execution host keeps the process running. To end a terminal, use **×** and confirm.

Continue with the [workspace guide](docs/guide.md), [terminal controls](docs/terminal.md) or [architecture overview](docs/architecture.md).
