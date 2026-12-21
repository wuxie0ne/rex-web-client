"""Touch viewport and input checks on a disposable C pane with a live tunnel."""

import asyncio
import secrets

from aiohttp import web
from playwright.async_api import async_playwright, expect

import server
from probe import cli
from tests.e2e import pane_action, probe_sockets, until, url


async def open_test(browser, sid):
    pg = await browser.new_page(
        viewport={"width": 390, "height": 844},
        is_mobile=True,
        has_touch=True,
        permissions=["clipboard-read", "clipboard-write"],
    )
    pg.set_default_timeout(8000)
    pg.on("pageerror", lambda e: print("page error", e, flush=True))
    await pg.goto(url)
    await pg.select_option("#loginLanguage", "zh-CN")
    await pg.fill("input", next(iter(server.codes)))
    await pg.click("form button")
    await pg.locator(f'#C button[data-session="{sid}"]').tap()
    await until(pg, "term && !term.options.disableStdin")
    return pg


async def check(pg):
    await expect(pg.locator("[data-part=latency]")).to_contain_text(" ms")
    cdp = await pg.context.new_cdp_session(pg)
    await expect(pg.locator("#tabBar")).to_be_hidden()
    await expect(pg.locator("#keybar")).to_be_hidden()
    await expect(pg.locator(".xterm-helper-textarea")).not_to_be_focused()
    await expect(pg.locator("#draftMobile")).to_have_text("写消息")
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
    await pg.tap("#draftMobile")
    editor = pg.locator(".terminalDraft textarea")
    await expect(editor).to_be_focused()
    await editor.fill("收到")
    await pg.tap(".terminalDraft header button")
    await expect(pg.locator("#draftMobile")).to_have_text("继续编辑草稿")
    await expect(pg.locator(".xterm-helper-textarea")).not_to_be_focused()
    print(
        "Touch keyboard, IME composition, insert, paste, copy, backspace, Enter and draft OK"
    )


async def tall_grid(browser, desktop, sid):
    # A phone should find the prompt on a tall desktop grid without taking
    # size control. The PTY echoes each line and cat writes it back.
    await desktop.set_viewport_size({"width": 1440, "height": 1200})
    await pane_action(desktop, "适应窗口")
    await until(desktop, "term.rows>42 && active.owner==='self'")
    grid = await desktop.evaluate("[term.cols,term.rows]")
    lines = "".join(f"log-{n:03d}\r" for n in range(120))
    await desktop.evaluate("s=>term.input(s)", lines)
    await until(desktop, "term.buffer.active.baseY+term.rows>240")
    phone = await open_test(browser, sid)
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
    position = """[term.buffer.active.viewportY,document.querySelector('#viewport').scrollTop]"""
    before = await phone.evaluate(position)
    base = await phone.evaluate("term.buffer.active.baseY")
    await desktop.evaluate(r"term.input('more\r')")
    await until(phone, "base=>term.buffer.active.baseY>=base+2", base)
    assert await phone.evaluate(position) == before
    await phone.tap("#historyBottom")
    await until(phone, latest)
    assert await phone.evaluate("[term.cols,term.rows]") == grid
    assert await desktop.evaluate("active.owner==='self'")
    await phone.close()
    print(
        "Phone follows live desktop output, holds scrollback and returns to latest OK"
    )


async def dashboard(browser, pg, sid, reported):
    await pg.tap(".phoneOverview")
    await expect(pg.locator("#overview")).to_be_visible()
    await pg.tap("#overviewClose")
    await expect(pg.locator("#draftMobile")).to_be_visible()
    await pg.tap("article.focused .phoneBack")
    await expect(pg.locator("#sessionView")).to_be_hidden()
    await expect(
        pg.locator(f'#B button[data-session="{reported}"] .activity')
    ).to_have_text("待处理")
    await expect(
        pg.locator(f'#C button[data-session="{sid}"] .activity')
    ).to_be_hidden()
    await expect(pg.locator("#B .paneRow .more").first).to_have_css("opacity", "1")
    await pg.tap("#filesButton")
    await expect(pg.locator("#filesDialog")).to_be_visible()
    await pg.tap("#filesClose")
    await pg.tap("#overviewOpen")
    block = pg.locator(f'#overviewB button[data-session="{reported}"]')
    unknown = pg.locator(f'#overviewC button[data-session="{sid}"]')
    await expect(unknown).to_contain_text("未知")
    await expect(block).to_contain_text("待处理")
    await expect(block).to_contain_text("37%")
    await expect(pg.locator("#overviewC")).to_contain_text("API 31")
    await block.tap()
    await until(
        pg, "s=>current.session_id===s && term && term.options.disableStdin", reported
    )
    await expect(pg.locator(".phoneBack")).to_contain_text("37%")
    await expect(pg.locator("#keys")).to_be_hidden()
    await pg.tap("article.focused .phoneBack")
    await pg.tap("#machineOpen")
    await pg.select_option("#language", "en")
    await pg.tap("#machineClose")
    await expect(
        pg.locator(f'#B button[data-session="{reported}"] .activity')
    ).to_have_text("Blocked")
    await pg.tap("#machineOpen")
    await pg.select_option("#language", "zh-CN")
    await pg.tap("#machineClose")
    await pg.tap("#overviewOpen")
    await unknown.tap()
    await until(
        pg, "s=>current.session_id===s && term && term.options.disableStdin", sid
    )
    await expect(pg.locator("#inputGuard")).to_be_visible()
    await pg.tap("#unlock")
    await until(pg, "!term.options.disableStdin")
    await expect(pg.locator("#inputGuard")).to_be_hidden()
    await pg.tap("#draftMobile")
    await expect(pg.locator(".terminalDraft textarea")).to_have_value("收到")
    await pg.tap(".terminalDraft .primary")
    await until(pg, "term.buffer.active.getLine(3).translateToString(true)==='收到'")
    await expect(pg.locator("#draftMobile")).to_have_text("写消息")
    await expect(pg.locator(".xterm-helper-textarea")).not_to_be_focused()
    await pg.set_viewport_size({"width": 844, "height": 390})
    await expect(pg.locator("#tabBar")).to_be_hidden()
    await expect(pg.locator(".phoneBack")).to_be_visible()
    await pg.set_viewport_size({"width": 390, "height": 844})
    await pane_action(pg, "适应窗口")
    await until(pg, "term.cols<70")
    old = await pg.evaluate("term.cols")
    other = await open_test(browser, sid)
    await other.set_viewport_size({"width": 1250, "height": 900})
    await pane_action(other, "适应窗口")
    await expect(other.locator("#pasteStatus")).to_contain_text("其他客户端")
    assert await other.evaluate("term.cols") == old
    await pg.tap("#access")
    await until(pg, "term.options.disableStdin")
    await expect(pg.locator("#access")).to_have_text("开启输入")
    await pane_action(other, "适应窗口")
    await until(other, "previous=>term.cols>previous", old)
    new = await other.evaluate("term.cols")
    await until(pg, "expected=>term.cols===expected", new)
    print("C negotiated sizes", old, new)
    await tall_grid(browser, other, sid)
    await other.close()
    await pg.reload()
    await until(
        pg,
        "s=>current && current.session_id===s && term && term.options.disableStdin",
        sid,
    )
    assert await pg.locator("aside").is_hidden()
    print(
        "OSC 7501, unknown, dashboard return, layout, multi-client resize ownership OK"
    )


async def main():
    assert server.origin == url
    path = probe_sockets["C"]
    sid = cli(
        path, "new", "mobile-" + secrets.token_hex(6), "--shell=none", "--", "cat"
    )
    runner = web.AppRunner(server.make_app([]), access_log=None, shutdown_timeout=1)
    reported = None
    try:
        reported = cli(
            probe_sockets["B"],
            "new",
            "status-" + secrets.token_hex(5),
            "--shell=none",
            "--",
            "sh",
            "-c",
            r"printf '\033]7501;state=blocked:kind=permission:app=fixture:progress=37\033\\'; exec cat",
        )
        await runner.setup()
        await web.TCPSite(runner, "127.0.0.1", 17832).start()
        async with async_playwright() as p:
            browser = await p.chromium.launch()
            pg = await open_test(browser, sid)
            await check(pg)
            await dashboard(browser, pg, sid, reported)
            await browser.close()
    finally:
        await runner.cleanup()
        cli(path, "kill", sid)
        if reported:
            cli(probe_sockets["B"], "kill", reported)


if __name__ == "__main__":
    asyncio.run(main())
