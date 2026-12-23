"""A terminal inspector must not expose a sibling's screen or late capture."""

import asyncio

from playwright.async_api import async_playwright, expect

from ade.endpoint import Endpoint
from tests.ade_fixture import paired_ade
from tests.ade_targets_e2e import delayed, reviewer
from tests.agents_e2e import chat
from tests.terminal_journey_e2e import launch
from tests.ui import browser_env, palette, ready, select_session, sign_in, until


async def exercise(pg, root):
    host = Endpoint.from_config({"socket": str(root / "left" / "host.sock")})
    sid = await launch(host, root / "terminal", "Origin TUI")
    (root / "terminal" / "go").touch()
    await sign_in(pg, "en")
    await select_session(pg, sid, host="studio")
    await pg.click("#splitX")
    await reviewer(pg, "build", root / "review")
    await pg.keyboard.press("Alt+1")
    await ready(pg, sid, False)
    await palette(pg, ">Terminal details")
    facts = pg.locator("#detailsPane #terminalFacts")
    await expect(facts).to_contain_text("Studio")
    await expect(facts).to_contain_text("Origin TUI")
    await expect(facts.locator("button")).to_be_enabled()
    # Only record whether the fixture marker reached a copy action.
    await pg.evaluate("""() => {
        window.originPane = active;
        window.copies = [];
        Object.defineProperty(navigator, "clipboard", {value: {
            writeText: async text => copies.push(text.includes("Waiting"))
        }});
    }""")
    async with delayed(pg, "**/api/studio/terminal/capture?**") as received:
        await pg.click("#detailsPane [data-capture=copy]")
        await asyncio.wait_for(received.wait(), 5)
        await pg.keyboard.press("Alt+2")
        await expect(chat(pg).locator(".agentInput")).to_have_value("build draft ")
    await until(pg, "!originPane.exporting")
    assert await pg.evaluate("copies.length === 0")
    await expect(facts.filter(has_text="Origin TUI")).to_be_hidden()
    await expect(
        pg.locator(
            "#detailsPane :is([data-capture], #terminalFacts button):visible:enabled"
        )
    ).to_have_count(0)

    await pg.keyboard.press("Alt+1")
    await ready(pg, sid, False)
    await palette(pg, ">Terminal details")
    await expect(facts).to_contain_text("Origin TUI")
    await pg.click("#detailsPane [data-capture=screen]")
    assert await pg.evaluate("copies") == [True]
    assert not (root / "terminal" / "keys").exists()


async def main():
    errors = []
    async with (
        paired_ade() as (root, _),
        async_playwright() as p,
        await p.chromium.launch(env=browser_env()) as browser,
        await browser.new_page(viewport={"width": 1440, "height": 900}) as pg,
    ):
        pg.on("pageerror", errors.append)
        pg.set_default_timeout(6500)
        await exercise(pg, root)
    assert not errors, errors


if __name__ == "__main__":
    asyncio.run(main())
