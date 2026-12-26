"""Exercise password settings on loopback with a temporary state directory and no Rex."""

import asyncio
import secrets
import tempfile
from contextlib import asynccontextmanager, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from aiohttp.test_utils import TestServer
from playwright.async_api import async_playwright, expect

import server
from machines import Machines
from tests.ui import browser_env


@asynccontextmanager
async def instance(root):
    registry = Machines(
        {
            "ade_hosts": {"studio": {"socket": str(root / "absent.sock")}},
        },
        root / "machines.json",
    )
    with patch.multiple(
        server, sessions={}, codes={}, streams={}, secure=False, cookie="rwp"
    ):
        with redirect_stdout(None):
            app = TestServer(server.make_app(registry=registry), shutdown_timeout=1)
            await app.start_server()
        try:
            origin = str(app.make_url("/")).rstrip("/")
            with patch.object(server, "origin", origin):
                yield origin
        finally:
            await app.close()


async def sign_in(pg, credential):
    await pg.fill("#login input", credential)
    await pg.click("#login button")
    await expect(pg.locator("#machineOpen")).to_be_visible(timeout=15000)


async def exercise(browser, root):
    first, second = secrets.token_urlsafe(20), secrets.token_urlsafe(20)
    errors = []
    async with instance(root) as url:
        pg = await browser.new_page()
        pg.on("pageerror", lambda e: errors.append(str(e)))
        await pg.goto(url)
        await sign_in(pg, next(iter(server.codes)))
        await pg.click("#machineOpen")
        await pg.click("#passwordSettings summary")
        await expect(pg.locator("#passwordForm button")).to_have_text("Set password")
        await expect(pg.locator("#currentPassword")).to_be_hidden()
        await pg.fill("#newPassword", first)
        await pg.fill("#confirmPassword", second)
        await pg.click("#passwordForm button")
        await expect(pg.locator("#passwordForm output")).to_have_text(
            "Passwords do not match"
        )
        await pg.fill("#confirmPassword", first)
        await pg.click("#passwordForm button")
        await expect(pg.locator("#passwordForm output")).to_have_text(
            "Password saved", timeout=15000
        )
        assert not server.codes
        await pg.close()
    async with instance(root) as url:
        pg = await browser.new_page(viewport={"width": 360, "height": 800})
        pg.on("pageerror", lambda e: errors.append(str(e)))
        await pg.goto(url)
        await pg.select_option("#loginLanguage", "zh-CN")
        await sign_in(pg, first)
        await pg.click("#machineOpen")
        await pg.click("#securitySettings summary")
        await expect(pg.locator("#securitySettings summary")).to_have_text("安全")
        await pg.fill("#idleScreen", "481")
        assert not await pg.evaluate("idleForm.checkValidity()")
        await pg.fill("#idleScreen", "0")
        await pg.fill("#idleInput", "3")
        await pg.click("#idleForm button")
        await expect(pg.locator("#idleForm output")).to_have_text("配置已保存")
        assert await pg.locator(".settingsBody").evaluate(
            "el=>el.scrollWidth<=el.clientWidth+1"
        )
        await pg.click("#securitySettings summary")
        await pg.click("#passwordSettings summary")
        await expect(pg.locator("#passwordForm button")).to_have_text("修改密码")
        assert await pg.locator("#machines").evaluate(
            "el=>el.scrollWidth<=el.clientWidth+1"
        )
        await pg.fill("#currentPassword", first)
        await pg.fill("#newPassword", second)
        await pg.fill("#confirmPassword", second)
        await pg.click("#passwordForm button")
        await expect(pg.locator("#passwordForm output")).to_have_text(
            "密码已保存", timeout=15000
        )
        for field in ("currentPassword", "newPassword", "confirmPassword"):
            await expect(pg.locator("#" + field)).to_have_value("")
        await pg.evaluate("""addEventListener("beforeunload", () => {
            const input = document.querySelector("#login input");
            sessionStorage.earlySignIn = String(!input.disabled && !!input.offsetWidth);
        }, {once: true})""")
        async with pg.expect_navigation(wait_until="domcontentloaded"):
            await pg.click("#logout")
        assert await pg.evaluate("sessionStorage.earlySignIn") == "false"
        await pg.fill("#login input", first)
        await pg.click("#login button")
        await expect(pg.locator("#login p")).to_have_text(
            "密码或登录码无效", timeout=15000
        )
        await sign_in(pg, second)
        await expect(pg.locator("#idleScreen")).to_have_value("0")
        await expect(pg.locator("#idleInput")).to_have_value("3")
        assert await pg.evaluate(
            """async()=> (await fetch('/api/auth')).headers.get('X-Rex-Lock-Minutes')==="0" """
        )
        await pg.close()
    assert not errors, errors
    print(
        "One-time sign-in, password setup, persistence across restart, mobile change, old password rejection and login OK"
    )


async def main():
    with tempfile.TemporaryDirectory() as directory:
        async with async_playwright() as p:
            browser = await p.chromium.launch(env=browser_env())
            await exercise(browser, Path(directory))
            await browser.close()


if __name__ == "__main__":
    asyncio.run(main())
