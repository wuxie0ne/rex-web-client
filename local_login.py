"""Issue one-use codes to the same local Linux UID without logging them."""

import argparse
import asyncio
import os
import secrets
import socket
import struct
import time

ADDRESS = "\0rex-web-code-" + str(os.getuid())
ADE_ADDRESS = ADDRESS + "-ade"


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

    return await asyncio.start_unix_server(issue, ADDRESS)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--ade", action="store_true")
    args = parser.parse_args()
    with socket.socket(socket.AF_UNIX) as client:
        client.settimeout(3)
        try:
            client.connect(ADE_ADDRESS if args.ade else ADDRESS)
        except ConnectionRefusedError:
            if args.ade:
                raise SystemExit("Start ADE with 'mise run ade' first.") from None
            raise
        if not same_uid(client):
            raise SystemExit("Unexpected server UID")
        print(client.makefile().readline().strip())
