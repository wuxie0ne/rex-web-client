"""Desktop layout, native session actions and read-only restoration on B and C."""

from pathlib import Path

from playwright.async_api import expect

import server
from probe import cli
from tests.local_checks import DESKTOP
from tests.ui import draft, part, session_button, sign_in, until


async def cursor_modes(pg):
    assert "smooth" in await pg.evaluate("glides")
    for mode, reduced, expected in (
        ("spring", "no-preference", "spring"),
        ("off", "no-preference", 0),
        ("smooth", "reduce", 0),
    ):
        await pg.emulate_media(reduced_motion=reduced)
        await pg.evaluate(
            """m=>{glides.length=0; prefs.cursorMotion=m;term.focus()}""", mode
        )
        await pg.keyboard.type("echo motion" + mode)
        await pg.keyboard.press("Enter")
        await until(
            pg,
            "m=>Array.from({length:term.rows},(_,i)=>term.buffer.active.getLine(i)?.translateToString(true)).includes('motion'+m)",
            mode,
        )
        await pg.wait_for_timeout(180)
        frames = await pg.evaluate("glides")
        assert expected in frames if expected else not frames, frames
    await pg.emulate_media(reduced_motion="no-preference")
    print("Smooth, spring, disabled and reduced motion OK")


async def cursor_path(pg):
    # Sample the visible cursor on every paint, not just the animation API.
    await pg.evaluate("term.focus()")
    await pg.keyboard.type("x" * 32)
    await until(pg, "term.buffer.active.cursorX===32")
    await pg.wait_for_timeout(250)
    await pg.evaluate("""()=>{
      const grid=term.element.querySelector('.terminalGrid');
      const layer=grid.querySelector('.cursorGlide');
      window.pathFrames=[];
      const start=grid.getBoundingClientRect();
      const row=term.buffer.active.cursorY;
      window.followCursor=true;
      function sample(){
        if(!window.followCursor)return;
        const box=layer.getBoundingClientRect();
        if(getComputedStyle(layer).opacity==='1'){
          pathFrames.push([(box.x-start.x)*term.cols/start.width,
            (box.y-start.y)*term.rows/start.height-row,
            grid.querySelectorAll('.xterm-cursor').length]);
        }
        requestAnimationFrame(sample);
      }
      const hook=term.onRender(()=>{
        if(layer.style.opacity==="1"){hook.dispose();sample();}
      });
    }""")
    await pg.keyboard.press("Enter")
    await until(pg, "term.buffer.active.cursorX===0 && pathFrames.length>0")
    await pg.wait_for_timeout(300)
    frames = await pg.evaluate("()=>{followCursor=false;return pathFrames}")
    assert frames[0][0] > 29 and abs(frames[0][1]) < 0.1, frames
    assert any(2 < x < 30 and 0 < y < 1 for x, y, _ in frames), frames
    assert all(native == 0 for _, _, native in frames), frames
    assert frames[-1][0] < 1 and abs(frames[-1][1] - 1) < 0.1, frames
    if await pg.evaluate("active.root.dataset.renderer==='dom'"):
        await expect(pg.locator("article.focused .xterm-cursor")).to_have_count(1)
    print(
        "Enter glide (column, row offset)",
        [(round(x, 1), round(y, 2)) for x, y, _ in frames],
    )


async def clipboard(pg, row):
    await pg.fill("#search", "/" + Path.cwd().parent.name)
    await expect(row).to_be_visible()
    await pg.fill("#search", "")
    await part(pg, "route").click()
    await pg.keyboard.press("Escape")
    actions = pg.locator("#contextActions")
    screen = pg.locator("article.focused .terminalGrid")
    await screen.click(button="right")
    await expect(actions.get_by_text("粘贴")).to_be_enabled()
    await pg.keyboard.press("Enter")
    await expect(actions).to_be_focused()
    await pg.keyboard.press("End")
    await expect(actions.get_by_text("关闭视图")).to_be_focused()
    await pg.keyboard.press("Escape")
    await expect(actions).to_be_hidden()
    await screen.click(button="right", modifiers=["Shift"])
    await expect(actions).to_be_hidden()
    await screen.click(button="right")
    await actions.get_by_text("全选").click()
    assert await pg.evaluate("term.hasSelection()")
    await pg.context.grant_permissions(["clipboard-read", "clipboard-write"])
    await screen.click(button="right")
    grid = await screen.bounding_box()
    await actions.get_by_text("复制", exact=True).click()
    feedback = part(pg, "pasteStatus")
    await expect(feedback).to_have_text("已复制")
    await expect(feedback).to_have_attribute("data-tone", "check")
    await expect(feedback.locator("svg")).to_be_visible()
    assert await screen.bounding_box() == grid
    await pg.wait_for_function(
        "async()=> (await navigator.clipboard.readText()).includes('B-ready')"
    )
    await expect(feedback).to_be_empty(timeout=2500)
    await pg.evaluate("term.clearSelection()")
    await pg.evaluate('navigator.clipboard.writeText("context-paste")')
    await screen.click(button="right")
    await actions.get_by_text("粘贴").click()
    await pg.wait_for_function(
        "()=>Array.from({length:term.rows},(_,i)=>term.buffer.active.getLine(i)?.translateToString(true)).some(line=>line?.includes('context-paste'))"
    )
    await pg.evaluate(r"""() => {
        window.mouseReports = 0;
        window.pasteCount = 0;
        term.onData(s => {
            if (s.startsWith("\x1b[<")) mouseReports++;
            if (s.includes("clip-line")) pasteCount++;
        });
        term.focus();
    }""")
    await pg.evaluate('navigator.clipboard.writeText("clip-line\\nnext")')
    await pg.keyboard.press("Control+Shift+v")
    paste_confirm = pg.get_by_role("alertdialog")
    await expect(paste_confirm).to_be_visible()
    await paste_confirm.get_by_role("button", name="取消").click()
    await expect(paste_confirm).to_be_hidden()
    assert await pg.evaluate("pasteCount") == 0
    # Some keyboards deliver insertFromPaste without a ClipboardEvent.
    await pg.evaluate(r"""() => {
        term.focus();
        term.textarea.dispatchEvent(new InputEvent("beforeinput", {
            inputType:"insertFromPaste", data:"clip-line\nnext", bubbles:true, cancelable:true
        }));
    }""")
    assert await pg.evaluate("pasteCount") == 0
    await expect(paste_confirm).to_be_visible()
    await paste_confirm.get_by_role("button", name="取消").click()
    await pg.evaluate("term.focus()")
    await pg.evaluate(r"""() => new Promise(resolve =>
        term.write("\x1b[?2004h\x1b[?1000h\x1b[?1006h",resolve))""")
    await pg.keyboard.press("Control+Shift+v")
    await until(pg, "pasteCount===1")
    # A single gesture can surface through both events. A second, deliberate
    # paste with the same contents must still work.
    await pg.evaluate(r"""() => {
        const data = "clip-line";
        const clipboardData = new DataTransfer();
        clipboardData.setData("text/plain", data);
        term.textarea.dispatchEvent(new ClipboardEvent("paste", {
            clipboardData, bubbles:true, cancelable:true
        }));
        term.textarea.dispatchEvent(new InputEvent("beforeinput", {
            inputType:"insertFromPaste", data, bubbles:true, cancelable:true
        }));
    }""")
    assert await pg.evaluate("pasteCount") == 2
    await pg.evaluate("new Promise(resolve => setTimeout(resolve, 0))")
    await pg.evaluate("""() => term.textarea.dispatchEvent(new InputEvent("beforeinput", {
        inputType:"insertFromPaste", data:"clip-line", bubbles:true, cancelable:true
    }))""")
    assert await pg.evaluate("pasteCount") == 3
    await screen.click(button="right")
    await expect(actions).to_be_hidden()
    count = await pg.evaluate("mouseReports")
    assert count > 0
    await screen.click(button="right", modifiers=["Alt"])
    await expect(actions).to_be_visible()
    await pg.keyboard.press("Escape")
    await screen.click(button="right", modifiers=["Shift"])
    await expect(actions).to_be_hidden()
    assert await pg.evaluate("mouseReports") == count

    # A Web selection in a mouse-reporting terminal remains local on right-click.
    await pg.evaluate(r"""() => new Promise(resolve =>
        term.write("\x1b[Hweb-text",resolve))""")
    cols, rows = await pg.evaluate("[term.cols,term.rows]")
    x = grid["x"] + 1
    y = grid["y"] + grid["height"] / (2 * rows)
    await pg.keyboard.down("Shift")
    await pg.mouse.move(x, y)
    await pg.mouse.down()
    await pg.mouse.move(x + 8 * grid["width"] / cols, y, steps=4)
    await pg.mouse.up()
    await pg.keyboard.up("Shift")
    assert await pg.evaluate("term.getSelection()") == "web-text"
    await screen.click(button="right")
    await actions.get_by_text("复制", exact=True).click()
    assert await pg.evaluate("navigator.clipboard.readText()") == "web-text"
    assert await pg.evaluate("mouseReports") == count
    assert await pg.evaluate("pasteCount") == 3
    print("TUI mouse reporting, Shift-drag, right-click routing and bracketed paste OK")
    print("Terminal context menu, keyboard navigation, copy and paste OK")


async def settings(pg, label):
    await part(pg, "route").click()
    inline = part(pg, "rename")
    await inline.fill(label + "-renamed")
    await inline.press("Enter")
    await expect(part(pg, "route")).to_contain_text(label + "-renamed")
    await expect(part(pg, "programTitle")).to_have_text("rw-title")
    await pg.evaluate("window.testSocket=socket")
    await pg.click("#machineOpen")
    await pg.select_option("#language", "en")
    await expect(pg.locator("#terminalInputToggle")).to_have_attribute(
        "title", "Lock terminal input on this page"
    )
    await expect(pg.locator("#terminalHome")).to_have_text("Terminal")
    await pg.select_option("#engine", "xterm")
    await expect(pg.locator("#cursorMotion option:checked")).to_have_text("Smooth")
    await pg.select_option("#cursorMotion", "spring")
    await pg.select_option("#latencyMode", "hide")
    assert await pg.evaluate(
        "Array.from(document.querySelectorAll('[data-part=latency]')).every(el=>el.hidden)"
    )
    await pg.select_option("#latencyMode", "show")
    await pg.click(".paneRow.active .more")
    await expect(pg.get_by_role("menuitem", name="Open read-only")).to_be_visible()
    await pg.keyboard.press("Escape")
    await pg.select_option("#language", "zh-CN")
    assert await pg.evaluate("testSocket===socket && !term.options.disableStdin")
    await pg.click("#machineClose")
    print(
        "Default English, Chinese settings, live language switch without reconnect OK"
    )


async def check_inspector_width(pg):
    async def geometry():
        return await pg.evaluate("""() => {
            const panel = document.querySelector('#filesDialog').getBoundingClientRect();
            return [panel.x, panel.width, document.querySelector('#panes').clientWidth];
        }""")

    initial = await geometry()
    for name in ("changes", "details", "files"):
        button = pg.locator(f"#inspectorTabs [data-tab={name}]")
        await button.press("Enter")
        await expect(pg.locator(f"#{name}Pane")).to_be_visible()
        await expect(button).to_be_focused()
        current = await geometry()
        assert current == initial, (name, initial, current)


async def dock(pg):
    actions = pg.locator("#contextActions")
    await pg.evaluate("window.testSocket=socket")
    await expect(pg.locator(".paneRow .view")).to_have_count(0)
    await expect(pg.locator(".paneRow.active .more")).to_have_css("opacity", "1")
    inactive = pg.locator(".paneRow:not(.active) .more").first
    await expect(inactive).to_have_css("opacity", "0")
    await inactive.hover()
    await expect(inactive).to_have_css("opacity", "1")

    async def widths():
        return await pg.evaluate(
            """()=>['aside','#sideActions','#hosts','.paneRow'].map(s=>document.querySelector(s).getBoundingClientRect().width)"""
        )

    baseline = await widths()
    for control in ("overviewOpen", "filesButton", "machineOpen", "terminalHome"):
        await pg.click("#" + control)
        if control == "filesButton":
            await expect(pg.locator("#filesDialog.floatingInspector")).to_be_visible()
            await pg.click("#inspectorDock")
            await expect(pg.locator("#readerGrip")).to_be_visible()
        assert await widths() == baseline, control
    await expect(pg.locator("#fileHost")).to_have_value("B")
    await check_inspector_width(pg)
    grip = pg.locator("#readerGrip")
    bounds = await grip.bounding_box()
    x, y = bounds["x"] + 3, bounds["y"] + 40
    await pg.mouse.move(x, y)
    await pg.mouse.down()
    await pg.mouse.move(x - 210, y, steps=4)
    await pg.mouse.up()
    assert (await grip.bounding_box())["x"] < x - 100
    await check_inspector_width(pg)
    await grip.dblclick()
    tree = pg.locator("#fileTree")
    await expect(pg.locator("#target")).to_have_value(str(Path.cwd().parent))
    await tree.get_by_text(Path.cwd().name, exact=True).click()
    readme = tree.get_by_text("README.md", exact=True)
    other_draft = pg.locator("article:not(.focused) [data-part=draftOpen]")
    await expect(other_draft).to_be_visible()
    assert await pg.evaluate(
        "current.host==='B' && [...panels].some(p=>p!==active && p.target.host==='C')"
    )
    await readme.drag_to(other_draft)
    await expect(draft(pg)).to_have_count(0)
    await expect(
        pg.locator("article:not(.focused) .terminalDraft textarea")
    ).to_have_value("")
    print("Cross-host path drop rejected OK")
    await readme.click(button="right")
    await expect(actions.get_by_text("下载文件")).to_be_visible()
    await actions.get_by_text("打开文件").click()
    await pg.wait_for_selector("#preview.markdown h1")
    assert await pg.evaluate("""()=>{
      const side=document.querySelector('aside').getBoundingClientRect();
      const tree=document.querySelector('#fileDock').getBoundingClientRect();
      const p=document.querySelector('#panes').getBoundingClientRect();
      const r=document.querySelector('.reader').getBoundingClientRect();
      const dialog=document.querySelector('#filesDialog').getBoundingClientRect();
      return side.right<=p.left && p.right<=dialog.left && tree.left>=dialog.left && tree.right<=r.left && p.width>300
    }""")
    await expect(pg.locator("#edit")).to_be_visible()
    await check_inspector_width(pg)
    await expect(pg.locator("#target")).to_have_value(str(Path.cwd()))
    await expect(readme).to_be_visible()
    await pg.click("#expandReader")
    await expect(pg.locator("#panes")).to_be_hidden()
    await check_inspector_width(pg)
    await pg.click("#expandReader")
    await pg.locator('#preview a[data-project="docs/results.md"]').first.click()
    await expect(pg.locator("#fileName")).to_have_text(
        str(Path.cwd() / "docs/results.md")
    )
    await expect(pg.locator("#fileTabs .fileTab")).to_have_count(2)
    for place in ("right", "top", "bottom", "left"):
        await pg.click("#machineOpen")
        await pg.select_option("#placement", place)
        await pg.click("#machineClose")
        await pg.wait_for_selector(".reader")
        assert await pg.evaluate(
            """place=>{
           const rect=s=>document.querySelector(s).getBoundingClientRect();
           const side=rect('aside'),p=rect('#panes'),r=rect('.reader'),d=rect('#fileDock'),dlg=rect('#filesDialog');
           if (p.width<315 || r.width<280 || !p.height || document.body.scrollWidth>innerWidth)return false;
           if (d.left<dlg.left-1 || r.right>dlg.right+1 || d.right>r.left+10) return false;
           if(place==='left')return side.right<=p.left && p.right<=dlg.left;
           if(place==='right')return dlg.right<=p.left && p.right<=side.left;
           return p.right<=dlg.left && (place==='top'?side.bottom<=p.top:p.bottom<=side.top)
        }""",
            place,
        ), place
        if place in ("top", "bottom"):
            await expect(tree).to_be_visible()
            await tree.get_by_text("README.md", exact=True).click()
            await expect(pg.locator("#fileName")).to_have_text(
                str(Path.cwd() / "README.md")
            )
            await expect(pg.locator("#preview.markdown h1")).to_be_visible()
            await expect(tree).to_be_visible()
            grip = await pg.locator("#pairGrip").bounding_box()
            x, y = grip["x"] + 3, grip["y"] + 40
            await pg.mouse.move(x, y)
            await pg.mouse.down()
            await pg.mouse.move(x + 40, y, steps=4)
            await pg.mouse.up()
            assert (await pg.locator("#pairGrip").bounding_box())["x"] > x + 20
            await pg.locator("#pairGrip").dblclick()
            await pg.click("#expandReader")
            await expect(tree).to_be_visible()
            await pg.click("#expandReader")
            await pg.locator('#preview a[data-project="docs/results.md"]').first.click()
            await expect(pg.locator("#fileName")).to_have_text(
                str(Path.cwd() / "docs/results.md")
            )
        await expect(pg.locator(".fileTab")).to_have_count(2)
    await pg.set_viewport_size({"width": 980, "height": 730})
    await expect(pg.locator("#panes")).to_be_visible()
    await expect(pg.locator("#filesDialog")).to_be_visible()
    await check_inspector_width(pg)
    await pg.set_viewport_size({"width": 1410, "height": 880})
    await expect(pg.locator(".fileTab")).to_have_count(2)
    print("Inspector keeps its width across tabs and four placements OK")
    await pg.click("#inspectorClose")
    assert await pg.evaluate("testSocket===socket && socket.readyState===1")
    print(
        "Lazy editor, B inspector, project Markdown link, zoom and terminal continuity OK"
    )
    await pg.wait_for_selector(".horizontal>.divider")
    await until(pg, "[...panels].every(p=>p.term.cols<85)")
    assert not await pg.locator("[data-part=keys]:visible").count()
    assert not await pg.locator("[data-part=viewport]").first.evaluate(
        "e=>e.scrollWidth>e.clientWidth+2"
    )
    await pg.click("#splitX")
    await pg.click("#filesButton")
    await expect(pg.locator("#panes")).to_be_visible()
    await pg.set_viewport_size({"width": 2200, "height": 920})
    await expect(pg.locator("#panes")).to_be_visible()
    assert await pg.evaluate(
        "Array.from(document.querySelectorAll('article')).every(el=>el.clientWidth>=280)"
    )
    await pg.click("#inspectorClose")
    await part(pg, "closePane").click()
    await pg.set_viewport_size({"width": 1410, "height": 880})
    print("Nested horizontal split keeps terminals and inspector accessible OK")


async def restore(pg, second, errors, created, sockets):
    url = pg.url
    await pg.click("#splitY")
    await expect(pg.locator("article")).to_have_count(3)
    await part(pg, "closePane").click()
    await pg.evaluate("""()=>{
      const split=document.querySelector(".split");
      split.firstElementChild.style.flexGrow="0.8";
      split.lastElementChild.style.flexGrow="1.2";
      saveLayout();
    }""")
    layout = await pg.evaluate("localStorage.rexLayout")
    await pg.click("#machineOpen")
    await expect(pg.locator("#logout")).to_have_text("退出登录")
    async with pg.expect_navigation(wait_until="domcontentloaded"):
        await pg.click("#logout")
    await expect(pg.locator("#login")).to_be_visible()
    await pg.wait_for_load_state("networkidle")
    assert await pg.evaluate("async()=> (await fetch('/api/auth')).status === 401")
    assert await pg.evaluate("localStorage.rexLayout") == layout
    # New tab, same browser profile, no sessionStorage inherited.
    new_page = await pg.context.new_page()
    await pg.close()
    pg = new_page
    pg.on("pageerror", errors.append)
    pg.set_default_timeout(10000)
    await pg.goto(url)
    await pg.fill("#login input", second)
    await pg.click("#login button")
    toggle = pg.locator("#terminalInputToggle")
    await expect(toggle).to_be_visible()
    await expect(toggle).to_have_attribute("aria-pressed", "true")
    await until(
        pg,
        "panels.size===2 && [...panels].every(p=>p.reusable() && !p.term.options.disableStdin)",
    )
    assert await pg.evaluate("sessionStorage.layout") == layout
    screen = pg.locator("article.focused .terminalGrid")
    actions = pg.locator("#contextActions")
    print("Sign out, new tab, split ratio, focus and desktop input default OK")
    await toggle.click()
    await pg.reload()
    await expect(pg.locator("#cursorMotion")).to_have_value("spring")
    await expect(pg.locator("article.inputLocked")).to_have_count(2)
    locked = part(pg, "inputGuard")
    await expect(locked).to_be_visible()
    await pg.evaluate("term.focus()")
    await pg.keyboard.press("q")
    await expect(part(pg, "pasteStatus")).to_contain_text("开启输入")
    assert await pg.evaluate("term.options.disableStdin")
    await expect(pg.locator("html")).to_have_attribute("lang", "zh-CN")
    await until(
        pg,
        "panels.size===2&&[...panels].every(p=>p.term?.options.disableStdin&&p.socket.readyState===1)",
    )
    await expect(
        pg.locator("[data-part=programTitle]").filter(has_text="rw-title")
    ).to_have_count(1)
    print(
        "B/C one-click creation, automatic label, inline rename and restored program title OK"
    )
    await expect(
        pg.locator("[data-part=latency]").filter(has_text=" ms")
    ).to_have_count(2)
    await screen.click(button="right")
    await expect(actions.get_by_text("粘贴")).to_be_disabled()
    await pg.keyboard.press("Escape")
    print("Read-only clipboard actions disabled OK")
    assert set(await pg.evaluate("[...panels].map(p=>p.target.session_id)")) == {
        v[0] for v in created.values()
    }
    await pg.click("#machineOpen")
    for place in ["top", "bottom", "right", "left"]:
        await pg.select_option("#placement", place)
        assert await pg.evaluate(
            """place=>{
          const a=document.querySelector('aside').getBoundingClientRect(),p=document.querySelector('#work').getBoundingClientRect();
          return {top:a.bottom<=p.top,bottom:a.top>=p.bottom,left:a.right<=p.left,right:a.left>=p.right}[place]
        }""",
            place,
        )
    await pg.select_option("#density", "compact")
    await pg.select_option("#fontSize", "17")
    await pg.select_option("#theme", "dark")
    await pg.click("#machineClose")
    assert await pg.evaluate("[...panels].every(p=>p.term.options.fontSize===17)")
    await part(pg, "closePane").click()
    await expect(pg.locator("article")).to_have_count(1)
    print(
        "Four placements, nested splits, close view, refresh read-only, appearance OK"
    )
    await toggle.click()
    await pg.evaluate("window.oldPane = active")
    first = await pg.evaluate("current.host")
    other = "C" if first == "B" else "B"
    for h in (first, other, first, first):
        sid = created[h][0]
        await session_button(pg, sid, h).click()
        await until(
            pg,
            "id=>current?.session_id===id && term && !term.options.disableStdin",
            sid,
        )
        if h == other:
            await until(
                pg,
                "parked.has(oldPane) && oldPane.root.classList.contains('inputLocked')",
            )
        else:
            assert await pg.evaluate("active===oldPane && socket.readyState===1")
    await pg.keyboard.type("rwSwitchCheck")
    await until(
        pg,
        """()=>{
          const hasMarker=t=>Array.from({length:t.rows},(_,i)=>
            t.buffer.active.getLine(t.buffer.active.baseY+i)?.translateToString(true)
          ).some(line=>line?.includes("rwSwitchCheck"));
          return hasMarker(term) && !hasMarker([...parked.keys()][0].term);
        }""",
    )
    await pg.evaluate(
        "window.parkedSocket=[...parked.keys()][0].socket; parkedSocket.close()"
    )
    await until(pg, "parked.size===0 && socket.readyState===1")
    print("Same-pane focus, warm return, background lock and eviction on disconnect OK")
    for h, (sid, old) in list(created.items()):
        menu = pg.locator(f'#{h} .paneRow:has(button[data-session="{sid}"]) .more')
        label = old + "-renamed"
        await menu.scroll_into_view_if_needed()

        async def geometry():
            return await pg.evaluate("""()=>[...document.querySelectorAll('#hosts,.paneRow,article')].map(el=>{
              const {x,y,width,height}=el.getBoundingClientRect();return [x,y,width,height];
            })""")

        before = await geometry()
        await menu.click()
        choices = await actions.get_by_role("menuitem").all_text_contents()
        await actions.get_by_text("重命名").click()
        field = pg.get_by_role("textbox", name="会话名称")
        await expect(field).to_be_focused()
        await expect(field).to_have_value(old if h == "C" else label)
        assert await geometry() == before
        if h == "C":
            await field.fill(label)
            await field.press("Enter")
        else:
            await field.fill("取消本次改名")
            await field.press("Escape")
        await expect(field).to_have_count(0)
        await expect(session_button(pg, sid, h).locator("small")).to_have_text(label)
        assert await geometry() == before
        await menu.click(button="right")
        assert await actions.get_by_role("menuitem").all_text_contents() == choices
        await actions.get_by_text("删除会话…").click()
        confirm = pg.get_by_role("alertdialog")
        await expect(confirm).to_contain_text(label)
        await expect(confirm.get_by_text("取消")).to_be_focused()
        assert await geometry() == before
        await confirm.get_by_text("取消").click()
        await menu.click()
        await actions.get_by_text("删除会话…").click()
        await confirm.get_by_text("确认删除").click()
        await expect(session_button(pg, sid, h)).to_have_count(0)
        async with server.Rex(sockets[h]) as r:
            assert sid not in [
                s["session_id"]
                for s in (await r.call("session.list")).get("sessions", [])
            ]
        del created[h]
    print(
        "B/C real shell, isolated input, rename, cancel and confirm deletion without typing OK"
    )


async def login_settings(pg, url):
    await pg.goto(url)
    await expect(pg.locator("#loginLanguage")).to_have_value("en")
    await expect(pg.locator("#login h1")).to_have_text("Connect to Rex")
    initial, second = list(server.codes)[:2]
    await pg.fill("#login input", initial)
    await pg.click("#login button")
    await expect(pg.locator("#machineOpen")).to_have_text("Settings")
    await expect(pg.locator("#search")).to_have_attribute(
        "placeholder", "Search sessions"
    )
    await pg.click("#machineOpen")
    await pg.select_option("#language", "zh-CN")
    await expect(pg.locator("#machineOpen")).to_have_text("设置")
    await pg.click("#machineClose")
    return second


async def shell(pg, host, created, verify):
    async with pg.expect_response(
        lambda r, host=host: (
            r.request.method == "POST" and r.url.endswith(f"/api/{host}/sessions")
        )
    ) as created_response:
        await pg.click(f"#{host} h3 button")
    res = await created_response.value
    item = await res.json()
    sid, label = item["session_id"], item["label"]
    created[host] = (sid, label)
    await until(
        pg,
        "id=>current?.session_id===id && term && !term.options.disableStdin",
        sid,
    )
    if verify:
        assert res.request.post_data_json["label"] == label
        assert label == ("终端 1" if host == "C" else "终端 2")
        assert label and not await pg.locator(".rowRename").is_visible()
        await expect(part(pg, "route")).to_contain_text(label)
        latency = part(pg, "latency")
        await expect(latency).to_contain_text(" ms")
        print(host, "control RTT", await latency.inner_text())
    directory = str(Path.cwd().parent) if host == "B" else "/tmp"
    # A terminal status reply can be echoed just before the marker.
    # Construct the marker in the shell so typed input cannot match it.
    await pg.keyboard.type("cd " + directory + "; echo " + host + "'-ready'")
    await pg.keyboard.press("Enter")
    await until(
        pg,
        "h=>Array.from({length:term.rows},(_,i)=>term.buffer.active.getLine(i)?.translateToString(true)).some(line=>line?.trimEnd().endsWith(h+'-ready'))",
        host,
    )
    row = session_button(pg, sid, host)
    if verify:
        await expect(row.locator("b")).to_have_text(
            directory.split("/")[-1], timeout=15000
        )
        await expect(row.locator("small")).to_have_text(label)
        await expect(part(pg, "route")).to_contain_text(directory.split("/")[-1])
    return row


async def run(case, pg, url, sockets, created, errors):
    if case == "cursor":
        await pg.add_init_script(
            "localStorage.rexAppearance = JSON.stringify({engine:'xterm'})"
        )
    if case == "dock":
        seen = []
        pg.on("request", lambda r: seen.append(r.url))
    if case == "restore":
        second = await login_settings(pg, url)
    else:
        await sign_in(pg, "zh-CN")
    await pg.wait_for_selector("#C .paneRow")
    if case == "dock":
        assert not any("/files/" in u for u in seen)
        assert not await pg.locator("dialog[open]").count()
        assert not any(u.endswith("/editor.bundle.js") for u in seen)
    if case == "cursor":
        await pg.evaluate("""()=>{
          window.glides=[];
          new MutationObserver(records=>{
            if(records.some(r=>r.target.classList?.contains("cursorGlide") && r.target.style.opacity==="1"))
              glides.push(prefs.cursorMotion);
          }).observe(document.body,{attributes:true,attributeFilter:["style"],subtree:true});
        }""")
    if case in ("dock", "restore"):
        await shell(pg, "C", created, verify=case == "restore")
        await pg.click("#splitX")
    row = await shell(pg, "B", created, verify=case == "restore")
    if case == "cursor":
        await cursor_modes(pg)
    await pg.keyboard.type("stty -echo -icanon; printf '\\033]2;rw-title\\007'; cat")
    await pg.keyboard.press("Enter")
    await expect(part(pg, "programTitle")).to_have_text("rw-title")
    if case == "cursor":
        await cursor_path(pg)
    elif case == "clipboard":
        await clipboard(pg, row)
    elif case == "dock":
        await dock(pg)
    elif case == "restore":
        await expect(row.locator("b")).to_have_text(
            Path.cwd().parent.name + " · cat", timeout=12000
        )
        print("B/C work titles follow cd and preserve native labels OK")
        await settings(pg, created["B"][1])
        await restore(pg, second, errors, created, sockets)
    else:
        raise ValueError(case)


async def test(browser, url, sockets, cases=DESKTOP):
    for case in cases:
        print(f"Checking {case}", flush=True)
        created, errors = {}, []
        try:
            async with await browser.new_context(
                viewport={"width": 1410, "height": 880}
            ) as context:
                pg = await context.new_page()
                pg.set_default_timeout(10000)
                pg.on("pageerror", errors.append)
                await run(case, pg, url, sockets, created, errors)
            assert not errors, errors
        finally:
            for h, (sid, label) in created.items():
                async with server.Rex(sockets[h]) as r:
                    if any(
                        s["session_id"] == sid
                        and s["label"] in (label, label + "-renamed")
                        for s in (await r.call("session.list")).get("sessions", [])
                    ):
                        cli(sockets[h], "kill", sid)
