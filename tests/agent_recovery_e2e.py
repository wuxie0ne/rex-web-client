"""Select program history explicitly, then continue an isolated ACP conversation."""

import asyncio
import sys
from pathlib import Path

from playwright.async_api import async_playwright, expect

from tests.ade_fixture import web_ade
from tests.agents_e2e import AGENTS, chat, send
from tests.ui import browser_env, delayed, sign_in


def profiles():
    adapter = [
        sys.executable,
        "-I",
        str(Path(__file__).with_name("fake_acp_history.py")),
    ]
    return {
        "Saved": [*adapter, "count"],
        "Unsupported": [*adapter, "no-load"],
        "Empty": [*adapter, "empty"],
        "Slow": [*adapter, "hang"],
    }


async def desktop(pg, root):
    await sign_in(pg, "en")
    await pg.locator(".agentAdd").click()
    dialog = pg.locator(".agentDialog")
    cwd = dialog.get_by_label("Working directory")
    profile = dialog.get_by_label("Profile")
    find = dialog.get_by_role("button", name="Find conversations")
    restore = dialog.get_by_role("button", name="Restore conversation")
    saved = dialog.get_by_role("radio", name="Saved review")
    await dialog.get_by_role("button", name="From history").press("Enter")
    await expect(cwd).to_be_focused()
    await expect(find).to_be_disabled()
    await profile.select_option("Saved")
    await cwd.fill(str(root))
    await expect(dialog).to_contain_text("other clients")
    assert not (root / "calls").exists()
    await cwd.press("Enter")
    await expect(saved).to_be_focused()
    await expect(saved).not_to_be_checked()
    await expect(restore).to_be_disabled()
    await expect(dialog).not_to_contain_text("private-")
    await dialog.get_by_role("button", name="Next page").press("Enter")
    await expect(dialog.get_by_role("radio", name="Earlier thread")).to_be_focused()
    await dialog.get_by_role("button", name="Previous page").press("Enter")
    await expect(saved).to_be_focused()
    await saved.press("Space")
    await expect(restore).to_be_enabled()

    # Neither the listing nor a previous selection travels with the new scope.
    await cwd.fill(str(root / "elsewhere"))
    await expect(saved).to_have_count(0)
    await expect(restore).to_have_count(0)
    await cwd.fill(str(root))
    await profile.select_option("Unsupported")
    await find.click()
    await expect(dialog.locator("output")).to_contain_text("does not support")
    await profile.select_option("Empty")
    await find.click()
    await expect(dialog).to_contain_text("No conversations found")
    await profile.select_option("Slow")
    await find.click()
    async with asyncio.timeout(3):
        while not (root / "listing").exists():
            await asyncio.sleep(0.02)
    await dialog.get_by_role("button", name="Cancel search").click()
    async with asyncio.timeout(3):
        while not (root / "closed").exists():
            await asyncio.sleep(0.02)
    await expect(find).to_be_enabled()
    await profile.select_option("Saved")
    # A late reply for a previous target cannot show up on a new profile.
    async with delayed(pg, AGENTS) as held:
        await find.click()
        await asyncio.wait_for(held.wait(), 3)
        await profile.select_option("Empty")
    await expect(saved).to_have_count(0)
    await profile.select_option("Saved")
    nickname = dialog.get_by_label("Name (optional)")
    async with delayed(pg, AGENTS) as held:
        await find.click()
        await asyncio.wait_for(held.wait(), 3)
        await nickname.focus()
    await expect(saved).to_be_visible()
    await expect(nickname).to_be_focused()
    await saved.press("Space")
    await restore.press("Enter")
    await expect(dialog).to_have_count(0)
    pane = chat(pg)
    await expect(pane.locator(".agentMeta strong")).to_have_text("Idle")
    await expect(pane.locator("[data-kind=status]")).to_have_text(
        "Conversation restored from the program"
    )
    await expect(pane.locator("[data-kind=agent]")).to_have_text("Checked ✓")
    await expect(pane.locator(".agentRequest")).to_have_count(0)
    await expect(pane.locator("textarea")).to_be_focused()
    assert "session/prompt" not in (root / "calls").read_text()
    assert await pg.evaluate("""() =>
        ![localStorage.porticoLayout, sessionStorage.porticoLayout].some(
          text => /Saved review|Checked|private-adapter/.test(text))""")
    await send(pg, "Continue")
    await expect(pane.locator("[data-kind=agent]").last).to_have_text("Echo: Continue")
    assert (root / "calls").read_text().count("session/load") == 1


async def secondary(peer, root):
    await sign_in(peer, "zh-CN")
    await peer.wait_for_function("() => layoutReady")
    await peer.locator(".agentAdd").click()
    dialog = peer.locator(".agentDialog")
    await dialog.get_by_role("button", name="从程序找回").click()
    await dialog.get_by_label("配置").select_option("Saved")
    await dialog.get_by_label("工作目录").fill(str(root))
    await dialog.get_by_role("button", name="查找对话").click()
    existing = dialog.get_by_role("radio", name="Saved review")
    await expect(existing).to_be_disabled()
    await expect(dialog).to_contain_text("已在此主机打开")
    await dialog.get_by_role("button", name="下一页").click()
    earlier = dialog.get_by_role("radio", name="Earlier thread")
    await expect(earlier).to_be_enabled()
    await earlier.click()
    await dialog.get_by_role("button", name="找回对话").click()
    await expect(chat(peer).locator("[data-kind=status]")).to_have_text(
        "已从程序恢复对话"
    )
    await expect(chat(peer).locator("textarea")).to_be_focused()
    await chat(peer).locator("textarea").fill("继续")
    await chat(peer).locator(".agentSend").click()
    await expect(chat(peer).locator("[data-kind=agent]").last).to_have_text(
        "Echo: 继续"
    )
    assert (root / "calls").read_text().count("session/load") == 2


async def delayed_start(pg, root):
    """The user can switch focus while a fresh pane awaits its first snapshot."""
    release = asyncio.Event()
    held = asyncio.Event()

    async def delay(route):
        if route.request.method == "GET":
            held.set()
            await release.wait()
        await route.continue_()

    await pg.locator(".agentAdd").click()
    dialog = pg.locator(".agentDialog")
    await dialog.get_by_label("Profile").select_option("Empty")
    await dialog.get_by_label("Working directory").fill(str(root))
    # The detail GET carries ?id=... and an existing list poll could deliver
    # the new row before the create response opens the conversation.
    pattern = AGENTS + "*"
    await pg.route(pattern, delay)
    await pg.evaluate("agentStore.hosts.get('studio').poll?.abort()")
    try:
        await dialog.get_by_role("button", name="Start agent").press("Enter")
        await expect(dialog).to_have_count(0)
        await asyncio.wait_for(held.wait(), 5)
        composer = chat(pg).locator("textarea")
        await expect(composer).to_be_focused()
        await expect(composer).not_to_be_editable()
        search = pg.locator("#search")
        await search.focus()
        release.set()
        await expect(composer).to_be_editable()
        await expect(search).to_be_focused()
    finally:
        release.set()
        await pg.unroute(pattern, delay)


async def main():
    errors = []
    async with (
        async_playwright() as p,
        await p.chromium.launch(env=browser_env()) as browser,
        web_ade(profiles()) as (root, _),
        await browser.new_page(viewport={"width": 1200, "height": 760}) as pg,
        await browser.new_page(color_scheme="dark") as peer,
    ):
        for page in (pg, peer):
            page.on("pageerror", errors.append)
            page.set_default_timeout(6500)
        await desktop(pg, root)
        await delayed_start(pg, root)
        await secondary(peer, root)
    assert not errors, errors


if __name__ == "__main__":
    asyncio.run(main())
