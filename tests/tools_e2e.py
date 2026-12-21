"""Browser and protocol checks using a private Rex daemon and temporary files."""

import asyncio
import secrets
import tempfile
from pathlib import Path
from unittest.mock import patch

from playwright.async_api import async_playwright, expect

import server
from probe import cli
from rexapi import TERM, Rex, attach
from tests.e2e import pane_action, pause_uploads, until
from tests.https_live_test import browser_env
from tests.isolated import sandbox


async def login(browser, errors, width=1340, lang="en"):
    pg = await browser.new_page(viewport={"width": width, "height": 840})
    pg.on("pageerror", lambda e: errors.append(str(e)))
    pg.set_default_timeout(7500)
    await pg.goto(server.origin)
    await pg.select_option("#loginLanguage", lang)
    code = secrets.token_urlsafe()
    server.codes[code] = float("inf")
    await pg.fill("#login input", code)
    await pg.click("#login button")
    await pg.wait_for_selector("#local .paneRow")
    return pg


async def palette(pg, query, enable=False):
    await pg.keyboard.press("Control+Shift+k")
    await expect(pg.locator("#quickQuery")).to_be_focused()
    await pg.fill("#quickQuery", query)
    await expect(pg.locator("#quick [aria-selected=true]")).to_have_count(1)
    await pg.keyboard.press("Shift+Enter" if enable else "Enter")
    await expect(pg.locator("#quick")).to_be_hidden()


async def ready(pg, sid, read_only):
    await until(
        pg,
        """([s,locked])=>current?.session_id===s && active.reusable() &&
           term.options.disableStdin===locked""",
        arg=[sid, read_only],
    )


async def workspaces(browser, errors, first, second):
    pg = await login(browser, errors)
    await pg.click(f'#local button[data-session="{first}"]')
    await ready(pg, first, False)
    await pg.click("#splitX")
    await pg.click(f'#local button[data-session="{second}"]')
    await ready(pg, second, False)
    await pg.click("#byWorkspace")
    groups = pg.locator("#workspaceList section")
    tabs = pg.locator("#terminalTabs [role=tab]")
    for name in ["Frontend", "Infrastructure"]:
        await pg.click("#createWorkspace")
        await pg.fill("#workspaceName", name)
        await pg.keyboard.press("Enter")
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
    await pg.set_viewport_size({"width": 375, "height": 760})
    await pg.click("article.focused .phoneBack")
    await expect(pg.locator("#createWorkspace")).to_be_hidden()
    await expect(
        groups.nth(1).get_by_role("button", name="Manage workspace")
    ).to_have_count(0)
    await groups.nth(1).locator(".workspaceOpen").click()
    await expect(row).to_be_hidden()
    await groups.nth(1).locator(".workspaceOpen").click()
    await expect(row).to_be_visible()
    await pg.set_viewport_size({"width": 1280, "height": 800})
    await groups.nth(1).get_by_role("button", name="Manage workspace").click()
    await pg.get_by_role("menuitem", name="Delete workspace…").click()
    await pg.get_by_role("alertdialog").locator(".primary").click()
    await expect(groups).to_have_count(2)
    await expect(groups.last).to_contain_text("fixture-a")
    await expect(groups.last).to_contain_text("fixture-b")
    await pg.click("#byHost")
    await pg.click(f'#local button[data-session="{third}"]')
    await ready(pg, third, False)
    await expect(pg.locator("#workspacePicker option:checked")).to_have_text("Frontend")
    await pg.close()
    print(
        "Session membership, split transfer, input intent, phone browsing and desktop deletion OK"
    )


async def workspace_tabs(browser, errors, first, second):
    pg = await login(browser, errors)
    tabs = pg.locator("#terminalTabs [role=tab]")
    await pg.click(f'#local button[data-session="{first}"]')
    await ready(pg, first, False)
    await pg.click("#splitX")
    await pg.click(f'#local button[data-session="{second}"]')
    await ready(pg, second, False)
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
    await pg.click("article.focused [data-part=closePane]")
    await tabs.first.click()
    await ready(pg, third, False)
    await pg.click(f'#local button[data-session="{second}"]', button="right")
    await pg.get_by_role("menuitem", name="Open read-only").click()
    await ready(pg, second, True)
    await expect(pg.locator("article.inputLocked")).to_have_count(2)
    await pg.reload()
    await ready(pg, second, True)
    await expect(tabs.last).to_have_text("Build & logs")
    await tabs.first.click()
    await ready(pg, third, True)
    await pg.click(f'#local button[data-session="{first}"]')
    await ready(pg, first, False)
    await expect(tabs).to_have_count(2)
    await expect(pg.locator("article.inputLocked")).to_have_count(1)
    await pg.set_viewport_size({"width": 375, "height": 760})
    await expect(pg.locator("#tabBar")).to_be_hidden()
    await pg.click("article.focused .phoneBack")
    await pg.click(f'#local button[data-session="{third}"]')
    await ready(pg, third, True)
    await pg.click("article.focused .phoneBack")
    await pg.click(f'#local button[data-session="{first}"]')
    await ready(pg, first, False)
    await expect(pg.locator("article:visible")).to_have_count(1)
    await pg.set_viewport_size({"width": 1300, "height": 800})
    await expect(pg.locator("article:visible")).to_have_count(2)
    await pg.click("article.focused [data-part=closePane]")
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
    await pg.click(f'#local button[data-session="{first}"]')
    await ready(pg, first, False)
    await pg.close()
    print("Workspace tab migration, reorder, split focus, narrow switch and close OK")


async def navigation(pg, first, second):
    await pg.locator("#local button[data-session]").filter(has_text="fixture-a").click()
    await ready(pg, first, False)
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


async def race_paths(pg):
    # Change the selection while a relative path is being checked.
    started, release, finished = asyncio.Event(), asyncio.Event(), asyncio.Event()

    async def hold(route):
        started.set()
        await release.wait()
        try:
            await route.fulfill(json={"cwd": "/stale"})
        finally:
            finished.set()

    pattern = "**/cwd?**"
    await pg.click("#draftOpen")
    dialog = pg.locator(".terminalDraft[open]")
    await dialog.locator("textarea").fill("pending")
    await dialog.locator(".draftPaths").click()
    picker = pg.locator("#pathPicker")
    await picker.get_by_text("hello world.txt", exact=True).click()
    await pg.route(pattern, hold)
    try:
        await pg.click("#pickApply")
        await asyncio.wait_for(started.wait(), 3)
        await pg.click("#pickFolder")
        release.set()
        await asyncio.wait_for(finished.wait(), 3)
        await expect(pg.locator("#pickApply")).to_be_enabled()
        await expect(pg.locator("#pathSelection button")).to_have_count(2)
        await expect(pg.locator("#pathResults")).to_contain_text("hello world.txt")
        await pg.keyboard.press("Escape")
        await expect(dialog.locator("textarea")).to_have_value("pending")
        await pg.keyboard.press("Escape")
    finally:
        release.set()
        await pg.unroute(pattern, hold)
    print("Changing path selection invalidates a pending directory check OK")


async def filter_while_loading(pg, base):
    # First page is incomplete and held back until there is a filter.
    # The prefix request must then go to the real Rex directory reader.
    started, release = asyncio.Event(), asyncio.Event()

    async def delayed(route):
        started.set()
        await release.wait()
        await route.fulfill(
            json={
                "path": str(base),
                "items": [{"kind": "dir", "name": "folder"}],
                "truncated": True,
            }
        )

    pattern = "**/terminal/tree?**"
    await pg.route(pattern, delayed, times=1)
    try:
        await pg.keyboard.press("Control+Shift+Period")
        await asyncio.wait_for(started.wait(), 3)
        await pg.fill("#pathQuery", "HELLO")
        release.set()
        await expect(pg.locator("#pathResults")).to_contain_text("hello world.txt")
        await expect(pg.locator("#pathResults p")).to_have_count(0)
        await pg.fill("#pathQuery", "fold")
        await expect(pg.locator("#pathResults")).to_contain_text("folder")
        await pg.fill("#pathQuery", "")
        await expect(pg.locator("#pathResults")).to_contain_text("hello world.txt")
        await pg.keyboard.press("Escape")
    finally:
        release.set()
        await pg.unroute(pattern, delayed)
    print(
        "A filter entered during a partial listing fetches the matching remote entries OK"
    )


async def path_input(pg, base):
    await pg.click("#draftOpen")
    dialog = pg.locator(".terminalDraft[open]")
    text = dialog.locator("textarea")
    await text.fill("Review ")
    await dialog.locator(".draftPaths").click()
    picker = pg.locator("#pathPicker")
    await picker.get_by_text("hello world.txt", exact=True).click()
    await picker.get_by_text("folder", exact=True).click()
    await picker.get_by_text("it's 中文.js", exact=True).click()
    await pg.click("#pickApply")
    await expect(text).to_have_value(
        "Review 'hello world.txt' 'folder/it'\\''s 中文.js'"
    )
    await expect(text).to_be_focused()
    await pg.keyboard.press("Escape")
    await pg.click("#filesButton")
    file = pg.locator("#fileTree button[data-kind=file]").filter(
        has_text="hello world.txt"
    )
    await file.drag_to(pg.locator("#draftOpen"))
    await expect(dialog).to_be_visible()
    assert str(base) in await text.input_value()
    await text.fill("")
    await pg.keyboard.press("Escape")
    await pg.click("#filesClose")
    await pg.keyboard.press("Control+Shift+Period")
    await pg.select_option("#pathStyle", "absolute")
    await pg.click("#pickFolder")
    await pg.click("#pickApply")
    await until(
        pg,
        "() => term.buffer.active.getLine(0)?.translateToString(true).includes('demo')",
    )
    print(
        "Remote files, folders, nesting, spaces, quotes, Unicode and drag into draft OK"
    )


async def attachments(pg):
    label = secrets.token_hex(6)
    names = [label + ".txt", label + ".png"]
    dialog = pg.locator(".terminalDraft[open]")
    payloads = [b"sample", b"png-fixture"]
    await pg.evaluate("""() => {
      const enqueue=transfers.enqueue;
      window.uploads=[];
      transfers.enqueue=(host,path,...args)=>{
        uploads.push(path);
        return enqueue(host,path,...args);
      }
    }""")
    try:
        await pg.click("#draftOpen")
        await dialog.locator(".draftFiles").set_input_files(
            [
                {"name": name, "mimeType": "application/octet-stream", "buffer": data}
                for name, data in zip(names, payloads, strict=True)
            ]
        )
        await expect(dialog.locator(".draftItems button")).to_have_count(2)
        assert await pg.evaluate("uploads.length===0")
        await pg.keyboard.press("Escape")
        await pg.click("#draftOpen")
        await expect(dialog.locator(".draftItems button")).to_have_count(2)
        await dialog.locator(".draftInsert").click()
        await expect(dialog).to_be_hidden()
        saved = await pg.evaluate("uploads")
        assert len(saved) == 2
        for path, payload in zip(saved, payloads, strict=True):
            assert Path(path).read_bytes() == payload
        await until(
            pg,
            """s=> Array.from({length:term.rows},(_,i)=>
            term.buffer.active.getLine(i)?.translateToString(true)).join("").includes(s)""",
            arg=label,
        )
    finally:
        for path in await pg.evaluate("uploads"):
            p = Path(path)
            if (
                p.parent == Path("/tmp")
                and p.name.startswith("rex-")
                and label in p.name
            ):
                p.unlink(missing_ok=True)
    print("Multiple attachments staged locally, uploaded once, pasted without Enter OK")


async def cancel_upload(pg):
    dialog = pg.locator(".terminalDraft[open]")
    await pg.click("#draftOpen")
    await pg.evaluate("""() => {
      const dt=new DataTransfer();
      dt.items.add(new File(["cancel-me"],"cancel.txt",{type:"text/plain"}));
      document.querySelector(".terminalDraft textarea").dispatchEvent(new ClipboardEvent("paste",{clipboardData:dt,bubbles:true}));
    }""")
    await pause_uploads(pg, after_first=False)
    await expect(dialog.locator(".draftItems button")).to_have_count(1)
    await dialog.locator(".primary").click()
    await until(pg, "paused.length===1")
    await dialog.locator(".draftCancel").click()
    await pg.evaluate("resumeFiles()")
    await expect(dialog.locator(".draftMessage")).to_contain_text("canceled")
    await expect(dialog.locator(".primary")).to_be_enabled()
    assert await pg.evaluate("!transfers.busy")
    path = Path(await pg.evaluate("uploads.at(-1)"))
    assert not path.exists()
    assert await pg.evaluate("""()=> !Array.from({length:term.rows},(_,i)=>
            term.buffer.active.getLine(i)?.translateToString(true)).join("").includes("cancel.txt")""")
    await dialog.locator(".draftItems button").click()
    await pg.keyboard.press("Escape")
    print("Pasted attachment, cancellation during file read and no implicit retry OK")


async def evicted_draft(pg, first, second):
    dialog = pg.locator(".terminalDraft[open]")
    text = dialog.locator("textarea")
    await pg.click("#draftOpen")
    await text.fill("keep this draft")
    await dialog.locator(".draftFiles").set_input_files(
        {"name": "pending.txt", "mimeType": "text/plain", "buffer": b"pending"}
    )
    await text.evaluate("el=>el.setSelectionRange(5,9)")
    await pg.keyboard.press("Escape")
    await expect(pg.locator("#draftOpen")).to_have_accessible_name(
        "Continue editing draft"
    )
    await palette(pg, "fixture-b")
    await ready(pg, second, True)
    await expect(pg.locator(".terminalDraft textarea")).to_have_value("")
    # Use the actual timeout cleanup without keeping the test idle for 90 s.
    await pg.evaluate("clearParked()")
    await palette(pg, "fixture-a", True)
    await ready(pg, first, False)
    await pg.click("#draftOpen")
    await expect(text).to_have_value("keep this draft")
    assert await text.evaluate("el=>[el.selectionStart,el.selectionEnd]") == [5, 9]
    await dialog.locator(".draftItems button").click()
    await text.fill("")
    await pg.keyboard.press("Escape")
    await expect(pg.locator("#draftOpen")).to_have_accessible_name("Open text input")
    assert await pg.evaluate("!uploads.some(p=>p.endsWith('pending.txt'))")
    print(
        "Evicting a terminal preserves only its own draft, cursor and unuploaded file OK"
    )


async def ports(pg, path, base):
    port_file = base / "port"
    script = """import socket,sys
from pathlib import Path
s=socket.socket()
s.bind(('127.0.0.1',0))
s.listen()
Path('port').write_text(str(s.getsockname()[1]))
input()
s.close()
print('closed')
input()
sys.exit(7)
"""
    sid = cli(
        path,
        "new",
        "web-fixture",
        "--cwd",
        str(base),
        "--shell=none",
        "--",
        "/usr/bin/python3",
        "-u",
        "-c",
        script,
    )
    async with asyncio.timeout(5):
        while not port_file.exists():
            await asyncio.sleep(0.02)
    address = "127.0.0.1:" + port_file.read_text()
    await pg.locator(f'#local button[data-session="{sid}"]').click()
    await ready(pg, sid, False)
    button = pg.locator("article.focused [data-part=panePorts]")
    await expect(button).to_have_attribute("data-count", "1")
    await button.click()
    await expect(pg.locator("#terminalPorts")).to_contain_text(address)
    await expect(pg.locator("#terminalPorts button")).to_have_count(1)
    await pg.context.grant_permissions(["clipboard-read", "clipboard-write"])
    await pg.locator("#terminalPorts button").click()
    await until(pg, "async s=>(await navigator.clipboard.readText())===s", address)
    async with Rex(path) as r:
        ref = await attach(r, sid)
        await r.call(TERM + ".write", **ref, args={"data": "\n"})
        await expect(button).to_be_hidden(timeout=10000)
        await expect(pg.locator("#terminalPorts")).to_contain_text("No listening ports")
        await pg.keyboard.press("Escape")
        await r.call(TERM + ".write", **ref, args={"data": "\n"})
    await expect(pg.locator("article.focused [data-part=status]")).to_contain_text(
        "Exit code 7"
    )
    print("Listening port discovery, loopback copy, live removal and exit code OK")
    await pg.evaluate(
        "() => createSession('local',{cwd:'/tmp/missing-'+crypto.randomUUID()})"
    )
    await until(pg, "active.reusable() && term.options.disableStdin")
    await expect(pg.locator("#undoNotices")).to_contain_text("Check the new terminal")
    print("Missing directory falls back read-only with a warning OK")


async def check_theme(pg):
    await pane_action(pg, "Fit to window")
    await until(pg, "active.owner==='self'")
    palette_changes = []
    call = Rex.call

    async def observe(r, method, **payload):
        result = await call(r, method, **payload)
        if method == TERM + ".set_theme":
            palette_changes.append(payload["args"]["scheme"])
        return result

    with patch.object(Rex, "call", observe):
        await pg.click("#machineOpen")
        await pg.uncheck("#syncTheme")
        await pg.select_option("#theme", "dark")
        await pg.click("#machineClose")
        await pane_action(pg, "Fit to window")
        await pg.click("#access")
        await until(pg, "active.reusable() && term.options.disableStdin")
        assert not palette_changes, palette_changes
        await pg.click("#machineOpen")
        await pg.check("#syncTheme")
        await pg.select_option("#theme", "light")
        await pg.click("#machineClose")
        await pg.click("#unlock")
        await until(pg, "active.reusable() && !term.options.disableStdin")
        await pane_action(pg, "Fit to window")
        async with asyncio.timeout(5):
            while not palette_changes:
                await asyncio.sleep(0.02)
        assert palette_changes == ["light"], palette_changes
    print("Opt-out, read-only theme change, size grant and one theme sync OK")


async def inspect(pg, other, first):
    await pane_action(pg, "Fit to window")
    await until(pg, "active.owner==='self'")
    await other.emulate_media(color_scheme="dark")
    await other.locator(f'#local button[data-session="{first}"]').click()
    await ready(other, first, False)
    await until(other, "active.owner==='other'")
    await pane_action(other, "命令面板")
    await other.fill("#quickQuery", ">终端详情")
    await other.press("#quickQuery", "Enter")
    changes = []
    call = Rex.call

    async def track_theme(r, method, **payload):
        result = await call(r, method, **payload)
        if method == TERM + ".set_theme":
            changes.append(payload["args"]["scheme"])
        return result

    with patch.object(Rex, "call", track_theme):
        await other.get_by_role("button", name="接管尺寸").click()
        await until(other, "active.owner==='self'")
        await until(pg, "active.owner==='other'")
        await other.get_by_role("button", name="交还尺寸").click()
        # Rex returns the claim to the previous owner when it is still queued.
        await until(other, "active.owner==='other'")
        await other.keyboard.press("Escape")
        await until(pg, "active.owner==='self'")
        async with asyncio.timeout(3):
            while len(changes) < 2:
                await asyncio.sleep(0.02)
        assert changes == ["dark", "light"], changes
    await palette(pg, ">Export history")
    await expect(pg.locator("#terminalPorts")).to_contain_text("No listening ports")
    for fmt in ["text", "html", "vt"]:
        async with pg.expect_download() as saved:
            await pg.click("#captureActions [data-capture=" + fmt + "]")
        data = (await (await saved.value).path()).read_bytes()
        assert b"demo" in data
        if fmt == "html":
            assert b"Content-Security-Policy" in data
    await pg.keyboard.press("Escape")
    print(
        "Explicit size takeover, release, port inspection and three history formats OK"
    )


async def narrow_draft(pg):
    await pg.set_viewport_size({"width": 320, "height": 740})
    await pg.click("#draftMobile")
    dialog = pg.locator(".terminalDraft[open]")
    await dialog.locator("textarea").fill("保留草稿")
    await dialog.locator(".draftFiles").set_input_files(
        [
            {"name": filename, "mimeType": "text/plain", "buffer": b"pending"}
            for filename in ("demo.txt", "中文附件.md")
        ]
    )
    # Approximate a software keyboard which resizes only the visual viewport.
    await pg.evaluate("document.body.style.setProperty('--visible-height','350px')")
    await expect(dialog.locator("textarea")).to_be_focused()
    assert await dialog.evaluate("""el=>el.scrollWidth<=el.clientWidth &&
       el.scrollHeight<=el.clientHeight && el.getBoundingClientRect().bottom<=350 &&
       el.querySelector('.draftMessage').scrollHeight<=el.querySelector('.draftMessage').clientHeight""")
    await dialog.locator("textarea").evaluate("el=>el.setSelectionRange(1,3)")
    await dialog.locator(".draftPaths").click()
    await pg.locator("#pathPicker").get_by_text("hello world.txt", exact=True).click()
    await expect(pg.locator("#pickApply")).to_be_enabled()
    assert await pg.locator(
        "#pathPicker"
    ).evaluate("""el=>el.scrollWidth<=el.clientWidth &&
        el.getBoundingClientRect().bottom<=350 && el.querySelector('#pathSelection button').getBoundingClientRect().height>=28""")
    await pg.keyboard.press("Escape")
    await expect(dialog.locator("textarea")).to_be_focused()
    await expect(dialog.locator("textarea")).to_have_value("保留草稿")
    assert await dialog.locator("textarea").evaluate(
        "el=>[el.selectionStart,el.selectionEnd]"
    ) == [1, 3]
    await expect(dialog.locator(".draftItems button")).to_have_count(2)
    await pg.keyboard.press("Escape")
    print("Narrow draft and path picker keep actions visible above the keyboard OK")


async def split(pg, path, first, base):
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
    await pg.click("article.focused [data-part=draftOpen]")
    await pg.fill(".terminalDraft[open] textarea", "undo-draft")
    await pg.keyboard.press("Escape")
    await pg.click("article.focused [data-part=closePane]")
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
    await pg.click("article.focused [data-part=closePane]")
    await ready(pg, first, False)
    print("Same-directory shell, isolated split and read-only view undo OK")
    return t["session_id"]


async def undo_session(pg, session_id, first):
    selector = f'#local button[data-session="{session_id}"]'
    row = pg.locator(selector)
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
    await pg.click("#draftOpen")
    await pg.fill(".terminalDraft[open] textarea", "")
    await pg.keyboard.press("Escape")
    await palette(pg, "fixture-a", True)
    await ready(pg, first, False)
    print("Rex close lease and restore with original ID and order OK")


async def network(pg, path, sid):
    original = Rex.stream
    streams = []

    async def stream(r, ref, offset=None):
        reply = await original(r, ref, offset)
        if ref["session_id"] == sid:
            streams.append((r, offset))
        return reply

    def abort(ws):
        # Force loss at the transport layer without sending a normal CLOSE.
        ws._response.connection.transport.abort()

    async def exactly_once(marker):
        await until(
            pg,
            """marker=>Array.from({length:term.buffer.active.length},(_,i)=>
              term.buffer.active.getLine(i)?.translateToString(true)).join("").split(marker).length===2""",
            marker,
        )

    # A fit in flight can legitimately make Rex require a fresh snapshot.
    # Keep the size fixed for the two byte-level resumption checks.
    auto_fit = await pg.evaluate("prefs.autoFit")
    await pg.evaluate("prefs.autoFit=false")
    notice = pg.locator("#pasteStatus")
    with patch.object(Rex, "stream", stream):
        await pane_action(pg, "Reconnect")
        await ready(pg, sid, True)
        await pg.click("#unlock")
        await ready(pg, sid, False)
        rex = streams[-1][0]
        generation = await pg.evaluate("generation")
        await pg.click("#draftOpen")
        await pg.fill(".terminalDraft textarea", "not sent")
        await pg.keyboard.press("Escape")
        for n in range(2):
            if n:
                await pg.click("#unlock")
                await ready(pg, sid, False)
                await pg.evaluate("term.input('prior-data-key')")
                await exactly_once("prior-data-key")
            abort(rex.data)
            async with asyncio.timeout(5):
                while len(streams) < n + 2:
                    await asyncio.sleep(0.03)
            assert streams[-1][1] and streams[-1][0] is rex
            await ready(pg, sid, True)
            assert await pg.evaluate("generation") == generation
            await expect(notice).to_contain_text(
                "Check your last input" if n else "Output restored"
            )
            marker = "resume-sentinel-" + str(n)
            async with Rex(path) as sender:
                ref = await attach(sender, sid)
                await sender.call(TERM + ".write", **ref, args={"data": marker})
            await exactly_once(marker)
        await pg.click("#unlock")
        await ready(pg, sid, False)
        await pg.evaluate("term.input('prior-control-key')")
        await exactly_once("prior-control-key")
        # The first TCP dial after an outage can fail before any welcome.
        # It must not consume the short-lived token or switch client identity.
        original_connect = Rex.connect
        dial_failed = False

        async def flaky_connect(r, *args, **kwargs):
            nonlocal dial_failed
            if not dial_failed and r.reconnect_token == rex.reconnect_token:
                dial_failed = True
                raise ConnectionError("test dial failed")
            return await original_connect(r, *args, **kwargs)

        with patch.object(Rex, "connect", flaky_connect):
            abort(rex.ws)
            await until(pg, "old=>generation>old && active.reusable()", generation)
        assert dial_failed
        await ready(pg, sid, True)
        assert streams[-1][1] is None and streams[-1][0].resumed
        assert streams[-1][0].client_id == rex.client_id
        await expect(notice).to_contain_text("Check your last input")
        for marker in ("prior-data-key", "prior-control-key"):
            await exactly_once(marker)
        await pg.evaluate("value=>prefs.autoFit=value", auto_fit)
        await pg.click("#unlock")
        await ready(pg, sid, False)
        await pg.click("#draftOpen")
        await expect(pg.locator(".terminalDraft textarea")).to_have_value("not sent")
        await pg.keyboard.press("Escape")
        print(
            "Two data resumptions, fresh control snapshot, identity, draft and read-only return OK"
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
printf '\033]9;4;1;47\007'
read wait
printf '\033]7501;state=blocked:kind=question:app=fixture:id=sub\007'
read duplicate
printf '\033]7501;state=blocked:kind=question:app=fixture:id=sub:progress=48\007'
read done
printf '\033]9;4;0\007\033]7501;state=done:app=fixture:id=sub\007'
read bell
printf '\033]9;private test body\007\007'
read end"""
    sid = cli(
        path,
        "new",
        "event-source",
        "--cwd",
        str(base),
        "--shell=none",
        "--",
        "sh",
        "-c",
        script,
    )
    row = pg.locator(f'#local button[data-session="{sid}"]')
    badge = row.locator(".activity")
    await expect(row).to_be_visible()
    await pg.click("#overviewOpen")
    await pg.click("#notifyToggle")
    await expect(pg.locator("#notifyToggle")).to_have_attribute("aria-pressed", "true")
    await pg.evaluate(
        "background=true; document.dispatchEvent(new Event('visibilitychange'))"
    )
    async with Rex(path) as r:
        ref = await attach(r, sid)

        async def advance():
            await r.call(TERM + ".write", **ref, args={"data": "go\n"})

        await advance()
        await expect(badge).to_have_text("47%")
        async with pg.expect_response("**/api/local/overview"):
            await pg.click("#overviewRefresh")
        await until(
            pg,
            """() => !supportsTerminal('local','nonexistent') &&
            document.querySelector('#overviewGrid').textContent.includes('47%')""",
        )
        await expect(badge).to_have_text("47%")
        await advance()
        await expect(badge).to_have_text("Blocked")
        await expect(pg.locator("#overviewOpen")).to_have_attribute("data-tasks", "1")
        assert await pg.title() == "(1) Rex · Workspace"
        await pg.click("#activityFilters [data-state=blocked]")
        await expect(
            pg.locator("#overviewGrid button[data-session]:visible")
        ).to_have_count(1)
        await expect(pg.locator("#overviewGrid")).to_contain_text("Question")
        await advance()
        await expect(pg.locator("#overviewGrid")).to_contain_text("48%")
        assert await pg.evaluate("reports.length===1")
        await pg.click("#nextWaiting")
        await ready(pg, sid, True)
        await advance()
        await expect(badge).to_have_text("Done")
        await advance()
        await until(pg, "reports.length===3")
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


async def large_history(pg, path):
    # More than one format RPC, but within the fixture's scrollback.
    line = "中测文" * 10 + "✅"
    sid = cli(
        path,
        "new",
        "long-history",
        "--shell=none",
        "--",
        "/usr/bin/python3",
        "-u",
        "-c",
        "import sys;print('\\n'.join(f'{i:04d}-'+sys.argv[1] for i in range(4400)));print('history-ready');input()",
        line,
    )
    await pg.locator(f'#local button[data-session="{sid}"]').click(button="right")
    await pg.get_by_role("menuitem", name="Open read-only").click()
    await ready(pg, sid, True)
    await until(
        pg,
        """()=>Array.from({length:term.rows},(_,i)=>
        term.buffer.active.getLine(term.buffer.active.baseY+i)?.translateToString(true)).includes("history-ready")""",
    )
    await palette(pg, ">Export history")
    async with pg.expect_download() as saved:
        await pg.click("#captureActions [data-capture=text]")
    data = (await (await saved.value).path()).read_bytes()
    assert len(data) > 256 << 10
    expected = [f"{i:04d}-{line}" for i in range(4400)] + ["history-ready"]
    assert data.decode().rstrip().splitlines() == expected
    await pg.click("#captureActions [data-capture=copy]")
    await expect(pg.locator("#detailsMessage")).to_contain_text("Copied")
    assert (
        await pg.evaluate("navigator.clipboard.readText()")
    ).rstrip().splitlines() == expected
    await pg.keyboard.press("Escape")
    print("Read-only history export and clipboard with 4,400 Unicode lines OK")


async def main():
    with tempfile.TemporaryDirectory(prefix="rex-tools-") as folder:
        root = Path(folder)
        base = root / "demo & 中文"
        (base / "folder").mkdir(parents=True)
        (base / "folder" / "it's 中文.js").write_text("42")
        (base / "hello world.txt").write_text("sample")
        async with sandbox(root) as path, async_playwright() as p:
            first = cli(
                path,
                "new",
                "fixture-a",
                "--cwd",
                str(base),
                "--shell=none",
                "--",
                "cat",
            )
            second = cli(
                path,
                "new",
                "fixture-b",
                "--cwd",
                str(base),
                "--shell=none",
                "--",
                "sh",
                "-c",
                "read line",
            )
            errors = []
            browser = await p.chromium.launch(env=browser_env())
            try:
                await workspaces(browser, errors, first, second)
                await workspace_tabs(browser, errors, first, second)
                pg = await login(browser, errors)
                await navigation(pg, first, second)
                await race_paths(pg)
                await filter_while_loading(pg, base)
                await path_input(pg, base)
                await attachments(pg)
                await cancel_upload(pg)
                await evicted_draft(pg, first, second)
                await check_theme(pg)
                other = await login(browser, errors, 375, "zh-CN")
                await inspect(pg, other, first)
                await narrow_draft(other)
                await other.close()
                shell = await split(pg, path, first, base)
                await undo_session(pg, shell, first)
                await network(pg, path, first)
                await activity(pg, path, base)
                await ports(pg, path, base)
                await large_history(pg, path)
                assert not errors, errors
            finally:
                await browser.close()


if __name__ == "__main__":
    asyncio.run(main())
