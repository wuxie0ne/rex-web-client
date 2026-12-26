"""Start from an empty desktop, then fill a split without disturbing its source."""

import asyncio

from playwright.async_api import async_playwright, expect

from tests.ade_fixture import web_ade
from tests.ade_host_e2e import command
from tests.git_fixture import repository
from tests.ui import browser_env, delayed, part, ready, sign_in, until


async def exercise(pg, root):
    repo = root / "catalog"
    await asyncio.to_thread(repository, repo)
    await sign_in(pg, "en", direct_keys=True)
    await expect(part(pg, "start")).to_be_focused()
    await expect(part(pg, "choose")).to_be_hidden()
    await expect(pg.locator(".welcomeAgent")).to_be_visible()
    await pg.keyboard.press("Enter")
    await until(pg, 'active?.owner === "self" && !term.options.disableStdin')
    left = await pg.evaluate("current.session_id")
    await command(pg, f"cd {repo}")
    await until(pg, "path => workInfo(current)?.cwd === path", str(repo))
    await pg.evaluate("window.originalSocket = active.socket")
    await pg.click("#sidebar")
    await pg.click("#splitX")
    await expect(pg.locator("#sessionSidebar")).to_be_hidden()
    here = pg.locator("article.focused .startHere")
    await expect(here).to_be_focused()
    await expect(part(pg, "choose")).to_be_visible()
    await expect(pg.locator(".launchPath:visible bdi")).to_have_text(str(repo))
    await expect(pg.locator("#hosts .paneRow")).to_have_count(1)
    await pg.keyboard.press("Enter")
    await until(pg, 'active?.owner === "self" && !term.options.disableStdin')
    assert await pg.evaluate("current.session_id") != left
    assert await pg.evaluate("terminalDirectory(current)") == str(repo)
    await part(pg, "hidePane").click()
    await ready(pg, left, False)
    assert await pg.evaluate("active.socket === originalSocket")

    # Navigation cancels a late lookup even when the user returns before it ends.
    await pg.click("#splitY")
    await expect(here).to_be_focused()
    async with delayed(pg, "**/api/studio/cwd?**") as held:
        await pg.keyboard.press("Enter")
        await asyncio.wait_for(held.wait(), 5)
        await pg.keyboard.press("Alt+1")
        await ready(pg, left, False)
        await pg.keyboard.press("Alt+2")
        await expect(here).to_be_focused()
    await expect(pg.locator(".launchContext[aria-busy]")).to_have_count(0)
    await expect(pg.locator("#hosts .paneRow")).to_have_count(2)
    await pg.locator("article.focused .startAgent").click()
    dialog = pg.locator(".agentDialog")
    await expect(dialog.get_by_label("Host")).to_have_value("studio")
    await expect(dialog.get_by_label("Working directory")).to_have_value(str(repo))
    await pg.keyboard.press("Escape")
    await pg.locator("article.focused .startChanges").click()
    await expect(
        pg.locator(".resourceList button").filter(has_text="app.py")
    ).to_be_visible()
    assert await pg.evaluate("current.view.path") == str(repo)
    await part(pg, "closePane").click()
    await ready(pg, left, False)

    # The directory shown when the split was made is no longer current.
    await pg.click("#splitX")
    await pg.keyboard.press("Alt+1")
    await command(pg, f"cd {root}")
    await until(
        pg, "async path => await terminalDirectory(current) === path", str(root)
    )
    await pg.keyboard.press("Alt+2")
    await pg.keyboard.press("Enter")
    await expect(pg.locator(".launchNote:visible")).to_contain_text("directory changed")
    await expect(pg.locator(".launchPath:visible bdi")).to_have_text(str(root))
    await expect(pg.locator("#hosts .paneRow")).to_have_count(2)
    await pg.locator("article.focused .startFiles").click()
    await expect(pg.locator("article.focused .resourceArea")).to_be_visible()
    assert await pg.evaluate("current.view.path") == str(root)
    await part(pg, "closePane").click()
    await ready(pg, left, False)
    assert await pg.evaluate("active.socket === originalSocket && panels.size === 1")


async def main():
    errors = []
    async with (
        async_playwright() as p,
        await p.chromium.launch(env=browser_env()) as browser,
        web_ade() as (root, _),
        await browser.new_page(viewport={"width": 1280, "height": 800}) as pg,
    ):
        pg.on("pageerror", errors.append)
        pg.set_default_timeout(6000)
        await exercise(pg, root)
    assert not errors, errors


if __name__ == "__main__":
    asyncio.run(main())
