"""Verify read-only reference capture and host responses in a private browser."""

import asyncio
import hashlib
import sys
import uuid

from playwright.async_api import async_playwright

from ade.endpoint import Endpoint
from tests.git_fixture import git
from tests.resources_e2e import PNG, environment
from tests.ui import browser_env

OUTPUT = r"""
import os, select, signal, tty
tty.setraw(0)
def resized(*_):
    open("resize", "w").close()
signal.signal(signal.SIGWINCH, resized)
os.write(1, "".join(f"item-{i:04d}\r\n" for i in range(2300)).encode())
open("ready", "w").close()
while not os.path.exists("finish"):
    if select.select([0], [], [], 0.02)[0] and os.read(0, 128):
        open("input", "w").close()
"""


async def reject(pg, source, expected):
    message = await pg.evaluate(
        """async source => {
            try { await referenceReader.read(source); }
            catch (error) { return error.message; }
        }""",
        source,
    )
    assert message == expected, message


async def capture(pg, work):
    endpoint = Endpoint.from_config({"socket": str(work / "host.sock")})
    terminal = await endpoint.request(
        "terminals",
        {
            "action": "create",
            "key": str(uuid.uuid4()),
            "argv": [sys.executable, "-I", "-c", OUTPUT],
            "cwd": str(work),
        },
    )
    source = {
        "kind": "terminal",
        "host": "studio",
        "session_id": "term:" + terminal["id"],
        "block_id": terminal["id"],
    }
    async with asyncio.timeout(5):
        while not (work / "ready").exists():
            await asyncio.sleep(0.01)

    async def sample(lines):
        text = "\n".join(f"item-{i:04d}" for i in range(2300 - lines, 2300))
        result = await pg.evaluate("source => referenceReader.read(source)", source)
        assert result == {
            "source": source,
            "text": text,
            "digest": hashlib.sha256(text.encode()).hexdigest(),
            "format": "screen",
            "partial": True,
        }

    # The live sample must never scroll the PTY. An exited one can safely
    # use the host's retained history, still capped to 60 reference lines.
    await sample(min(terminal["rows"], 60))
    (work / "finish").touch()
    async with asyncio.timeout(5):
        while (await endpoint.request("terminals"))["terminals"][0]["live"]:
            await asyncio.sleep(0.02)
    await sample(60)
    await reject(
        pg, {**source, "block_id": str(uuid.uuid4())}, "Invalid reference source."
    )


async def mismatches(pg, root):
    base = git(root, "rev-parse", "HEAD")
    source = {
        "kind": "diff",
        "host": "studio",
        "path": str(root),
        "file": "app.py",
        "base": base,
    }
    legacy = {
        "repo": True,
        "root": str(root),
        "file": "app.py",
        "diff": "unverified",
        "truncated": False,
    }
    changed = "The reference source changed. Select it again."
    await pg.route(
        "**/files/git-diff?*",
        lambda route: route.fulfill(json={**legacy, "base": base}),
        times=1,
    )
    await reject(pg, dict(source, head="d" * 40), changed)
    for update in (
        {},
        {"base": "0" * 40},
        {"base": base, "head": "d" * 40},
        {"base": base, "file": "other.py"},
        {"base": base, "root": str(root.parent)},
    ):
        await pg.route(
            "**/files/git-diff?*",
            lambda route, _request, data=legacy | update: route.fulfill(json=data),
            times=1,
        )
        await reject(
            pg,
            source,
            changed
            if update
            else "The host did not report the Git base. Upgrade that host and try again.",
        )

    image = {"kind": "file", "host": "studio", "path": str(root / "image.png")}
    # The file changed format between preview and download without changing size.
    await pg.route(
        "**/files/download?*",
        lambda route: route.fulfill(body=bytes(len(PNG))),
        times=1,
    )
    await reject(pg, image, changed)
    # A valid PNG signature alone does not guarantee a displayable image.
    await pg.route(
        "**/files/download?*",
        lambda route: route.fulfill(body=PNG[:8] + bytes(len(PNG) - 8)),
        times=1,
    )
    await reject(pg, image, "Image changed or unavailable. Refresh to retry.")
    await reject(
        pg,
        {**image, "path": str(root / "large.png")},
        "This reference is too large to preview.",
    )
    await pg.route(
        "**/files/preview?*",
        lambda route: route.fulfill(status=403, body="private host detail"),
        times=1,
    )
    await reject(pg, image, "You do not have permission to read this reference.")
    assert (
        await pg.evaluate(
            """async source => {
            const original = fleet.hosts;
            const read = referenceReader.read(source);
            fleet.hosts = original.map(host => ({...host, address: "replaced"}));
            try { await read; }
            catch (error) { return error.message; }
            finally { fleet.hosts = original; }
        }""",
            image,
        )
        == changed
    )
    assert await pg.evaluate(
        """async source => {
            const controller = new AbortController();
            const read = referenceReader.read(source, controller.signal);
            controller.abort();
            try { await read; }
            catch (error) { return error.name === "AbortError"; }
        }""",
        image,
    )


async def main():
    async with (
        async_playwright() as p,
        await p.chromium.launch(env=browser_env()) as browser,
        environment(browser) as (pg, root),
    ):
        await capture(pg, root.parent)
        await mismatches(pg, root)
        assert not (root.parent / "input").exists()
        assert not (root.parent / "resize").exists()
    print("Reference capture, source mismatches, permissions and cancellation OK")


if __name__ == "__main__":
    asyncio.run(main())
