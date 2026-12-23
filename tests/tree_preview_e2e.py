"""Read working files while all four panes, two drafts and a real TUI stay put."""

import asyncio

from playwright.async_api import async_playwright, expect

from ade.endpoint import Endpoint
from tests.ade_fixture import web_ade
from tests.ade_targets_e2e import delayed
from tests.agents_e2e import chat, start
from tests.resources_e2e import environment, open_pane, samples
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


async def exercise(pg, work):
    root = work / "sample"
    await asyncio.to_thread(samples, root)
    for i in range(10):
        (root / f"test_{i}.py").write_text(f"assert value == {i}\n")
    tui = work / "run"
    host = Endpoint.from_config({"socket": str(work / "host.sock")})
    sid = await launch(host, tui)
    (tui / "go").touch()
    await sign_in(pg, "en")
    await select_session(pg, sid, host="studio")
    await pg.click("#splitX")
    await start(pg, "Reviewer", root)
    await chat(pg).locator("textarea").fill("unsent review")
    await open_pane(pg, "files", root)
    await pg.keyboard.press("Alt+1")
    await ready(pg, sid, False)
    await open_pane(pg, "changes", root)
    await pg.locator(".resourceList button").filter(has_text="app.py").click()
    patch = pg.locator(".resourcePatch")
    await expect(patch).to_contain_text("+value = 2")
    await pg.keyboard.press("Alt+1")
    await ready(pg, sid, False)
    await part(pg, "draftOpen").click()
    await draft(pg).locator("textarea").fill("shell draft")
    tree = pg.get_by_role("tree")
    app = tree.get_by_role("treeitem", name="app.py")
    await pg.locator(".treeToggle").click()
    await expect(pg.locator(".treeHint")).to_be_visible()
    image = tree.get_by_role("treeitem", name="image.png", exact=True)
    await image.press("Space")
    await expect(pg.locator(".quickLook")).to_be_visible()
    await pg.keyboard.press("Escape")
    await expect(image).to_be_focused()
    await expect(pg.locator("#terminalPanel article")).to_have_count(4)
    await expect(tab_buttons(pg)).to_have_count(1)
    # Let the preceding split's debounced fit and workspace update settle.
    await pg.wait_for_timeout(400)
    grids = (tui / "sizes").read_text()
    layout = await pg.evaluate("JSON.stringify(terminalTabs)")
    writes = []
    pg.on(
        "request",
        lambda r: (
            writes.append(r.method)
            if "/api/workspaces" in r.url and r.method != "GET"
            else None
        ),
    )

    preview = pg.locator(".treePreview")
    code = preview.locator(".cm-content")
    async with delayed(pg, "**/files/preview?*app.py") as held:
        await app.click()
        await asyncio.wait_for(held.wait(), 5)
        await image.click()
        await expect(preview.locator("img")).to_be_visible()
    await expect(preview.locator("img")).to_be_visible()
    await expect(code).to_have_count(0)
    for i in range(10):
        row = tree.get_by_role("treeitem", name=f"test_{i}.py")
        await row.click()
        await expect(code).to_contain_text(f"assert value == {i}")
    await row.press("ArrowUp")
    await expect(code).to_contain_text("assert value == 8")
    await expect(code).to_have_attribute("contenteditable", "false")
    await expect(patch).to_contain_text("+value = 2")
    await expect(pg.locator(".agentInput")).to_have_value("unsent review")
    assert await pg.evaluate("JSON.stringify(terminalTabs)") == layout
    assert not writes
    await pg.keyboard.press("Alt+1")
    await expect(draft(pg).locator("textarea")).to_be_focused()
    await expect(draft(pg).locator("textarea")).to_have_value("shell draft")
    await part(pg, "screen").click(position={"x": 60, "y": 35})
    await pg.keyboard.press("Escape")
    await received(tui, b"\x1b")
    await expect(code).to_contain_text("assert value == 8")
    assert (tui / "sizes").read_text() == grids
    await row.press("Escape")
    await expect(preview).to_have_count(0)
    await expect(row).to_be_focused()
    await row.press("Alt+p")
    await expect(preview).to_be_visible()
    await row.dblclick()
    await expect(tab_buttons(pg)).to_have_count(2)
    await expect(pg.locator("article.focused .cm-content")).to_contain_text(
        "assert value == 9"
    )


async def wide(browser):
    async with environment(browser) as (pg, root):
        (root / "long.py").write_text("line\n" * 100)
        await open_pane(pg, "files", root)
        tree = pg.get_by_role("tree")
        row = tree.get_by_role("treeitem", name="long.py")
        await row.press("Alt+p")
        preview = pg.locator(".treePreview")
        await expect(preview.locator(".cm-content")).to_be_visible()
        assert (await tree.bounding_box())["x"] < (await preview.bounding_box())["x"]
        scroll = preview.locator(".cm-scroller")
        # Switch before the browser can deliver its deferred scroll event.
        assert (
            await scroll.evaluate("""el => {
            el.scrollTop = 190;
            const offset = el.scrollTop;
            openNewTab();
            return offset;
        }""")
            == 190
        )
        await expect(preview).to_have_count(0)
        (root / "long.py").write_text("updated\n" + "line\n" * 100)
        await tab_buttons(pg).first.click()
        await expect(preview.locator(".cm-content")).to_contain_text("updated")
        await expect(scroll).to_have_js_property("scrollTop", 190)
        await tree.get_by_role("treeitem", name="docs", exact=True).click()
        await expect(preview.locator(".treeHint")).to_be_visible()
        await expect(scroll).to_have_count(0)
        image = tree.get_by_role("treeitem", name="image.png", exact=True)
        await image.click()
        await expect(preview.locator("img")).to_be_visible()
        await preview.locator(".treeKeep").click()
        await expect(pg.locator("article.focused .resourceImage")).to_be_visible()
        await expect(pg.locator("article.resourcePane")).to_have_count(2)


async def main():
    errors = []
    async with (
        async_playwright() as p,
        await p.chromium.launch(env=browser_env()) as browser,
        web_ade() as (work, _),
        await browser.new_page(viewport={"width": 1280, "height": 800}) as pg,
    ):
        pg.on("pageerror", errors.append)
        pg.set_default_timeout(6000)
        await exercise(pg, work)
        await wide(browser)
    assert not errors, errors


if __name__ == "__main__":
    asyncio.run(main())
