# Python gateway reference

This directory freezes the previous gateway for protocol tests and migration
comparisons. Production runs the Go executable. Add new behavior and regression
tests to Go. Keep changes here limited to running the reference in isolation.

Run a browser scenario against both implementations from the repository root
with `mise run check host` and `PORTICO_TEST_GATEWAY=python mise run check host`.
The test package adds this directory to its import path so existing unit tests
and host fixture clients can use the original imports.

Remove this copy once Go tests cover the remaining Python protocol assertions,
the browser fixtures have independent host clients, and migration comparisons
no longer need the old gateway.
