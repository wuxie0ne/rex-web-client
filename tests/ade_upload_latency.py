"""Measure browser uploads to a private ADE host over a delayed TLS link."""

import asyncio
import secrets
import tempfile
import time
from pathlib import Path

from playwright.async_api import async_playwright

from ade.settings import read_token
from machines import Machines
from tests.ade_fixture import host_at
from tests.ade_weak_link import Link
from tests.hc_fixture import isolated_hc
from tests.https_e2e import tls_fixture
from tests.isolated import workspace
from tests.ui import browser_env, sign_in, until


async def upload(page, path):
    start = time.perf_counter()
    cpu = time.process_time()
    result = await page.evaluate(
        """path => new Promise(resolve => {
        const chunks = Array.from({length:40}, (_,i) => new Uint8Array(262144).fill(i));
        transfers.enqueue("studio", path, new File(chunks, "data"), false, resolve);
    })""",
        str(path),
    )
    elapsed = time.perf_counter() - start
    cpu = time.process_time() - cpu
    assert result == "上传完成"
    assert path.read_bytes() == b"".join(bytes([i]) * 262144 for i in range(40))
    print(f"10 MiB: {elapsed:.3f} s, {10 / elapsed:.2f} MiB/s, Python CPU {cpu:.3f} s")


async def main():
    with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
        root = Path(tmp)
        token = root / "token"
        token.write_text(secrets.token_urlsafe(32))
        token.chmod(0o600)
        async with (
            isolated_hc() as hc,
            host_at(root, hc, token=read_token(token)) as socket,
            tls_fixture(root, socket) as (url, _),
            await asyncio.start_server(Link(url).proxy, "127.0.0.1", 0) as gate,
        ):
            host = {
                "url": f"https://rex.lab.test:{gate.sockets[0].getsockname()[1]}",
                "token_file": str(token),
            }
            config = {"rex_local": False, "ade_hosts": {"studio": host}}
            async with (
                workspace(Machines(config, root / "machines.json")),
                async_playwright() as p,
                await p.chromium.launch(env=browser_env()) as browser,
                await browser.new_page() as page,
            ):
                await sign_in(page, "en")
                await until(page, 'layoutReady && machine("studio")?.available')
                for i in range(2):
                    await upload(page, root / f"file{i}")


if __name__ == "__main__":
    asyncio.run(asyncio.wait_for(main(), 60))
