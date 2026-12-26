"""Issue one-use codes to the same local Linux UID without logging them."""

import argparse
import asyncio
import errno
import os
import secrets
import socket
import struct
import time

ADDRESS = "\0rex-web-code-" + str(os.getuid()) + "-ade-web"


class LoginSocketBusy(Exception):
    pass


def same_uid(sock):
    cred = sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12)
    return struct.unpack("iII", cred)[1] == os.getuid()


async def listen(codes):
    async def issue(reader, writer):
        try:
            if not same_uid(writer.get_extra_info("socket")):
                return
            now = time.monotonic()
            for value, deadline in list(codes.items()):
                if deadline <= now:
                    del codes[value]
            code = secrets.token_urlsafe(16)
            codes[code] = now + 300
            writer.write((code + "\n").encode())
            await writer.drain()
        finally:
            writer.close()

    try:
        return await asyncio.start_unix_server(issue, ADDRESS)
    except OSError as exc:
        if exc.errno != errno.EADDRINUSE:
            raise
        raise LoginSocketBusy(
            "The ADE login socket is already in use for this user. "
            "Stop the existing gateway with Ctrl+C in its terminal before restarting. "
            "Find it with 'ss -xlpn | grep rex-web-code-"
            f"{os.getuid()}-ade-web'."
        ) from exc


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.parse_args()
    with socket.socket(socket.AF_UNIX) as client:
        client.settimeout(3)
        try:
            client.connect(ADDRESS)
        except ConnectionRefusedError:
            raise SystemExit("Start 'mise run ade-web' first.") from None
        if not same_uid(client):
            raise SystemExit("Unexpected server UID")
        print(client.makefile().readline().strip())
