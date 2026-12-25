"""Count visible updates and GET bytes for a long, offline ACP response."""

import asyncio
import itertools
import statistics
import time

from playwright.async_api import async_playwright, expect

from tests.ade_fixture import web_ade
from tests.agents_e2e import chat, send, start
from tests.ui import browser_env, sign_in


async def main():
    async with (
        web_ade() as (root, _),
        async_playwright() as p,
        await p.chromium.launch(env=browser_env()) as browser,
        await browser.new_page(viewport={"width": 1366, "height": 840}) as pg,
    ):
        await sign_in(pg, "en")
        await start(pg, "Probe", root)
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
        await chat(pg).evaluate("""el => {
            performance.clearResourceTimings();
            window.ticks = [];
            let length = 0;
            new MutationObserver(() => {
                const n = el.querySelector('[data-kind=agent]')?.textContent.length;
                if (n > length) {
                    length = n;
                    ticks.push(performance.now());
                }
            }).observe(el, {childList:true, characterData:true, subtree:true});
        }""")
        before = time.process_time()
        await send(pg, "stream probe")
        reply = chat(pg).locator("[data-kind=agent]")
        await expect(reply).to_contain_text("中文🧭" * 24, timeout=10000)
        await expect(chat(pg).locator(".agentMeta strong")).to_have_text("Idle")
        cpu = time.process_time() - before
        text = await reply.text_content()
        assert text[24000:] == "中文🧭" * 24
        (
            ticks,
            size,
        ) = await pg.evaluate("""[ticks, performance.getEntriesByType('resource')
          .filter(e => e.name.includes('/agents?'))
          .reduce((sum, e) => sum + e.transferSize, 0)]""")
        intervals = [b - a for a, b in itertools.pairwise(ticks)]
        print(
            f"updates={len(ticks)} median gap={statistics.median(intervals):.0f} ms GET={size} bytes CPU={cpu:.3f}s"
        )


if __name__ == "__main__":
    asyncio.run(main())
