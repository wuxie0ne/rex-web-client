"""Exercise real Vim and tmux in a disposable local Rex session."""

import asyncio
import os
import secrets
import shutil
import subprocess
import tempfile
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from aiohttp.test_utils import TestServer
from playwright.async_api import async_playwright, expect

import server
from machines import Machines
from probe import cli
from tests.ui import browser_env, ready, until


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
                pg.on("pageerror", lambda e: print("err", e))
                await pg.goto(origin)
                await pg.fill("#login input", next(iter(server.codes)))
                await pg.click("#login button")
                await pg.click(f'#local button[data-session="{sid}"]')
                await ready(pg, sid, False)
                await expect(pg.locator("#terminalInputToggle")).to_have_attribute(
                    "aria-pressed", "true"
                )
                await pg.evaluate(r"""()=>{
      window.keys=[];
      const send=socket.send.bind(socket);
      socket.send=data=>{
        const msg=JSON.parse(data);
        if(msg.type==="input" && !["\x1b[I","\x1b[O"].includes(msg.data))
          keys.push(msg.data);
        send(data);
      };
      window.visible=()=>{const a=term.buffer.active;
        return Array.from({length:term.rows},(_,i)=>a.getLine(a.baseY+i)?.translateToString(true).trimEnd()).join("\n")
      };
    }""")
                # Repeat the mode query even on Vim builds that skip it.
                await pg.evaluate(r"""() => new Promise(done =>
                    term.write("\x1b[?12$p", done))""")
                assert await pg.evaluate("keys.length") == 0
                press = pg.keyboard.press
                await until(pg, "visible().includes('START')")
                await press("Enter")
                await until(
                    pg,
                    "term.buffer.active.type==='alternate' && visible().includes('example.txt')",
                )
                await pg.keyboard.type("iHello World")
                await until(pg, "visible().includes('Hello World')")
                await press("Escape")
                await pg.keyboard.type("yyp")
                await until(pg, "visible().startsWith('Hello World\\nHello World')")
                await pg.context.grant_permissions(
                    ["clipboard-read", "clipboard-write"]
                )
                # A stray browser paste would run x on only the current line.
                await pg.evaluate("navigator.clipboard.writeText('x')")
                await press("0")
                await press("Control+v")
                await pg.keyboard.type("klx")
                await until(pg, "visible().startsWith('llo World\\nllo World')")
                await pg.keyboard.type("jA")
                await pg.evaluate("navigator.clipboard.writeText(' 测试')")
                await press("Control+Shift+v")
                await press("Control+BracketLeft")
                await pg.keyboard.type(":wq")
                await press("Enter")
                await until(pg, "visible().includes('SAVED')")
                assert (
                    tmp / "example.txt"
                ).read_bytes() == "llo World\nllo World 测试\n".encode()
                keys = await pg.evaluate("keys.join('')")
                # Vim requests modifyOtherKeys. Both its legacy ESC and
                # extended Ctrl+[ leave insert mode, verified by :wq above.
                if await pg.evaluate("term.engine === 'ghostty'"):
                    keys = keys.replace("\x1b[27;5;91~", "\x1b")
                assert (
                    keys.replace("\x1b[200~", "").replace("\x1b[201~", "")
                    == "\riHello World\x1byyp0\x16klxjA 测试\x1b:wq\r"
                ), repr(keys)
                print("Vim block edit, Ctrl+Shift+V paste, Ctrl+[, :wq passed")
                await press("Enter")
                # tmux can paint its status bar before the shell starts reading.
                await until(pg, "visible().includes('Rex test>')")
                await pg.keyboard.type("sleep 15")
                await press("Enter")
                await until(pg, "visible().includes('sleep 15')")
                await press("Control+c")
                await pg.keyboard.type("echo INTERRUPT_OK")
                await press("Enter")
                await until(pg, "visible().split('INTERRUPT_OK').length >= 3")
                for key, expected in [
                    ("c", "1:1:0"),
                    ("p", "0:1:0"),
                    ("n", "1:1:0"),
                    ("%", "1:2:0"),
                    ("ArrowLeft", "1:2:0"),
                    ("[", "1:2:1"),
                    ("q", "1:2:0"),
                    ('"', "1:3:0"),
                    ("Control+d", "1:2:0"),
                ]:
                    if key not in ("q", "Control+d"):
                        await press("Control+b")
                    await press(key)
                    for _ in range(60):
                        await asyncio.sleep(0.05)
                        state = (
                            await asyncio.to_thread(
                                subprocess.check_output,
                                [
                                    tmux,
                                    "-S",
                                    str(tmp / "mux"),
                                    "display-message",
                                    "-p",
                                    "#{window_index}:#{window_panes}:#{pane_in_mode}:#{pane_index}",
                                ],
                                text=True,
                            )
                        ).strip()
                        if state.startswith(expected + ":") and (
                            key != "ArrowLeft" or state.endswith(":0")
                        ):
                            break
                    else:
                        raise AssertionError((key, state, expected))
                await press("Control+b")
                await press("d")
                await until(pg, "visible().includes('DETACHED')")
                print("tmux windows, splits, focus, copy mode, detach, Ctrl+C/D passed")
                await b.close()
    finally:
        await app.close()


tmux = shutil.which("tmux")


async def main():
    if not tmux:
        raise SystemExit("Requires tmux on PATH")
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        registry = Machines({}, tmp / "machines.json")
        registry.socket = os.environ.get("REX_TEST_SOCKET", registry.socket)
        sid = cli(
            registry.socket,
            "new",
            "tui-check-" + secrets.token_hex(5),
            "--cwd",
            d,
            "--shell=none",
            "--",
            "sh",
            "-c",
            """
export LC_ALL=C.UTF-8 SHELL=/bin/sh
unset TMUX
echo START
read line
vi -i NONE -n -u NONE -N --cmd 'set encoding=utf-8' example.txt || exit
echo SAVED
read line
"$1" -f /dev/null -S "$PWD/mux" new-session -s probe env PS1='Rex test> ' /bin/sh -i
echo DETACHED
exec cat
""",
            "sh",
            tmux,
        )
        try:
            await run(tmp, registry, sid)
        finally:
            await asyncio.to_thread(
                subprocess.run,
                [tmux, "-S", str(tmp / "mux"), "kill-server"],
                check=False,
                stderr=subprocess.DEVNULL,
            )
            cli(registry.socket, "kill", sid)


asyncio.run(main())
