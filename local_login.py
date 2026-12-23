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
STANDALONE_ADDRESS = ADE_ADDRESS + "-web"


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
    profile = parser.add_mutually_exclusive_group()
    profile.add_argument("--ade", action="store_true")
    profile.add_argument("--standalone", action="store_true")
    args = parser.parse_args()
    address = ADE_ADDRESS if args.ade else ADDRESS
    if args.standalone:
        address = STANDALONE_ADDRESS
    with socket.socket(socket.AF_UNIX) as client:
        client.settimeout(3)
        try:
            client.connect(address)
        except ConnectionRefusedError:
            if args.ade or args.standalone:
                name = "ade-web" if args.standalone else "ade"
                raise SystemExit(f"Start 'mise run {name}' first.") from None
            raise
        if not same_uid(client):
            raise SystemExit("Unexpected server UID")
        print(client.makefile().readline().strip())
