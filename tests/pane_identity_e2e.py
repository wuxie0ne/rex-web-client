"""Identify narrow terminal splits and namesake ACP conversations by sight."""

import asyncio

from playwright.async_api import async_playwright, expect

from tests.ade_fixture import web_ade
from tests.ade_host_e2e import command
from tests.agents_e2e import chat, start
from tests.arrange_e2e import drag
from tests.ui import (
    browser_env,
    observe_current,
    pane_action,
    part,
    ready,
    sign_in,
    until,
)


async def terminals(pg, cwd):
    for label, split in (("server", None), ("tests", "horizontal")):
        target = await pg.evaluate(
            "options => createSession('studio', options)",
            {"label": label, "cwd": str(cwd), "split": split},
        )
        await ready(pg, target["session_id"], False)
        await command(pg, f"role={label}")
        if not split:
            await observe_current(pg)
            await ready(pg, target["session_id"], True)
    await until(
        pg,
        "cwd => [...panels].every(p => workInfo(p.target)?.cwd === cwd)",
        str(cwd),
    )
    panes = pg.locator("#terminalPanel article")
    await expect(panes).to_have_count(2)
    await pg.evaluate("""window.originalStreams = new Map(
        [...panels].map(p => [p.target.session_id, p.socket]))""")
    for width in (1280, 900):
        await pg.set_viewport_size({"width": width, "height": 800})
        await expect(pg.locator("#hosts")).to_be_visible()
        for pane, name in ((panes.first, "server"), (panes.last, "tests")):
            # textContent includes the old hidden session suffix in narrow splits.
            title = pane.locator(".paneTitle")
            for token in ("Studio", name):
                await expect(title).to_contain_text(token, use_inner_text=True)
            assert await title.evaluate("""el => [...el.querySelectorAll('.paneHost,bdi')]
                .every(node => node.clientWidth && node.scrollWidth <= node.clientWidth + 1)""")

    await part(pg, "route").press("Enter")
    rename = part(pg, "rename")
    await expect(rename).to_have_value("tests")
    await rename.fill("unit")
    await rename.press("Enter")
    await expect(part(pg, "route")).to_contain_text("unit", use_inner_text=True)
    await drag(pg, panes.last.locator(".paneTitle"), panes.first, "Swap panes")
    await ready(pg, target["session_id"], False)
    await expect(panes.first.locator(".paneTitle")).to_contain_text(
        "unit", use_inner_text=True
    )
    assert await pg.evaluate("""[...panels].every(p =>
        p.socket === originalStreams.get(p.target.session_id) &&
        p.term.options.disableStdin === (p.target.label === 'server'))""")
    # Do not refocus after the swap. Ask the receiving shell for its own marker.
    await pg.keyboard.type('printf %s "$role" > received')
    await pg.keyboard.press("Enter")
    result = cwd / "received"
    async with asyncio.timeout(5):
        while not result.exists() or not result.read_text():
            await asyncio.sleep(0.02)
    assert result.read_text() == "tests"


async def conversations(pg, cwd):
    await pg.set_viewport_size({"width": 1280, "height": 800})
    await start(pg, "Logic", cwd)
    first = await pg.evaluate("current.block_id")
    await start(pg, "Logic", cwd)
    second = await pg.evaluate("current.block_id")
    await chat(pg).locator(".agentMode").select_option("request_report")
    await chat(pg).locator(".agentChoose").select_option(first)
    await expect(chat(pg).locator(".agentRecipient")).to_contain_text(first[:8])

    await pg.click("#quickOpen")
    query = pg.locator("#quickQuery")
    results = pg.locator("#quickResults [role=option]")
    write = pg.locator("#quickWrite")
    await query.fill("Logic")
    await expect(results).to_have_count(2)
    for key in (first, second):
        await expect(results.filter(has_text=key[:8])).to_have_count(1)
    await query.fill(first[:8])
    await expect(results).to_have_count(1)
    await expect(write).to_be_hidden()
    await query.press("Enter")
    await expect(part(pg, "route")).to_contain_text(first[:8], use_inner_text=True)
    await expect(part(pg, "route")).not_to_have_attribute("role", "button")
    assert await pg.evaluate("id => current.block_id === id", first)
    assert await pg.evaluate("""() => {
        const targets = JSON.parse(sessionStorage.layout).workspaces
          .flatMap(g => g.tabs).flatMap(t => tabLeaves(t.layout))
          .map(n => n.target).filter(isAgent);
        return targets.length === 2 && targets.every(t => t.label === 'Logic');
    }""")

    await pane_action(pg, "Open file tree in pane")
    await expect(pg.locator("article.focused .resourceArea")).to_be_visible()
    await expect(part(pg, "route")).not_to_have_attribute("role", "button")
    await pg.keyboard.press("Control+Shift+k")
    # Moving the highlight alone must update the available actions.
    await query.fill("Studio")
    await expect(results).to_have_count(5)
    for index in range(5):
        row = results.nth(index)
        await expect(row).to_have_attribute("aria-selected", "true")
        name = await row.locator("b").inner_text()
        if "Logic" in name or "File tree" in name:
            await expect(write).to_be_hidden()
        else:
            await expect(write).to_be_visible()
        await query.press("ArrowDown")
    await query.press("Escape")


async def run(browser):
    errors = []
    async with (
        web_ade() as (root, _),
        await browser.new_page(viewport={"width": 1280, "height": 800}) as pg,
    ):
        pg.set_default_timeout(7500)
        pg.on("pageerror", errors.append)
        cwd = root / "demo"
        cwd.mkdir()
        await sign_in(pg, "en")
        await until(pg, "layoutReady && agentStore.hosts.get('studio')?.online")
        await terminals(pg, cwd)
        await conversations(pg, cwd)
    assert not errors, errors


async def main():
    async with (
        async_playwright() as p,
        await p.chromium.launch(env=browser_env()) as browser,
    ):
        await run(browser)


if __name__ == "__main__":
    asyncio.run(main())
