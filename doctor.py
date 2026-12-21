"""Read-only compatibility check for configured Rex endpoints."""

import asyncio

from machines import Machines
from native_files import FS
from rexapi import TERM, Rex
from server import REX_ERRORS, config

# Check the fields used by this client, not exact equality of the entire API.
CONTRACT = {
    "session.create": (
        "label initial_windows idempotency_key",
        "session_id initial_windows",
    ),
    "session.set_label": ("session_id label", "revision"),
    "session.destroy": ("session_id", ""),
    "session.list": ("", "sessions"),
    "session.view": ("session_id", "windows"),
    "session.attach_all": ("event_scope", "sessions"),
    "session.attach": ("session_id", "client_id view"),
    "session.own_block": ("session_id block_ids mode", "blocks"),
    "session.disown_block": ("session_id block_ids", "blocks"),
    "data.connect": ("session_id block_id data_ref_id subprotocol", "ticket"),
    TERM + ".write": ("data", "bytes_written"),
    TERM + ".resize": ("columns rows", ""),
    TERM + ".program_status": ("", "records"),
    TERM + ".modes": ("", "modes"),
    TERM + ".process": ("", "foreground"),
}


REMOTE_FILES = {
    TERM + ".list_dir": ("path prefix", "path home entries truncated"),
    TERM + ".download_begin": ("ref path", "ticket size"),
    FS + ".download_begin": ("ref paths", "ticket roots entries size"),
    FS + ".upload_begin": ("ref path roots entries size", "ticket"),
}


def mismatches(schema, remote=False):
    methods = {m["name"]: m for m in schema["methods"]}
    for group in schema["block_types"]:
        creator = group["creator"]
        if creator in (TERM, FS):
            methods.update({creator + "." + m["name"]: m for m in group["methods"]})
    required = CONTRACT | REMOTE_FILES if remote else CONTRACT
    for name, (inputs, outputs) in required.items():
        if name not in methods:
            yield name
            continue
        method = methods[name]
        for key, fields in (
            (
                "args_schema"
                if name.startswith((TERM + ".", FS + "."))
                else "input_schema",
                inputs,
            ),
            ("output_schema", outputs),
        ):
            props = method.get(key, {}).get("properties", {})
            for field in fields.split():
                if field not in props:
                    yield f"{name} {key}.{field}"


async def check(machines, h):
    try:
        async with asyncio.timeout(15), Rex(await machines.path(h)) as r:
            version = await r.call("server.version")
            async with r.http.get(r.origin + "/api/help", allow_redirects=False) as res:
                res.raise_for_status()
                errors = list(mismatches(await res.json(), h != machines.local))
            print(
                h,
                machines.rows[h]["label"],
                version["rex_version"],
                "server API",
                version["api_revision"],
                "negotiated 31",
                "missing: " + ", ".join(errors) if errors else "fields OK",
            )
            return not errors
    except REX_ERRORS as exc:
        print(h, "check failed", type(exc).__name__)
        return False


async def main():
    machines = Machines(config)
    try:
        checks = [check(machines, h) for h in machines.rows if machines.available(h)]
        if not all(await asyncio.gather(*checks)):
            raise SystemExit(1)
    finally:
        await machines.cleanup(None)


if __name__ == "__main__":
    asyncio.run(main())
