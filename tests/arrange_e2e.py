"""Arrange real, disposable terminals by dragging, clicking and keyboard."""

import argparse
import asyncio
import tempfile
from pathlib import Path

from playwright.async_api import async_playwright, expect

from probe import cli
from tests.e2e import pane_action, until
from tests.https_live_test import browser_env
from tests.isolated import sandbox
from tests.tools_e2e import login, ready


async def drag(pg, source, dest, label, x=0.5, y=0.5, *, cancel=False):
    preview = pg.locator("#paneDropPreview")
    await source.hover()
    await pg.mouse.down()
    box = await dest.bounding_box()
    a = box["x"] + x * box["width"]
    b = box["y"] + y * box["height"]
    await pg.mouse.move(a, b, steps=7)
    await pg.mouse.move(a, b)
    await expect(preview).to_be_visible()
    await expect(preview).to_have_attribute("data-label", label)
    if await dest.evaluate("el=>el.matches('article')"):
        # A fit or a terminal paint may change the xterm layer under the
        # pointer before release. Drops must still target the same pane.
        assert await dest.evaluate(
            "(el, xy)=>document.elementFromPoint(...xy)===el", [a, b]
        )
    if cancel:
        await pg.keyboard.press("Escape")
    await pg.mouse.up()
    await expect(preview).to_be_hidden()
    await expect(pg.locator("#panes.arranging")).to_have_count(0)


async def layout(pg, *names):
    await expect(pg.locator("article")).to_have_count(len(names))
    await until(pg, "[...panels].every(p=>p.reusable())")
    assert await pg.evaluate("[...panels].map(p=>p.target.label)") == list(names)
    assert await pg.evaluate("""()=>{
        const targets = workspaces.flatMap(w=>w.tabs.flatMap(tab=>tabLeaves(tab.layout)))
          .map(item=>item.target).filter(Boolean);
        return targets.every((t,i)=>targets.findIndex(q=>samePane(t,q))===i) &&
          [...panels].every(p=>p.root.isConnected && p.leaf.target===p.target) &&
          active.root.classList.contains("focused");
    }""")


async def dragging(pg, ids):
    def session(label):
        return pg.locator(f'#local button[data-session="{ids[label]}"]')

    async def select(label):
        await session(label).click()
        await ready(pg, ids[label], False)

    panes = pg.locator("article")
    tabs = pg.locator("#terminalTabs [role=tab]")
    await select("build")
    await select("logs")
    await select("build")
    await until(pg, "[...parked.keys()].some(p=>p.reusable())")
    await pg.evaluate("""window.initialSockets = new Map(
        [...panels,...parked.keys()].map(p=>[p.target.label,p.socket]))""")
    await drag(pg, session("logs"), panes.first, "Split right", x=0.93)
    await layout(pg, "build", "logs")
    await expect(tabs).to_have_count(1)
    await ready(pg, ids["logs"], False)
    await pg.click("article.focused [data-part=draftOpen]")
    await pg.fill("article.focused .terminalDraft textarea", "keep this draft")
    await pg.keyboard.press("Escape")
    await pg.click("article.focused [data-part=access]")
    await ready(pg, ids["logs"], True)
    await drag(pg, panes.last.locator(".paneTitle"), panes.first, "Swap panes")
    await layout(pg, "logs", "build")
    await ready(pg, ids["logs"], True)
    await pg.click("#unlock")
    await ready(pg, ids["logs"], False)
    await expect(panes.first.locator(".terminalDraft textarea")).to_have_value(
        "keep this draft"
    )
    await drag(pg, panes.first.locator(".paneTitle"), panes.last, "Split below", y=0.93)
    await layout(pg, "build", "logs")
    await expect(pg.locator(".split.vertical")).to_have_count(1)
    assert await pg.evaluate(
        "[...panels].every(p=>p.socket===initialSockets.get(p.target.label))"
    )
    await pg.keyboard.type("onlylogs")
    await until(
        pg, "term.buffer.active.getLine(0).translateToString(true).includes('onlylogs')"
    )
    assert await pg.evaluate(
        "[...panels][0].term.buffer.active.getLine(0).translateToString(true)===''"
    )
    print("Single live view, input isolation, lock, draft and socket continuity OK")

    await drag(
        pg, panes.last.locator(".paneTitle"), pg.locator("#addTab"), "Move to new tab"
    )
    await expect(tabs).to_have_count(2)
    await layout(pg, "logs")
    await pg.click("#splitY")
    await select("tasks")
    await layout(pg, "logs", "tasks")
    await tabs.first.click()
    await ready(pg, ids["build"], False)
    await drag(pg, tabs.last, panes.first, "Split right", x=0.93)
    await layout(pg, "build", "logs", "tasks")
    await expect(tabs).to_have_count(1)
    await expect(pg.locator(".horizontal > .vertical")).to_have_count(1)
    await ready(pg, ids["tasks"], False)
    await select("tests")
    await tabs.first.click()
    await panes.first.locator("[data-part=screen]").click()
    await pg.click("#splitY")
    await expect(pg.locator(".emptySplit:visible")).to_have_count(1)
    await select("tests")
    await layout(pg, "build", "tests", "logs", "tasks")
    await expect(tabs).to_have_count(1)
    await expect(pg.locator("#splitX")).to_be_disabled()
    await drag(
        pg, session("shell"), panes.first, "A tab can contain up to four panes", x=0.94
    )
    await drag(pg, session("shell"), panes.last, "Replace view", cancel=True)
    await layout(pg, "build", "tests", "logs", "tasks")
    await pg.click("#zoom")
    await expect(pg.locator("article:visible")).to_have_count(1)
    await pg.click("#zoom")
    await expect(pg.locator("article:visible")).to_have_count(4)
    await pg.reload()
    await ready(pg, ids["tests"], True)
    await layout(pg, "build", "tests", "logs", "tasks")
    await expect(pg.locator("article.inputLocked")).to_have_count(4)
    await pg.set_viewport_size({"width": 360, "height": 780})
    await expect(pg.locator("#tabBar")).to_be_hidden()
    await pg.click("article.focused .phoneBack")
    await session("logs").click()
    await ready(pg, ids["logs"], True)
    await expect(pg.locator("article:visible")).to_have_count(1)
    await expect(pg.locator("article.focused .phoneBack")).to_contain_text("logs")
    await expect(pg.locator("[data-part=draftMobile]:visible")).to_have_count(0)
    await pg.click("article.focused [data-part=unlock]")
    await ready(pg, ids["logs"], False)
    await pg.click("article.focused [data-part=draftMobile]")
    dialog = pg.locator(".terminalDraft[open]")
    await expect(dialog.locator("header")).to_contain_text("logs")
    await expect(dialog.locator("textarea")).to_have_value("")
    await dialog.locator("textarea").fill("mobile reply")
    await dialog.locator(".primary").click()
    await until(
        pg,
        "term.buffer.active.getLine(0).translateToString(true)==='onlylogsmobile reply'",
    )
    assert await pg.evaluate("""[...panels].filter(p=>p!==active).every(
        p=>!p.term.buffer.active.getLine(0).translateToString(true))""")
    await pg.set_viewport_size({"width": 1280, "height": 800})
    await layout(pg, "build", "tests", "logs", "tasks")
    await expect(pg.locator("article:visible")).to_have_count(4)
    print(
        "Detach, merge split trees, fill from another tab, capacity, cancellation and mobile focus OK"
    )


async def menu_actions(pg, ids):
    def session(label):
        return pg.locator(f'#local button[data-session="{ids[label]}"]')

    async def focus_tab_bar():
        await pg.keyboard.press("Control+Shift+p")
        await expect(pg.locator("#quickQuery")).to_be_focused()
        await pg.keyboard.type("focus tab bar")
        await expect(pg.locator("#quickQuery")).to_have_value(">focus tab bar")
        await pg.keyboard.press("Enter")
        await expect(tabs.last).to_be_focused()

    panes = pg.locator("article")
    tabs = pg.locator("#terminalTabs [role=tab]")
    destination = pg.locator("#arrangeDestination")
    for name in ("tests", "build"):
        await session(name).click()
        await ready(pg, ids[name], False)
    await focus_tab_bar()
    # Receiving an input grant must not redirect the next arrow into the PTY.
    await pg.keyboard.press("ArrowLeft")
    await ready(pg, ids["tests"], False)
    await expect(tabs.first).to_be_focused()
    await pg.keyboard.press("ArrowRight")
    await ready(pg, ids["build"], False)
    await expect(tabs.last).to_be_focused()
    await pg.keyboard.press("Enter")
    await expect(pg.locator("article.focused .xterm-helper-textarea")).to_be_focused()
    await session("tests").click(button="right")
    await pg.get_by_role("menuitem", name="Move into current tab…").press("Enter")
    await expect(destination).to_be_focused()
    await pg.keyboard.press("Escape")
    await expect(tabs).to_have_count(2)
    await focus_tab_bar()
    await pg.keyboard.press("Control+ArrowLeft")
    await expect(tabs.first).to_be_focused()
    await expect(tabs.last).to_have_attribute("aria-selected", "true")
    await pg.keyboard.press("Shift+F10")
    await expect(pg.get_by_role("menu")).to_be_focused()
    await pg.keyboard.press("Escape")
    await expect(tabs.first).to_be_focused()
    await pg.keyboard.press("Shift+F10")
    await pg.keyboard.press("ArrowDown")
    await pg.keyboard.press("ArrowDown")
    await expect(
        pg.get_by_role("menuitem", name="Merge into current tab…")
    ).to_be_focused()
    await pg.keyboard.press("Enter")
    await expect(destination).to_be_focused()
    await pg.keyboard.press("Tab")
    await expect(pg.get_by_role("button", name="Split above")).to_be_focused()
    await pg.keyboard.press("Enter")
    await layout(pg, "tests", "build")
    await expect(tabs).to_have_count(1)
    await pane_action(pg, "Move to new tab")
    await layout(pg, "tests")
    await pane_action(pg, "Move pane…")
    await expect(destination).to_be_focused()
    await pg.get_by_role("button", name="Split below").click()
    await layout(pg, "build", "tests")
    await expect(tabs).to_have_count(1)
    await pane_action(pg, "Move pane…")
    await pg.get_by_role("button", name="Swap panes").click()
    await layout(pg, "tests", "build")
    await pg.click("article.focused [data-part=paneMenu]")
    await pg.keyboard.press("Escape")
    await expect(pg.locator("article.focused [data-part=paneMenu]")).to_be_focused()
    print("Keyboard placement, pane actions, cancellation, merge and focus OK")

    await pg.click("#byWorkspace")
    groups = pg.locator("#workspaceList section")
    await pg.click("#createWorkspace")
    await pg.fill("#workspaceName", "Project")
    await pg.keyboard.press("Enter")
    await expect(groups).to_have_count(2)
    await expect(panes).to_have_count(1)
    row = (
        pg.locator(".workspaceSession")
        .filter(has=pg.get_by_text("tests", exact=True))
        .locator("button")
        .first
    )
    await drag(pg, row, panes.first, "Fill pane")
    confirmation = pg.get_by_role("alertdialog")
    await expect(confirmation).to_contain_text("All panes of this session")
    await pg.keyboard.press("Escape")
    await expect(groups.last).to_contain_text("tests")
    await expect(groups.first.locator(".workspaceSession")).to_have_count(0)
    await drag(pg, row, panes.first, "Fill pane")
    await confirmation.get_by_role("button", name="Move", exact=True).click()
    await layout(pg, "tests")
    await expect(groups.first).to_contain_text("tests")
    await expect(groups.last).to_contain_text("build")
    await groups.last.locator(".workspaceOpen").click()
    await layout(pg, "build")
    await groups.first.locator(".workspaceOpen").click()
    await layout(pg, "tests")
    await pg.click("#splitX")
    await (
        groups.last.locator(".workspaceSession")
        .filter(has_text="build")
        .locator("button")
        .first.click()
    )
    await confirmation.get_by_role("button", name="Move", exact=True).click()
    await layout(pg, "tests", "build")
    await expect(groups.first.locator(".workspaceSession")).to_have_count(2)
    await expect(tabs).to_have_count(1)
    await tabs.first.dblclick()
    await pg.fill("#tabBar input", "Development")
    await pg.keyboard.press("Enter")
    await expect(pg.get_by_role("tabpanel", name="Development")).to_be_visible()
    await pg.fill("#search", "development")
    await expect(pg.locator(".workspaceSession:visible")).to_have_count(2)
    await pg.press("#search", "Enter")
    await expect(pg.locator("#quickQuery")).to_have_value("development")
    await expect(pg.locator("#quickResults [role=option]")).to_have_count(2)
    await pg.keyboard.press("Escape")
    await pg.fill("#search", "")
    await pg.click("#byHost")
    await drag(pg, session("logs"), panes.last, "Replace view")
    await confirmation.get_by_role("button", name="Move", exact=True).click()
    await layout(pg, "tests", "logs")
    await pg.locator("#undoNotices").get_by_text("Undo", exact=True).click()
    await ready(pg, ids["build"], True)
    await expect(panes).to_have_count(3)
    await expect(pg.locator("article.inputLocked")).to_have_count(1)
    print(
        "Cross-workspace confirmation, cancellation, partial transfer and view undo OK"
    )
    await pg.click("#byWorkspace")
    menu = (
        groups.first.locator(".workspaceSession")
        .filter(has_text="tests")
        .locator("button")
        .last
    )
    await menu.click()
    await pg.get_by_role("menuitem", name="Rename", exact=True).click()
    await pg.fill(".workspaceSession .rowRename input", "runner")
    await pg.keyboard.press("Enter")
    await expect(groups.first).to_contain_text("runner")
    await expect(panes.first.locator("[data-part=route]")).to_contain_text("runner")
    await (
        groups.first.locator(".workspaceSession")
        .filter(has_text="runner")
        .locator("button")
        .last.click()
    )
    await pg.get_by_role("menuitem", name="Delete session…").click()
    await confirmation.get_by_role("button", name="Cancel").click()
    await expect(groups.first).to_contain_text("runner")
    print("Tab name search, grouped rename and deletion cancellation OK")


async def move_to_tab(pg, ids):
    for name in ("build", "logs"):
        await pg.click(f'#local button[data-session="{ids[name]}"]')
        await ready(pg, ids[name], False)
    tabs = pg.locator("#terminalTabs [role=tab]")
    await drag(pg, pg.locator(".paneTitle"), tabs.first, "Move into tab")
    await layout(pg, "build", "logs")
    await expect(tabs).to_have_count(1)
    # Restore a pre-workspace snapshot with an extra copy of a live view.
    await pg.evaluate("""()=>{
        const duplicate=selectedTab.layout.children[0];
        sessionStorage.layout=JSON.stringify({tabs:[{layout:duplicate},{layout:selectedTab.layout}],selected:1});
    }""")
    await pg.reload()
    await ready(pg, ids["logs"], True)
    await layout(pg, "build", "logs")
    await expect(tabs).to_have_count(1)
    print("Move to background tab and restore one view per terminal OK")
    await expect(pg.locator("#recent")).to_be_hidden()
    await pg.click("article.focused [data-part=closePane]")
    await expect(pg.locator("#recent button")).to_have_count(1)
    await pg.click("#recent button")
    await ready(pg, ids["logs"], True)
    await expect(pg.locator("#recent")).to_be_hidden()
    await pg.click("#unlock")
    await ready(pg, ids["logs"], False)
    await pg.click("#splitX")
    # An explicit read-only request for an already visible terminal should
    # lock and focus it, leaving the empty split available for another task.
    await pg.click(f'#local button[data-session="{ids["logs"]}"]', button="right")
    await pg.get_by_role("menuitem", name="Open read-only").click()
    await ready(pg, ids["logs"], True)
    await expect(pg.locator(".emptySplit:visible")).to_have_count(1)
    await expect(pg.locator("article")).to_have_count(2)
    await drag(
        pg,
        pg.locator(f'#local button[data-session="{ids["tasks"]}"]'),
        tabs.last,
        "Move into tab",
    )
    await layout(pg, "logs", "tasks")
    await expect(pg.locator("article.inputLocked")).to_have_count(1)
    await pg.click("#byWorkspace")
    tasks = pg.locator(".workspaceSession").filter(has_text="tasks")
    await expect(tasks.locator("small")).to_have_text("Studio · logs")
    await drag(pg, tasks.locator("button").first, tabs.first, "Move into tab")
    await layout(pg, "build", "tasks")
    await expect(tasks.locator("small")).to_have_text("Studio · build")
    await tabs.last.click()
    await ready(pg, ids["logs"], True)
    print(
        "Recovery, explicit lock and session drops onto active and background tabs OK"
    )


async def native_blocks(pg, sid, build):
    rows = pg.locator(f'#local button[data-session="{sid}"]')
    tabs = pg.locator("#terminalTabs [role=tab]")
    await expect(rows).to_have_count(2)
    await expect(rows.last).to_contain_text("#2 Logs")
    await rows.first.click()
    await ready(pg, sid, False)
    await pg.click("#access")
    await ready(pg, sid, True)
    await rows.last.click()
    await ready(pg, sid, False)
    await expect(tabs).to_have_text(["native #1", "native #2 Logs"])
    await expect(pg.locator("#route")).to_contain_text("native #2 Logs")
    await pg.click("#byWorkspace")
    await pg.click("#createWorkspace")
    await pg.fill("#workspaceName", "Project")
    await pg.keyboard.press("Enter")
    groups = pg.locator("#workspaceList section")
    await (
        groups.last.locator(".workspaceSession")
        .filter(has_text="build")
        .locator("button")
        .first.drag_to(groups.first.locator(".workspaceOpen"))
    )
    await groups.first.locator(".workspaceSession button").first.click()
    await ready(pg, build, False)
    # Move the requested block into the split, bringing its sibling tab
    # into the same workspace without taking its input lock away.
    second = groups.last.locator(".workspaceSession").filter(has_text="native #2 Logs")
    await drag(
        pg, second.locator("button").first, pg.locator("article"), "Split right", x=0.9
    )
    await (
        pg.get_by_role("alertdialog")
        .get_by_role("button", name="Move", exact=True)
        .click()
    )
    await layout(pg, "build", "native")
    await ready(pg, sid, False)
    await expect(tabs).to_have_text(["build", "native #1"])
    await expect(groups.first.locator(".workspaceSession")).to_have_count(3)
    await expect(groups.first.locator(".workspaceOpen span")).to_have_text("2")
    await expect(groups.last).not_to_contain_text("native")
    await tabs.last.click()
    await ready(pg, sid, True)
    await tabs.first.click()
    await ready(pg, sid, False)
    await expect(pg.locator("article.focused [data-part=route]")).to_contain_text(
        "native #2 Logs"
    )
    await pg.reload()
    await ready(pg, sid, True)
    await layout(pg, "build", "native")
    await expect(tabs).to_have_text(["build", "native #1"])
    print("Distinct native block titles, group membership and independent locks OK")


async def overflowing_tabs(pg, ids):
    tabs = pg.locator("#terminalTabs [role=tab]")
    for label, sid in ids.items():
        await pg.click(f'#local button[data-session="{sid}"]')
        await ready(pg, sid, False)
        await tabs.last.press("F2")
        field = pg.locator("#terminalTabs input")
        await field.fill(f"Integration environment · {label}")
        await field.press("Enter")
    await tabs.last.press("Enter")
    await pg.set_viewport_size({"width": 1280, "height": 800})
    visible = """()=>{
      const list=document.querySelector('#terminalTabs');
      const box=list.getBoundingClientRect(), tab=selectedTab.row.getBoundingClientRect();
      return list.scrollWidth>list.clientWidth && tab.right<=box.right+1 && tab.left>=box.left-1;
    }"""
    await until(pg, visible)
    await expect(pg.locator(".xterm-helper-textarea")).to_be_focused()
    strip = pg.locator("#terminalTabs")
    offset = await strip.evaluate("el=>el.scrollLeft")
    await strip.hover()
    await pg.mouse.wheel(0, -240)
    await until(pg, "x=>document.querySelector('#terminalTabs').scrollLeft<x", offset)
    await expect(tabs.last).to_have_attribute("aria-selected", "true")
    await pg.keyboard.press("Alt+PageDown")
    await ready(pg, ids["build"], False)
    await until(pg, visible)
    await pg.keyboard.press("Alt+PageUp")
    await ready(pg, ids["shell"], False)
    await until(pg, visible)
    print("Active tab stays visible on resize, wheel browsing and wraparound OK")


async def main(engine):
    with tempfile.TemporaryDirectory() as directory:
        async with sandbox(Path(directory)) as sock, async_playwright() as p:
            ids = {
                name: cli(
                    sock,
                    "new",
                    name,
                    "--shell=none",
                    "--",
                    "sh",
                    "-c",
                    "stty -echo -icanon; exec cat",
                )
                for name in ("build", "logs", "tasks", "tests", "shell")
            }
            errors = []
            browser = await getattr(p, engine).launch(
                env=browser_env() if engine == "chromium" else None
            )
            try:
                pg = await login(browser, errors)
                await dragging(pg, ids)
                await pg.close()
                pg = await login(browser, errors)
                await menu_actions(pg, ids)
                await pg.close()
                pg = await login(browser, errors)
                await move_to_tab(pg, ids)
                await pg.close()
                pg = await login(browser, errors, width=1920)
                await overflowing_tabs(pg, ids)
                await pg.close()
                sid = cli(sock, "new", "native", "--shell=none", "--", "cat")
                cli(
                    sock,
                    "split",
                    "-s",
                    sid,
                    "--label",
                    "Logs",
                    "--shell=none",
                    "--",
                    "cat",
                )
                pg = await login(browser, errors)
                await native_blocks(pg, sid, ids["build"])
                await pg.close()
                assert not errors, errors
            finally:
                if errors:
                    print(errors)
                await browser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--browser", choices=("chromium", "firefox", "webkit"), default="chromium"
    )
    asyncio.run(main(parser.parse_args().browser))
