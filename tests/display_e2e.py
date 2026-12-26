"""Local Rex history restoration and fragmented terminal animation checks."""

import asyncio
import base64
import io
import os
import secrets
import sys
import tempfile
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from aiohttp.test_utils import TestServer
from PIL import Image
from playwright.async_api import async_playwright, expect

import server
from machines import Machines
from probe import cli
from tests.ui import browser_env, part, select_session, until


async def run(tmp, registry, sid):
    with redirect_stdout(None):
        app = TestServer(server.make_app([], registry=registry), shutdown_timeout=1)
        await app.start_server()
    try:
        origin = str(app.make_url("/")).rstrip("/")
        with patch.multiple(server, origin=origin, secure=False, cookie="rwp"):
            async with async_playwright() as p:
                b = await p.chromium.launch(env=browser_env())
                pg = await b.new_page()
                pg.set_default_timeout(8000)
                errors = []
                pg.on("pageerror", errors.append)
                await pg.goto(origin)
                await pg.fill("#login input", next(iter(server.codes)))
                await pg.click("#login button")
                await select_session(pg, sid)
                await terminal_symbols(pg)
                await draft_input(pg)
                await canvas_and_images(pg)
                await exercise(pg)
                await mobile(pg)
                assert not errors, errors
                await b.close()
    finally:
        await app.close()


async def terminal_symbols(pg):
    await until(pg, """term.options.fontFamily.includes('Rex Icons')""")
    # A missing icon can still measure one cell. Compare the rasterized glyphs
    # too so repeated missing-character boxes cannot pass on a minimal host.
    await pg.evaluate(r"""() => {
      const canvas = document.createElement("canvas");
      canvas.width = canvas.height = 32;
      const ctx = canvas.getContext("2d");
      for (const weight of ["normal", "bold"]) {
        ctx.font = weight + " 15px " + term.options.fontFamily;
        const cell = ctx.measureText("M").width;
        const seen = new Set();
        for (const glyph of "⌘⇧⌥⌫⌃⎋\ue0b0\uf120\uf07b\uea60\u{f04c5}") {
          if (Math.abs(ctx.measureText(glyph).width - cell) > 0.1)
            throw Error("Wrong terminal width for " + glyph);
          ctx.clearRect(0, 0, 32, 32);
          ctx.fillText(glyph, 2, 22);
          const pixels = canvas.toDataURL();
          if (seen.has(pixels)) throw Error("Duplicate glyph for " + glyph);
          seen.add(pixels);
        }
      }
    }""")
    print("Keyboard symbols, Powerline and Nerd Fonts occupy one cell each")


async def draft_input(pg):
    await pg.evaluate(r"""() => {
      window.draftWrites = [];
      window.savedSend = socket.send;
      socket.send = function(data) {
        const msg = typeof data === "string" && JSON.parse(data);
        if (msg.type === "input" && !["\x1b[I", "\x1b[O"].includes(msg.data))
          draftWrites.push(msg.data);
        else savedSend.call(this, data);
      };
    }""")
    dialog = pg.locator(".terminalDraft")
    text = dialog.locator("textarea")
    await part(pg, "draftOpen").click()
    await expect(text).to_be_focused()
    await expect(dialog.locator(".primary")).to_be_disabled()
    cdp = await pg.context.new_cdp_session(pg)
    await cdp.send(
        "Input.imeSetComposition",
        {"text": "测试输入", "selectionStart": 4, "selectionEnd": 4},
    )
    await pg.keyboard.insert_text("测试输入。")
    await pg.keyboard.press("Enter")
    await pg.keyboard.insert_text("第二行")
    await pg.keyboard.press("Escape")
    await expect(dialog).to_be_hidden()
    assert await pg.evaluate("draftWrites") == []
    await part(pg, "draftOpen").click()
    await expect(text).to_have_value("测试输入。\n第二行")
    # No bracketed paste in this pane. Dismissing the warning keeps the draft.
    await dialog.locator(".primary").click()
    warn = pg.get_by_role("alertdialog")
    await expect(warn).to_be_visible()
    await warn.get_by_role("button", name="Cancel").click()
    await expect(warn).to_be_hidden()
    await expect(text).to_have_value("测试输入。\n第二行")
    assert await pg.evaluate("draftWrites") == []
    await pg.evaluate(r'new Promise(done => term.write("\x1b[?2004h", done))')
    await dialog.locator(".primary").click()
    assert await pg.evaluate("draftWrites.splice(0)") == [
        "\x1b[200~测试输入。\r第二行\x1b[201~",
        "\r",
    ]
    await pg.evaluate(r'new Promise(done => term.write("\x1b[?2004l", done))')
    await part(pg, "draftOpen").click()
    await text.fill("确认插入")
    await dialog.locator(".draftInsert").click()
    await expect(dialog).to_be_hidden()
    assert await pg.evaluate("draftWrites.splice(0)") == ["确认插入"]
    await part(pg, "draftOpen").click()
    await expect(text).to_have_value("")
    await text.fill("确认发送")
    await text.press("Control+Enter")
    assert await pg.evaluate("draftWrites.splice(0)") == ["确认发送", "\r"]
    size = pg.viewport_size
    await pg.set_viewport_size({"width": 390, "height": 844})
    await part(pg, "draftMobile").click()
    await expect(text).to_be_focused()
    await text.fill("手机发送")
    await dialog.locator(".primary").click()
    assert await pg.evaluate("draftWrites") == ["手机发送", "\r"]
    await pg.set_viewport_size(size)
    await pg.evaluate("() => {socket.send = savedSend}")
    print("Native terminal draft, IME, cancel, insert and send OK")


PROGRAM = r"""
import time
def output(s):
    print(s, end="", flush=True)

input('READY')
for n in range(5500):print(f'log-{n:05}')
input('HISTORY')
time.sleep(.5)
for n in range(30):print('NEW OUTPUT',n)
input('CONTINUE')
output('\x1b[?1049h\x1b[?25l\x1b[2J\x1b[HSTAGE')
input()
for style in ('split', 'color'):
    start=time.monotonic()
    for i in range(54):
        if style=='split':
            output('\x1b[H\x1b[2J')
            time.sleep(.010)
            payload=('FRAME %03d'%i+'  #' * 20+'\r\n')*16
        else:
            payload='\x1b[HFRAME %03d'%i
            for y in range(20):
                payload+=f'\x1b[{y+2};1H'+''.join(f'\x1b[38;2;{(i*3+x)%256};{y*10};180m▀' for x in range(76))
            payload='\x1b[?2026h'+payload+'\x1b[0m\x1b[?2026l'
        output(payload)
        time.sleep(max(0,start+(i+1)/30-time.monotonic()))
    output('\x1b[HEND-'+style)
    input()
output('\x1b[?25h\x1b[?1049l')
input('RETURNED')
for row, png in [(1,'FIRST_PNG'), (6,'FIRST_PNG'), (6,'SECOND_PNG')]:
    output(f'\x1b[{row};1H\x1b_Ga=T,f=100,C=1,q=2,c=8,r=3,i=42,m=1;'+png[:64]+'\x1b\\')
    output('\x1b_Gm=0;'+png[64:]+'\x1b\\')
    input()
output('\x1b_Ga=d,d=I,i=42,q=2\x1b\\')
input('DONE')
"""


async def canvas_and_images(pg):
    # Use the real parser with deterministic boundaries independent of PTY batching.
    await pg.evaluate(
        r"""async data => {
        const root = document.body.appendChild(document.createElement("div"));
        root.style.cssText = "position:fixed;inset:0";
        const module = await WebAssembly.compileStreaming(fetch("/ghostty.wasm"));
        const {Ghostty} = await import("/ghostty-web.js");
        const vt = new Ghostty(new WebAssembly.Instance(module)).createTerminal(80,24);
        const snapshot = vt.snapshot();
        vt.free();
        const t = await mountTerminal(term.engine, root, {snapshot, cols:80, rows:24}, () => true);
        if (t.engine !== "ghostty") throw Error("engine fallback");
        const graphics = terminalImages(t);
        const encode = s => new TextEncoder().encode(s);
        const write = s => graphics.write(encode(s));
        const image = id => '\x1b_Ga=T,f=100,c=8,r=3,i='+id+',m=1;'+data.slice(0,2048)+'\x1b\\'+
            '\x1b_Gm=0;'+data.slice(2048)+'\x1b\\';
        const first = image(1);
        const revoked = [];
        const revoke = URL.revokeObjectURL;
        URL.revokeObjectURL = url => { revoked.push(url); revoke.call(URL,url); };
        const images = () => [...root.querySelectorAll(".terminalImages img")];
        const check = (ok, name) => { if (!ok) throw Error(name); };
        try {
          // Compare the same frame with and without skipping space glyphs.
          // Include a cursor on a blank cell, decorations and a selection.
          const canvas = root.querySelector("canvas");
          const ctx = canvas.getContext("2d");
          const draw = ctx.fillText;
          t.focus();
          await write('\x1b[48;2;30;90;150;4;9mA        B\x1b[0m\x1b[3G');
          const frame = fillText => {
            ctx.fillText = fillText;
            t.render(true);
            return canvas.toDataURL();
          };
          const native = CanvasRenderingContext2D.prototype.fillText;
          const plain = frame(native);
          check(frame(draw) === plain, 'decorated space or cursor changed');
          t.select(4, 0, 3);
          const selected = frame(native);
          check(plain !== selected && selected === frame(draw), 'selection changed');
          t.clearSelection();
          t.blur();
          await write('\x1b[2J\x1b[H');
          await write('\x1b[2;3H'+first+'\x1b[7;1H'+image(2)+'END');
          const [a,b] = images();
          await Promise.all([a.decode(), b.decode()]);
          check(a.src === b.src && t.buffer.active.getLine(6).translateToString(true)==='END','order or URL');
          check(a.style.transform !== b.style.transform, 'placement');
          const url=a.src;
          for(const i of [1,2,3,17,500,2050,first.length-1]) {
            await write('\x1b[2J\x1b[4;1H'+first.slice(0,i));
            await write(first.slice(i));
            check(images().length===1 && images()[0]===a && a.src===url, 'split at '+i);
          }
          await write('\x1b_Ga=d,d=I,i=1\x1b\\\x1b_Ga=p,i=2,c=8,r=3\x1b\\');
          check(images()[0]===b && !revoked.includes(url), 'shared resource was released early');
          await write('\x1b_Ga=d,d=A\x1b\\');
          check(!images().length && revoked.filter(u=>u===url).length===1, 'leaked object URL');
        } finally {
          URL.revokeObjectURL = revoke;
          graphics.dispose();
          t.dispose();
          root.remove();
        }
    }""",
        png((10, 20, 30)),
    )
    print("Canvas space pixels, Kitty packet splits, ordering, resource cleanup OK")


async def exercise(pg):
    press = pg.keyboard.press
    await until(pg, "term && term.cols>=80 && !term.options.disableStdin")
    await until(
        pg,
        "term.buffer.active.getLine(0)?.translateToString(true).includes('READY') && term.cols>80",
    )
    await pg.evaluate("term.focus()")
    await press("Enter")
    await until(
        pg,
        "term.buffer.normal.baseY>4500 && term.buffer.normal.getLine(term.buffer.normal.baseY+term.rows-1)?.translateToString(true).includes('HISTORY')",
    )
    await pg.mouse.move(720, 320)
    await pg.mouse.wheel(0, -540)
    await until(pg, "term.buffer.active.viewportY < term.buffer.active.baseY")
    await press("Control+Shift+f")
    query = pg.locator(".terminalFind input")
    await query.fill("log-01000")
    await until(
        pg, "term.getSelection()==='log-01000' && term.buffer.active.viewportY<1000"
    )
    await press("Escape")
    await expect(query).to_be_hidden()
    await pg.click("#historyBottom")
    await until(pg, "term.buffer.active.viewportY===term.buffer.active.baseY")
    await press("Enter")
    await pg.evaluate("term.scrollLines(-120)")
    await asyncio.sleep(0.2)
    first = "()=>{const a=term.buffer.active;return a.getLine(a.viewportY).translateToString(true)}"
    before = await pg.evaluate(first)
    await until(
        pg,
        "term.buffer.normal.getLine(term.buffer.normal.baseY+term.rows-1)?.translateToString(true).includes('CONTINUE')",
    )
    assert await pg.evaluate(first) == before and before.startswith("log-"), before
    await pg.click("#historyBottom")
    await until(pg, "term.buffer.active.viewportY===term.buffer.active.baseY")
    print("Wheel, search, jump to bottom and scroll position under output OK")
    await press("Control+Shift+f")
    await expect(query).to_be_focused()
    # The running program can switch screens while the search bar has focus.
    await pg.evaluate(r'term.input("\r")')
    await until(pg, "term.buffer.active.type==='alternate'")
    await expect(query).to_be_hidden()
    await expect(pg.locator(".terminalInput")).to_be_focused()
    for style in ["split", "color"]:
        await pg.evaluate("""()=>{
          window.samples=[];
          window.sub=term.onRender(()=>{
            let a=term.buffer.active;
            samples.push([performance.now(),a.getLine(0).translateToString(true).trim().slice(0,9)]);
          })
        }""")
        await press("Enter")
        await until(
            pg,
            "s=>term.buffer.active.getLine(0).translateToString(true).startsWith(s)",
            "END-" + style,
        )
        await asyncio.sleep(0.1)
        times = await pg.evaluate("()=>{sub.dispose();return samples}")
        frames = {s for _, s in times if s.startswith("FRAME")}
        blanks = sum(not s for _, s in times)
        print(
            style,
            "unique",
            len(frames),
            "blank",
            blanks,
            "ms",
            round(times[-1][0] - times[0][0]),
            "renderer",
            await pg.evaluate("term.element.closest('article').dataset.renderer"),
            flush=True,
        )
        assert frames and blanks < 5, times
    # The final synchronized frame contains 76 × 20 upper half-blocks.
    # Check device pixels at opposite corners and below the first block.
    pixels = await pg.evaluate("""() => {
      const canvas = term.grid.querySelector("canvas");
      const ctx = canvas.getContext("2d");
      const sample = (col, row) => Array.from(ctx.getImageData(
        Math.floor(col * canvas.width / term.cols),
        Math.floor(row * canvas.height / term.rows), 1, 1
      ).data);
      return [sample(0.5, 1.25), sample(75.5, 20.25), sample(0.5, 1.75), sample(80.5, 1.75)];
    }""")
    assert pixels[:2] == [[159, 0, 180, 255], [234, 190, 180, 255]], pixels
    assert pixels[2] == pixels[3] != pixels[0], pixels

    # libghostty exposes only the active buffer. Check primary history on return.
    toggle = pg.locator("#terminalInputToggle")
    await toggle.click()
    await pg.reload()
    await expect(toggle).to_have_attribute("aria-pressed", "false")
    await until(pg, "active.reusable() && term.options.disableStdin")
    await expect(part(pg, "draftOpen")).to_be_hidden()
    await expect(part(pg, "draftMobile")).to_be_hidden()
    assert await pg.evaluate("""term.buffer.active.type==='alternate' &&
        term.buffer.active.getLine(0).translateToString(true).startsWith('END-color')""")
    await toggle.click()
    await expect(pg.locator(".terminalInput")).to_be_focused()
    await press("Enter")
    await until(pg, "term.buffer.active.type==='normal'")
    await until(
        pg,
        "term.buffer.normal.baseY>4500 && term.buffer.normal.getLine(0).translateToString(true).startsWith('log-')",
    )
    print("Reload inside alternate screen and return to primary history OK")

    for row, color in [(1, (229, 93, 84)), (6, (229, 93, 84)), (6, (15, 188, 139))]:
        await press("Enter")
        img = pg.locator(".terminalImages img")
        await img.wait_for()
        if row == 6 and color[0] == 229:
            await until(
                pg,
                """() => {
              const image=document.querySelector('.terminalImages img');
              const screen=term.grid.getBoundingClientRect();
              return image && Math.abs((image.getBoundingClientRect().top-screen.top)*term.rows/screen.height-5)<0.1;
            }""",
            )
            assert await img.evaluate("el=>el===firstImage && el.src===lastURL")
        else:
            await until(
                pg,
                "() => {const img=document.querySelector('.terminalImages img');return img && img.src!==window.lastURL && img.complete}",
            )
        assert await img.evaluate("""el=>{
          window.lastURL=el.src;
          window.firstImage??=el;
          return el===firstImage;
        }""")
        assert (
            Image.open(io.BytesIO(await img.screenshot())).getpixel((5, 5))[:3] == color
        )
    await press("Enter")
    await expect(img).to_have_count(0)
    print(
        "Kitty PNG retransmission, move without decode, changed pixels and removal OK"
    )


async def mobile(pg):
    await pg.click("#terminalInputToggle")
    await until(pg, "active.reusable() && term.options.disableStdin")
    await expect(part(pg, "draftOpen")).to_be_hidden()
    await expect(part(pg, "draftMobile")).to_be_hidden()
    await pg.click("#machineOpen")
    for limit in ["50000", "10000"]:
        await pg.select_option("#scrollback", limit)
        assert await pg.evaluate("term.options.scrollback") == int(limit)
    await pg.click("#machineClose")
    await pg.set_viewport_size({"width": 390, "height": 844})
    await pg.locator(".lockedSearch").click()
    await pg.fill(".terminalFind input", "log-02500")
    await until(pg, "term.getSelection()==='log-02500'")
    await until(
        pg,
        """()=>{
        const b = term.buffer.active;
        return Array.from({length: term.rows}, (_, i) =>
          b.getLine(b.viewportY + i)?.translateToString(true)).includes("log-02500");
    }""",
    )
    await pg.locator(".terminalFind button").last.click()
    await pg.click("#historyBottom")
    await until(pg, "term.buffer.active.viewportY===term.buffer.active.baseY")
    cdp = await pg.context.new_cdp_session(pg)
    await cdp.send("Emulation.setTouchEmulationEnabled", {"enabled": True})
    for y in [230, 270, 330, 390, 450]:
        await cdp.send(
            "Input.dispatchTouchEvent",
            {
                "type": "touchStart" if y == 230 else "touchMove",
                "touchPoints": [{"x": 120, "y": y}],
            },
        )
    await cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
    await until(pg, "term.buffer.active.viewportY<term.buffer.active.baseY-3")
    assert await pg.evaluate("term.options.disableStdin")
    await expect(pg.locator(".terminalInput")).not_to_be_focused()
    for kind in ["touchStart", "touchEnd"]:
        await cdp.send(
            "Input.dispatchTouchEvent",
            {
                "type": kind,
                "touchPoints": [{"x": 120, "y": 230}] if kind == "touchStart" else [],
            },
        )
    await expect(pg.locator(".terminalInput")).not_to_be_focused()
    await pg.reload()
    await until(pg, "prefs.scrollback===10000")
    print("History preference, read-only mobile search and touch scroll OK")


def png(color):
    out = io.BytesIO()
    Image.new("RGB", (64, 64), color).save(out, "PNG", compress_level=0)
    return base64.b64encode(out.getvalue()).decode()


async def main():
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        registry = Machines({}, tmp / "machines.json")
        registry.socket = os.environ.get("REX_TEST_SOCKET", registry.socket)
        sid = cli(
            registry.socket,
            "new",
            "display-" + secrets.token_hex(5),
            "--cwd",
            d,
            "--shell=none",
            "--",
            sys.executable,
            "-u",
            "-c",
            PROGRAM.replace("FIRST_PNG", png((229, 93, 84))).replace(
                "SECOND_PNG", png((15, 188, 139))
            ),
        )
        try:
            await run(tmp, registry, sid)
        finally:
            cli(registry.socket, "kill", sid)


if __name__ == "__main__":
    asyncio.run(main())
