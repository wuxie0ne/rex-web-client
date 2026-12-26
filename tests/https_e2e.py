import asyncio
import ssl
import subprocess
from contextlib import asynccontextmanager
from unittest.mock import patch

import aiohttp

from tests.host_proxy import tunnel


class TestResolver(aiohttp.abc.AbstractResolver):
    async def resolve(self, host, port, family):
        assert host in ("rex.lab.test", "wrong.test")
        return [
            {
                "hostname": host,
                "host": "127.0.0.1",
                "port": port,
                "family": family,
                "proto": 0,
                "flags": 0,
            }
        ]

    async def close(self):
        pass


@asynccontextmanager
async def tls_fixture(tmp, socket, *, client_cert=True):
    cert, key = tmp / "cert.pem", tmp / "key.pem"
    await asyncio.to_thread(
        subprocess.run,
        [
            "openssl",
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-days",
            "1",
            "-subj",
            "/CN=rex.lab.test",
            "-addext",
            "subjectAltName=DNS:rex.lab.test",
            "-keyout",
            key,
            "-out",
            cert,
        ],
        check=True,
        stderr=subprocess.DEVNULL,
    )
    tls = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH, cafile=cert)
    tls.load_cert_chain(cert, key)
    if client_cert:
        tls.verify_mode = ssl.CERT_REQUIRED
    client = ssl.create_default_context(cafile=cert)
    client.load_cert_chain(cert, key)
    peers = set()

    async def proxy(reader, writer):
        upstream, unix = await asyncio.open_unix_connection(socket)
        peers.add(writer)
        try:
            await tunnel(reader, writer, upstream, unix)
        finally:
            peers.discard(writer)
            unix.close()
            writer.close()

    listener = await asyncio.start_server(proxy, "127.0.0.1", 0, ssl=tls)
    port = listener.sockets[0].getsockname()[1]
    factory = aiohttp.TCPConnector

    def connector(*, resolver):
        return factory(ssl=client, resolver=TestResolver())

    async with listener:
        with patch("aiohttp.TCPConnector", connector):
            yield f"https://rex.lab.test:{port}", peers
