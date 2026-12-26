"""Count visible updates and GET bytes for a long, offline ACP response."""

import argparse
import asyncio
import itertools
import statistics
import time

from playwright.async_api import async_playwright, expect

from tests.ade_fixture import web_ade
from tests.agents_e2e import chat, send, start
from tests.ui import browser_env, sign_in


async def main(split):
    async with (
        web_ade() as (root, _),
        async_playwright() as p,
        await p.chromium.launch(env=browser_env()) as browser,
        await browser.new_page(viewport={"width": 1366, "height": 840}) as pg,
    ):
        await sign_in(pg, "en")
        await start(pg, "Probe", root)
        if split:
            await pg.click("#splitX")
            await start(pg, "Reviewer", root)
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
        if split:
            await pg.locator("article:not(.focused) .agentInput").click()
            await send(pg, "stream probe")
        count = 2 if split else 1
        replies = pg.locator(".agentChat [data-kind=agent]")
        suffix = "中文🧭" * 24
        await expect(replies).to_contain_text([suffix] * count, timeout=10000)
        await expect(pg.locator(".agentChat .agentMeta strong")).to_have_text(
            ["Idle"] * count
        )
        cpu = time.process_time() - before
        assert [text[24000:] for text in await replies.all_text_contents()] == [
            suffix
        ] * count
        ticks, size, tails = await pg.evaluate("""() => {
            const reads = performance.getEntriesByType('resource')
              .filter(e => e.name.includes('/agents?'));
            const ids = reads.map(e => new URL(e.name).searchParams)
              .filter(q => q.has('tail')).map(q => q.get('id'));
            return [ticks, reads.reduce((sum, e) => sum + e.transferSize, 0), new Set(ids).size];
        }""")
        assert tails == count, (tails, count)
        intervals = [b - a for a, b in itertools.pairwise(ticks)]
        print(
            f"tail readers={tails} updates={len(ticks)} median gap={statistics.median(intervals):.0f} ms GET={size} bytes CPU={cpu:.3f}s"
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--split", action="store_true")
    asyncio.run(main(parser.parse_args().split))
