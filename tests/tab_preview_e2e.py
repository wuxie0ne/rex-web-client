"""Inspect two identical tab titles without disturbing any of four raw PTYs."""

import asyncio
import json
import re

from playwright.async_api import async_playwright, expect

from tests.ade_fixture import web_ade
from tests.agents_e2e import chat, start
from tests.commit_pane_e2e import commits, compare
from tests.host_client import HostClient
from tests.resources_e2e import environment, open_pane
from tests.terminal_journey_e2e import launch, received
from tests.ui import (
    browser_env,
    draft,
    part,
    ready,
    select_session,
    sign_in,
    tab_buttons,
)


async def exercise(pg, root):
    host = HostClient(root / "host.sock")
    paths = [root / name for name in ("release", "regression", "local", "smoke")]
    terminals = []
    for path, name in zip(paths, ("server", "tests", "server", "tests")):
        terminals.append(await launch(host, path, name))
        (path / "go").touch()
    readonly, writer, local, smoke = terminals
    events = []

    def watch(ws):
        if "/terminal?" not in ws.url:
            return
        events.append("connect")
        ws.on("close", lambda *_: events.append("close"))
        ws.on("framesent", lambda data: events.append(json.loads(data)["type"]))

    pg.on("websocket", watch)
    await sign_in(pg, "en", direct_keys=True)
    await select_session(pg, readonly, host="studio")
    await pg.click("#splitX")
    await select_session(pg, writer, host="studio")
    await pg.keyboard.press("Alt+1")
    await ready(pg, readonly, False)
    await select_session(pg, local, host="studio")
    await pg.click("#splitY")
    await select_session(pg, smoke, host="studio")
    await part(pg, "draftOpen").click()
    text = draft(pg).locator("textarea")
    await text.fill("local changes")
    await text.evaluate("e => e.setSelectionRange(6,13)")
    await pg.locator("article [data-part=screen]").first.click(
        position={"x": 50, "y": 90}
    )
    await ready(pg, local, False)
    screen = pg.locator("article.focused .terminalInput")
    await expect(screen).to_be_focused()

    tabs = tab_buttons(pg)
    await expect(tabs).to_have_text(["server", "server"])
    await expect(tabs.first).to_have_attribute(
        "aria-description", re.compile("regression")
    )
    preview = pg.locator("#tabPreview")
    rows = preview.get_by_role("button")
    # Wait for the last resize and layout save before observing the hover.
    await pg.wait_for_timeout(420)
    await pg.evaluate("""() => {
        window.originalStream = active.socket;
        window.mounts = 0;
        // A real mount replaces the pane tree. Hover and focus changes must not.
        const observer = new MutationObserver(records => {
            mounts += records.filter(record => record.removedNodes.length).length;
        });
        observer.observe(document.querySelector("#terminalPanel"), {childList: true});
    }""")
    layout = await pg.evaluate("JSON.stringify(terminalTabs)")
    grids = [(path / "sizes").read_text() for path in paths]
    writes = []
    pg.on(
        "request",
        lambda r: (
            writes.append(r.method)
            if "/api/workspaces" in r.url and r.method != "GET"
            else None
        ),
    )
    events.clear()
    await tabs.first.hover()
    await expect(rows).to_have_count(2)
    await expect(rows.first).to_contain_text("Studio")
    await expect(rows.first).to_contain_text("/release")
    await expect(rows.last).to_contain_text("/regression")
    await expect(preview.locator(".tabPaneMap .lastFocus")).to_have_text("1")
    await expect(preview.locator(".tabPaneMap")).to_have_css("flex-direction", "row")
    await rows.last.hover()
    await expect(screen).to_be_focused()
    await pg.keyboard.press("j")
    await pg.keyboard.press("Escape")
    await expect(preview).to_be_hidden()
    await received(paths[2], b"j\x1b")
    await tabs.first.hover()
    await expect(preview).to_be_visible()
    await tabs.last.hover()
    await expect(rows.last).to_contain_text("/smoke")
    await expect(preview.locator(".tabPaneMap")).to_have_css("flex-direction", "column")
    await pg.keyboard.press("Control+Shift+Period")
    await expect(pg.locator("#quickQuery")).to_be_focused()
    await expect(preview).to_be_hidden()
    await pg.keyboard.press("Escape")
    await pg.mouse.move(800, 560)

    await tabs.last.press("Control+ArrowLeft")
    await expect(tabs.first).to_be_focused()
    await expect(preview).to_be_visible()
    await pg.keyboard.press("ArrowDown")
    await expect(rows.first).to_be_focused()
    await pg.keyboard.press("ArrowDown")
    await expect(rows.last).to_be_focused()
    await pg.keyboard.press("Escape")
    await expect(tabs.first).to_be_focused()
    await expect(preview).to_be_hidden()
    await expect(tabs.last).to_have_attribute("aria-selected", "true")
    assert await pg.evaluate(
        "active.socket === originalStream && active.owner === 'self' && !mounts"
    )
    assert layout == await pg.evaluate("JSON.stringify(terminalTabs)")
    # A scheduled heartbeat can land during the preview interaction.
    assert not writes and set(events) - {"ping"} == {"input"}, (writes, events)
    assert grids == [(path / "sizes").read_text() for path in paths]

    # Jump straight to the background writer, preserving the other pane's lock.
    await pg.keyboard.press("ArrowDown")
    await pg.keyboard.press("End")
    await pg.keyboard.press("Enter")
    await ready(pg, writer, False)
    await expect(screen).to_be_focused()
    await expect(preview).to_be_hidden()
    assert await pg.evaluate("mounts === 1")
    await pg.keyboard.press("k")
    await received(paths[1], b"k")
    await tabs.first.hover()
    await preview.locator(".tabPaneMap").get_by_text("1", exact=True).click()
    await ready(pg, readonly, False)
    assert await pg.evaluate("mounts === 1")
    await tabs.last.hover()
    await rows.last.click()
    await ready(pg, smoke, False)
    await expect(text).to_be_focused()
    await pg.keyboard.press("x")
    await expect(text).to_have_value("local x")
    # Eviction disposes the original textarea. The next visit lands on a
    # sibling first, so the later grant cannot move focus to the draft.
    await tabs.first.click()
    await ready(pg, readonly, False)
    await pg.evaluate("terminalCache.invalidate()")
    await tabs.last.hover()
    await rows.first.click()
    await ready(pg, local, False)
    await expect(screen).to_be_focused()
    await pg.keyboard.press("Alt+2")
    await ready(pg, smoke, False)
    await expect(text).to_be_focused()
    await pg.keyboard.press("Enter")
    await expect(text).to_have_value("local x\n")
    # Clicking the TUI explicitly reverses the choice on the next return.
    await part(pg, "screen").click(position={"x": 50, "y": 35})
    await expect(screen).to_be_focused()
    await tabs.first.click()
    await ready(pg, readonly, False)
    await tabs.last.click()
    await ready(pg, smoke, False)
    await expect(screen).to_be_focused()
    await received(paths[2], b"j\x1b")
    assert not any((path / "keys").exists() for path in [paths[0], paths[3]])


async def resources(browser):
    async with environment(browser, direct_keys=True) as (pg, root):
        base, head = await asyncio.to_thread(commits, root)
        await start(pg, "Reviewer", root)
        await chat(pg).locator("textarea").fill("unsent review")
        await pg.click("#splitX")
        await open_pane(pg, "files", root)
        await pg.click("#splitY")
        await compare(pg, root, base, head)
        await pg.keyboard.press("Alt+1")
        await pg.click("#splitY")
        await open_pane(pg, "preview", root / "app.py")
        await expect(pg.locator("#terminalPanel article")).to_have_count(4)
        await open_pane(pg, "preview", root / "docs" / "source file.py")
        await expect(pg.locator("article.focused .cm-content")).to_contain_text(
            "sample"
        )
        tabs = tab_buttons(pg)
        await expect(tabs).to_have_count(2)
        files = []
        pg.on(
            "request", lambda r: files.append(r.method) if "/files/" in r.url else None
        )
        await tabs.first.hover()
        preview = pg.locator("#tabPreview")
        rows = preview.get_by_role("button")
        await expect(rows).to_have_count(4)
        await expect(preview).to_contain_text("Reviewer")
        await expect(preview).not_to_contain_text("unsent review")
        await expect(preview).to_contain_text(f"{base[:10]} → {head[:10]}")
        await expect(preview).to_contain_text("/app.py")
        assert not files
        await tabs.first.press("ArrowDown")
        await pg.keyboard.press("1")
        await expect(chat(pg).locator("textarea")).to_have_value("unsent review")


async def main():
    errors = []
    async with (
        async_playwright() as p,
        await p.chromium.launch(env=browser_env()) as browser,
    ):
        async with (
            web_ade(profiles={}) as (work, _),
            await browser.new_page(viewport={"width": 1280, "height": 800}) as pg,
        ):
            pg.on("pageerror", errors.append)
            pg.set_default_timeout(6000)
            await exercise(pg, work)
        await resources(browser)
    assert not errors, errors
    print(
        "Tab preview, keyboard and pointer selection, PTY isolation and draft return OK"
    )


if __name__ == "__main__":
    asyncio.run(main())
