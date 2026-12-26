# Portico architecture

[Documentation](README.md) · [Design decisions](decisions.md) · [Execution protocol](protocol.md) · [Measurements](results.md)

A browser connects to one **gateway**. Each workspace can contain terminals, conversations and files from several **execution servers**. The gateway holds the shared workspace. The selected execution server runs the work under its local account.

```text
Browser · TypeScript and Ghostty
    │ HTTP and WebSocket · browser login
    ▼
portico · Go gateway · embedded UI, host registry, workspaces, tasks
    ├── private Unix socket ──────────► local ade-server
    └── private HTTPS and WSS proxy ──► remote ade-server
                                            ├── herdr-core · PTYs and scrollback
                                            ├── ACP providers · agent processes
                                            └── local filesystem and Git
```

Local and remote servers expose the same [protocol](protocol.md). One registry entry selects the terminal, agent, Git and file endpoint together. If that registration disappears, the request fails. A path never falls back to the gateway's filesystem.

## Where to change behavior

| Area | Start here | Boundary to preserve |
| --- | --- | --- |
| [Browser and assets](internals/browser.md) | [Application entry](../frontend/app/main.ts) | Initialize controllers before authenticating. Keep test probes out of the shipped module. |
| [Workspace and tasks](internals/workspace.md) | [State model](../frontend/workspace), [gateway documents](../server/internal/web) | Share structure and task metadata. Keep focus, selections and drafts local. |
| [Terminal lifecycle](internals/terminal.md) | [Pane controller](../frontend/app/pane.ts), [stream hub](../server/internal/terminal/stream.go) | Gate user input on readiness, focus and the page switch. Coordinate grid size separately. |
| [Agent execution and review](internals/agents.md) | [Agent service](../server/internal/agent), [review checks](../server/internal/disk/review.go) | Bind actions to the original conversation, directory and evidence. |
| [Files and comparisons](internals/files.md) | [Disk service](../server/internal/disk), [gateway copy](../server/internal/web/copy.go) | Keep the host, path and revision together. Recheck authorization before publication. |

## Following a request

1. The [gateway](../server/cmd/portico) serves an embedded UI. The [browser](../frontend/app/bootstrap.ts) reads the login state, host registry and shared layout together from `GET /api/bootstrap`. A 401 opens sign-in. A temporary failure keeps the workspace hidden while the browser retries the read.
2. Each [login](../server/internal/web/auth.go) owns a revocable lease. The gateway reports the login marker and idle limits in `X-Portico-*` response headers. A host operation also pins the [selected registration](../server/internal/web/routes.go). Both must still be current after an asynchronous read or confirmation. Changing panes cannot redirect a pending action.
3. The [endpoint](../server/internal/web/endpoint.go) verifies protocol version and persistent host identity. The [execution server](../server/cmd/ade-server/main.go) checks the caller and resolves a specific terminal, conversation or resource. Its instance ID distinguishes restarts of the same installation.
4. The browser can fetch another snapshot after a missed revision notification. A lost response to a mutation has different consequences. Look up its receipt or inspect the original target. If neither establishes delivery, show the uncertainty and leave the next action to the user.

## Authentication and host registration

The [gateway](gateway.md) listens on loopback and uses a private login socket. Browsers share cookies across ports, so each gateway includes its port in the cookie name. For [private HTTPS](setup.md#private-https-for-ade-web), the incoming Host selects the allowed origin and cookie. Writes and WebSocket upgrades must match that origin. Accepting forwarded headers as proof of origin would weaken the boundary.

A [paired server](host.md#connect-a-remote-host-over-https) has separate Unix listeners for local administration and the authenticated proxy. The [admission policy](setup.md#configuration) applies when adding a connection. An existing pairing keeps its exact HTTPS destination across gateway restarts and temporary loss of the Tailscale CLI. Changing the address requires a fresh invitation and the same pinned host identity. The gateway revokes the previous credential through the verified endpoint. A disabled registration stays disabled during rotation. A new registration gets a fresh ID so a reused DNS name cannot inherit another host's tasks.

Each enabled endpoint owns its connection pool. Changes to the Unix socket device, inode or change time retire the pool and force fresh verification. Requests share the transport but read the current credential and check file permissions independently. Disabling a host disconnects that gateway's clients. Revoking a device on the execution server cancels its requests and streams. Neither action can retract a command already delivered to a PTY.

## What survives interruption

| Event | Surviving state | Recovery |
| --- | --- | --- |
| Browser disconnect | Host processes and gateway documents | Reattach to the exact target and wait for a fresh paint. Never replay input. |
| Gateway restart | Host processes and saved gateway state | Sign in again. Reload open tabs after an upgrade so all editors understand the current document format. |
| Execution server restart | Registered terminals if the original core survives, files and durable launch records | Reconcile terminal IDs. In-memory ACP conversations and grants end. Provider history may allow [explicit recovery](internals/agents.md#recovering-an-acp-conversation). |
| Core loss | Files and gateway metadata | Running PTYs and their scrollback are lost. A cached frame cannot recreate a process. |
| Host identity mismatch | The old registration and its associations | Stop and verify the destination before replacing the registration. |

The host reserves a request key, intent digest and UUID in SQLite before spawning a terminal. On restart it reconciles that ID with core labels and refuses to adopt unrelated terminals. The [core adapter](../server/internal/terminal/hc.go) isolates runtime framing. Replacing the core would require a migration plan for live terminals and [comparable interactive measurements](results.md).

Keep the gateway's state directory separate from execution server state. A second gateway may reach the same execution account using its own registry and documents. Two gateways writing the same state directory would bypass each other's in-process locks. See [gateway deployment](gateway.md) and [host lifecycle](host.md#lifecycle-and-recovery).
