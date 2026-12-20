"""Touch viewport and input checks on a disposable C pane with a live tunnel."""

import asyncio
import secrets

from aiohttp import web
from playwright.async_api import async_playwright, expect

import server
from probe import cli
from tests.e2e import probe_sockets, until, url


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
    print("touch viewport IME composition, insert, paste, copy, backspace and Enter OK")


async def dashboard(browser, pg, sid, reported):
    await pg.tap("#sidebar")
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
    await pg.tap("#sidebar")
    await pg.tap("#overviewOpen")
    await unknown.tap()
    await until(
        pg, "s=>current.session_id===s && term && term.options.disableStdin", sid
    )
    await expect(pg.locator("#inputGuard")).to_be_visible()
    await pg.tap("#unlock")
    await until(pg,"!term.options.disableStdin")
    await expect(pg.locator("#inputGuard")).to_be_hidden()
    await pg.tap("#fit")
    await until(pg, "term.cols<70")
    old = await pg.evaluate("term.cols")
    other = await open_test(browser, sid)
    await other.set_viewport_size({"width": 1250, "height": 900})
    await other.click("#fit")
    await expect(other.locator("#pasteStatus")).to_contain_text("其他客户端")
    assert await other.evaluate("term.cols") == old
    await pg.tap("#access")
    await until(pg, "term.options.disableStdin")
    await expect(pg.locator("#access")).to_have_text("开启输入")
    await other.click("#fit")
    await until(other, "previous=>term.cols>previous", old)
    new = await other.evaluate("term.cols")
    await until(pg, "expected=>term.cols===expected", new)
    print("C negotiated sizes", old, new)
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
