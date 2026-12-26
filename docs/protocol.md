# ADE execution server protocol

[Architecture](architecture.md) · [Gateway deployment](gateway.md) · [Host deployment](host.md) · [Testing](testing.md)

The gateway (`portico`) talks to the execution server (`ade-server`) over private HTTP and WebSocket routes. The browser uses a [separate gateway API](#browser-integration). Only the execution server talks to the terminal core. Keep the core socket private.

## Boundary and version

The current **protocol version is 2**. All execution routes retain the **`/v1` prefix**. Read authenticated `GET /v1/info` before dispatching work. Never infer compatibility from the URL, executable release or core version.

| Field | Lifetime or meaning |
| --- | --- |
| `host_id` | Persistent UUID in the server's private state directory |
| `instance_id` | Fresh UUID on every server start |
| `server_version`, `protocol_version` | Build identifier and integer protocol version |
| `arch`, `hostname` | Machine diagnostics |
| `capabilities` | Required entries are `local_input`, `snapshot`, `files`, `git`, `acp` and `review_checks`. The gateway accepts a server without `diagnostics`. |

The [host runtime](../server/internal/host/runtime.go) supplies this information. The [gateway endpoint](../server/internal/web/endpoint.go) caches a verified handshake and invalidates it on a failed refresh. Send the verified UUID as `X-ADE-Host` on subsequent requests. An identity mismatch returns HTTP 409 with `host_changed`. Stop and verify the destination. The gateway's registry key, the server UUID and the process instance ID have separate lifetimes. A restarted server can reconnect to a surviving PTY, but its in-memory agent approvals expire.

When available, [`GET /v1/diagnostics`](../server/internal/host/diagnostics.go) reports CPU utilization, memory and disk usage in bytes, and the configured Git version. A null numeric measurement means unavailable. Disk usage refers to the filesystem holding server state.

## Enrollment and authorization

The local control listener is a private Unix socket. A private HTTPS proxy forwards remote HTTP and WSS to `remote.sock`. Preserve authorization and WebSocket upgrades. Listener selection determines which operations are available. Never proxy the administrative socket.

| Listener | Request | Effect |
| --- | --- | --- |
| Local | `POST /v1/pair/admin` | Supply an exact HTTPS origin to issue an invitation. Separate operations list devices, revoke one device or revoke all devices. |
| Remote | `GET /v1/pair` | Check the service, intended origin and invitation prefix before sending the full code. |
| Remote | `POST /v1/pair` | Exchange the invitation, origin and new token. The server consumes the invitation and retains a token digest. |
| Remote | `POST /v1/unpair` | Withdraw the calling gateway's grant. |

The [gateway](../server/internal/web/pairing.go) limits new pairings to eligible Tailscale peers on port 8443 or operator-approved origins. It rejects redirects. The [server](../server/internal/access/access.go) expires an invitation after five minutes or five wrong attempts. The gateway stores the new credential in a separate owner-only file and verifies the live event stream before publishing a registration. A changed login or registry during enrollment triggers rollback.

Remote operations after enrollment require bearer authentication. Revocation cancels requests and closes streams associated with that grant. After a network failure, verify removal on the host. Keep credentials, invitations, private paths and terminal bytes out of logs.

## Terminals

| Request | Contract |
| --- | --- |
| `GET /v1/terminals` | Current terminal records and core version |
| `POST /v1/terminals` | Actions `create`, `rename`, `move` and `destroy`. Rename and destroy check the expected label. |
| `GET /v1/terminals/events` | WebSocket carrying terminal and host activity snapshots |
| `GET /v1/terminals/{id}/snapshot` | Passive JSON with `text`, `scope` and `complete`. Live scope is `screen` with `complete: false`. Finished terminals can return `history`. |
| `GET /v1/terminals/{id}/stream?local_input={id}` | Interactive WebSocket. A live terminal requires an exact selector match (400 on mismatch). A finished terminal returns 410. |

The [gateway projection](../server/internal/web/terminal_projection.go) maps session `term:{id}` and block `{id}` to the same terminal. A [passive snapshot](../server/internal/terminal/terminals.go) reads zero history rows from a live application to avoid sending wheel events. See the [upgrade reproducer](internals/terminal.md#passive-reads).

### Stream order

1. The [server](../server/internal/terminal/stream.go) sends a JSON `resize` before its associated binary output. The first binary message begins with ASCII `V`. Later messages begin with `D`. Feed the bytes after each marker to one parser in order. A paint can span several messages.
2. Wait for `ready` and a functioning renderer before enabling input. Suppress device replies during restoration. The browser owns a page input switch and sends user input only from its focused pane. Multiple clients may type concurrently.
3. On disconnect, discard unsent keystrokes. Reattach to the exact target and wait for its fresh paint. A reply to a ping carries no evidence of command delivery.

| Client message | Meaning |
| --- | --- |
| `input`, `automatic` | JSON `data` of up to 16,384 Unicode code points. The server accepts automatic device replies from one eligible viewer. |
| `fit`, `take`, `release` | Coordinate terminal size independently of input. The server reports `owner` changes. |
| `visibility` | A false `visible` value parks a viewer, releases its grid ownership and cancels staged paste. |
| `ping` | A nonnegative `seq` below 2³¹ is echoed in `pong`. |
| Binary PNG, then `paste` or `cancelPaste` | Stage an image separately from inserting its path. Check the intended foreground process before insertion. |

## Files, Git and reviews

All [disk routes](../server/internal/disk/routes.go) execute on the selected host. Preserve literal paths and original target identity across asynchronous operations.

| Request | Preconditions and results |
| --- | --- |
| `GET /v1/files/tree`, `preview`, `download` | Read metadata or file bytes. A tree `prefix` filters names case-insensitively and requests a truncation flag. |
| `POST /v1/files/save`, `rename`, `delete` | Saving checks the preview version. Rename and delete check displayed identity. Permanent deletion requires exact path confirmation. Inspect `X-Delete-State` for `unstarted` or `partial` on failure. |
| `GET /v1/files/write` | WebSocket for uploads and directory creation. See [publication](#upload-publication). |
| `GET /v1/files/git-files`, `git-status`, `git-diff` | Working-tree paths or changes. `POST /v1/files/git-diff` compares submitted previous text with the live file. |
| `GET /v1/files/commits/git-status`, `git-diff` | Compare two full commit IDs at the specified root. Git before 2.41 returns 501. Reject mismatched endpoints or roots. |
| `GET /v1/files/task-repo`, `POST /v1/worktree` | Discover the repository and starting commit, then preview or explicitly create a sibling checkout. |

### Upload publication

Start with a JSON text message containing `action` and `path`. The [writer](../server/internal/disk/writes.go) handles `mkdir` directly. For `upload`, include the byte `size` and wait for `{"received":0}`. Send binary chunks of 256 KiB except the final remainder. The gateway permits up to four outstanding chunks. Each receipt gives a cumulative offset. Wait for the exact final offset, including zero for an empty file, then send the literal text `commit`. Only `{"done":true}` confirms publication. If the final response is lost, inspect the destination before any retry.

## Agents and checked evidence

[`GET /v1/agents`](../server/internal/agent/list.go) lists conversations. The optional `id` selects one detail. `since` tracks list revisions and `detail_since` tracks a conversation revision. Set `tail=1` with a known `detail_since` to permit an append-only response. Negotiate agent features using the list response. The [agent controller](internals/agents.md#conversation-updates) handles transcript deltas and full refreshes.

For a lost mutation response, the [action service](../server/internal/agent/service.go) checks a lookup against the original key and payload. Change only the action name for a receipt query. A missing or mismatched receipt leaves delivery uncertain. Never silently repeat the original operation.

| Route | Operation → receipt query |
| --- | --- |
| `POST /v1/agents` | `create` → `lookup_start`, `prompt` → `lookup_prompt`, `reply` → `lookup_reply` |
| `POST /v1/agents` | `delegate` → `lookup_delegate`, `request_report` → `lookup_request_report`, `request_review` → `lookup_review` |
| `POST /v1/review-summary` | `summarize_checked` → `lookup_summary` |

[`POST /v1/review-checks`](../server/internal/disk/review.go) distinguishes `inspect`, `inspect_record`, `run` and `lookup`. Historical inspection cannot authorize a later launch. The execution server validates the selected checkout and reviews at dispatch. The gateway supplies [recorded evidence](internals/agents.md#checking-a-reviewed-revision) for a checked summary.

## Browser integration

The [browser relay](../server/internal/web/routes.go) resolves short registry keys and checks the login before forwarding work. Two operations span multiple steps.

- [Host-to-host copy](../server/internal/web/copy.go) uses the browser WebSocket `/api/{destination}/files/copy`. Supply a JSON `source` containing host and absolute path, a destination `path` with the same basename, and byte `size`. The hosts must be distinct and authorized. Bytes travel from source download through the gateway to destination upload. The browser receives offsets and confirms `commit` at the final offset. Closing before commit cancels the temporary upload.
- A browser request for a checked summary identifies a run. The gateway resolves completed evidence for the same host and original lead before forwarding to `/v1/review-summary`. Browser-provided text cannot establish a verification result.
