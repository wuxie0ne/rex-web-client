"""Verify real Rex events with two Chromium clients and no REST snapshot fallback."""

import asyncio
import os
import secrets
import shutil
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
from tests.https_live_test import browser_env


async def session_sidebar(pages, path, other):
    # A disposable foreground process sets the same OSC title as Codex.
    with tempfile.TemporaryDirectory() as tmp:
        tool = shutil.copy("/bin/sh", Path(tmp) / "codex")
        sid = cli(
            path,
            "new",
            "order-" + secrets.token_hex(5),
            "--shell=none",
            "--",
            tool,
            "-c",
            r"printf '\033]0;⠏ Fix session order\007'; read line; "
            r"printf '\033]0;⠋ Review changes\007'; read line; exec cat",
        )
        try:
            desktop, mobile = pages
            row = f'#local button[data-session="{sid}"]'
            peer = f'#local button[data-session="{other}"]'
            for pg in pages:
                await expect(pg.locator(row + " b")).to_have_text("Fix session order")
                await expect(pg.locator(row + " small")).to_contain_text("order-")
            async with Rex(path) as r:
                ref = await attach(r, sid)
                await r.call(TERM + ".write", **ref, args={"data": "next\n"})
                await expect(desktop.locator(row + " b")).to_have_text("Review changes")
                await desktop.fill("#search", "Review changes")
                await expect(desktop.locator(row)).to_be_visible()
                await expect(desktop.locator(peer)).to_be_hidden()
                await desktop.fill("#search", "")
                order = f"{row}, {peer}"
                first, second = await desktop.locator(order).evaluate_all(
                    "els => els.map(el => el.dataset.session)"
                )
                a, b = (row, peer) if first == sid else (peer, row)
                await desktop.locator(b).drag_to(
                    desktop.locator(a), target_position={"x": 30, "y": 4}
                )
                for pg in pages:
                    await expect(pg.locator(order).first).to_have_attribute(
                        "data-session", second
                    )
                await mobile.reload()
                await expect(mobile.locator(order)).to_have_count(2)
                await expect(mobile.locator(order).first).to_have_attribute(
                    "data-session", second
                )
                await mobile.locator(b).locator("..").locator(".more").click()
                await expect(
                    mobile.get_by_role("menuitem", name="Move down")
                ).to_have_count(0)
                await expect(
                    mobile.get_by_role("menuitem", name="Move to workspace")
                ).to_have_count(0)
                await expect(mobile.locator(b)).to_have_attribute("draggable", "false")
                await mobile.keyboard.press("Escape")
                await desktop.locator(b).locator("..").locator(".more").click()
                await desktop.get_by_role("menuitem", name="Move down").click()
                for pg in pages:
                    await expect(pg.locator(order).first).to_have_attribute(
                        "data-session", first
                    )
                await desktop.evaluate('document.body.dataset.placement = "top"')
                await desktop.locator(b).drag_to(
                    desktop.locator(a), target_position={"x": 6, "y": 20}
                )
                await expect(mobile.locator(order).first).to_have_attribute(
                    "data-session", second
                )
                await desktop.evaluate('document.body.dataset.placement = "left"')
                await r.call(TERM + ".write", **ref, args={"data": "end\n"})
                await expect(desktop.locator(row + " b")).not_to_have_text(
                    "Review changes"
                )
            print("Live titles, search, desktop ordering and phone updates OK")
        finally:
            cli(path, "kill", sid)


async def run(browser, app, path):
    pages = []
    fallback = []
    for width in (1280, 360):
        pg = await browser.new_page(viewport={"width": width, "height": 820})
        pg.on(
            "request",
            lambda req: (
                fallback.append(req.url)
                if req.method == "GET" and req.url.endswith(("/sessions", "/overview"))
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
        await session_sidebar(pages, path, sid)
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
                browser = await p.chromium.launch(env=browser_env())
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
