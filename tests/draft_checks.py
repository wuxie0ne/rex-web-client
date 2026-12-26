"""Draft and path picker scenarios for a disposable terminal."""

import asyncio
import secrets
from pathlib import Path

from playwright.async_api import expect

from tests.ui import draft, palette, part, pause_uploads, ready, until


async def links(pg, base):
    folder = base / "src"
    folder.mkdir()
    (folder / "示例.py").write_text("one\ntwo\nthree\n")
    screen = pg.locator("article.focused .terminalGrid")
    # Calculate the wrapped path after the browser has replaced the headless grid.
    await until(
        pg,
        """cwd => active.owner === "self" && term.cols > 80 &&
            term.cols === term.proposeDimensions()?.cols && workInfo(current)?.cwd === cwd""",
        str(base),
    )
    cols, rows = await pg.evaluate("[term.cols,term.rows]")
    prefix = "报告 " + "x" * (cols - 14) + " "
    await pg.evaluate("s=>term.input(s)", prefix + "src/示例.py:2:1 done\r")
    await until(
        pg,
        "()=>term.buffer.active.getLine(1)?.translateToString(true)?.startsWith('.py:2:1 done')",
    )
    grid = await screen.bounding_box()

    async def click(x, y, ctrl=True):
        await screen.click(
            position={
                "x": (x + 0.5) * grid["width"] / cols,
                "y": (y + 0.5) * grid["height"] / rows,
            },
            modifiers=["Control"] if ctrl else [],
        )

    await click(cols - 6, 0, False)
    await expect(pg.locator("#filesDialog")).to_be_hidden()
    await click(7, 1)
    await expect(pg.locator("#filesDialog")).to_be_hidden()
    await click(6, 1)
    await expect(pg.locator("#fileName")).to_have_text(str(folder / "示例.py"))
    await expect(pg.locator("#cursorInfo")).to_contain_text("Ln 2")
    print("Wide text, wrapped terminal links, boundary and line jump OK")


async def paths(pg, base):
    await race_paths(pg)
    await filter_while_loading(pg, base)
    await nested_completion(pg, base)
    await path_input(pg, base)


async def drafts(pg, first, second):
    await pg.evaluate("""() => {
      const enqueue=transfers.enqueue;
      window.uploads=[];
      transfers.enqueue=(host,path,...args)=>{
        uploads.push(path);
        return enqueue(host,path,...args);
      }
    }""")
    await attachments(pg)
    await cancel_upload(pg)
    await evicted_draft(pg, first, second)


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
    await part(pg, "draftOpen").click()
    dialog = draft(pg)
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
    # The prefix request must then go to the real host directory reader.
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


async def nested_completion(pg, base):
    await part(pg, "draftOpen").click()
    dialog = draft(pg)
    text = dialog.locator("textarea")
    menu = dialog.locator(".draftAtMenu")
    await text.fill("@folder/it")
    await expect(menu).to_contain_text("it's 中文.js")
    await text.press("ArrowLeft")
    await expect(menu).to_be_hidden()
    await text.fill("@fol")
    await expect(menu).to_contain_text("folder")
    await text.press("Tab")
    await expect(text).to_have_value("@folder/")
    await expect(menu).to_contain_text("it's 中文.js")

    # A foreground process changed its directory after the suggestions loaded.
    async def changed(route):
        await route.fulfill(json={"cwd": "/changed"})

    await pg.route("**/cwd?**", changed)
    try:
        await text.press("Enter")
        await expect(menu).to_be_hidden()
        await expect(text).to_have_value("@folder/")
    finally:
        await pg.unroute("**/cwd?**", changed)
    await text.fill("Review @folder/it")
    await menu.locator("button").first.click()
    expected = "Review 'folder/it'\\''s 中文.js' "
    await expect(text).to_have_value(expected)
    received = base.parent / "received"
    assert not received.exists()
    await dialog.locator("button.primary").click()
    async with asyncio.timeout(5):
        while not received.exists() or not received.stat().st_size:
            await asyncio.sleep(0.05)
    assert received.read_text() == expected
    print("Nested completion, stale cwd, quoting and literal PTY input OK")


async def path_input(pg, base):
    await part(pg, "draftOpen").click()
    dialog = draft(pg)
    text = dialog.locator("textarea")
    await text.fill("Review ")
    assert await pg.evaluate(
        "document.querySelector('article.focused [data-part=viewport]').getBoundingClientRect().height > 100"
    )
    await text.type("@hello")
    await expect(dialog.locator(".draftAtMenu")).to_be_visible()
    await text.press("Enter")
    await expect(text).to_have_value("Review 'hello world.txt' ")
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
    await file.click()
    await expect(pg.locator("#quoteToDraft")).to_be_visible()
    (base / "hello world.txt").write_text("updated-on-disk")
    await pg.evaluate("window.dispatchEvent(new Event('focus'))")
    await expect(pg.locator("#fileInfo")).to_contain_text("Synced with disk update")
    (base / "hello world.txt").write_text("sample")
    await pg.click("#quoteToDraft")
    await expect(dialog).to_be_visible()
    await expect(text).to_have_value(
        "Review 'hello world.txt' 'folder/it'\\''s 中文.js'@'hello world.txt' "
    )
    await text.fill("")
    await pg.keyboard.press("Control+Shift+m")
    await expect(dialog).to_be_hidden()
    await pg.keyboard.press("Control+Shift+m")
    await expect(dialog).to_be_visible()
    await pg.keyboard.press("Escape")
    await file.drag_to(part(pg, "draftOpen"))
    await expect(dialog).to_be_visible()
    assert str(base) in await text.input_value()
    await text.fill("")
    await pg.keyboard.press("Escape")
    await pg.click("#inspectorClose")
    await pg.keyboard.press("Control+Shift+Period")
    await pg.select_option("#pathStyle", "absolute")
    await pg.click("#pickFolder")
    await pg.click("#pickApply")
    await until(
        pg,
        "path => Array.from({length:term.rows},(_,i)=>term.buffer.active.getLine(i)?.translateToString(true)).join('').includes(path)",
        str(base),
    )
    print(
        "Remote files, folders, nesting, spaces, quotes, Unicode and drag into draft OK"
    )


async def attachments(pg):
    label = secrets.token_hex(6)
    names = [label + ".txt", label + ".png"]
    dialog = draft(pg)
    payloads = [b"sample", b"png-fixture"]
    try:
        await part(pg, "draftOpen").click()
        await dialog.locator(".draftFiles").set_input_files(
            [
                {"name": name, "mimeType": "application/octet-stream", "buffer": data}
                for name, data in zip(names, payloads, strict=True)
            ]
        )
        await expect(dialog.locator(".draftItems button")).to_have_count(2)
        assert await pg.evaluate("uploads.length===0")
        await pg.keyboard.press("Escape")
        await part(pg, "draftOpen").click()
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
                and p.name.startswith("portico-")
                and label in p.name
            ):
                p.unlink(missing_ok=True)
    print("Multiple attachments staged locally, uploaded once, pasted without Enter OK")


async def cancel_upload(pg):
    dialog = draft(pg)
    await part(pg, "draftOpen").click()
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
    dialog = draft(pg)
    text = dialog.locator("textarea")
    await part(pg, "draftOpen").click()
    await text.fill("keep this draft")
    await dialog.locator(".draftFiles").set_input_files(
        {"name": "pending.txt", "mimeType": "text/plain", "buffer": b"pending"}
    )
    await text.evaluate("el=>el.setSelectionRange(5,9)")
    await pg.keyboard.press("Escape")
    await expect(part(pg, "draftOpen")).to_have_accessible_name(
        "Continue editing draft"
    )
    await palette(pg, "fixture-b")
    await ready(pg, second, False)
    await expect(pg.locator(".terminalDraft textarea")).to_have_value("")
    # Use the actual timeout cleanup without keeping the test idle for 90 s.
    await pg.evaluate("terminalCache.invalidate()")
    await palette(pg, "fixture-a")
    await ready(pg, first, False)
    await part(pg, "draftOpen").click()
    await expect(text).to_have_value("keep this draft")
    assert await text.evaluate("el=>[el.selectionStart,el.selectionEnd]") == [5, 9]
    await dialog.locator(".draftItems button").click()
    await text.fill("")
    await pg.keyboard.press("Escape")
    await expect(part(pg, "draftOpen")).to_have_accessible_name("Open text input")
    assert await pg.evaluate("!uploads.some(p=>p.endsWith('pending.txt'))")
    print(
        "Evicting a terminal preserves only its own draft, cursor and unuploaded file OK"
    )


async def narrow_draft(pg):
    await pg.set_viewport_size({"width": 320, "height": 740})
    await part(pg, "draftMobile").click()
    dialog = draft(pg)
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
