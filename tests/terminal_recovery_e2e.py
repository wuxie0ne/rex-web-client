"""Drop terminal frames without a WebSocket close or a network error."""

import asyncio
import json
import re
from urllib.parse import parse_qs, urlsplit

from playwright.async_api import async_playwright, expect

from tests.ade_fixture import web_ade
from tests.ade_host_e2e import command
from tests.ui import browser_env, draft, part, ready, session_button, sign_in, until


async def exercise(pg, root):
    first = None
    dials = 0
    silent = None
    messages = []
    probes = []

    def intercept(ws):
        nonlocal first, dials
        peer = ws.connect_to_server()
        sid = parse_qs(urlsplit(ws.url).query)["session_id"][0]
        first = first or sid
        if sid != first:
            return
        dials += 1
        dial = dials

        def upstream(data):
            kind = json.loads(data)["type"]
            messages.append((dial, kind))
            if kind == "automatic":
                return
            if dial == 1 and silent is None and kind == "ping":
                # Keep output flowing in place of pongs. A device status
                # query should generate one automatic reply, never a key.
                ws.send(b"D" + b"still live\r\n" * 1024 + b"\x1b[6n")
            elif dial == 2 and silent == 1 and kind == "ping":
                probes.append((ws, json.loads(data)["seq"]))
            elif dial != silent:
                peer.send(data)

        def downstream(data):
            # Also stall one new stream before its first paint.
            if dial != silent and dial != 3:
                ws.send(data)

        ws.on_message(upstream)
        peer.on_message(downstream)

    await pg.route_web_socket(re.compile(r"/api/studio/terminal\?"), intercept)
    # Slow fonts must not hold up the socket. Keep the actual grid unmounted
    # until the metrics are stable so we never fit using a fallback font.
    await pg.add_init_script("""{
        const load = document.fonts.load.bind(document.fonts);
        const gate = new Promise(resolve => window.releaseFonts = resolve);
        document.fonts.load = async (...args) => {
            if (args[0].includes("JetBrains Mono")) await gate;
            return load(...args);
        };
    }""")
    await pg.clock.install()
    await sign_in(pg, "en")
    await pg.click("#newSession")
    await until(pg, "active.socket?.readyState === 1 && !active.term")
    button = session_button(pg, first, "studio")
    await button.click()
    assert await pg.evaluate("generation === 1")
    # An idle lock while the first paint is pending must override even an
    # access grant that travelled with ready. Do not fit or send any input.
    await pg.evaluate("terminalInput.set(false); releaseFonts()")
    await ready(pg, first, True)
    assert (1, "fit") not in messages and (1, "input") not in messages
    await pg.click("#terminalInputToggle")
    await ready(pg, first, False)
    assert (1, "access") not in messages
    await pg.evaluate("""() => {
        window.left = active;
        prefs.latencyMode = "hide";
        left.style();
    }""")
    await expect(part(pg, "latency")).to_be_hidden()
    for _ in range(4):
        replies = messages.count((1, "automatic"))
        await pg.clock.run_for(12500)
        async with asyncio.timeout(4):
            while messages.count((1, "automatic")) == replies:
                await asyncio.sleep(0.01)
    assert dials == 1 and (1, "input") not in messages

    silent = 1
    await pg.clock.run_for(25000)
    await pg.clock.fast_forward(70000)
    await pg.clock.run_for(12500)
    assert dials == 1
    await pg.evaluate("""() => {
        Object.defineProperty(document, "hidden", {value: true, configurable: true});
        document.dispatchEvent(new Event("visibilitychange"));
    }""")
    before = messages.count((1, "ping"))
    await pg.clock.run_for(50000)
    assert dials == 1 and messages.count((1, "ping")) == before
    await pg.evaluate("""() => {
        delete document.hidden;
        document.dispatchEvent(new Event("visibilitychange"));
    }""")
    await pg.clock.run_for(38000)
    await until(pg, "left.generation === 2")
    await ready(pg, first, False)
    assert "Check your last input" not in await part(pg, "pasteStatus").inner_text()
    await button.click()
    assert await pg.evaluate("generation === 2")
    assert (2, "access") not in messages

    await pg.evaluate("prefs.latencyMode = 'show'; left.style()")
    hint = part(pg, "draftOpen").locator(".localEdit")
    for delay in (1100, 12000):
        await expect(hint).to_be_hidden()
        await pg.clock.run_for(delay)
        async with asyncio.timeout(3):
            while not probes:
                await asyncio.sleep(0.01)
        ws, seq = probes.pop()
        ws.send(json.dumps({"type": "pong", "seq": seq}))
        await until(
            pg,
            "active.root.querySelector('[data-part=latency]').textContent.endsWith('ms')",
        )
    await expect(hint).to_be_visible()
    await expect(hint).to_have_text("Edit locally")
    await expect(part(pg, "draftOpen")).to_have_accessible_name("Edit locally")
    await expect(pg.locator(".terminalInput")).to_be_focused()
    # Check local send feedback without introducing a real shell command.
    assert await pg.evaluate("""() => {
        const ws = active.socket, send = ws.send, inputs = [];
        ws.send = data => inputs.push(JSON.parse(data).data);
        try { term.input("k"); } finally { ws.send = send; }
        return inputs.join("") === "k" && active.root.classList.contains("inputSent");
    }""")
    await pg.clock.run_for(300)
    assert not await pg.evaluate("active.root.classList.contains('inputSent')")
    await pg.evaluate("prefs.latencyMode = 'hide'; left.style()")
    await expect(hint).to_be_hidden()
    count = root / "count"
    await command(pg, f"printf x >>{count}")
    await part(pg, "draftOpen").click()
    await draft(pg).locator("textarea").fill("keep this")
    await pg.keyboard.press("Escape")
    # The first command reached the PTY. The second leaves the browser but
    # is lost in transit. Neither may be issued again on a replacement dial.
    silent = 2
    # Simulate a browser send queue that stays nonempty beyond the first
    # interactive check. A ping must not count against a draining paste.
    await pg.evaluate("""Object.defineProperty(left.socket, "bufferedAmount",
        {value: 4096, configurable: true})""")
    keys = messages.count((2, "input"))
    await command(pg, f"printf y >>{count}")
    assert messages.count((2, "input")) > keys
    await pg.click("#splitX")
    await part(pg, "start").click()
    await until(pg, 'active!==left && active.term && active.owner==="self"')
    await pg.evaluate("""() => {
        window.sibling = active.socket;
        window.old = left.socket;
        active.focus();
    }""")
    assert count.read_bytes() == b"x"
    await pg.clock.run_for(4500)
    assert dials == 2
    await pg.evaluate("delete left.socket.bufferedAmount")
    # Advance in small steps to let the live sibling answer its pings
    # and to inspect the transient warning as soon as the new dial lands.
    await pg.clock.run_for(14000)
    assert dials == 3, "Silent connection survived interactive probes"
    for _ in range(18):
        await pg.clock.run_for(3000)
        if await pg.evaluate("left.generation >= 4"):
            break
    await until(pg, "left.generation === 4 && left.reusable()")
    assert await pg.evaluate(
        "left.traffic.reconnects === 2 && left.traffic.lastRecovery > 0"
    )
    assert dials == 4 and all(dial != 3 for dial, _ in messages)
    await pg.evaluate("""() => {
        old.onmessage({data: JSON.stringify({type:"access",writable:true})});
        old.onclose();
    }""")
    assert await pg.evaluate("""!left.term.options.disableStdin &&
        active.socket === sibling && active.owner === "self" &&
        document.activeElement === active.term.textarea""")
    # Use the current keyboard focus, without refocusing either pane.
    marker = root / "sibling"
    await pg.keyboard.type(f"printf z >{marker}")
    await pg.keyboard.press("Enter")
    async with asyncio.timeout(3):
        while not marker.exists() or marker.read_bytes() != b"z":
            await asyncio.sleep(0.01)
    assert count.read_bytes() == b"x"
    assert (4, "access") not in messages and (4, "input") not in messages
    await pg.locator("article:not(.focused) .paneHost").click()
    await ready(pg, first, False)
    await expect(part(pg, "pasteStatus")).to_contain_text("Check your last input")
    await part(pg, "draftOpen").click()
    await expect(draft(pg).locator("textarea")).to_have_value("keep this")
    assert (4, "input") not in messages and count.read_bytes() == b"x"


async def main():
    async with (
        web_ade() as (root, _),
        async_playwright() as p,
        await p.chromium.launch(env=browser_env()) as browser,
        await browser.new_page(viewport={"width": 1400, "height": 860}) as pg,
    ):
        errors = []
        pg.set_default_timeout(7500)
        pg.on("pageerror", errors.append)
        await exercise(pg, root)
        assert not errors, errors


if __name__ == "__main__":
    asyncio.run(main())
