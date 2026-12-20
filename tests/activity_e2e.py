"""Verify real Rex events with two Chromium clients and no REST snapshot fallback."""

import asyncio
import os
import secrets
import tempfile
import time
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from aiohttp.test_utils import TestServer
from playwright.async_api import async_playwright, expect

import server
from activity import WATCHERS
from machines import Machines
from probe import cli
from rexapi import TERM, Rex, attach


async def run(browser, app, path):
    pages = []
    fallback = []
    for width in (1280, 360):
        pg = await browser.new_page(viewport={"width": width, "height": 820})
        pg.on(
            "request",
            lambda req: (
                fallback.append(req.url)
                if req.url.endswith(("/sessions", "/overview"))
                else None
            ),
        )
        await pg.goto(server.origin)
        await pg.fill("#login input", next(iter(server.codes)))
        await pg.click("#login button")
        await pg.wait_for_selector("#local h3 .online", state="attached")
        pages.append(pg)
    watches = app.app[WATCHERS]
    watch = watches["local"]
    assert len(watch.listeners) == 2
    started = time.monotonic()
    sid = cli(
        path,
        "new",
        "events-" + secrets.token_hex(5),
        "--shell=none",
        "--",
        "sh",
        "-c",
        r"read -r line; printf '\033]7501;state=blocked:kind=permission:app=fixture:progress=37\033\\'; exec cat",
    )
    try:
        selector = f'#local button[data-session="{sid}"]'
        for pg in pages:
            await expect(pg.locator(selector)).to_have_count(1)
        print(
            "External creation visible in both browsers (ms)",
            round((time.monotonic() - started) * 1000),
        )
        await pages[0].click("#overviewOpen")
        async with Rex(path) as r:
            ref = await attach(r, sid)
            desktop = pages[0]
            await desktop.locator(selector).click(button="right")
            await desktop.locator("#contextActions [role=menuitem]").last.click()
            confirmation = desktop.get_by_role("alertdialog")
            await expect(confirmation).to_be_visible()
            label = "watch-" + secrets.token_hex(6)
            await r.call(
                "session.set_label",
                session_id=sid,
                label=label,
            )
            await expect(pages[1].locator(selector)).to_have_attribute(
                "data-label", label
            )
            await asyncio.sleep(0.4)
            await expect(confirmation).to_be_visible()
            await desktop.keyboard.press("Escape")
            for pg in pages:
                await expect(pg.locator(selector)).to_have_attribute(
                    "data-label", label
                )
            await asyncio.sleep(0.5)
            started = time.monotonic()
            await r.call(TERM + ".write", **ref, args={"data": "report\n"})
            for pg in pages:
                await expect(pg.locator(selector + " .activity")).to_have_class(
                    "activity blocked"
                )
            await expect(
                pages[0].locator(
                    f'#overviewlocal button[data-session="{sid}"] progress'
                )
            ).to_have_attribute("value", "37")
            print(
                "OSC status visible in both browsers (ms)",
                round((time.monotonic() - started) * 1000),
            )
        assert not fallback, fallback
    finally:
        cli(path, "kill", sid)
    for pg in pages:
        await expect(pg.locator(selector)).to_have_count(0)
        await pg.close()
    async with asyncio.timeout(5):
        while watches:
            await asyncio.sleep(0.05)
    assert not fallback and not watch.listeners
    print("Shared control, external deletion, no REST polling and final unsubscribe OK")


async def main():
    with tempfile.TemporaryDirectory() as tmp:
        path = os.environ.get("REX_TEST_SOCKET", Machines(server.config).socket)
        registry = Machines(
            {"local_socket": path, "ssh_targets": []}, Path(tmp) / "machines.json"
        )
        with redirect_stdout(None):
            app = TestServer(server.make_app([], registry=registry))
            await app.start_server()
        try:
            async with async_playwright() as p:
                browser = await p.chromium.launch()
                with patch.multiple(
                    server,
                    origin=str(app.make_url("/")).rstrip("/"),
                    secure=False,
                    cookie="rwp",
                ):
                    await run(browser, app, path)
                await browser.close()
        finally:
            await app.close()


if __name__ == "__main__":
    asyncio.run(main())
