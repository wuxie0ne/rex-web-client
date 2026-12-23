"""Exercise the browser-to-PTY input boundary without a live Rex host."""

import asyncio

from aiohttp import web
from aiohttp.test_utils import TestServer
from playwright.async_api import async_playwright

from server import assets
from tests.ui import browser_env


async def run():
    app = web.Application()

    async def index(request):
        return web.Response(
            content_type="text/html",
            text="""
            <script src="/engines.js"></script>
            <script src="/terminal.js"></script><body></body>""",
        )

    app.router.add_get("/", index)
    app.router.add_get("/{name}", assets)
    async with TestServer(app) as server, async_playwright() as p:
        browser = await p.chromium.launch(env=browser_env())
        page = await browser.new_page()
        await page.goto(str(server.make_url("/")))
        await page.evaluate("""async () => {
          const module = await WebAssembly.compileStreaming(fetch("/ghostty.wasm"));
          const {Ghostty} = await import("/ghostty-web.js");
          const vt = new Ghostty(new WebAssembly.Instance(module)).createTerminal(80,24);
          const snapshot = vt.snapshot();
          vt.free();
          window.term = await mountTerminal('ghostty', document.body, {snapshot}, () => true);
          if (term.engine !== "ghostty") throw Error("Unexpected engine fallback");
          term.focus();
          window.keys = [];
          window.epoch = 0;
          window.copies = [];
          window.activePane = true;
          bindTerminalKeys(term, text => copies.push(text), () => activePane);
          bindTerminalInput(term, msg => keys.push(msg.data), () => epoch);
        }""")
        # OSC 52 writes need no drag. Queries must never generate PTY replies.
        await page.evaluate(r"""async () => {
          const write = data => new Promise(done =>
            term.write("\x1b]52;" + data + "\x07", done));
          await write("c;eWFuaw==");
          await write(";5Lit5paH");
          activePane = false;
          await write("c;YmFk");
          activePane = true;
          term.options.disableStdin = true;
          await write("c;YmFk");
          term.options.disableStdin = false;
          for (const data of ["c;?", "c;!bad", "c;AA==", "c;/w==", "p;YmFk"])
            await write(data);
        }""")
        assert await page.evaluate("copies") == ["yank", "中文"]
        assert await page.evaluate("keys") == []
        cdp = await page.context.new_cdp_session(page)

        async def compose(text):
            await cdp.send(
                "Input.imeSetComposition",
                {"text": text, "selectionStart": len(text), "selectionEnd": len(text)},
            )

        async def check(*expected):
            # Wait for the composition duplicate check to expire.
            await page.evaluate("new Promise(resolve => setTimeout(resolve, 10))")
            actual = await page.evaluate("keys.splice(0)")
            assert actual == list(expected), (actual, expected)

        insert = page.keyboard.insert_text
        press = page.keyboard.press
        await compose("zhong")
        await insert("中")
        await check("中")
        await compose("我去")
        await compose("我去公式")
        await check()
        await insert("我去公司。")
        await check("我去公司。")

        trace = []
        page.on("console", lambda msg: trace.append(msg.text))
        await page.evaluate("traceTerminalIME()")
        # A voice hotkey can produce a non-229 keydown before native
        # compositionend. xterm normally flushes the draft on that key.
        for code, key, composing in [
            (252, "Unidentified", True),
            (252, "Unidentified", False),
            (91, "Meta", True),
            (32, " ", False),
        ]:
            await compose("测试一下豆包输入法")
            await check()
            allowed = await page.evaluate(
                """([keyCode, key, isComposing]) => term.textarea.dispatchEvent(
                  new KeyboardEvent("keydown", {
                    keyCode, key, isComposing, bubbles:true, cancelable:true
                  }))""",
                [code, key, composing],
            )
            assert allowed  # The IME still needs the browser default.
            await check()
            await insert("测试一下豆包输入法。")
            await check("测试一下豆包输入法。")
            await page.evaluate(
                """([keyCode,key]) => term.textarea.dispatchEvent(
                  new KeyboardEvent("keyup", {keyCode,key,bubbles:true}))""",
                [code, key],
            )
        await compose("测试一下")
        await check()
        await page.keyboard.press("F2")
        await check()
        await compose("测试一下豆包输入法")
        await insert("测试一下豆包输入法。")
        await check("测试一下豆包输入法。")
        await compose("取消输入")
        await compose("")
        await check()

        assert any("IME-252 Unidentified" in line for line in trace)
        assert any("compositionend" in line for line in trace)
        assert any("onData" in line for line in trace)
        assert "测试" not in "".join(trace)

        for length, final in [(4, "明天出发。"), (2, "公司。"), (4, "我去公式")]:
            await compose("我去公")
            await insert("我去公式")
            await check("我去公式")
            await page.evaluate(
                """n => {
              const a = term.textarea;
              a.setSelectionRange(a.value.length - n, a.value.length);
            }""",
                length,
            )
            await insert(final)
            if final == "我去公式":
                await check()
            else:
                await check("\x7f" * length + final)

        # A second insert in the same task can describe the same DOM change.
        await page.evaluate("""() => {
          const a = term.textarea;
          a.dispatchEvent(new CompositionEvent("compositionstart", {bubbles:true}));
          a.value += "你好";
          a.dispatchEvent(new CompositionEvent("compositionend", {data:"你好",bubbles:true}));
          a.dispatchEvent(new InputEvent("input", {
            inputType:"insertText", data:"你好", bubbles:true, composed:true
          }));
        }""")
        await check("你好")
        await insert("你好")
        await check("你好")

        # A prior writer's composition cannot authorize deleting any text.
        await compose("cao")
        await insert("草稿")
        await check("草稿")
        await page.evaluate("""() => {
          epoch++;
          const a = term.textarea;
          a.setSelectionRange(a.value.length - 2, a.value.length);
        }""")
        await insert("定稿")
        await check("定稿")

        for key in ("Shift+Enter", "Control+Enter"):
            await press(key)
            await check("\x1b[13;2u")
        await page.evaluate(r'new Promise(done => term.write("\x1b[?2004h", done))')
        for key in ("Shift+Enter", "Control+Enter"):
            await press(key)
            await check("\x1b[200~\n\x1b[201~")
        await press("Enter")
        await press("Control+c")
        await check("\r", "\x03")
        # Plain Ctrl+letter belongs to the terminal when nothing is selected.
        for index, letter in enumerate("abcdefghijklmnopqrstuvwxyz", 1):
            await press("Control+" + letter)
            await check(chr(index))
        await page.evaluate("activePane = false")
        await press("Control+v")
        await check()
        await page.evaluate("activePane = true")
        await press("Control+Shift+c")
        await press("Control+Insert")
        await check()
        assert await page.evaluate("copies.slice(-2)") == ["", ""]
        await page.evaluate("new Promise(done => term.write('select', done))")
        await page.evaluate("term.select(0, 0, 6)")
        for shortcut in ("Control+c", "Control+Shift+c", "Control+Insert", "Meta+c"):
            await press(shortcut)
            await check()
            assert await page.evaluate("copies.at(-1)") == "select"
        await page.evaluate("term.clearSelection()")
        await page.evaluate("term.options.disableStdin = true")
        await press("Control+v")
        await press("Shift+Enter")
        await press("Control+Enter")
        await check()
        await browser.close()
        print("Terminal IME corrections, repeated text and multiline keys passed")


if __name__ == "__main__":
    asyncio.run(run())
