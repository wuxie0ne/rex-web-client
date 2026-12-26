"""Workspace membership, tab persistence, session navigation and undo."""

from playwright.async_api import expect

from tests.isolated import terminals
from tests.ui import (
    assert_page_input,
    create_workspace,
    draft,
    palette,
    part,
    ready,
    select_session,
    session_button,
    tab_buttons,
    terminal_page,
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
    await expect(pg.locator("#workspacePicker option:checked")).to_have_text("Frontend")
    await ready(pg, first, False)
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
    await pg.click("#terminalInputToggle")
    await ready(pg, first, True)
    await tabs.last.click()
    await ready(pg, third, True)
    await tabs.first.click()
    await ready(pg, first, True)
    await tabs.first.click(button="right")
    await pg.get_by_role("menuitem", name="Hide and keep running").click()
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
    await expect(pg.locator("#workspacePicker option:checked")).to_have_text(
        "Infrastructure"
    )
    await ready(pg, first, True)
    await row.locator("button").first.click()
    await ready(pg, first, True)
    await pg.click("#terminalInputToggle")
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
    # Focus mode must not persist a hidden sidebar or replace the focused PTY.
    mode = pg.locator("#immersion")
    sidebar = pg.locator("#sessionSidebar")
    saved = await pg.evaluate("localStorage.showSessions")
    stream = await pg.evaluate_handle("active.socket")
    await mode.click()
    await expect(sidebar).to_be_hidden()
    await expect(mode).to_have_accessible_name("Exit focus mode")
    await expect(pg.locator("article.focused .terminalInput")).to_be_focused()
    await assert_page_input(pg, True, 2)
    more = pg.locator("#layoutMore")
    await more.press("Enter")
    await pg.get_by_role("menuitem", name="Maximize pane").click()
    await expect(pg.locator("article:visible")).to_have_count(1)
    await palette(pg, ">exit focus mode")
    await expect(sidebar).to_be_visible()
    await expect(pg.locator("article:visible")).to_have_count(1)
    await pg.keyboard.press("Alt+z")
    await expect(pg.locator("article:visible")).to_have_count(2)
    assert await pg.evaluate("localStorage.showSessions") == saved
    assert await stream.evaluate("socket => socket === active.socket")
    await stream.dispose()
    # Upgrade a layout written by the single-workspace client.
    await pg.evaluate("sessionStorage.layout=JSON.stringify(selectedTab.layout)")
    await pg.reload()
    await ready(pg, second, False)
    await pg.click("#terminalInputToggle")
    await ready(pg, second, True)
    await assert_page_input(pg, False, 2)
    toggle = pg.locator("#terminalInputToggle")
    assert await toggle.get_attribute("aria-keyshortcuts") is None
    await tabs.first.press("Control+Shift+Enter")
    await assert_page_input(pg, False, 2)
    await toggle.click()
    await ready(pg, second, False)
    await expect(pg.locator("article.focused .terminalInput")).to_be_focused()
    await assert_page_input(pg, True, 2)
    screen = part(pg, "screen")
    bounds = await screen.bounding_box()
    await toggle.click()
    await assert_page_input(pg, False, 2)
    assert await screen.bounding_box() == bounds
    await toggle.click()
    await assert_page_input(pg, True, 2)
    await part(pg, "draftOpen").click()
    await draft(pg).locator("textarea").fill("never submit on lock")
    await pg.keyboard.press("Control+Shift+Enter")
    await assert_page_input(pg, True, 2)
    await pg.keyboard.press("Escape")
    await toggle.click()
    await assert_page_input(pg, False, 2)
    await expect(draft(pg)).to_have_count(0)
    assert await pg.evaluate("active.draft.read().value") == "never submit on lock"
    await ready(pg, second, True)
    await tabs.first.dblclick()
    field = pg.locator("#tabBar input")
    await field.fill("Build & logs")
    await field.press("Enter")
    await pg.click("#splitY")
    await pg.click("#addTab")
    await expect(tabs).to_have_count(2)
    await until(pg, "active.reusable() && term.options.disableStdin")
    third = await pg.evaluate("current.session_id")
    await pg.click("#terminalInputToggle")
    await ready(pg, third, False)
    await expect(pg.locator("article")).to_have_count(1)
    await tabs.first.drag_to(tabs.last)
    await expect(tabs.last).to_have_text("Build & logs")
    await pg.keyboard.press("Alt+PageDown")
    await expect(pg.locator("article")).to_have_count(3)
    await part(pg, "closePane").click()
    await tabs.first.click()
    await ready(pg, third, False)
    await session_button(pg, second).click(button="right")
    await expect(pg.get_by_role("menuitem", name="Open read-only")).to_have_count(0)
    await pg.get_by_role("menuitem", name="Open terminal", exact=True).click()
    await ready(pg, second, False)
    await assert_page_input(pg, True)
    await pg.evaluate(
        "sessionStorage.rexObservers = JSON.stringify([adeModel.paneKey(current)])"
    )
    await pg.reload()
    await ready(pg, second, False)
    assert await pg.evaluate("sessionStorage.getItem('rexObservers') === null")
    await expect(
        pg.locator('article [data-part="unlock"], article [data-part="access"]')
    ).to_have_count(0)
    await expect(tabs.last).to_have_text("Build & logs")
    await tabs.first.click()
    await ready(pg, third, False)
    await select_session(pg, first)
    await expect(tabs).to_have_count(2)
    await assert_page_input(pg, True)
    await expect(pg.locator("article:visible")).to_have_count(2)
    await part(pg, "hidePane").click()
    await ready(pg, second, False)
    await tabs.first.click()
    await ready(pg, third, False)
    await pg.locator("#undoNotices").get_by_text("Undo", exact=True).click()
    await ready(pg, first, False)
    await expect(pg.locator("article:visible")).to_have_count(2)
    await tabs.last.focus()
    await pg.keyboard.press("Delete")
    await ready(pg, third, False)
    await expect(tabs).to_have_count(1)
    await select_session(pg, first)
    print("Workspace tab migration, reorder, split focus, undo and close OK")


async def navigation(pg, first, second):
    await pg.keyboard.press("Control+Shift+k")
    await expect(pg.locator("#quickQuery")).to_be_focused()
    await pg.fill("#quickQuery", "@cat")
    await expect(pg.get_by_role("option")).to_have_count(1)
    await pg.keyboard.press("Escape")
    await expect(pg.locator(".terminalInput")).to_be_focused()
    await palette(pg, "Studio fixture-b")
    await ready(pg, second, False)
    await pg.click("#terminalInputToggle")
    await ready(pg, second, True)
    await part(pg, "screen").click()
    await pg.keyboard.press("q")
    await expect(part(pg, "pasteStatus")).to_contain_text(
        "Click the lock in the tab bar"
    )
    await pg.keyboard.press("Meta+Shift+Enter")
    await assert_page_input(pg, False)
    await pg.click("#terminalInputToggle")
    await ready(pg, second, False)
    await expect(pg.locator("article.focused .terminalInput")).to_be_focused()
    await pg.click("#terminalInputToggle")
    await ready(pg, second, True)
    await pg.keyboard.press("Alt+Backquote")
    await ready(pg, first, True)
    await pg.keyboard.press("Alt+Backquote")
    await ready(pg, second, True)
    await palette(pg, "fixture-a", shift=True)
    await ready(pg, first, True)
    await pg.click("#terminalInputToggle")
    await ready(pg, first, False)
    await pg.keyboard.press("Control+Shift+p")
    await expect(pg.locator("#quickQuery")).to_have_value(">")
    await pg.keyboard.press("ArrowDown")
    await expect(pg.locator("#quickQuery")).to_have_attribute(
        "aria-activedescendant", "quickResult1"
    )
    await pg.keyboard.press("Escape")
    # A task link navigates to an existing view without moving it. The
    # sidebar can then deliberately fill the same empty desktop split.
    linked = await pg.evaluate("current")
    await select_session(pg, second)
    await pg.click("#splitX")
    await pg.evaluate("target => visitPane(target)", linked)
    await ready(pg, first, False)
    await expect(tab_buttons(pg)).to_have_count(2)
    await tab_buttons(pg).last.click()
    await expect(pg.locator(".emptySplit:visible")).to_have_count(1)
    await select_session(pg, first)
    await expect(tab_buttons(pg)).to_have_count(1)
    await expect(pg.locator("article:visible")).to_have_count(2)
    print("Switcher, keyboard focus, linked views and explicit split placement OK")


async def sessions(pg, path, first, base):
    await palette(pg, ">Split right here")
    await until(
        pg, "panels.size===2 && active.reusable() && !term.options.disableStdin"
    )
    t = await pg.evaluate("current")
    assert t["session_id"] != first
    assert (await terminals(path))[t["session_id"]]["cwd"] == str(base)
    assert await pg.evaluate("id=>[...panels].some(p=>p.target.session_id===id)", first)
    await pg.keyboard.press("Alt+Shift+ArrowLeft")
    await until(pg, "id=>current?.session_id===id", first)
    await pg.keyboard.press("Alt+2")
    await until(pg, "id=>current?.session_id===id", t["session_id"])
    await pg.keyboard.press("Alt+z")
    await expect(pg.locator("#panes")).to_have_class("page zoomed")
    await pg.keyboard.press("Alt+z")
    await expect(pg.locator("#panes")).not_to_have_class("page zoomed")
    await part(pg, "draftOpen").click()
    await draft(pg).locator("textarea").fill("undo-draft")
    await pg.keyboard.press("Escape")
    await part(pg, "hidePane").click()
    await ready(pg, first, False)
    await pg.locator("#undoNotices").get_by_text("Undo", exact=True).click()
    await ready(pg, t["session_id"], False)
    assert await pg.evaluate("panels.size===2")
    await expect(pg.locator("article.focused .terminalDraft textarea")).to_have_value(
        "undo-draft"
    )
    await expect(
        pg.locator("article:not(.focused) .terminalDraft textarea")
    ).to_have_value("")
    await part(pg, "hidePane").click()
    await ready(pg, first, False)
    print("Same-directory shell, isolated split and view undo OK")
    session_id = t["session_id"]
    row = session_button(pg, session_id)
    await expect(row).to_have_count(1)
    await row.click()
    await ready(pg, session_id, False)
    await expect(pg.locator(".terminalDraft textarea")).to_have_value("undo-draft")
    print("Reopened the same live terminal from the host list OK")


async def sync(browser, pg, first):
    # A blank device must not prevent an older browser from importing its layout.
    await pg.evaluate("""()=>{
        sessionStorage.layout=JSON.stringify({workspaces:[
          {tabs:[{layout:{}}]},
          {name:"Imported",members:[],tabs:[{layout:{},name:"Saved"}]}
        ],current:1});
    }""")
    await pg.reload()
    await expect(tab_buttons(pg)).to_have_text("Saved")
    await expect(pg.locator("#workspacePicker option:checked")).to_have_text("Imported")
    await pg.select_option("#workspacePicker", index=0)
    await select_session(pg, first)
    async with terminal_page(browser) as other:
        await ready(other, first, False)
        await other.click("#terminalInputToggle")
        await ready(other, first, True)
        await ready(pg, first, False)
        await expect(other.locator("#workspacePicker option")).to_have_count(2)
        await pg.click("#byWorkspace")
        await create_workspace(pg, "Shared")
        await expect(other.locator("#workspacePicker option")).to_have_count(3)
        await ready(other, first, True)
        await expect(other.locator("#workspacePicker option:checked")).to_have_text(
            "Unassigned"
        )
        await other.select_option("#workspacePicker", label="Shared")
        await tab_buttons(other).first.press("F2")
        await other.locator("#tabBar input").fill("Shared tab")
        await other.keyboard.press("Enter")
        await expect(tab_buttons(pg)).to_have_text("Shared tab")
        await pg.click("#splitX")
        await expect(other.locator("article")).to_have_count(2)
        await other.select_option("#workspacePicker", index=0)
        await ready(other, first, True)
        await expect(pg.locator("#workspacePicker option:checked")).to_have_text(
            "Shared"
        )

        # Drop one write, then let another client commit before the retry.
        await other.route("**/api/workspaces", lambda r: r.abort(), times=1)
        await tab_buttons(other).first.press("F2")
        await other.locator("#tabBar input").fill("Offline edit")
        await other.keyboard.press("Enter")
        await expect(
            other.get_by_text("Workspaces are out of sync.", exact=False)
        ).to_be_visible()
        await create_workspace(pg, "Winner")
        await expect(other.locator("#workspacePicker option")).to_have_count(4)
        await expect(
            other.get_by_text("Workspace conflict.", exact=False)
        ).to_be_visible()
        assert await other.evaluate(
            'sessionStorage.rexLayoutConflict.includes("Offline edit")'
        )
        await expect(tab_buttons(other).first).not_to_have_text("Offline edit")
        await ready(other, first, True)

        # Retry a failed move without changing the other browser's selection.
        await pg.route("**/api/workspaces", lambda r: r.abort(), times=1)
        row = pg.locator(".workspaceSession").filter(has_text="fixture-a")
        await row.locator("button").first.drag_to(
            pg.locator(".workspaceOpen").filter(has_text="Imported")
        )
        await expect(pg.locator("#workspacePicker option:checked")).to_have_text(
            "Imported"
        )
        await ready(pg, first, False)
        await other.click("#byWorkspace")
        await expect(other.locator("#workspaceList section").first).to_contain_text(
            "fixture-a", timeout=8000
        )
        await expect(other.locator("#workspacePicker option:checked")).to_have_text(
            "Unassigned"
        )
        await other.select_option("#workspacePicker", label="Imported")
        await expect(tab_buttons(other)).to_have_count(2)
        await tab_buttons(other).last.click()
        await ready(other, first, True)
        await ready(pg, first, False)
    print(
        "Legacy import, independent locks and selection, live sync and conflict recovery OK"
    )
