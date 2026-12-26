"""Run independently selectable workflows with a fresh browser context and ADE host."""

import argparse
import asyncio

from aiohttp import WSMsgType
from playwright.async_api import expect

from ade.endpoint import Endpoint
from tests import draft_checks, ghostty_checks, idle_checks, tab_checks
from tests.isolated import launch_terminal, run_scenarios
from tests.local_checks import TOOLS, scenarios
from tests.ui import (
    enable_restored,
    ready,
    select_session,
    session_button,
    terminal_page,
    until,
)


async def activity(pg, path, base):
    await pg.evaluate("""() => {
      window.reports=[];
      window.Notification=class {
        static permission="granted";
        static async requestPermission(){return this.permission}
        constructor(title,args){reports.push([title,args]);}
      };
      window.background=false;
      Object.defineProperty(document,"hidden",{get:()=>background,configurable:true});
    }""")
    script = r"""read start
printf '\033]7501;state=working:app=fixture:id=sub:progress=47\007'
read wait
printf '\033]7501;state=blocked:kind=question:app=fixture:id=sub\007'
read duplicate
printf '\033]7501;state=blocked:kind=question:app=fixture:id=sub:progress=48\007'
read another
printf '\033]7501;state=blocked:kind=question:app=fixture:id=sub:progress=49\007'
read done
printf '\033]7501;state=done:app=fixture:id=sub\007'
read end"""
    sid = await launch_terminal(path, "event-source", "sh", "-c", script, cwd=base)
    row = session_button(pg, sid)
    badge = row.locator(".activity")
    await expect(row).to_be_visible()
    await pg.click("#overviewOpen")
    await pg.click("#notifyToggle")
    await expect(pg.locator("#notifyToggle")).to_have_attribute("aria-pressed", "true")
    await pg.evaluate(
        "background=true; document.dispatchEvent(new Event('visibilitychange'))"
    )
    host = Endpoint.from_config({"socket": str(path)})
    tid = sid.removeprefix("term:")
    async with host.stream(f"terminals/{tid}/stream?local_input={tid}") as writer:
        async with asyncio.timeout(5):
            async for msg in writer:
                if msg.type == WSMsgType.TEXT and msg.json()["type"] == "ready":
                    break
            else:
                raise AssertionError("writer disconnected before the paint completed")

        async def advance():
            await writer.send_json({"type": "input", "data": "go\n"})

        await advance()
        await expect(badge).to_have_text("47%")
        async with pg.expect_response("**/api/studio/overview"):
            await pg.click("#overviewRefresh")
        await until(
            pg,
            """() => !supportsTerminal('studio','nonexistent') &&
            document.querySelector('#overviewGrid').textContent.includes('47%')""",
        )
        await expect(badge).to_have_text("47%")
        await advance()
        await expect(badge).to_have_text("Blocked")
        await expect(pg.locator("#overviewOpen")).to_have_attribute("data-tasks", "1")
        await expect(pg.locator("#triageWaiting")).not_to_have_js_property(
            "hidden", True
        )
        await expect(pg.locator("#attentionBox")).to_be_visible()
        await pg.locator("#attentionBox .attentionPeek").first.click()
        await expect(pg.locator("#attentionBox .attentionSnippet")).to_be_visible()
        await pg.locator("#attentionBox .attentionPeek").first.click()
        await expect(pg.locator("#attentionBox .attentionSnippet")).to_have_count(0)
        assert await pg.title() == "(1) Rex · Workspace"
        await pg.click("#activityFilters [data-state=blocked]")
        await expect(
            pg.locator("#overviewGrid button[data-session]:visible")
        ).to_have_count(1)
        await expect(pg.locator("#overviewGrid")).to_contain_text("Question")
        await pg.click('#activityGroup [data-group="workspace"]')
        await expect(pg.locator("#overviewGrid")).to_contain_text("Unassigned")
        await pg.click('#activityGroup [data-group="priority"]')
        await expect(pg.locator("#overviewGrid")).to_contain_text("By priority")
        # A progress frame arrives while the user is opening the preview.
        await pg.locator("#overviewGrid .overviewPreview").hover()
        await pg.mouse.down()
        try:
            await advance()
            await expect(pg.locator("#overviewGrid")).to_contain_text("48%")
        finally:
            await pg.mouse.up()
        await expect(pg.locator("#overviewDetail")).to_be_visible()
        await expect(pg.locator(".overviewDetailRecords")).to_contain_text("48%")
        await pg.click('#activityGroup [data-group="host"]')
        await expect(pg.locator("#overviewGrid")).to_contain_text("48%")
        assert await pg.evaluate("reports.length===1")
        # The host view must keep the main button usable during updates too.
        await pg.locator("#overviewGrid .overviewName b").hover()
        await pg.mouse.down()
        try:
            await advance()
            await expect(pg.locator("#overviewGrid")).to_contain_text("49%")
        finally:
            await pg.mouse.up()
        await ready(pg, sid, False)
        await pg.click("#overviewOpen")
        await pg.click("#nextWaiting")
        await ready(pg, sid, False)
        await expect(pg.locator("#triageWaiting")).to_be_visible()
        await pg.keyboard.press("Control+Shift+k")
        await pg.fill("#quickQuery", "!")
        await expect(pg.locator("#quickResults [role=option]")).to_have_count(1)
        await pg.keyboard.press("Escape")
        await pg.keyboard.press("Alt+n")
        await ready(pg, sid, False)
        await advance()
        await expect(badge).to_have_text("Done")
        await until(pg, "reports.length===2")
        assert await pg.evaluate(
            "!JSON.stringify(reports).includes('private') && !JSON.stringify(reports).includes('event-source')"
        )
    await pg.evaluate(
        "background=false; document.dispatchEvent(new Event('visibilitychange'))"
    )
    await expect(pg).to_have_title("Rex · Workspace")
    print(
        "OSC progress, child priority, notification privacy, no duplicate transitions and next waiting OK"
    )


async def run(case, browser, root, path):
    base = root / "demo & 中文"
    base.mkdir()
    if case in ("paths", "drafts"):
        (base / "folder").mkdir()
        (base / "folder" / "it's 中文.js").write_text("42")
        (base / "hello world.txt").write_text("sample")

    async def create(name, *command):
        return await launch_terminal(path, name, *command, cwd=base)

    if case == "ghostty":
        first = await create("native", "/usr/bin/python3", "-c", ghostty_checks.PROGRAM)
        second = await create("other", "cat")
        async with terminal_page(browser) as pg:
            return await ghostty_checks.exercise(pg, first, second, base)
    if case == "links":
        first = await create(
            "fixture-a",
            "sh",
            "-c",
            r"""stty -echo; while IFS= read -r line; do printf '\033[2J\033[H%s' "$line"; done""",
        )
    elif case == "paths":
        first = await create(
            "fixture-a",
            "sh",
            "-c",
            'IFS= read -r line; printf \'%s\' "$line" > "$1"; cat',
            "paths",
            str(base.parent / "received"),
        )
    else:
        first = await create("fixture-a", "cat")
    if case in ("workspaces", "idle", "tabs", "navigation", "drafts"):
        second = await create("fixture-b", "sh", "-c", "read line")
    async with terminal_page(browser) as pg:
        if case == "sync":
            return await tab_checks.sync(browser, pg, first)
        await select_session(pg, first)
        if case == "idle":
            await idle_checks.exercise(browser, pg, first, second)
        elif case == "workspaces":
            await tab_checks.workspaces(pg, first, second)
        elif case == "tabs":
            await tab_checks.workspace_tabs(pg, first, second)
        elif case == "navigation":
            await tab_checks.navigation(pg, first, second)
        elif case == "drafts":
            await draft_checks.drafts(pg, first, second)
            async with terminal_page(browser, 375, "zh-CN") as other:
                await enable_restored(other, first)
                await draft_checks.narrow_draft(other)
        elif case == "paths":
            await draft_checks.paths(pg, base)
        elif case == "links":
            await draft_checks.links(pg, base)
        elif case == "notifications":
            await activity(pg, path, base)
        elif case == "sessions":
            await tab_checks.sessions(pg, path, first, base)
        else:
            raise ValueError(case)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--browser", choices=("chromium", "firefox", "webkit"), default="chromium"
    )
    args = scenarios(TOOLS, parser)
    asyncio.run(run_scenarios(args.cases, run, args.browser))
