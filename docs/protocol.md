# Rex revision 31 protocol notes

[Architecture](architecture.md) · [Test results](results.md) · [Rex API](https://www.superlogical.com/rex/docs/reference/api)

These notes apply to the official Rex adapter in the standard and mixed gateways. The [independent execution host](host.md) uses its own private API. The adapter resumes a lost data leg while the browser, parser and control connection survive. A new browser connection always receives a fresh snapshot.

## Control connection

Open a persistent WebSocket at `GET /api/control` with subprotocol `rex.control.v1`. Each WebSocket text message carries one JSON object. The server supports optional `permessage-deflate` without context takeover.

The client sends exactly one `hello` within five seconds of connecting, followed only by `request` messages. Keep the hello under 512 bytes and uncompressed to avoid exposing reconnect tokens through compression. The server starts with `welcome` and then sends `response` and `event` messages. Ignore unknown types. Older servers may close the connection, so send new message types only when the negotiated revision supports them.

### Negotiation

- `hello.api_revision` and `hello.api_min_revision` declare the supported range. Rex Web requests revision 31. The server selects `welcome.api_revision` or closes with `1008` if the ranges do not overlap.
- Require `welcome.protocol` to equal `rex.control.v1`. The server advertises at least 65,536 bytes in `limits.max_message_bytes`. Enforce the lower of the local and advertised limits.
- A client attempting control reconnection may send the latest `reconnect_token` in `hello`. Older servers may omit `welcome.client`. When present, `resumed` indicates whether the previous client identity was restored. Otherwise treat the connection as new. Each welcome issues a replacement token. Retain the previous one until a new welcome arrives. Never log tokens.

### Requests and events

Each `request.id` must be a nonempty string unique among outstanding requests. Reuse while pending closes the connection. Match replies by `response.id`. The response's `seq` is the last event sequence queued before the server started processing that request. Apply subsequent events with higher sequence numbers on top of the result.

Failures contain `error` instead of `payload`, with a stable `code`, human-readable `message` and HTTP-style `status`. Use the status for unfamiliar error codes.

## Open a terminal stream

1. Attach the control connection to the session with `session.attach` or `session.bootstrap`. Listing via `session.attach_all` alone is insufficient.
2. Rex Web requests terminal tickets in `session.bootstrap` and selects the one for the requested session, block, data source and subprotocol. Bootstrap may issue unused tickets for other visible blocks. If the server lacks bootstrap, the adapter falls back to `session.attach`. When there is no matching ticket, call `data.connect` with `data_ref_id` set to `terminal` and subprotocol `rex.data.terminal.v1`. The ticket is 16 bytes encoded as 22 unpadded base64url characters. It is single-use, valid for 60 seconds and bound to the control connection's user.
3. Connect to `GET /api/data` with the same data subprotocol and compression disabled.
4. Within five seconds, send a binary `HELLO` containing `0x01` followed by the 16 decoded ticket bytes.
5. Expect a single binary `WELCOME` or `REJECT`. Rejection closes the connection with reason `data handshake rejected`. After acceptance, concatenate the binary messages in order. Each carries 1 to 65,536 stream bytes. WebSocket message boundaries have no stream meaning.

### Handshake layout

All integers are unsigned and little-endian.

| Message | Bytes | Fields in wire order |
| --- | ---: | --- |
| `HELLO` | 17 | `0x01`, 16-byte ticket |
| `RESUME` | 25 | `0x02`, latest 16-byte stream token, 64-bit received byte count |
| `WELCOME` | 32 | `0x81`, new 16-byte stream token, three zero bytes, 32-bit retention in milliseconds, nonzero 64-bit channel nonce |
| `REJECT` | 2 | `0x82`, reason code |

Extra bytes after the fixed parts of `HELLO` and `RESUME` are ignored for extensibility. `WELCOME` is exactly 32 bytes.

### Rejection codes

| Code | Meaning |
| --- | --- |
| `0x01` | Unknown, expired, used or wrong-user ticket or token, or missing session |
| `0x02` | Existing connection for this client, block and data source |
| `0x03` | Stream unavailable, block closed or resume count below the server's sent count |
| `0x04` | Connection limit reached, reserved for retry later |
| `0x05` | Malformed handshake, timeout or resume count above the sent count |
| `0x06` | Internal server failure |
| `0x07` | Ticket or token belongs to another subprotocol |

Treat unknown codes as failures. A rejected `HELLO` still consumes the ticket. After a rejected `RESUME`, obtain a new ticket and start a fresh stream with `HELLO`.

## Snapshot and stream boundaries

A fresh stream starts with one Ghostty terminal snapshot, followed by program output. Rex inserts control records at safe boundaries. The record format is `ESC _ rex1;<nonce>;<json> ESC \`. Compare the decimal nonce with the value in `WELCOME`. Ignore mismatches and unknown JSON types.

- `resize` carries columns, rows, cell dimensions in pixels (zero if unknown) and the block owner at the time the size was set. It appears immediately after the snapshot and on size changes. Ownership changes alone do not emit it.
- `theme` replaces the previous foreground, background, cursor and 256-color palette settings. Omitted colors use built-in defaults. The first theme normally follows the initial resize and can be omitted for default colors.
- `child_exited` reports the exit code. Program output ends but the stream stays open.

Resuming does not send another snapshot. A client must preserve its terminal state and exact stream position. To obtain a fresh snapshot, start a new stream. For plain screen text, the API also offers `com.superlogical.terminal.format`.

## Stream resumption and data loss

The documented retention window after disconnection is 60 seconds. Stop reading the old connection, open another data connection with the same subprotocol and send `RESUME` with the latest stream token and cumulative byte count. Only one connection may be active per client, block and data source. A second `HELLO` while the previous connection is still active can fail with `0x02`.

A successful resume needs neither a ticket nor a control connection. The new `WELCOME` rotates the token, preserves the nonce and reports the retention period in milliseconds. Output resumes at the first unconsumed byte.

Count only stream bytes the application actually consumed across all connections. Exclude handshake bytes and any bytes prefetched by the WebSocket library but not processed. An incorrect count can end the stream.

After rejection, retention expiry or backlog overflow (`1013`), obtain a fresh ticket and send `HELLO`. A new stream discards any unconsumed output from the old stream. Close code `1000` ends the stream, including when sent by the client. A `1001` keepalive timeout calls for resumption. Do not reconnect after `4000 block closed`. Inspect other close codes and reasons for provider cancellation, unavailable capabilities or internal failure. Data and control connections use the same ping cadence.

### Recovery in Rex Web

`rexapi.frames` counts each complete binary WebSocket message after the parser yields all available output. This includes any suffix that remains in the parser, such as a partial APC prefix. For an interrupted upstream stream, keep that parser, use the next `WELCOME` token and require the same nonce. A resume attempt needs a complete initial snapshot, a live control reader and server retention. The adapter requires new data before another resume attempt. A failed attempt closes the browser bridge so its retry can request a fresh snapshot.

An interruption revokes input immediately and advances the browser grant epoch. The browser might still be sending input or sizing requests before it receives the interruption notice. The adapter discards these queued requests until it sees an explicit access request for the new epoch and target. WebSocket ordering ensures that previously queued keys arrive before the new access request. A write already dispatched to Rex has an uncertain outcome. Rex Web asks the user to check the terminal and never repeats the write.

Control loss also closes the bridge. For up to 30 seconds the server can reuse the opaque reconnect token with the same login, host, endpoint, session, block and browser connection ID. Only the server sees the token. After a resumed welcome it releases any retained size claim. The browser gets a fresh snapshot even if Rex preserved its client ID. Both recovery paths resume typing only when the stream is ready and page input is enabled.

## Input boundary

Terminal data flows from server to client. The server ignores client data after `WELCOME`. Use the control connection for input through `client.key` or `com.superlogical.terminal.write`. Block methods identify the target by `session_id` and `block_id` with method parameters under `args`. Missing methods return `method_not_found`.

`pane_control.py` binds a writable grant to the current connection. A data interruption advances the grant epoch. With `local_input=1`, a successful snapshot negotiates a writable connection in `ready`. After resumption the client sends the matching epoch as a transport barrier and blocks typing until the acknowledgement arrives. Older clients request a grant when enabling input. Separate `session.own_block` requests use `request` for ordinary fits and `take` only for an explicit takeover. The bridge observes ownership events as well as resize markers.

## Optional terminal methods

The shared activity connection checks `block_creator.list` for known methods. Only a list of supported names goes to the browser. Missing discovery metadata leaves the older request-and-handle-error path available.

- `list_dir` returns the resolved directory and optional prefix-filtered entries. The HTTPS folder reader uses `download_begin` and a one-use `rex.data.bytes.v1` ticket. Size is advisory. An ordinary file download completes on a normal data close.
- `format` returns text, HTML or VT. If there is a result ID, keep the exact ID and continue through `blob_read` using the UTF-8 byte length already collected. A truncated `ports` response instead stores the whole JSON result, starting at offset zero.
- `ports` supplies an initial TCP listener list. `ports_changed` updates the count and refreshes an open details dialog. Only the selected-record flag from `program_resume_records` reaches the browser.
- The shared feed handles OSC 7501 program status and OSC 9;4 progress. Bell and desktop notification events are reduced to change stamps before transmission. Program text never becomes a browser command.
