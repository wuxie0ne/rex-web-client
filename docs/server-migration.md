# Independent execution server

[Direction](direction.md) · [Architecture](architecture.md) · [Test scenarios](testing.md)

The user should be able to run one command on a Linux execution account, paste the resulting invitation in the Web UI and close the installation shell. A remote machine should need no checkout, Python, Node, mise or project build tools. Git and user-selected agent programs are external tools. Tailscale is an optional way to publish the authenticated listener.

## Implementation status

The ADE branch now uses the Go execution server and a single Web gateway profile. [Deployment and migration](host.md) describe the operator steps. [Measured results](results.md) cover native arm64 execution. The amd64 binary is cross-compiled. Native amd64, real systemd user services and a real tailnet still need deployment validation. The installation tests simulate both service managers. No public download or automatic update service is assumed.

## Migration order and acceptance

1. Pin the Go toolchain and capture independent host behavior with disposable cores. Use the existing API as a behavioral fixture while replacing the implementation.
2. Port the terminal stream, launch receipts, file and Git workers, task checks and ACP conversations. Compare the same PTY and simulated agent workflows against the Go executable. Preserve target binding, cancellation and uncertainty on lost receipts.
3. Ship a verified core with each Linux executable. Keep its lifecycle independent. Separate installations, mutable state and credentials. Verify a clean install, invitation, repeat pairing, upgrade failure and rollback with isolated service state.
4. Use a single authenticated host API over local sockets and private HTTPS. Resolve tailnet short names against exact known peer DNS names. Avoid per-pane handshakes. A future OpenSSH connector can forward the authenticated socket without changing host operations.
5. Move gateway tests to the independent runtime before retiring the old host, official Rex adapter and mixed profile. Preserve the standalone origin and registry, keep unrelated data offline and never redirect an unresolved operation to the gateway machine.
6. Verify keyboard and touch workflows, restart, multi-client input, interrupted uploads, credentials, proxy failures and diagnostic output. Record measured limitations and release prerequisites.

## Connection contract

Keep the existing /v1/ reverse proxy prefix. Authenticated GET /v1/info identifies the stable host, current instance, API revision and server build. Check identity when registering or re-establishing a connection. A different server at an existing origin must never inherit pending actions. Credentials are scoped to one gateway. The local management socket alone may issue invitations. Forwarding that socket to an untrusted network would grant administrative access.

The Web gateway owns layout and login. Server state stays with the execution account. Preserve the original launch database, token hashes and core socket during migration. Back up state before any incompatible change. No service installation, upgrade, migration of live data or deployment runs as a side effect of building or testing.
