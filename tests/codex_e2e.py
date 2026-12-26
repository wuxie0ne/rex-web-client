"""Opt-in live test. Sends one visual challenge via a prestarted isolated Codex."""

import asyncio
import os
import re
import secrets

from playwright.async_api import async_playwright, expect

import server
from attachments import recipient
from machines import Machines
from rexapi import Rex, attach
from tests.isolated import workspace
from tests.ui import browser_env, select_session, sign_in

SCREEN = """()=>Array.from({length:term.rows},(_,i)=>term.buffer.active.getLine(i+term.buffer.active.baseY)?.translateToString(true)).join('\\n')"""


async def run(pg, sid, host, endpoint, agent):
    if agent != "codex":
        pg.on("dialog", lambda d: d.accept())

    async def pid():
        async with Rex(endpoint) as r:
            sessions = (await r.call("session.list"))["sessions"]
            assert any(
                s["session_id"] == sid and s["label"].startswith("rw" + agent + "-")
                for s in sessions
            )
            app, process_id = await recipient(r, await attach(r, sid))
            assert app == agent
            return process_id

    before = await pid()
    assert before
    await sign_in(pg, "en")
    await select_session(pg, sid, host=host)

    async def screen():
        return await pg.evaluate(SCREEN)

    async def paste():
        token = "".join(secrets.choice("23456789") for _ in range(7))
        await pg.evaluate(
            """async token=>{
          const canvas=document.createElement('canvas');
          canvas.width=750;canvas.height=200;
          const c=canvas.getContext('2d');
          c.fillStyle='white';c.fillRect(0,0,750,200);
          c.font='bold 124px monospace';c.fillStyle='black';c.fillText(token,75,145);
          const blob=await new Promise(resolve=>canvas.toBlob(resolve,'image/png'));
          await navigator.clipboard.write([new ClipboardItem({'image/png':blob})]);
        }""",
            token,
        )
        await pg.keyboard.press("Shift+Insert")
        await asyncio.sleep(2)
        visible = await screen()
        assert token not in visible
        if agent == "codex":
            assert "clip-" not in visible and re.search(r"\[Image #?1\]", visible)
        else:
            if agent == "pi":
                assert "clip-" in visible
            else:
                assert "media attached" in visible and "image/png" in visible
        return token

    async def remove():
        for _ in range(3):
            if "Image #" not in await screen():
                return
            await pg.keyboard.press("Backspace")
            await asyncio.sleep(0.4)

    if agent == "codex":
        assert "Image #" not in await screen()
        await paste()
        await remove()
        assert "Image #" not in await screen()
    token = await paste()
    await pg.keyboard.insert_text(
        " Read the specified PNG with the read tool and reply with only its seven digits."
        if agent == "pi"
        else " Read the seven digits in this attached picture. Reply with only those digits. Do not use tools."
    )
    await asyncio.sleep(0.8)
    assert token not in await screen()
    assert before == await pid()
    await pg.keyboard.press("Enter")
    for _ in range(90):
        await asyncio.sleep(1)
        output = await screen()
        if token in output:
            assert before == await pid()
            print("model returned random image marker", token, "same PID", before)
            break
    else:
        raise AssertionError("Visual marker not returned")
    await pg.click("#terminalInputToggle")
    await pg.reload()
    await expect(pg.locator("#unlock")).to_be_visible()
    assert await pg.evaluate("term.options.disableStdin")


async def main():
    sid = os.environ["CODEX_TEST_SESSION"]
    assert re.fullmatch("session:[0-9a-f-]{36}", sid)
    registry = Machines(server.config)
    host = os.environ.get("REX_TEST_HOST", registry.local)
    endpoint = await registry.path(host)
    async with (
        workspace(registry),
        async_playwright() as p,
        await p.chromium.launch(env=browser_env()) as browser,
    ):
        pg = await browser.new_page(permissions=["clipboard-read", "clipboard-write"])
        await run(pg, sid, host, endpoint, os.environ.get("REX_TEST_AGENT", "codex"))


if __name__ == "__main__":
    asyncio.run(main())
