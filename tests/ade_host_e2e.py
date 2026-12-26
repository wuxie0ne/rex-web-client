"""Independent ADE path with Ghostty, real PTYs, desktop and phone clients."""

import asyncio
import shutil

from playwright.async_api import async_playwright, expect

from tests.ade_fixture import web_ade
from tests.ui import browser_env, part, ready, session_button, sign_in, until


async def command(pg, words):
    await pg.evaluate("active.focus()")
    await pg.keyboard.type(words)
    await pg.keyboard.press("Enter")


async def vim(pg, root):
    """Exercise block selection in Vim, then check bytes written by the PTY."""
    if not shutil.which("vim"):
        return
    path = root / "block.txt"
    path.write_text("1first\n2second\n")
    await command(pg, f"vim -Nu NONE -i NONE -n {path}")
    await until(
        pg, "term.buffer.active.type==='alternate' && visible().includes('1first')"
    )
    await pg.context.grant_permissions(["clipboard-read", "clipboard-write"])
    await pg.evaluate("navigator.clipboard.writeText('iSHOULD_NOT_PASTE')")
    await pg.keyboard.press("Control+v")
    await pg.keyboard.type("jx")
    await until(pg, "visible().includes('first\\nsecond')")
    await pg.keyboard.type(":wq")
    await pg.keyboard.press("Enter")
    await until(pg, "term.buffer.active.type!=='alternate'")
    assert path.read_text() == "first\nsecond\n"


async def phone_reply(browser, pg, sid, root):
    grid = await pg.evaluate("[term.cols,term.rows]")
    async with await browser.new_page(
        viewport={"width": 390, "height": 844},
        is_mobile=True,
        has_touch=True,
    ) as phone:
        errors = []
        phone.on("pageerror", errors.append)
        phone.set_default_timeout(7500)
        await sign_in(phone, "zh-CN")
        await phone.wait_for_function("() => window.activePane && layoutReady")
        await ready(phone, sid, True)
        await until(phone, 'active.owner==="other"')
        assert await phone.evaluate("[term.cols,term.rows]") == grid
        await phone.tap("#terminalInputToggle")
        await ready(phone, sid, False)
        path = root / "phone"
        await phone.evaluate(
            'cmd => term.input(cmd+"\\r")', f"printf from-phone >{path}"
        )
        async with asyncio.timeout(5):
            while not path.exists() or path.read_text() != "from-phone":
                await asyncio.sleep(0.02)
        assert await pg.evaluate("[term.cols,term.rows]") == grid
        assert await pg.evaluate('active.owner==="self" && !term.options.disableStdin')
        await phone.reload()
        await phone.wait_for_function("() => window.activePane && layoutReady")
        await ready(phone, sid, False)
        assert await phone.evaluate("[term.cols,term.rows]") == grid
        assert not errors, errors


async def split_focus(pg, left, right):
    async def cursors(enabled):
        await until(
            pg,
            """enabled => panels.size === 2 && [...panels].every(p => {
              const t = p.term, r = t.renderer;
              if (!t.wasmTerm.getCursor().visible) return false;
              return enabled && p === active
                ? document.activeElement === t.textarea && Number.isFinite(r.nextCursorBlink)
                : !r.lastCursorShown && !Number.isFinite(r.nextCursorBlink);
            })""",
            enabled,
        )

    await cursors(True)
    other = pg.locator("article:not(.focused)")
    await other.locator(".paneTitle .paneHost").click()
    await ready(pg, left, False)
    await cursors(True)
    grip = await pg.locator(".divider").bounding_box()
    await pg.mouse.move(grip["x"] + 2, grip["y"] + 20)
    await pg.mouse.down()
    await pg.mouse.move(grip["x"] + 24, grip["y"] + 20)
    await pg.mouse.up()
    await cursors(True)
    await pg.keyboard.type("printf 'FOCUS-%s\\n' LEFT")
    await pg.keyboard.press("Enter")
    await until(pg, "visible().includes('FOCUS-LEFT')")
    await pg.keyboard.press("Control+Shift+f")
    await cursors(False)
    await pg.keyboard.press("Escape")
    await cursors(True)
    await other.locator("[data-part=viewport]").click(position={"x": 60, "y": 2})
    await ready(pg, right, False)
    await cursors(True)
    await pg.click("#terminalInputToggle")
    await ready(pg, right, True)
    assert await pg.evaluate("[...panels].every(p => p.term.options.disableStdin)")
    await cursors(False)
    await pg.click("#terminalInputToggle")
    await ready(pg, right, False)
    await cursors(True)
    await other.locator(".ghostty canvas").click(position={"x": 60, "y": 30})
    await ready(pg, left, False)
    await cursors(True)
    await other.locator(".ghostty canvas").click(position={"x": 60, "y": 30})
    await ready(pg, right, False)
    await cursors(True)
    assert not await pg.evaluate("visible().includes('FOCUS-LEFT')")


async def desktop(browser, pg, root):
    await pg.add_init_script(r"""
    window.visible=()=>{
      const a=term.buffer.active;
      return Array.from({length:term.rows},(_,i)=>
        a.getLine(a.baseY+i)?.translateToString(true)).join("\n")
    };
    """)
    await sign_in(pg, "en")
    await expect(pg.locator("#hosts > [data-host=studio] h3 .online")).to_be_visible()
    await pg.click("#machineOpen")
    await expect(pg.locator("#addMachine")).to_be_hidden()
    await expect(pg.locator("#engine")).to_be_hidden()
    await expect(pg.locator("#adeHostHint")).to_contain_text("ADE hosts use Ghostty")
    card = pg.locator(".machineCard[data-host=studio]")
    await card.get_by_role("button", name="Test").click()
    await expect(card.locator("output")).to_contain_text("herdr-core")
    await pg.click("#machineClose")
    await pg.click("#overviewOpen")
    await expect(pg.locator("#overviewGrid")).to_contain_text("herdr-core")
    await pg.click("#terminalHome")
    await pg.locator("#newSession").click()
    await until(
        pg, 'active?.term && !term.options.disableStdin && active.owner==="self"'
    )
    assert await pg.evaluate("term.engine") == "ghostty"
    sid = await pg.evaluate("current.session_id")
    assert sid.startswith("term:")
    first = session_button(pg, sid, "studio")
    await command(pg, "printf 'ADE-%s\\n' START")
    await until(pg, "visible().includes('ADE-START')")
    await vim(pg, root)
    await phone_reply(browser, pg, sid, root)

    # A dropped viewer follows the page switch. Dropping the old input
    # grant cannot replay a command already received by the PTY.
    path = root / "count"
    await command(pg, f"printf x >>{path}")
    await until(pg, "visible().includes('printf x')")
    old = await pg.evaluate("generation")
    await pg.evaluate("socket.close()")
    await until(pg, "n => generation>n", old)
    await ready(pg, sid, False)
    assert path.read_text() == "x"
    await ready(pg, sid, False)
    await command(pg, "printf 'LEFT-%s\\n' PANE")
    await until(pg, "visible().includes('LEFT-PANE')")
    await pg.click("#splitX")
    await part(pg, "start").click()
    await until(
        pg,
        "sid => current && current.session_id!==sid && term && !term.options.disableStdin",
        sid,
    )
    other = await pg.evaluate("current.session_id")
    close_tab = pg.locator("#terminalTabs .selected > button:last-of-type")
    await expect(close_tab).to_have_attribute(
        "title", "Close tab and keep sessions running"
    )
    await command(pg, "printf 'RIGHT-%s\\n' PANE")
    await until(pg, "visible().includes('RIGHT-PANE')")
    assert not await pg.evaluate("visible().includes('LEFT-PANE')")
    await split_focus(pg, sid, other)
    second = session_button(pg, other, "studio")
    await second.locator("..").locator(".more").click()
    await pg.get_by_role("menuitem", name="Move up", exact=True).click()
    await expect(pg.locator("#hosts button[data-session]").first).to_have_attribute(
        "data-session", other
    )
    await part(pg, "hidePane").click()
    await ready(pg, sid, False)
    await expect(pg.locator("#terminalPanel article")).to_have_count(1)
    assert not await pg.evaluate("visible().includes('RIGHT-PANE')")
    # Another program can publish a new title while the pointer is down.
    # Wait for the real host event before releasing on the session button.
    go = root / "title-go"
    await command(
        pg,
        f"while [ ! -f {go} ]; do sleep .02; done; printf '\\033]2;changed-title\\007'",
    )
    # A feed snapshot should decorate its changed tree once, with the new
    # activity, and leave unrelated host controls attached.
    await first.evaluate("""button => {
      const header = button.closest("section").querySelector("h3");
      const observer = new MutationObserver(records => {
        if (button.dataset.detail !== "changed-title") return;
        observer.disconnect();
        window.titlePaints = records.filter(r => r.attributeName === "title").length;
        window.keptHeader = header.isConnected;
      });
      observer.observe(button, {attributeFilter: ["data-detail", "title"]});
    }""")
    await second.hover()
    await pg.mouse.down()
    try:
        go.touch()
        await expect(first).to_have_attribute("data-detail", "changed-title")
        assert await pg.evaluate("titlePaints === 1 && keptHeader")
    finally:
        await pg.mouse.up()
    await ready(pg, other, False)
    await until(pg, "document.activeElement === term.textarea")
    await until(pg, "visible().includes('RIGHT-PANE')")
    await part(pg, "closePane").click()
    await pg.locator(".confirmation .danger").click()
    await expect(session_button(pg, other, "studio")).to_have_count(0)
    await expect(first).to_be_visible()
    await first.click()
    await ready(pg, sid, False)
    await expect(close_tab).to_have_attribute("title", "End terminal")
    await close_tab.click()
    await pg.locator(".confirmation .danger").click()
    await expect(first).to_have_count(0)
    await expect(part(pg, "welcome")).to_be_visible()
    await expect(pg.locator("#terminalTabs [role=tab]")).to_have_count(1)


async def presets(pg, root):
    # An older terminal-only preset must still launch once in each directory.
    dest = root / "project"
    dest.mkdir()
    await pg.evaluate(
        """([cwd, project]) => {
          localStorage.rexWorkspacePresets = JSON.stringify([{id: 'old', name: 'Pair',
            slots: [{host: 'studio', cwd}, {host: 'studio', cwd: project, split: 'vertical'}]}]);
          openPresetDialog();
        }""",
        [str(root), str(dest)],
    )
    await pg.click("#presetList .primary")
    await expect(pg.locator("#hosts button[data-session]")).to_have_count(2)
    await pg.wait_for_function(
        """cwd => panels.size === 2 && workInfo(current)?.cwd === cwd""", arg=str(dest)
    )
    await pg.evaluate("dir => openResource(active, 'files', dir)", str(dest))
    await expect(pg.get_by_role("tree")).to_be_visible()
    await pg.evaluate("openPresetDialog()")
    await pg.fill("#presetName", "Pair with files")
    await pg.click("#presetSave")
    await pg.locator("#presetList .primary").first.click()
    await expect(pg.locator("#hosts button[data-session]")).to_have_count(4)
    await expect(pg.locator("article.resourcePane")).to_have_count(1)
    await pg.wait_for_function(
        """([left, right]) => {
          const leaves = adeModel.tabLeaves(selectedTab.layout);
          return selectedTab.layout.direction === 'vertical' && leaves.length === 3 &&
            workInfo(leaves[0].target)?.cwd === left &&
            workInfo(leaves[1].target)?.cwd === right &&
            leaves[2].target?.view?.path === right;
        }""",
        arg=[str(root), str(dest)],
    )

    # Save both tabs, then lose the second shell's reply after the host
    # accepted it. Retry must not restart the batch or create another PTY.
    await pg.evaluate("openPresetDialog()")
    await pg.fill("#presetName", "Development")
    await pg.get_by_role("button", name="Save workspace template").click()
    keys = []
    held, release = asyncio.Event(), asyncio.Event()

    async def interrupt(route):
        request = route.request
        if request.method != "POST":
            return await route.continue_()
        keys.append(request.post_data_json["key"])
        if len(keys) == 2:
            response = await route.fetch()
            assert response.ok
            return await route.abort()
        if len(keys) == 6:
            response = await route.fetch()
            held.set()
            await release.wait()
            return await route.fulfill(response=response)
        await route.continue_()

    await pg.route("**/api/studio/sessions", interrupt)
    await pg.get_by_role("button", name="Open new workspace").click()
    await pg.locator("#presetDialog").get_by_role("button", name="Retry").click()
    await expect(pg.locator("#workspacePicker option:checked")).to_have_text(
        "Development"
    )
    await expect(pg.locator("#terminalTabs [role=tab]")).to_have_count(2)
    await expect(pg.locator("#hosts button[data-session]")).to_have_count(8)
    assert len(keys) == 5 and keys[1] == keys[2] and len(set(keys)) == 4
    await until(pg, "panels.size === 3 && !sessionStorage.rexPendingRevision")
    await pg.reload()
    await pg.select_option("#workspacePicker", label="Unassigned")
    await pg.evaluate("openPresetDialog()")
    await pg.get_by_role("button", name="Return to open workspace").click()
    await expect(pg.locator("#workspacePicker option:checked")).to_have_text(
        "Development"
    )
    assert len(keys) == 5

    # Stop during an outstanding create. Its terminal survives without
    # replacing the workspace or sending the remaining launch requests.
    await pg.evaluate("openPresetDialog()")
    await pg.get_by_role("button", name="Open new workspace").click()
    try:
        await asyncio.wait_for(held.wait(), 5)
        await pg.keyboard.press("Escape")
        await expect(pg.locator("#presetDialog")).to_be_hidden()
    finally:
        release.set()
    await expect(pg.locator("#hosts button[data-session]")).to_have_count(9)
    await expect(pg.locator("#workspacePicker option:checked")).to_have_text(
        "Development"
    )
    assert len(keys) == 6
    await pg.unroute("**/api/studio/sessions", interrupt)


async def main():
    async with (
        web_ade() as (root, _),
        async_playwright() as p,
        await p.chromium.launch(env=browser_env()) as browser,
        await browser.new_page(viewport={"width": 1400, "height": 860}) as pg,
    ):
        errors = []
        pg.set_default_timeout(8500)
        pg.on("pageerror", errors.append)
        await desktop(browser, pg, root)
        await presets(pg, root)
        assert not errors, errors


if __name__ == "__main__":
    asyncio.run(main())
