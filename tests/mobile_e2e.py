"""Independent touch, progress, draft and sizing checks on disposable terminals."""

import secrets

from playwright.async_api import expect

from tests.isolated import launch_terminal
from tests.ui import (
    draft,
    pane_action,
    part,
    phone_back,
    ready,
    session_button,
    sign_in,
    until,
)


async def open_test(browser, sid, errors, *, restored=False):
    pg = await browser.new_page(
        viewport={"width": 390, "height": 844},
        is_mobile=True,
        has_touch=True,
        permissions=["clipboard-read", "clipboard-write"],
    )
    pg.set_default_timeout(8000)
    pg.on("pageerror", lambda e: errors.append(str(e)))
    await sign_in(pg, "zh-CN")
    toggle = pg.locator("#terminalInputToggle")
    await expect(toggle).to_have_attribute("aria-pressed", "false")
    if not restored:
        await expect(toggle).to_be_visible()
        await session_button(pg, sid, "C").tap()
    await ready(pg, sid, True)
    await expect(toggle).to_have_count(1)
    await expect(pg.locator("article.focused .lockedSearch")).to_be_visible()
    initial = await toggle.bounding_box()
    assert initial["width"] >= 44 and initial["height"] >= 44
    await toggle.tap()
    assert await toggle.bounding_box() == initial
    await ready(pg, sid, False)
    await expect(toggle).to_have_attribute("aria-pressed", "true")
    return pg


async def keys(pg):
    await expect(pg.locator("[data-part=latency]")).to_contain_text(" ms")
    cdp = await pg.context.new_cdp_session(pg)
    await expect(pg.locator("#tabBar")).to_be_hidden()
    await expect(pg.locator("#keybar")).to_be_hidden()
    await expect(pg.locator(".terminalInput")).not_to_be_focused()
    await expect(part(pg, "draftMobile")).to_have_text("写消息")
    await pg.tap("#toggleKeys")
    await expect(pg.locator("#toggleKeys")).to_have_attribute("aria-expanded", "true")
    await pg.tap("#ime")
    await cdp.send(
        "Input.imeSetComposition",
        {"text": "zhong", "selectionStart": 5, "selectionEnd": 5},
    )
    await cdp.send("Input.insertText", {"text": "中文测试"})
    await expect(pg.locator("#ime")).to_have_value("中文测试")
    line = "term.buffer.active.getLine(0).translateToString(true).trimEnd()"
    assert await pg.evaluate(line) == ""
    await pg.tap("#insert")
    await until(pg, line + "==='中文测试'")
    await pg.evaluate("navigator.clipboard.writeText('paste')")
    await pg.tap("#paste")
    await until(pg, line + "==='中文测试paste'")
    await pg.evaluate("navigator.clipboard.writeText('before-copy')")
    await pg.evaluate("term.select(8,0,5)")
    await pg.tap("#copy")
    await until(pg, "async()=>await navigator.clipboard.readText()==='paste'")
    await pg.locator("#keybar").get_by_text("退格", exact=True).tap()
    await until(pg, line + "==='中文测试past'")
    assert await pg.evaluate("document.documentElement.scrollWidth<=innerWidth")
    await pg.locator("#keybar").get_by_text("↵", exact=True).tap()
    await until(pg, line.replace("getLine(0)", "getLine(1)") + "==='中文测试past'")
    await pg.tap("#toggleKeys")
    await expect(pg.locator("#keybar")).to_be_hidden()
    print("Touch keyboard, IME composition, paste, copy, backspace and Enter OK")


async def tall_grid(browser, desktop, sid, errors):
    # A phone should find the prompt on a tall desktop grid without taking
    # size control. The PTY echoes each line and cat writes it back.
    previous = await desktop.evaluate("term.rows")
    await desktop.set_viewport_size({"width": 1440, "height": 1200})
    await pane_action(desktop, "适应窗口")
    await until(desktop, "rows=>term.rows>rows && active.owner==='self'", previous)
    grid = await desktop.evaluate("[term.cols,term.rows]")
    lines = "".join(f"log-{n:03d}\r" for n in range(120))
    await desktop.evaluate("s=>term.input(s)", lines)
    await until(desktop, "term.buffer.active.baseY+term.rows>240")
    phone = await open_test(browser, sid, errors, restored=True)
    await phone.emulate_media(reduced_motion="reduce")
    latest = """()=>{
        const v=document.querySelector('#viewport'), b=term.buffer.active;
        return b.viewportY===b.baseY && v.scrollTop>0 &&
            v.scrollTop+v.clientHeight>=v.scrollHeight-1
    }"""
    await until(phone, latest)
    await phone.tap("#toggleKeys")
    await until(phone, latest)
    await phone.tap("#toggleKeys")
    await until(phone, latest)
    cdp = await phone.context.new_cdp_session(phone)
    for y in [230, 265, 290, 330, 355]:
        await cdp.send(
            "Input.dispatchTouchEvent",
            {
                "type": "touchStart" if y == 230 else "touchMove",
                "touchPoints": [{"x": 132, "y": y}],
            },
        )
    await cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
    await until(phone, "term.buffer.active.viewportY<term.buffer.active.baseY")
    await expect(phone.locator(".terminalInput")).not_to_be_focused()
    position = """[term.buffer.active.viewportY,document.querySelector('#viewport').scrollTop]"""
    before = await phone.evaluate(position)
    base = await phone.evaluate("term.buffer.active.baseY")
    await desktop.evaluate(r"term.input('more\r')")
    await until(phone, "base=>term.buffer.active.baseY>=base+2", base)
    assert await phone.evaluate(position) == before
    await phone.tap("#historyBottom")
    await until(phone, latest)
    observed = await phone.evaluate("[term.cols,term.rows]")
    assert observed == grid, (
        observed,
        grid,
        await desktop.evaluate("[term.cols,term.rows]"),
    )
    assert await desktop.evaluate("active.owner==='self'")
    await phone.touchscreen.tap(132, 230)
    await expect(phone.locator(".terminalInput")).to_be_focused()
    await phone.close()
    print(
        "Phone follows live desktop output, holds scrollback and returns to latest OK"
    )


async def overview(pg, sid, reported):
    await pg.tap(".phoneOverview")
    await expect(pg.locator("#overview")).to_be_visible()
    await pg.tap("#overviewClose")
    await expect(part(pg, "draftMobile")).to_be_visible()
    await phone_back(pg).tap()
    await expect(pg.locator("#sessionView")).to_be_hidden()
    for control in ("#newSession", "#taskAdd"):
        await expect(pg.locator(control)).to_be_hidden()
    await expect(pg.locator(".brand #filesButton")).to_be_visible()
    await expect(
        pg.locator(f'#hosts [data-host=B] button[data-session="{reported}"] .activity')
    ).to_have_text("待处理")
    await expect(
        pg.locator(f'#hosts [data-host=C] button[data-session="{sid}"] .activity')
    ).to_be_hidden()
    await expect(pg.locator("#hosts [data-host=B] .paneRow .more").first).to_have_css(
        "opacity", "1"
    )
    await pg.tap("#filesButton")
    await expect(pg.locator("#filesDialog")).to_be_visible()
    await pg.tap("#filesClose")
    await pg.tap("#overviewOpen")
    block = pg.locator(f'#overviewGrid [data-host=B] button[data-session="{reported}"]')
    unknown = pg.locator(f'#overviewGrid [data-host=C] button[data-session="{sid}"]')
    await expect(unknown).to_contain_text("未知")
    await expect(block).to_contain_text("待处理")
    await expect(block).to_contain_text("37%")
    await expect(pg.locator("#overviewGrid [data-host=C]")).to_contain_text(
        "herdr-core"
    )
    await block.tap()
    await until(
        pg, "s=>current.session_id===s && term && !term.options.disableStdin", reported
    )
    await expect(phone_back(pg)).to_contain_text("37%")
    await expect(pg.locator("#keys")).to_be_visible()
    await phone_back(pg).tap()
    await pg.tap("#machineOpen")
    await pg.select_option("#language", "en")
    await pg.tap("#machineClose")
    await expect(pg.locator("#terminalInputToggle")).to_have_attribute(
        "title", "Lock terminal input on this page"
    )
    await expect(
        pg.locator(f'#hosts [data-host=B] button[data-session="{reported}"] .activity')
    ).to_have_text("Blocked")
    await pg.tap("#machineOpen")
    await pg.select_option("#language", "zh-CN")
    await pg.tap("#machineClose")
    await pg.tap("#terminalHome")
    await pg.set_viewport_size({"width": 844, "height": 390})
    await expect(pg.locator("#tabBar")).to_be_hidden()
    await expect(phone_back(pg)).to_be_visible()
    await pg.set_viewport_size({"width": 390, "height": 844})
    await phone_back(pg).tap()
    await session_button(pg, sid, "C").tap()
    await ready(pg, sid, False)
    await pg.reload()
    await expect(pg.locator("#terminalInputToggle")).to_have_attribute(
        "aria-pressed", "true"
    )
    await ready(pg, sid, False)
    print("Overview, host status, language and landscape navigation OK")


async def reply(pg, sid, reported):
    await part(pg, "draftMobile").tap()
    editor = draft(pg).locator("textarea")
    await expect(editor).to_be_focused()
    await editor.fill("收到")
    await draft(pg).locator("header button").tap()
    await expect(part(pg, "draftMobile")).to_have_text("继续编辑草稿")
    await expect(pg.locator(".terminalInput")).not_to_be_focused()
    await pg.tap(".phoneOverview")
    await pg.locator(
        f'#overviewGrid [data-host=B] button[data-session="{reported}"]'
    ).tap()
    await ready(pg, reported, False)
    await expect(phone_back(pg)).to_contain_text("37%")
    await expect(pg.locator("article.focused .phoneNextWaiting")).to_be_visible()
    await part(pg, "draftMobile").tap()
    await ready(pg, reported, False)
    await expect(draft(pg)).to_be_visible()
    chips = pg.locator("article.focused .quickChips")
    await expect(chips).to_be_visible()
    await draft(pg).locator("header button").tap()
    assert await chips.evaluate(r"""el => {
        const ws = active.socket, send = ws.send, keys = [];
        ws.send = data => keys.push(JSON.parse(data).data);
        const [enter, yes] = el.querySelectorAll("button");
        try {
            yes.click();
            yes.click();
            enter.click();
            return yes.disabled && enter.disabled && keys.join("") === "y\r";
        } finally { ws.send = send; }
    }""")
    await expect(chips.get_by_text("y", exact=True)).to_be_enabled()
    await pg.tap(".phoneOverview")
    await pg.locator(f'#overviewGrid [data-host=C] button[data-session="{sid}"]').tap()
    await ready(pg, sid, False)
    await expect(pg.locator("article.focused .lockedSearch")).to_be_hidden()
    await part(pg, "draftMobile").tap()
    await expect(draft(pg).locator("textarea")).to_have_value("收到")
    await draft(pg).locator(".primary").tap()
    # This cat has PTY echo disabled. Only a submitted line can come back.
    await until(pg, "term.buffer.active.getLine(0).translateToString(true)==='收到'")
    await expect(part(pg, "draftMobile")).to_have_text("写消息")
    await expect(pg.locator(".terminalInput")).not_to_be_focused()
    print(
        "Draft, cross-host switch and explicit submission to the original terminal OK"
    )


async def resize(browser, pg, sid, errors):
    await pane_action(pg, "适应窗口")
    await until(pg, "term.cols<70")
    old = await pg.evaluate("term.cols")
    other = await open_test(browser, sid, errors, restored=True)
    await other.set_viewport_size({"width": 1250, "height": 900})
    await pane_action(other, "适应窗口")
    await expect(other.locator("#pasteStatus")).to_contain_text("其他客户端")
    assert await other.evaluate("term.cols") == old
    await pg.tap("#terminalInputToggle")
    await until(pg, "term.options.disableStdin")
    assert await pg.evaluate("active.owner === 'self'")
    await pane_action(pg, "终端详情")
    await pg.get_by_role("button", name="交还尺寸").tap()
    await until(pg, "active.owner !== 'self'")
    await pg.tap("#terminalDetails .closeTool")
    await pane_action(other, "适应窗口")
    await until(other, "previous=>term.cols>previous", old)
    new = await other.evaluate("term.cols")
    await until(pg, "expected=>term.cols===expected", new)
    print("C negotiated sizes", old, new)
    await tall_grid(browser, other, sid, errors)
    await other.close()
    await pg.reload()
    await until(
        pg,
        "s=>current && current.session_id===s && term && term.options.disableStdin",
        sid,
    )
    assert await pg.locator("#sessionSidebar").is_hidden()
    print("Multi-client size ownership and read-only recovery OK")


async def test(browser, sockets, cases):
    errors = []
    for case in cases:
        print(f"Checking {case}", flush=True)
        command = ("sh", "-c", "stty -echo; exec cat") if case == "reply" else ("cat",)
        sid = await launch_terminal(
            sockets["C"], "mobile-" + secrets.token_hex(6), *command
        )
        reported = None
        if case in ("overview", "reply"):
            reported = await launch_terminal(
                sockets["B"],
                "status-" + secrets.token_hex(5),
                "sh",
                "-c",
                r"printf '\033]7501;state=blocked:kind=permission:app=fixture:progress=37\033\\'; exec cat",
            )
        pg = await open_test(browser, sid, errors)
        try:
            if case == "keys":
                await keys(pg)
            elif case == "overview":
                await overview(pg, sid, reported)
            elif case == "reply":
                await reply(pg, sid, reported)
            elif case == "resize":
                await resize(browser, pg, sid, errors)
            else:
                raise ValueError(case)
        finally:
            await pg.close()
        assert not errors, errors
