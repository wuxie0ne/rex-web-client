"""Independent keyboard input and a shared PTY grid across warm and cold returns."""

import asyncio
import json
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from playwright.async_api import async_playwright, expect

from ade.endpoint import Endpoint
from tests.ade_fixture import web_ade
from tests.terminal_journey_e2e import launch, received
from tests.ui import (
    browser_env,
    ready,
    select_session,
    sign_in,
    tab_buttons,
    until,
)


async def legacy_return(pg, first, last):
    """An older host ignores the option and still needs access replies."""
    stream = Endpoint.stream

    def old_stream(endpoint, path, **options):
        return stream(endpoint, path.partition("?local_input=")[0], **options)

    tabs = tab_buttons(pg)
    with patch.object(Endpoint, "stream", old_stream):
        await pg.reload()
        await pg.wait_for_function("window.activePane && layoutReady")
        await ready(pg, first, False)
        await tabs.last.click()
        await ready(pg, last, False)
        await until(pg, "[...parked.keys()].every(p => p.reusable())")
        # Pause both the outgoing revoke and the incoming grant. Return
        # before either arrives. Neither viewer should need another socket.
        await pg.evaluate("""() => {
            window.delayedAccess = [];
            for (const {socket} of [active, ...parked.keys()]) {
                const receive = socket.onmessage;
                socket.onmessage = event => {
                    if (typeof event.data !== 'string' ||
                        JSON.parse(event.data).type !== 'access') return receive(event);
                    socket.onmessage = receive;
                    delayedAccess.push(() => receive(event));
                };
            }
            terminalTabs[0].button.click();
            terminalTabs.at(-1).button.click();
        }""")
        await until(pg, "delayedAccess.length === 2")
        assert await pg.evaluate("term.options.disableStdin")
        await pg.evaluate("delayedAccess.forEach(release => release())")
        await ready(pg, last, False)
        await until(
            pg,
            """parked.size === 1 && [...parked.keys()].every(p =>
                p.reusable() && p.term.options.disableStdin)""",
        )


async def exercise(a, b, root):
    host = Endpoint.from_config({"socket": str(root / "host.sock")})
    sessions = []
    for i in range(5):
        cwd = root / str(i)
        sessions.append(await launch(host, cwd, f"tab-{i}"))
        (cwd / "go").touch()
    sid, path = sessions[0], root / "0"
    dials, access, visibility = [], [], []

    def observe(ws):
        url = urlsplit(ws.url)
        if url.path != "/api/studio/terminal":
            return
        target = parse_qs(url.query)["session_id"][0]
        dials.append(target)

        def sent(data):
            if not isinstance(data, str):
                return
            msg = json.loads(data)
            if msg["type"] == "access":
                access.append(target)
            elif msg["type"] == "visibility" and target == sid:
                visibility.append(msg["visible"])

        ws.on("framesent", sent)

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

    assert await a.evaluate("parkedFrames.has(terminalTabs[0].layout.target)")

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

    # A needs a fresh socket for the evicted tab. B owns the grid and
    # remains writable even after A starts typing at a different viewport.
    sizes = (path / "sizes").read_text()
    await tabs.first.click()
    await ready(a, sid, False)
    await expect(a.locator(".parkedFrame")).to_have_count(0)
    await until(a, "active.owner === 'other'")
    assert dials == [*sessions, sid]
    await type_key(a, "a")
    await type_key(b, "b")

    # Round trips in one JS task cannot rely on any server responses.
    # The first key after every switch must go to the selected terminal.
    visibility.clear()
    assert await a.evaluate("""() => {
        const original = active.socket;
        for (let i = 0; i < 5; i++) {
            terminalTabs.at(-1).button.click();
            if (term.options.disableStdin || active.socket === original) return false;
            terminalTabs[0].button.click();
            if (term.options.disableStdin || active.socket !== original ||
                document.activeElement !== term.textarea) return false;
            term.input("x");
        }
        return true;
    }""")
    typed += b"x" * 5
    await received(path, typed)
    await type_key(b, "b")
    # Allow the debounced automatic fit to run.
    await a.wait_for_timeout(180)
    assert await b.evaluate("active.owner === 'self'")
    assert (path / "sizes").read_text() == sizes
    assert visibility == [False, True] * 5

    # Releasing the size does not revoke input on either device.
    await b.evaluate("active.setSizeControl('release')")
    await until(b, "active.owner === 'free' && !term.options.disableStdin")
    await until(a, "active.owner === 'free' && !term.options.disableStdin")
    await type_key(a, "a")
    await type_key(b, "b")
    assert dials == [*sessions, sid]
    assert not access
    assert not any((root / str(i) / "keys").exists() for i in range(1, 5))

    dials.clear()
    await legacy_return(a, sid, sessions[-1])
    assert dials == [sid, sessions[-1]]
    await a.keyboard.press("z")
    await received(root / "4", b"z")
    assert (path / "keys").read_bytes() == typed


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
