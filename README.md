<h1 align="center"><img src="static/portico.svg" width="36" alt=""> Portico</h1>

<p align="center"><strong>One browser workspace for terminals across your machines.</strong></p>

<p align="center">
  <a href="#quick-start">Quick start</a> ·
  <a href="docs/guide.md">User guide</a> ·
  <a href="docs/results.md#limited-link-echo">Network benchmarks</a> ·
  <a href="docs/README.md">Documentation</a> ·
  <a href="LICENSE">MIT license</a>
</p>

Start a build on a remote machine, watch your local API logs and review a Git diff side by side. Close your laptop. Your processes keep running on their hosts, and you can answer a waiting prompt from your phone.

![Portico showing API logs and a Git diff on Studio alongside integration tests on Build](docs/assets/workspaces.png)

*The Atlas demo spans two hosts. Integration tests are 67% complete, and a release check is waiting for a reply.*

## When bandwidth drops

A burst of logs can fill a slow connection and leave your next keystroke waiting behind the output. Portico compresses terminal traffic. In a test with 4,096 lines of repetitive logs, compression cut downstream traffic by **88%** and brought median key echo from **1,217 ms to 256 ms**.

| Simulated connection | Without compression | With compression |
| --- | ---: | ---: |
| 120 ms round trip, 2 Mbit/s down, idle | 121 ms | 121 ms |
| Same link during a log burst | 1,217 ms | 256 ms |
| Same burst with a half-second drop to 0.5 Mbit/s and 240 ms round trip | 1,621 ms | 660 ms |

These are transport timings. Browser rendering adds time, and less repetitive output compresses less. [See the Chromium measurements and reproduce the test](docs/results.md#limited-link-echo).

- **Type locally.** Use the [draft box](docs/terminal.md#compose-terminal-input) to edit a command without waiting for each character to travel to the host and back. Choose whether to send Enter.
- **Reconnect safely.** Portico pauses input while the terminal reconnects and never replays interrupted keystrokes. [Check the last output](docs/guide.md#recover-after-a-disconnection) before resending a command.

## Pick up a prompt on your phone

Open **Activity overview**, tap the blocked release check and read the question with input locked. Unlock input to draft a reply. The draft shows the host and terminal so you can check the destination before sending. Your desktop panes stay in place.

<p align="center">
  <img src="docs/assets/phone-overview.png" width="30%" alt="Activity overview showing a blocked release check and integration tests at 67%">
  <img src="docs/assets/phone-terminal.png" width="30%" alt="Release check asking which test suite to run, with input locked">
  <img src="docs/assets/phone-reply.png" width="30%" alt="A draft reply of smoke addressed to Release check on Build">
</p>

## Quick start

Portico is self-hosted and designed for **one trusted user**. A signed-in browser can run commands and change files with each connected account's permissions. Keep the gateway on loopback or behind [private HTTPS](docs/setup.md#private-https-for-ade-web).

For a first run on Linux x86-64 or ARM64, use Git, curl, [mise](https://mise.jdx.dev/) and a browser with WebAssembly support. If you already run Portico, [reuse the existing services](docs/setup.md#start-locally).

```sh
git clone https://github.com/wuxie0ne/portico.git
cd portico
# Review mise.toml before trusting the checkout
mise trust ./mise.toml
mise install
mise run setup-ui
mise run ade-setup
mise run ade-host
```

Leave the host running. From the same checkout, run `mise run ade-web` in a second terminal. Once the gateway starts, run `mise run ade-web-login` in a third. Open [Portico on localhost](http://127.0.0.1:17835) and enter the one-use code within five minutes.

Choose **+** beside **Studio** to open a shell. Run `top`, close the browser tab and return to the same terminal. Press **q** to quit `top`.

## Grow your workspace

- **Add machines.** One [Go gateway](docs/gateway.md) serves the browser UI and saves the workspace. Install an [execution host](docs/host.md) on each machine and connect over [private HTTPS](docs/host.md#connect-a-remote-host-over-https) or [SSH](docs/ssh.md). The standalone binaries run without a checkout or toolchain.
- **Find a running session.** Open [Quick switch](docs/guide.md#switch-sessions-and-run-commands) with **Ctrl+Shift+.** on Windows or Linux, or **Control+Command+K** on macOS. Search across hosts or type `>` for commands.
- **Keep your tools.** Run your shell, editor or AI CLI in a Ghostty terminal. Open [files and Git changes](docs/files.md) in adjacent panes. [Managed agent conversations](docs/agents.md) are optional.

## Contribute

Start with the [product direction](docs/direction.md) and [architecture](docs/architecture.md). The [contributor guide](CONTRIBUTING.md) covers development on `dev`, testing and submitting changes.
