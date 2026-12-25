"""Measure focus within a four-pane tab and returning from a sibling tab."""

import asyncio
import statistics

from playwright.async_api import async_playwright

from ade.endpoint import Endpoint
from tests.ade_fixture import web_ade
from tests.terminal_journey_e2e import launch, received
from tests.ui import browser_env, ready, select_session, sign_in, tab_buttons, until


async def exercise(pg, root):
    host = Endpoint.from_config({"socket": str(root / "host.sock")})
    ids = []
    for i in range(5):
        path = root / str(i)
        ids.append(await launch(host, path, f"pane-{i}"))
        (path / "go").touch()
    dials = []
    pg.on(
        "websocket",
        lambda ws: dials.append(ws) if "/studio/terminal?" in ws.url else None,
    )
    await pg.add_init_script("""{
        window.fitDelays = [];
        window.WebSocket = class extends WebSocket {
            constructor(...args) {
                super(...args);
                this.addEventListener("message", ({data}) => {
                    if (typeof data !== "string" || !this.url.includes("/studio/terminal?")) return;
                    const msg = JSON.parse(data);
                    if (msg.type === "ready" && msg.writable) this.start = performance.now();
                });
            }
            send(data) {
                if (this.start && typeof data === "string" && JSON.parse(data).type === "fit") {
                    fitDelays.push(performance.now() - this.start);
                    this.start = null;
                }
                super.send(data);
            }
        };
    }""")
    await sign_in(pg, "en")
    for i in range(4):
        if i:
            await pg.click("#splitX" if i == 1 else "#splitY")
        await select_session(pg, ids[i], host="studio")
        await until(pg, 'active.owner === "self"')
    delays = await pg.evaluate("fitDelays")
    print(f"first fit p50={statistics.median(delays):.1f} ms", flush=True)
    # Exercise the desktop tab strip without starting 32 additional PTYs.
    await pg.evaluate("""() => {
        for (let i = 0; i < 32; i++) terminalTabs.push({layout: {}});
        saveLayout();
    }""")
    samples = await pg.evaluate("""() => Array.from({length: 48}, (_, i) => {
        const start = performance.now();
        focusPaneIndex(i % 4);
        if (document.activeElement !== active.term.textarea) throw Error("stale focus");
        return performance.now() - start;
    })""")
    print(
        f"focus p50={statistics.median(samples):.2f} ms p95={statistics.quantiles(samples, n=20)[18]:.2f} ms",
        flush=True,
    )
    await pg.evaluate("""() => {
        for (const tab of terminalTabs.slice(1)) removeTab(tab);
        saveLayout();
    }""")
    await pg.keyboard.press("k")
    await received(root / "3", b"k")
    await select_session(pg, ids[4], host="studio")
    await until(pg, 'active.owner === "self"')
    before = len(dials)
    await tab_buttons(pg).first.click()
    await ready(pg, ids[3], False)
    await until(
        pg,
        "panels.size === 4 && [...panels].every(p => p.reusable() && !p.term.options.disableStdin)",
    )
    print(f"four-pane return opened {len(dials) - before} sockets", flush=True)
    await pg.keyboard.press("m")
    await received(root / "3", b"km")
    assert len(dials) == before


async def main():
    async with (
        web_ade({}) as (root, _),
        async_playwright() as p,
        await p.chromium.launch(env=browser_env()) as browser,
        await browser.new_page(viewport={"width": 1640, "height": 1060}) as pg,
    ):
        await exercise(pg, root)


if __name__ == "__main__":
    asyncio.run(main())
