#!/bin/sh
set -eu
umask 077
# Optional compatibility tunnel for the standalone two-host probes only.
alias_name=${REX_TEST_SSH:-$(python3 -c 'import json; print(json.load(open("config.json")).get("legacy_tunnel", ""))')}
case "$alias_name" in ""|-*|*[!a-zA-Z0-9_.-]*) echo "Set REX_TEST_SSH to a trusted SSH alias" >&2; exit 1;; esac
uid=$(ssh -T -S none -o BatchMode=yes -o StrictHostKeyChecking=yes -o ClearAllForwardings=yes "$alias_name" id -u)
case "$uid" in ""|*[!0-9]*) exit 1;; esac
dir=/run/user/$(id -u)/rex-web
mkdir -p "$dir"
[ "$(stat -c %u:%a "$dir")" = "$(id -u):700" ] || exit 1
exec 9>"$dir/lock"
flock -n 9 || exit 1
# Only unlink the symlink this launcher owns. Each SSH gets a new socket.
tmp=$(mktemp -d "$dir/ssh.XXXXXX")
ln -s "$tmp/sock" "$dir/c.sock"
cleanup() {
    if [ "$(readlink "$dir/c.sock")" = "$tmp/sock" ]; then unlink "$dir/c.sock"; fi
    if [ -S "$tmp/sock" ]; then unlink "$tmp/sock"; fi
    rmdir "$tmp"
}
trap cleanup EXIT
trap 'kill "$pid" 2>/dev/null || true; wait "$pid" || true; exit' INT TERM HUP
ssh -NT -S none -o BatchMode=yes -o StrictHostKeyChecking=yes \
    -o ExitOnForwardFailure=yes -o ServerAliveInterval=10 -o ServerAliveCountMax=3 \
    -L "$tmp/sock:/run/user/${uid}/rex/server.sock" "$alias_name" &
pid=$!
wait "$pid"
