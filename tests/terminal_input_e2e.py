"""Exercise the browser-to-PTY input boundary without a live host."""

import asyncio
import tempfile
from pathlib import Path

from playwright.async_api import async_playwright

from tests.ade_fixture import studio_workspace
from tests.gateway import ROOT
from tests.ui import browser_env


async def cursor_focus(page):
    # Exercise both the frozen frame and the live display. Focus changes must
    # not override a TUI's cursor style or duplicate its focus reports.
    await page.evaluate(r"""async () => {
      const vt = term.wasmTerm, renderer = term.renderer;
      const write = data => new Promise(done => term.write(data, done));
      function expectCursor(shown, blinking) {
        if (renderer.lastCursorShown !== shown ||
            Number.isFinite(renderer.nextCursorBlink) !== blinking)
          throw Error("Unexpected Ghostty cursor paint or blink timer");
      }
      await write("\x1b[?1004h\x1b[2 q");
      expectCursor(true, false);
      term.blur();
      expectCursor(false, false);
      if (!vt.getCursor().visible) throw Error("Blur changed the VT cursor");
      term.focus();
      expectCursor(true, false);
      await write("\x1b[?1004l\x1b[1 q");
      term.options.disableStdin = true;
      expectCursor(false, false);
      term.options.disableStdin = false;
      expectCursor(true, true);
      await write("\x1b[?2026h\x1b[?25l");
      term.blur();
      expectCursor(false, false);
      term.focus();
      expectCursor(true, true);
      await write("\x1b[?2026l");
      term.blur();
      term.focus();
      expectCursor(false, false);
      await write("\x1b[?25h");
    }""")
    # Enabling 1004 first reports the current focus, then one event per change.
    assert await page.evaluate("keys.splice(0)") == ["\x1b[I", "\x1b[O", "\x1b[I"]


async def run():
    with tempfile.TemporaryDirectory() as directory:
        await exercise(Path(directory))


async def exercise(root):
    async def index(route):
        await route.fulfill(
            content_type="text/html",
            body="""
            <link rel="stylesheet" href="/style.css">
            <div data-part="screen" style="position:absolute;left:137px;top:53px"></div>""",
        )

    async with (
        studio_workspace(root, root / "absent.sock") as url,
        async_playwright() as p,
    ):
        browser = await p.chromium.launch(env=browser_env())
        page = await browser.new_page(device_scale_factor=2)
        await page.route(url + "/", index)

        # Only these two application modules run on the isolated input page.
        # Use the gateway's real adapters, runtime, WASM and fonts.
        async def module(route):
            await route.fulfill(
                path=ROOT / "frontend" / "app" / Path(route.request.url).name,
                content_type="text/javascript",
            )

        for name in ("engines.js", "terminal-input.js"):
            await page.route(url + "/" + name, module)
        await page.goto(url)
        await page.evaluate("""async () => {
          const {mountTerminal} = await import("/engines.js");
          const {bindTerminalKeys, bindTerminalInput} = await import("/terminal-input.js");
          const module = await WebAssembly.compileStreaming(fetch("/ghostty.wasm"));
          const {Ghostty} = await import("/ghostty-web.js");
          const vt = new Ghostty(new WebAssembly.Instance(module)).createTerminal(80,24);
          const snapshot = vt.snapshot();
          vt.free();
          const screen = document.querySelector('[data-part=screen]');
          window.term = await mountTerminal('ghostty', screen, {snapshot}, () => true);
          if (term.engine !== "ghostty") throw Error("Unexpected engine fallback");
          term.focus();
          window.keys = [];
          window.epoch = 0;
          window.copies = [];
          window.activePane = true;
          bindTerminalKeys(term, text => copies.push(text), () => activePane);
          bindTerminalInput(term, msg => keys.push(msg.data), () => epoch);
        }""")
        await cursor_focus(page)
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

        async def cursor(sequence=""):
            await page.evaluate(
                """async data => {
              if (data) await new Promise(done => term.write(data, done));
              await new Promise(requestAnimationFrame);
              const area = term.textarea, canvas = term.grid.querySelector("canvas");
              const a = area.getBoundingClientRect(), c = canvas.getBoundingClientRect();
              const {cursorX, cursorY} = term.buffer.active;
              const w = c.width / term.cols, h = c.height / term.rows;
              if (document.activeElement !== area ||
                  Math.abs(a.left - c.left - cursorX * w) > 1 ||
                  Math.abs(a.top - c.top - cursorY * h) > 1 ||
                  Math.abs(a.height - h) > 1 ||
                  document.elementFromPoint(a.left + 1, a.top + 1) !== canvas)
                throw Error("IME input is not anchored to the terminal cursor");
            }""",
                sequence,
            )

        async def preedit(text):
            await page.evaluate(
                """text => {
              const preview = term.grid.querySelector(".ime-preedit");
              if (!text) {
                if (preview?.textContent) throw Error("Stale IME preview");
                return;
              }
              if (preview?.textContent !== text || !preview.checkVisibility({opacityProperty:true}))
                throw Error("Missing visible IME preview");
              const box = preview.getBoundingClientRect();
              const area = term.textarea.getBoundingClientRect();
              const canvas = term.grid.querySelector("canvas").getBoundingClientRect();
              if (box.width < area.width || Math.abs(box.top - area.top) > 1 ||
                  Math.abs(box.left - Math.min(area.left, canvas.right - box.width)) > 1)
                throw Error("IME preview is misplaced");
            }""",
                text,
            )

        # Full-screen TUIs can hide the hardware cursor while still positioning
        # it for IMEs. The browser needs the anchor before composition starts.
        await cursor("\x1b[?1049h\x1b[?25l\x1b[22;3H> 中文")
        await cursor("\x1b[22;31H")
        await compose("zh")
        await preedit("zh")
        await compose("zhong")
        await preedit("zhong")
        await cursor()
        await check()
        await insert("中")
        await preedit("")
        await check("中")
        await cursor("\x1b[?25h\x1b[24;80H")
        await compose("pinyin")
        await preedit("pinyin")
        await compose("")
        await preedit("")
        await check()
        await cursor("\x1b[?1049l")
        await compose("我去")
        await compose("我去公式")
        await check()
        await insert("我去公司。")
        await check("我去公司。")

        trace = []
        page.on("console", lambda msg: trace.append(msg.text))
        await page.evaluate(
            "async () => (await import('/terminal-input.js')).traceTerminalIME(term)"
        )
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
        print("Terminal cursor focus, IME, repeated text and multiline keys passed")


if __name__ == "__main__":
    asyncio.run(run())
