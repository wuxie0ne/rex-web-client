"""Add a TLS host in Settings, work on it and disconnect without ending its shell."""

import asyncio
import tempfile
from pathlib import Path

from playwright.async_api import async_playwright, expect

from ade.remote import admin
from machines import Machines
from tests.ade_fixture import host_at
from tests.ade_host_e2e import command
from tests.hc_fixture import isolated_hc
from tests.https_e2e import tls_fixture
from tests.isolated import workspace
from tests.ui import (
    browser_env,
    draft,
    palette,
    part,
    ready,
    session_button,
    sign_in,
    until,
)


async def enter(pg, invitation):
    await pg.locator("#pairUrl").evaluate(
        """(input, text) => {
          const clipboardData = new DataTransfer();
          clipboardData.setData("text/plain", text);
          input.dispatchEvent(new ClipboardEvent("paste", {clipboardData, bubbles:true, cancelable:true}));
        }""",
        invitation,
    )
    await expect(pg.locator("#pairLabel")).to_be_focused()
    await pg.locator("#pairLabel").fill("Build")
    await pg.keyboard.press("Enter")


async def rejected(pg, token, card, h, sid):
    # Rotate only the disposable gateway credential so it can be fixed in
    # place. Actual remote revocation is covered by the private TLS API test.
    saved = token.read_bytes()
    await part(pg, "draftOpen").click()
    await draft(pg).locator("textarea").fill("unsent")
    token.write_text("x" * 43)
    recovery = pg.locator('article.focused .paneRecovery[data-state="credentials"]')
    try:
        await pg.evaluate("active.socket.close()")
        await expect(recovery).to_be_visible()
        await expect(pg.locator("#login")).to_be_hidden()
        await expect(pg.locator("#hosts > [data-host=studio] .online")).to_be_visible()
        await expect(pg.locator(f"#hosts > [data-host={h}]")).to_contain_text(
            "Credentials rejected"
        )
        await expect(part(pg, "screen").locator("canvas").first).to_be_visible()
        await recovery.locator(".recoveryDraft").click()
        await expect(pg.locator(".recoveryPreview textarea")).to_have_value("unsent")
        await pg.keyboard.press("Escape")
        await recovery.locator(".recoveryRetry").click()
        check = card.locator(".hostCheck")
        await expect(check).to_be_focused()
        await expect(card.locator(".credentialHint")).to_contain_text(
            "save your drafts"
        )
        await check.click()
        await expect(card.locator("output")).to_contain_text("rejected")
        await pg.evaluate('window.dispatchEvent(new Event("online"))')
        assert await pg.evaluate("!active.socket && !active.term && !active.owner")
    finally:
        token.write_bytes(saved)
    await check.click()
    await expect(card.locator(".credentialHint")).to_be_hidden()
    await pg.click("#machineClose")
    await ready(pg, sid, True)
    await expect(session_button(pg, sid, h)).to_be_visible()
    await until(pg, "id => agentStore.hosts.get(id)?.online", h)


async def exercise(browser, registry, root, url):
    errors = []
    async with (
        await browser.new_page(viewport={"width": 1320, "height": 850}) as pg,
        await browser.new_page(
            viewport={"width": 360, "height": 780}, has_touch=True, is_mobile=True
        ) as phone,
    ):
        for page in (pg, phone):
            page.on("pageerror", errors.append)
            page.set_default_timeout(8000)
        await sign_in(pg, "en")
        await expect(pg.locator("#hosts > [data-host=studio]")).to_be_visible()
        await palette(pg, ">pair tailscale")
        await expect(pg.locator("#pairUrl")).to_be_focused()
        await expect(pg.locator("#pairSubmit")).to_be_disabled()
        await pg.fill("#pairUrl", url)
        await pg.fill("#pairCode", "BBBB-BBBB-BBBB-BBBB")
        await pg.keyboard.press("Escape")
        await expect(pg.locator("#pairCode")).to_have_value("")
        await expect(pg.locator("#pairOpen")).to_be_focused()
        await pg.get_by_role("button", name="Add ADE host").click()
        code = (await admin({}, root / "remote", {"origin": url}))["code"]
        wrong = ("B" if code[0] == "A" else "A") + code[1:]
        await enter(pg, url + " " + wrong)
        await expect(pg.locator("#pairResult")).to_contain_text("do not match")
        await expect(pg.locator("#pairCode")).to_be_focused()
        await expect(pg.locator("#pairCode")).to_have_value("")
        await enter(pg, url + " " + code + "\n")
        await expect(pg.locator("#pairDialog")).to_be_hidden()
        await expect(pg.locator("#machineNotice")).to_contain_text("Host added")
        h = list(registry.ade)[-1]
        assert h != "studio"
        card = pg.locator(f".machineCard[data-host={h}]")
        await expect(card.locator("code")).to_have_text(url)
        await expect(card.get_by_role("button", name="New terminal")).to_be_focused()
        await expect(pg.locator(f"#hosts > [data-host={h}] .online")).to_be_visible()
        assert await pg.evaluate(
            """code=> !JSON.stringify([fleet,localStorage,sessionStorage]).includes(code)""",
            code,
        )
        await pg.keyboard.press("Enter")
        await until(pg, "host => current?.host===host && active?.owner==='self'", h)
        sid = await pg.evaluate("current.session_id")
        marker = root / "marker"
        await command(pg, f"printf x >>{marker}")
        async with asyncio.timeout(5):
            while not marker.exists():
                await asyncio.sleep(0.025)
        await rejected(pg, Path(registry.ade[h].token_file), card, h, sid)
        await pg.reload()
        await ready(pg, sid, True)
        assert marker.read_text() == "x"

        await sign_in(phone, "zh-CN")
        await ready(phone, sid, True)
        await phone.evaluate('document.getElementById("machineOpen").click()')
        await phone.get_by_role("button", name="添加 ADE 主机").tap()
        await expect(phone.locator("#pairCode")).to_have_accessible_name("一次性配对码")
        assert await phone.locator("#pairForm").evaluate(
            "el => el.scrollWidth <= el.clientWidth + 1"
        )
        for selector in ("#pairSubmit", "#pairCopy", "#pairCode"):
            assert (await phone.locator(selector).bounding_box())["height"] >= 44
        await phone.tap("#pairCancel")
        phone_card = phone.locator(f".machineCard[data-host={h}]")
        await phone_card.get_by_role("button", name="停用").tap()
        await expect(phone_card.get_by_role("button", name="启用")).to_be_enabled()
        await expect(session_button(pg, sid, h)).to_have_count(0)
        assert not registry.available(h)
        await phone_card.get_by_role("button", name="启用").tap()
        await expect(phone_card.get_by_role("button", name="停用")).to_be_enabled()
        await pg.click("#refresh")
        await expect(session_button(pg, sid, h)).to_be_visible()
        await session_button(pg, sid, h).click()
        await ready(pg, sid, False)
        endpoint = registry.ade[h]
        assert len((await endpoint.request("terminals"))["terminals"]) == 1
        await phone_card.get_by_role("button", name="移除").tap()
        await phone.locator(".confirmation .danger").tap()
        await expect(phone_card).to_have_count(0)
        await expect(phone.locator("#machineNotice")).to_contain_text(
            "已移除主机并撤销"
        )
        assert not Path(endpoint.token_file).exists()
        assert marker.read_text() == "x"
        assert not errors, errors


async def main():
    with tempfile.TemporaryDirectory(prefix="pair-", dir="/tmp") as tmp:
        root = Path(tmp)
        async with (
            isolated_hc() as left,
            isolated_hc() as right,
            host_at(root / "local", left) as studio,
            host_at(root / "remote", right, remote=True),
            tls_fixture(root, root / "remote/remote.sock") as (url, _),
        ):
            registry = Machines(
                {
                    "rex_local": False,
                    "ade_hosts": {"studio": {"label": "Studio", "socket": str(studio)}},
                    "ade_pair_targets": [url],
                },
                root / "web/machines.json",
                allow_pairing=True,
            )
            async with (
                workspace(registry),
                async_playwright() as p,
                await p.chromium.launch(env=browser_env()) as browser,
            ):
                await exercise(browser, registry, root, url)
    print(
        "ADE pairing, HTTPS and WSS, desktop and phone, disable, resume and remove OK"
    )


if __name__ == "__main__":
    asyncio.run(main())
