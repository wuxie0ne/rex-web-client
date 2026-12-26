# ADE execution server protocol

[Architecture](architecture.md) · [Gateway deployment](gateway.md) · [Host deployment](host.md) · [Testing](testing.md)

## Boundary and version

The browser talks to the Go gateway (`portico`). Its [relay](../server/internal/web/routes.go) resolves a host ID to an execution server and translates the browser API to the private HTTP and WebSocket routes below. The independently deployed execution server (`ade-server`) connects to its terminal core separately. Never expose the core socket to the gateway or browser.

The current protocol is **2**. The HTTP route prefix stays `/v1`. Clients must read the protocol version from authenticated `GET /v1/info` independently of the route prefix, executable version or core version. Use matching gateway and server releases. An incompatible host needs an upgrade before use. Do not fall back to another machine, a local filesystem operation or another terminal protocol.

| Field | Meaning |
| --- | --- |
| `host_id` | Persistent UUID in the execution server’s private state directory |
| `instance_id` | UUID generated each time the execution server starts |
| `server_version`, `protocol_version` | Build identifier and integer protocol version |
| `arch`, `hostname` | CPU architecture and machine name for diagnostics |
| `capabilities` | Required features `local_input`, `snapshot`, `files`, `git`, `acp` and `review_checks`, plus optional `diagnostics` |

The [server runtime](../server/internal/host/runtime.go) owns these fields. The gateway’s short host ID in tasks and layouts is a separate registry key. A restarted process may still reach a surviving PTY. A previous approval, pending keystroke or in-memory ACP turn must never be applied to a different process.

The [gateway endpoint](../server/internal/web/endpoint.go) caches the first successful protocol handshake. A failed refresh invalidates the cache. Initial verification binds that endpoint to the persistent `host_id`. Send the expected UUID in `X-ADE-Host` on subsequent requests. A mismatched identity returns HTTP 409 with `host_changed` before dispatch. Stop and verify the destination. Replacing a host or restoring state merits an explicit operator decision. A stable server identity does not make a previous in-memory turn valid.

## Enrollment and authorization

The gateway reaches a local server on a private Unix socket. A private HTTPS proxy forwards remote HTTP and WSS traffic to the authenticated listener on `remote.sock`. Preserve Authorization and WebSocket upgrades. Keep the administrative listener private.

1. A local operator requests a one-use code for an exact HTTPS origin via `POST /v1/pair/admin`. The code expires in five minutes or after five wrong attempts.
2. The gateway checks the allowed destination and reads `GET /v1/pair`. The public selector contains the service, intended origin and invitation prefix. A mismatch ends the exchange before the full code is sent.
3. The gateway stages a new per-pairing credential, then posts the invitation, origin and token to `/v1/pair`. The server consumes the invitation once and stores a token digest. The gateway verifies the live event stream before publishing the registry entry.
4. Subsequent requests use bearer authentication. `POST /v1/unpair` withdraws the calling gateway’s grant. The local operator can list or revoke device IDs independently. Revocation cancels the affected requests and closes streams. Verify the result on the host if the connection fails during removal.

See [server access control](../server/internal/access/access.go) and [gateway enrollment](../server/internal/web/pairing.go). Keep tokens, invitations, terminal bytes and personal paths out of logs.

## Terminals

| Route | Operation |
| --- | --- |
| `GET /v1/terminals` | Current terminal records and core version |
| `POST /v1/terminals` | Create, rename, reorder or destroy one terminal |
| `GET /v1/terminals/events` | WebSocket snapshots for host activity and terminal state |
| `GET /v1/terminals/{id}/snapshot` | Passive text, scope and completeness. Live applications return a screen sample. Finished terminals may return history. |
| `GET /v1/terminals/{id}/stream?local_input={id}` | Interactive WebSocket for a live terminal |

The [gateway](../server/internal/web/terminal_projection.go) maps session `term:{id}` and block `{id}` to the same terminal. The server rejects a missing or mismatched input selector. A finished terminal cannot open a new interactive stream.

The [stream](../server/internal/terminal/stream.go) carries JSON text messages and binary terminal output. A `resize` notice precedes its output. The first binary message starts with ASCII `V` and following messages start with `D`. Feed the bytes after the marker to the same terminal parser in order. A VT paint can span messages. Wait for `ready` before accepting user input.

- `input` carries user data. `automatic` carries terminal device replies from one eligible renderer. The browser suppresses replies while restoring the initial paint.
- Each browser page owns one local input switch. There is no access negotiation on tab changes. Concurrent clients can type. The focused pane receives the page’s input.
- `fit`, `take` and `release` manage the grid independently. `owner` reports control changes. A parked viewer sends `visibility` and stops sending input.
- `ping` and `pong` measure transport responsiveness. They do not acknowledge a command. Discard pending input on disconnect. Reattach by exact identity and restore a new paint before accepting more keys.
- PNG staging and explicit paste are separate operations. Check the foreground process again before insertion. A failed or canceled paste must never submit text to a newly focused pane.

## Files, Git and reviews

The [disk routes](../server/internal/disk/routes.go) all run on the selected execution server. Paths are literal. The browser and gateway must preserve the target across asynchronous operations.

- `GET /v1/files/tree`, `preview` and `download` read metadata or file bytes. For terminal path completion, the gateway resolves relative paths against that terminal’s current directory. A supplied `prefix` requests case-insensitive name filtering and a truncation flag.
- `POST /v1/files/save` checks the preview version. Rename and delete require the displayed identity. Permanent deletion requires an exact path confirmation. On failure, inspect `X-Delete-State` for `unstarted` or `partial`.
- The browser-only WebSocket `/api/{destination}/files/copy` takes a JSON object with `source` (host and absolute path), destination `path` and byte `size`. Both hosts must be registered, distinct and authorized. The gateway routes the source download into the existing destination upload. The browser receives offsets including zero and the final size, sends `commit` at the final offset and waits for `done`. No file bytes pass through the browser. Closing before commit cancels the temporary upload. Loss of the commit response requires checking the destination.
- The `/v1/files/write` WebSocket starts with a JSON header containing action, path and upload size. For uploads, wait for received offset zero. Send binary chunks of 256 KiB except the last. The gateway allows four outstanding frames. Only after all offsets are acknowledged can it forward the text message `commit`. A successful response has `done: true`. Verify the destination after an uncertain result.
- `GET /v1/files/git-files`, `git-status` and `git-diff` read working-tree paths or changes. Posting previous text to `git-diff` compares it with the live file. Fixed comparisons use `/v1/files/commits/git-status` and `git-diff` with exact commit IDs and root. Git older than 2.41 returns HTTP 501 for fixed comparisons.
- `GET /v1/files/task-repo` discovers the repository and starting commit. `POST /v1/worktree` previews or explicitly creates a sibling checkout.
- `GET /v1/agents` and `POST /v1/agents` list conversations and perform typed actions. `POST /v1/review-checks` separates inspection, launch and receipt lookup. Historical inspection cannot authorize another check. `POST /v1/review-summary` binds a checked summary to a particular run.

A request can reach the execution server before the gateway observes a failure. Use a known receipt or inspect the original target. Never silently issue another launch, edit, approval or prompt.
