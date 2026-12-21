"""Fresh local-only install plus a disposable session on a trusted SSH target."""

import asyncio
import os
import secrets
import tempfile
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from aiohttp.test_utils import TestServer
from playwright.async_api import async_playwright, expect

import server
from machines import Forward, Machines
from probe import cli
from tests.e2e import until

ALIAS = os.environ.get("REX_TEST_SSH") or server.config.get("legacy_tunnel")


async def run(browser, state, sid):
    registry = Machines({"ssh_targets": [ALIAS]}, state)
    registry.socket = os.environ.get("REX_TEST_SOCKET", registry.socket)
    with redirect_stdout(None):
        app = TestServer(server.make_app([], registry=registry))
        await app.start_server()
    url = str(app.make_url("/")).rstrip("/")
    try:
        with (
            patch.object(server, "origin", url),
            patch.object(server, "secure", False),
            patch.object(server, "cookie", "rwp"),
        ):

            async def login(width):
                pg = await browser.new_page(viewport={"width": width, "height": 820})
                pg.set_default_timeout(10000)
                pg.on("pageerror", lambda e: print("browser error", e))
                await pg.goto(url)
                await pg.select_option("#loginLanguage", "zh-CN")
                await pg.fill("form input", next(iter(server.codes)))
                await pg.click("form button")
                await pg.wait_for_selector("#local h3")
                return pg

            pg = await login(1200)
            await pg.click("#machineOpen")
            await pg.select_option("#transport", "ssh")
            await expect(pg.locator("#sshTarget")).to_have_value(ALIAS)
            await pg.click("#machineCheck")
            await expect(pg.locator("#checkResult")).to_contain_text(
                "API 31", timeout=22000
            )
            await pg.fill("#machineLabel", "演示机")
            await pg.click("#machineAdd")
            card = pg.locator(".machineCard").filter(has_text=ALIAS)
            h = await card.get_attribute("data-host")
            await card.scroll_into_view_if_needed()
            before = await card.bounding_box()
            await card.get_by_text("改名").click()
            assert await card.bounding_box() == before
            await card.locator("input").fill("测试开发机")
            await card.get_by_role("button", name="保存名称").click()
            await expect(card).to_contain_text("测试开发机")
            assert Machines(registry.config, state).rows[h]["label"] == "测试开发机"
            await pg.reload()
            target = f'#{h} button[data-session="{sid}"]'
            await pg.click(target)
            await expect(pg.locator("#status")).to_have_text("可输入")
            await pg.keyboard.press("x")
            await until(
                pg, "term.buffer.active.getLine(0).translateToString(true)==='x'"
            )
            assert not await pg.locator("#filesDialog").is_visible()
            await pg.click("#filesButton")
            await expect(pg.locator("#fileHost")).to_have_value(h)
            await expect(pg.locator("#target")).to_have_value("/tmp", timeout=15000)
            await pg.fill("#target", "/etc/hosts")
            await pg.press("#target", "Enter")
            await expect(pg.locator("#fileName")).to_have_text(
                "/etc/hosts", timeout=15000
            )
            await pg.click("#hideReader")
            await pg.click("#followFolder")
            await expect(pg.locator("#target")).to_have_value("/tmp")
            await pg.click("#filesClose")
            generation = await pg.evaluate("generation")
            proc = registry.forwards[h].proc
            proc.terminate()
            await proc.wait()
            await until(
                pg,
                "g=>generation>g && term && term.options.disableStdin && term.buffer.active.getLine(0).translateToString(true)==='x'",
                generation,
            )
            await pg.wait_for_selector("#access")
            assert registry.forwards[h].proc is not proc
            print("Interrupted SSH transport reopens original pane read-only")
            if os.environ.get("REX_UI_CAPTURE"):
                await pg.click("#machineOpen")
                await pg.locator(f'[data-host="{h}"]').wait_for()
                await pg.screenshot(path=os.environ["REX_UI_CAPTURE"] + "/desktop.png")
                await pg.click("#machineClose")
            await pg.click("#overviewOpen")
            await expect(pg.locator(f"#overview{h}")).to_contain_text("测试开发机")
            await pg.click("#overviewClose")
            await expect(pg.locator("#inputGuard")).to_be_visible()
            await pg.evaluate("term.focus()")
            await pg.keyboard.type("blocked")
            await expect(pg.locator("#pasteStatus")).to_contain_text("开启输入")
            await pg.click("#unlock")
            await expect(pg.locator("#inputGuard")).to_be_hidden()
            await pg.keyboard.press("z")
            await until(
                pg, "term.buffer.active.getLine(0).translateToString(true)==='xz'"
            )
            print(
                "Add, verify, rename, reload, actual C echo, overview, read-only return OK"
            )
            mobile = await login(360)
            await mobile.click("#machineOpen")
            mcard = mobile.locator(f'[data-host="{h}"]')
            await mcard.wait_for()
            await mobile.click("#addMachine summary")
            assert await mobile.locator("#machines").evaluate(
                "el=>el.scrollWidth<=el.clientWidth && document.documentElement.scrollWidth<=innerWidth"
            )
            if os.environ.get("REX_UI_CAPTURE"):
                await mobile.screenshot(
                    path=os.environ["REX_UI_CAPTURE"] + "/mobile.png"
                )
            forward = registry.forwards[h]
            pid = forward.proc
            path = forward.socket
            await mcard.get_by_text("停用").click()
            await expect(pg.locator("#status")).to_contain_text("已停用")
            await expect(mcard.get_by_text("启用", exact=True)).to_be_visible()
            assert pid.returncode is not None and not path.exists()
            assert (await pg.request.get(url + f"/api/{h}/sessions")).status == 404
            await expect(pg.locator("#local h3")).to_contain_text("在线")
            await mcard.get_by_text("启用", exact=True).click()
            await mobile.click("#machineClose")
            await mobile.click(target)
            await until(
                mobile,
                "term && term.buffer.active.getLine(0).translateToString(true)==='xz'",
            )
            await mobile.click("article.focused .phoneBack")
            await mobile.click("#machineOpen")
            await expect(mobile.locator("#machineNotice")).to_be_empty()
            await mcard.scroll_into_view_if_needed()
            before = await mcard.bounding_box()
            await mcard.get_by_text("移除", exact=True).click()
            assert await mcard.bounding_box() == before
            await mcard.get_by_text("确认移除").click()
            await expect(mcard).to_have_count(0)
            assert h not in Machines(registry.config, state).rows
            await expect(mobile.locator("#status")).to_contain_text("移除")
            print(
                "360px, cross-device disable, socket reclamation, local isolation, reconnect and remove OK"
            )
    finally:
        await app.close()


async def main():
    if not ALIAS:
        raise SystemExit("Set REX_TEST_SSH to a trusted SSH alias")
    forward = Forward(ALIAS)
    try:
        path = await forward.path()
        sid = cli(
            path,
            "new",
            "machine-check-" + secrets.token_hex(4),
            "--shell=none",
            "--",
            "/bin/sh",
            "-c",
            "cd /tmp && exec cat",
        )
        try:
            async with async_playwright() as p:
                browser = await p.chromium.launch()
                with tempfile.TemporaryDirectory() as root:
                    await run(browser, Path(root) / "machines.json", sid)
                await browser.close()
        finally:
            cli(path, "kill", sid)
    finally:
        await forward.close()


if __name__ == "__main__":
    asyncio.run(main())
