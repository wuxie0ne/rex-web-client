"""Add a TLS host in Settings, work on it and disconnect without ending its shell."""

import argparse
import asyncio
import json
import tempfile
from pathlib import Path

from playwright.async_api import async_playwright, expect

from tests.ade_fixture import admin, host_at
from tests.ade_host_e2e import command
from tests.gateway import BINARY, workspace
from tests.hc_fixture import isolated_hc
from tests.https_e2e import tls_fixture
from tests.isolated import terminals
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
        await expect(card.locator(".credentialHint")).to_contain_text("Pair again")
        await check.click()
        await expect(card.locator("output")).to_contain_text("rejected")
        await pg.evaluate('window.dispatchEvent(new Event("online"))')
        assert await pg.evaluate("!active.socket && !active.term && !active.owner")
    finally:
        token.write_bytes(saved)
    await check.click()
    await expect(card.locator(".credentialHint")).to_be_hidden()
    await pg.click("#machineClose")
    await ready(pg, sid, False)
    await expect(session_button(pg, sid, h)).to_be_visible()
    await until(pg, "id => agentStore.hosts.get(id)?.online", h)


async def exercise(browser, root, url, *, desktop_only):
    errors = []
    options = (
        {}
        if desktop_only
        else {
            "viewport": {"width": 360, "height": 780},
            "has_touch": True,
            "is_mobile": True,
        }
    )
    async with (
        await browser.new_page(viewport={"width": 1320, "height": 850}) as pg,
        await browser.new_page(**options) as manager,
    ):
        for page in (pg, manager):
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

        async def proxy_error(route):
            await route.fulfill(
                status=502,
                content_type="text/html",
                body="<!DOCTYPE html><title>proxy-internal</title>",
            )

        await pg.route("**/api/machines", proxy_error, times=1)
        await enter(pg, url + " BBBB-BBBB-BBBB-BBBB")
        result = pg.locator("#pairResult")
        await expect(result).to_contain_text("Pairing is unconfirmed")
        await expect(result).to_contain_text("HTTP 502")
        await expect(result).not_to_contain_text("proxy-internal")
        await expect(pg.locator("#pairCode")).to_have_value("")
        code = (await admin({}, root / "remote", {"origin": url}))["code"]
        wrong = ("B" if code[0] == "A" else "A") + code[1:]
        await enter(pg, url + " " + wrong)
        await expect(pg.locator("#pairResult")).to_contain_text("do not match")
        await expect(pg.locator("#pairCode")).to_be_focused()
        await expect(pg.locator("#pairCode")).to_have_value("")
        await enter(pg, url + " " + code + "\n")
        await expect(pg.locator("#pairDialog")).to_be_hidden()
        await expect(pg.locator("#machineNotice")).to_contain_text("Host added")
        h = await pg.evaluate("fleet.hosts.find(host => host.id !== 'studio').id")

        def saved_host():
            return json.loads((root / "web/machines.json").read_text())[h]

        def token_path():
            return root / "web/paired" / (saved_host().get("key_id", h) + ".key")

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
        await rejected(pg, token_path(), card, h, sid)
        await pg.reload()
        await ready(pg, sid, False)
        assert marker.read_text() == "x"

        await sign_in(manager, "zh-CN")
        # A second page starts with its own desktop or phone default.
        await ready(manager, sid, not desktop_only)
        await manager.evaluate('document.getElementById("machineOpen").click()')
        if not desktop_only:
            await manager.get_by_role("button", name="添加 ADE 主机").tap()
            await expect(manager.locator("#pairCode")).to_have_accessible_name(
                "一次性配对码"
            )
            assert await manager.locator("#pairForm").evaluate(
                "el => el.scrollWidth <= el.clientWidth + 1"
            )
            for selector in ("#pairSubmit", "#pairCopy", "#pairCode"):
                assert (await manager.locator(selector).bounding_box())["height"] >= 44
            await manager.tap("#pairCancel")

        async def activate(button):
            if desktop_only:
                await button.click()
            else:
                await button.tap()

        await part(pg, "draftOpen").click()
        await draft(pg).locator("textarea").fill("keep this draft")
        files = draft(pg).locator(".draftFiles")
        await files.set_input_files(
            {"name": "note.txt", "mimeType": "text/plain", "buffer": b"unsent"}
        )
        await expect(draft(pg).locator(".draftItems button")).to_have_count(1)
        controls = manager.locator(f".machineCard[data-host={h}]")
        await activate(controls.locator(".hostCheck"))
        await expect(controls.locator("output")).to_contain_text("GiB")
        assert await controls.evaluate("el => el.scrollWidth <= el.clientWidth + 1")
        key = token_path()
        await activate(controls.get_by_role("button", name="重新配对"))
        await expect(manager.locator("#pairUrl")).to_have_value(url)
        code = (await admin({}, root / "remote", {"origin": url}))["code"]
        await manager.fill("#pairCode", code)
        await activate(manager.locator("#pairSubmit"))
        await expect(manager.locator("#machineNotice")).to_contain_text("已更新配对")
        assert token_path() != key and not key.exists()
        await ready(pg, sid, False)
        await expect(draft(pg).locator("textarea")).to_have_value("keep this draft")
        disable = controls.get_by_role("button", name="停用")
        enable = controls.get_by_role("button", name="启用")
        await activate(disable)
        await expect(enable).to_be_enabled()
        await expect(session_button(pg, sid, h)).to_have_count(0)
        assert saved_host()["enabled"] is False
        await until(pg, "id => !machine(id).enabled && !active.socket", h)
        await activate(enable)
        await expect(disable).to_be_enabled()
        await pg.locator("#terminalHome").click(button="right")
        await pg.get_by_role("menuitem", name="Refresh sessions").click()
        await expect(session_button(pg, sid, h)).to_be_visible()
        assert await pg.evaluate("!active.target && !active.socket")
        await session_button(pg, sid, h).click()
        await ready(pg, sid, False)
        await part(pg, "draftOpen").click()
        await expect(draft(pg).locator("textarea")).to_have_value("keep this draft")
        await expect(draft(pg).locator(".draftItems button")).to_have_text("note.txt")
        assert await pg.evaluate("active.draft.read().files[0].text()") == "unsent"
        current_key = token_path()
        assert len(await terminals(root / "remote/host.sock")) == 1
        await activate(controls.get_by_role("button", name="移除"))
        await activate(manager.locator(".confirmation .danger"))
        await expect(controls).to_have_count(0)
        await expect(manager.locator("#machineNotice")).to_contain_text(
            "已移除主机并撤销"
        )
        await until(pg, "id => !machine(id) && !active.socket", h)
        assert await pg.evaluate("!active.draft.hasDraft() && !detachedDrafts.length")
        assert not current_key.exists()
        assert marker.read_text() == "x"
        assert not errors, errors


async def main(*, desktop_only=False):
    with tempfile.TemporaryDirectory(prefix="pair-", dir="/tmp") as tmp:
        root = Path(tmp)
        async with (
            isolated_hc() as left,
            isolated_hc() as right,
            host_at(root / "local", left) as studio,
            host_at(root / "remote", right, remote=True),
            tls_fixture(
                root, root / "remote/remote.sock", client_cert=BINARY == "python"
            ) as (url, _),
        ):
            config = {
                "ade_hosts": {"studio": {"label": "Studio", "socket": str(studio)}},
                "ade_pair_targets": [url],
            }
            async with (
                workspace(root / "web", config, ca=root / "cert.pem"),
                async_playwright() as p,
                await p.chromium.launch(env=browser_env()) as browser,
            ):
                await exercise(browser, root, url, desktop_only=desktop_only)
    print("ADE pairing, HTTPS and WSS, draft recovery, disable, resume and remove OK")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--desktop-only", action="store_true")
    asyncio.run(main(desktop_only=parser.parse_args().desktop_only))
