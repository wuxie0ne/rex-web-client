# Independent Go gateway and execution server

[Direction](direction.md) · [Architecture](architecture.md) · [Test scenarios](testing.md)

The user should be able to run one command on a Linux execution account, paste the resulting invitation in the Web UI and close the installation shell. A remote machine should need no checkout, Python, Node, mise or project build tools. Git and user-selected agent programs are external tools. Tailscale is an optional way to publish the authenticated listener.

## Implementation status

The two Go services ship separately. `mise run web-bundle` packages [portico](gateway.md) with its browser assets. `mise run ade-bundle` packages [ade-server](host.md) with the pinned terminal core. Upgrading a gateway leaves execution services running. Keep both sides compatible with [protocol 2](protocol.md).

For an existing Python deployment, follow [the gateway cutover and recovery procedure](gateway.md#move-from-a-source-service). Keep the public origin, port, registration IDs and standalone state directory. Stop the old gateway before activating the replacement. Browser logins expire on restart. Reconnect and inspect interrupted operations on their original hosts before deciding whether to retry.

Python remains a development dependency. The [frozen Python gateway](../tests/reference/README.md) supports white-box tests and performance comparisons only. Exercise new behavior against the Go gateway with Go tests and disposable browser scenarios. Retire the reference once Go tests cover the remaining assertions, test clients are independent and benchmarks no longer require it.

[Measured results](results.md) cover native arm64 execution. The amd64 execution server is cross-compiled. Native amd64, real systemd user services and a real tailnet still need deployment validation. The installation tests simulate both service managers. No public download or automatic update service is assumed.

## Migration acceptance

1. Exercise both executables with disposable state and a private terminal core. Verify the gateway can reload saved hosts, layouts, tasks, references and launch receipts. Test browser login, origin checks and credential revocation.
2. Compare keyboard and touch workflows, terminal reconnects, multi-client input, Git and file transfers, task checks and simulated ACP conversations. Interrupt a launch and an upload. Confirm that the original target remains bound and that missing receipts never cause an implicit retry.
3. Verify clean installation, upgrades, failure recovery and rollback separately for each service. Restart the gateway while a terminal is running and confirm the browser can reconnect to the same terminal. Preserve the standalone origin and registry, and leave retired profiles untouched.
4. Exercise the authenticated host API over local sockets and private HTTPS. Check invitation exchange, repeat pairing, proxy failures and diagnostic output. Never redirect an unresolved operation to the gateway machine. Record measured limitations and release prerequisites.

## Connection contract

Keep the existing /v1/ reverse proxy prefix. Authenticated GET /v1/info identifies the stable host, current instance, API revision and server build. Check identity when registering or re-establishing a connection. A different server at an existing origin must never inherit pending actions. Credentials are scoped to one gateway. The local management socket alone may issue invitations. Forwarding that socket to an untrusted network would grant administrative access.

The Web gateway owns layout and login. Server state stays with the execution account. Preserve the original launch database, token hashes and core socket during migration. Back up state before any incompatible change. No service installation, upgrade, migration of live data or deployment runs as a side effect of building or testing.
