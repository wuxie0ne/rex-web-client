"""Measure the path from navigation to a restored ADE terminal in Chromium."""

import asyncio
import time

from playwright.async_api import async_playwright

from tests.ade_fixture import web_ade
from tests.isolated import browser_logins
from tests.ui import browser_env, sign_in, until


async def measure(browser, url, sid):
    async with await browser.new_page() as pg:
        # Keep the read-only workload used for the historical baseline.
        await pg.add_init_script("sessionStorage.rexTerminalInput = 'false'")
        pg.set_default_timeout(45000)
        await pg.context.add_cookies(
            [{"name": browser_logins.get().cookie, "value": "startup", "url": url}]
        )
        cdp = await pg.context.new_cdp_session(pg)
        await cdp.send("Network.enable")
        await cdp.send(
            "Network.emulateNetworkConditions",
            {
                "offline": False,
                "latency": 120,
                "downloadThroughput": 250000,
                "uploadThroughput": 250000,
            },
        )
        for phase in ("cold", "reload"):
            cpu = time.process_time()
            if phase == "cold":
                await pg.goto(url, wait_until="domcontentloaded")
            else:
                await pg.reload(wait_until="domcontentloaded")
            await pg.wait_for_function(
                """sid => window.activePane && current?.session_id === sid &&
                  active.reusable() && term.engine === "ghostty" && term.options.disableStdin""",
                arg=sid,
            )
            timings = await pg.evaluate("""async () => {
              await new Promise(requestAnimationFrame);
              const ready = performance.now();
              await document.fonts.ready;
              const [nav] = performance.getEntriesByType("navigation");
              const resources = performance.getEntriesByType("resource")
                .filter(r => !new URL(r.name).pathname.startsWith("/api/"));
              return {
                dom: Math.round(nav.domContentLoadedEventEnd),
                ready: Math.round(ready),
                fonts: Math.round(performance.now()),
                bytes: resources.reduce((n,r) => n+r.transferSize, nav.transferSize),
                resources: resources.length,
              };
            }""")
            elapsed = time.process_time() - cpu
            print(phase, timings, f"CPU={elapsed * 1000:.0f} ms", flush=True)


async def main():

    async with (
        web_ade() as (_, url),
        async_playwright() as p,
        await p.chromium.launch(env=browser_env()) as browser,
    ):
        async with await browser.new_page() as pg:
            await sign_in(pg, "en")
            await pg.click("#newSession")
            await until(pg, "active?.term && !term.options.disableStdin")
            sid = await pg.evaluate("current.session_id")
            await until(pg, "layoutReady && active.owner === 'self'")
        browser_logins.get().sessions["startup"] = time.monotonic() + 180
        for _ in range(2):
            await measure(browser, url, sid)


if __name__ == "__main__":
    asyncio.run(main())
