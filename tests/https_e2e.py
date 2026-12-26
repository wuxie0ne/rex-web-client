import asyncio
import ssl
import subprocess
from contextlib import asynccontextmanager

from tests.host_proxy import tunnel


@asynccontextmanager
async def tls_fixture(tmp, socket):
    cert, key = tmp / "cert.pem", tmp / "key.pem"
    await asyncio.to_thread(
        subprocess.run,
        [
            "openssl",
            "req",
            "-x509",
            "-newkey",
            "ec",
            "-pkeyopt",
            "ec_paramgen_curve:prime256v1",
            "-nodes",
            "-days",
            "1",
            "-subj",
            "/CN=portico.lab.test",
            "-addext",
            "subjectAltName=DNS:portico.lab.test",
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
    async with listener:
        yield f"https://portico.lab.test:{port}", peers
