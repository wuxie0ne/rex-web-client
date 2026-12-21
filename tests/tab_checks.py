"""Workspace membership, tab persistence, session navigation and undo."""

from playwright.async_api import expect

from rexapi import TERM, Rex, attach
from tests.ui import (
    create_workspace,
    draft,
    palette,
    part,
    ready,
    select_session,
    session_button,
    tab_buttons,
    until,
)


async def workspaces(pg, first, second):
    await pg.click("#splitX")
    await select_session(pg, second)
    await pg.click("#byWorkspace")
    groups = pg.locator("#workspaceList section")
    tabs = tab_buttons(pg)
    for name in ["Frontend", "Infrastructure"]:
        await create_workspace(pg, name)
    await expect(groups).to_have_count(3)
    await expect(groups.last).to_contain_text("Unassigned")
    row = pg.locator(".workspaceSession").filter(
        has=pg.get_by_text("fixture-a", exact=True)
    )
    await row.locator("button").first.drag_to(groups.first.locator(".workspaceOpen"))
    await expect(groups.first).to_contain_text("fixture-a")
    await expect(groups.last).to_contain_text("fixture-b")
    await groups.first.locator(".workspaceToggle").click()
    await expect(row).to_be_hidden()
    await groups.first.locator(".workspaceOpen").click()
    await expect(row).to_be_visible()
    await ready(pg, first, False)
    await expect(pg.locator("article")).to_have_count(1)
    await pg.click("#addTab")
    await expect(tabs).to_have_count(2)
    await until(pg, "active.reusable() && !term.options.disableStdin")
    third = await pg.evaluate("current.session_id")
    await expect(groups.first.locator(".workspaceSession")).to_have_count(2)
    await groups.last.locator(".workspaceOpen").click()
    await ready(pg, second, False)
    await expect(tabs).to_have_count(1)
    await pg.select_option("#workspacePicker", label="Frontend")
    await ready(pg, third, False)
    await tabs.first.click()
    await ready(pg, first, False)
    await pg.click("#access")
    await ready(pg, first, True)
    await tabs.last.click()
    await ready(pg, third, False)
    await tabs.first.click()
    await ready(pg, first, True)
    await tabs.first.press("Delete")
    await expect(groups.first.locator(".workspaceSession")).to_have_count(2)
    await expect(tabs).to_have_count(1)
    await pg.reload()
    await ready(pg, third, True)
    await expect(groups.first).to_contain_text("fixture-a")
    await row.locator("button").last.click()
    await pg.get_by_role("menuitem", name="Move to workspace").click()
    await pg.select_option("#moveDestination", label="Infrastructure")
    await pg.click("#workspaceSubmit")
    await expect(groups.nth(1)).to_contain_text("fixture-a")
    await row.locator("button").first.click()
    await ready(pg, first, False)
    await expect(tabs).to_have_count(1)
    await groups.nth(1).get_by_role("button", name="Manage workspace").click()
    await pg.get_by_role("menuitem", name="Delete workspace…").click()
    await pg.get_by_role("alertdialog").locator(".primary").click()
    await expect(groups).to_have_count(2)
    await expect(groups.last).to_contain_text("fixture-a")
    await expect(groups.last).to_contain_text("fixture-b")
    await pg.click("#byHost")
    await select_session(pg, third)
    await expect(pg.locator("#workspacePicker option:checked")).to_have_text("Frontend")
    print("Session membership, split transfer, input intent and desktop deletion OK")


async def workspace_tabs(pg, first, second):
    tabs = tab_buttons(pg)
    await pg.click("#splitX")
    await select_session(pg, second)
    await expect(tabs).to_have_count(1)
    # Upgrade a layout written by the single-workspace client.
    await pg.evaluate("sessionStorage.layout=JSON.stringify(selectedTab.layout)")
    await pg.reload()
    await ready(pg, second, True)
    await expect(pg.locator("article.inputLocked")).to_have_count(2)
    await tabs.first.dblclick()
    field = pg.locator("#tabBar input")
    await field.fill("Build & logs")
    await field.press("Enter")
    await pg.click("#splitY")
    await pg.click("#addTab")
    await expect(tabs).to_have_count(2)
    await until(pg, "active.reusable() && !term.options.disableStdin")
    third = await pg.evaluate("current.session_id")
    await expect(pg.locator("article")).to_have_count(1)
    await tabs.first.drag_to(tabs.last)
    await expect(tabs.last).to_have_text("Build & logs")
    await pg.keyboard.press("Alt+PageDown")
    await expect(pg.locator("article")).to_have_count(3)
    await part(pg, "closePane").click()
    await tabs.first.click()
    await ready(pg, third, False)
    await session_button(pg, second).click(button="right")
    await pg.get_by_role("menuitem", name="Open read-only").click()
    await ready(pg, second, True)
    await expect(pg.locator("article.inputLocked")).to_have_count(2)
    await pg.reload()
    await ready(pg, second, True)
    await expect(tabs.last).to_have_text("Build & logs")
    await tabs.first.click()
    await ready(pg, third, True)
    await select_session(pg, first)
    await expect(tabs).to_have_count(2)
    await expect(pg.locator("article.inputLocked")).to_have_count(1)
    await expect(pg.locator("article:visible")).to_have_count(2)
    await part(pg, "closePane").click()
    await ready(pg, second, True)
    await tabs.first.click()
    await ready(pg, third, True)
    await pg.locator("#undoNotices").get_by_text("Undo", exact=True).click()
    await ready(pg, first, True)
    await expect(pg.locator("article:visible")).to_have_count(2)
    await tabs.last.focus()
    await pg.keyboard.press("Delete")
    await ready(pg, third, True)
    await expect(tabs).to_have_count(1)
    await select_session(pg, first)
    print("Workspace tab migration, reorder, split focus, undo and close OK")


async def navigation(pg, first, second):
    await pg.keyboard.press("Control+Shift+k")
    await expect(pg.locator("#quickQuery")).to_be_focused()
    await pg.fill("#quickQuery", "@cat")
    await expect(pg.get_by_role("option")).to_have_count(1)
    await pg.keyboard.press("Escape")
    await expect(pg.locator(".xterm-helper-textarea")).to_be_focused()
    await palette(pg, "Studio fixture-b")
    await ready(pg, second, True)
    await pg.keyboard.press("Alt+Backquote")
    await ready(pg, first, True)
    await pg.keyboard.press("Alt+Backquote")
    await ready(pg, second, True)
    await palette(pg, "fixture-a", True)
    await ready(pg, first, False)
    await pg.keyboard.press("Control+Shift+p")
    await expect(pg.locator("#quickQuery")).to_have_value(">")
    await pg.keyboard.press("ArrowDown")
    await expect(pg.locator("#quickQuery")).to_have_attribute(
        "aria-activedescendant", "quickResult1"
    )
    await pg.keyboard.press("Escape")
    print("Switcher, program filter, keyboard, focus and read-only backtracking OK")


async def sessions(pg, path, first, base):
    await palette(pg, ">Split right here")
    await until(
        pg, "panels.size===2 && active.reusable() && !term.options.disableStdin"
    )
    t = await pg.evaluate("current")
    assert t["session_id"] != first
    async with Rex(path) as r:
        ref = await attach(r, t["session_id"], t["block_id"])
        proc = await r.call(TERM + ".process", **ref, args={})
        assert proc["child"]["cwd"] == str(base)
    assert await pg.evaluate("id=>[...panels].some(p=>p.target.session_id===id)", first)
    await part(pg, "draftOpen").click()
    await draft(pg).locator("textarea").fill("undo-draft")
    await pg.keyboard.press("Escape")
    await part(pg, "closePane").click()
    await ready(pg, first, False)
    await pg.locator("#undoNotices").get_by_text("Undo", exact=True).click()
    await ready(pg, t["session_id"], True)
    assert await pg.evaluate("panels.size===2")
    await expect(pg.locator("article.focused .terminalDraft textarea")).to_have_value(
        "undo-draft"
    )
    await expect(
        pg.locator("article:not(.focused) .terminalDraft textarea")
    ).to_have_value("")
    await part(pg, "closePane").click()
    await ready(pg, first, False)
    print("Same-directory shell, isolated split and read-only view undo OK")
    session_id = t["session_id"]
    row = session_button(pg, session_id)
    await expect(row).to_have_count(1)
    order = await pg.locator("#local button[data-session]").evaluate_all(
        "rows=>rows.map(b=>b.dataset.session)"
    )
    await row.click(button="right")
    await pg.get_by_role("menuitem", name="Close session…").click()
    await (
        pg.get_by_role("alertdialog")
        .get_by_role("button", name="Close session")
        .click()
    )
    await expect(row).to_have_count(0)
    item = pg.locator("#undoNotices > div").filter(has_text="Closed session")
    await item.get_by_text("Undo", exact=True).click()
    await expect(row).to_have_count(1)
    after = await pg.locator("#local button[data-session]").evaluate_all(
        "rows=>rows.map(b=>b.dataset.session)"
    )
    assert after == order
    await row.click()
    await ready(pg, session_id, False)
    await expect(pg.locator(".terminalDraft textarea")).to_have_value("undo-draft")
    print("Rex close lease and restore with original ID and order OK")
