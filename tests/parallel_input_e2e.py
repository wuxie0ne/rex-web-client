"""Returning to a hidden ADE terminal must not silently join another writer."""

import asyncio
import json
import re
from urllib.parse import parse_qs, urlsplit

from playwright.async_api import async_playwright, expect

from ade.endpoint import Endpoint
from tests.ade_fixture import web_ade
from tests.terminal_journey_e2e import launch, received
from tests.ui import (
    browser_env,
    enable_restored,
    part,
    ready,
    select_session,
    sign_in,
    tab_buttons,
    until,
)


async def exercise(a, b, root):
    host = Endpoint.from_config({"socket": str(root / "host.sock")})
    sessions = []
    for i in range(5):
        cwd = root / str(i)
        sessions.append(await launch(host, cwd, f"tab-{i}"))
        (cwd / "go").touch()
    sid, path = sessions[0], root / "0"
    joins, events = [], []

    def observe(ws):
        url = urlsplit(ws.url)
        if url.path != "/api/studio/terminal":
            return
        if parse_qs(url.query)["session_id"] != [sid]:
            return

        def frame(data):
            if not isinstance(data, str):
                return
            msg = json.loads(data)
            if msg["type"] == "ready":
                joins.append(msg.get("host_instance"))
            elif msg["type"] == "access":
                if msg.get("enabled"):
                    events.append(("access", msg.get("resume")))
                elif msg.get("reason"):
                    events.append(msg["reason"])
            elif msg["type"] in ("fit", "take", "input"):
                events.append(msg["type"])

        ws.on("framesent", frame)
        ws.on("framereceived", frame)

    a.on("websocket", observe)
    await sign_in(a, "en")
    for item in sessions:
        await select_session(a, item, host="studio")
        await until(a, "active.owner === 'self'")
    tabs = tab_buttons(a)
    await expect(tabs).to_have_count(5)
    assert not await a.evaluate(
        "id => [...parked.keys()].some(p => p.target.session_id === id)", sid
    )

    await sign_in(b, "en")
    await select_session(b, sid, host="studio")
    await until(b, "active.owner === 'self'")
    typed = b""

    async def type_key(page, key):
        nonlocal typed
        await page.keyboard.press(key)
        typed += key.encode()
        await received(path, typed)

    await type_key(b, "b")

    async def return_to_terminal(owner):
        sizes = (path / "sizes").read_text()
        events.clear()
        await tabs.first.click()
        notice = part(a, "pasteStatus")
        await expect(notice).to_contain_text(
            re.compile("another browser", re.IGNORECASE)
        )
        await expect(notice).to_be_visible()
        await ready(a, sid, True)
        await a.evaluate("term.focus()")
        await a.keyboard.press("x")
        await type_key(b, "b")
        # Allow the delayed automatic fit to fire if A was granted input.
        await a.wait_for_timeout(180)
        assert await b.evaluate("active.owner") == owner
        assert (path / "sizes").read_text() == sizes
        assert len(joins) == 2 and joins[0] and joins[0] == joins[1]
        assert events == [("access", joins[0]), "other_writer"]

        await enable_restored(a, sid)
        assert events[2] == ("access", None)
        await type_key(a, "a")
        await type_key(b, "b")

    # The first tab was evicted. Returning opens a new stream to the same PTY.
    await return_to_terminal("self")

    # This time the stream is still parked. Giving up size control does not
    # relinquish B's input grant, even though both clients now see a free grid.
    await tabs.last.click()
    await ready(a, sessions[-1], False)
    await b.evaluate("active.setSizeControl('release')")
    await until(b, "active.owner === 'free' && !term.options.disableStdin")
    await until(
        a,
        """id => [...parked.keys()].some(p =>
            p.target.session_id === id && p.owner === 'free' && p.reusable())""",
        sid,
    )
    await return_to_terminal("free")
    assert not any((root / str(i) / "keys").exists() for i in range(1, 5))


async def main():
    errors = []
    async with (
        web_ade({}) as (root, _),
        async_playwright() as p,
        await p.chromium.launch(env=browser_env()) as browser,
        await browser.new_page(viewport={"width": 1440, "height": 900}) as a,
        await browser.new_page(viewport={"width": 1280, "height": 800}) as b,
    ):
        for page in (a, b):
            page.set_default_timeout(7500)
            page.on("pageerror", errors.append)
        await exercise(a, b, root)
    assert not errors, errors


if __name__ == "__main__":
    asyncio.run(main())
