"""Simulate a sleeping browser while the disposable Rex sessions stay live."""

import secrets

from playwright.async_api import expect

import server
from tests.ui import draft, part, ready, select_session, terminal_page, until


async def advance(pg, minutes, *, wake=True):
    await pg.evaluate(
        """([minutes, wake])=>{
        window.elapsed = (window.elapsed || 0) + minutes * 60000;
        window.realNow ??= Date.now;
        Date.now = () => realNow() + elapsed;
        if (wake) document.dispatchEvent(new Event("visibilitychange"));
    }""",
        [minutes, wake],
    )


async def exercise(browser, pg, first, second):
    toggle = pg.locator("#terminalInputToggle")
    await expect(toggle).to_have_attribute("aria-pressed", "true")
    await pg.click("#splitX")
    await select_session(pg, second)
    await expect(pg.locator("article.inputLocked")).to_have_count(0)
    await part(pg, "draftOpen").click()
    await draft(pg).locator("textarea").fill("still here")
    await until(pg, "!!localStorage.rexActivity")
    await advance(pg, 14)
    await expect(draft(pg)).to_be_visible()
    await pg.evaluate("new Promise(resolve=>term.write('background output', resolve))")
    await pg.evaluate("window.dispatchEvent(new KeyboardEvent('keydown', {key:'a'}))")
    # Another tab reported activity during sleep. Only the shared screen
    # deadline moves forward, not this page's terminal input deadline.
    await pg.evaluate("""() => {
        const {tag} = JSON.parse(localStorage.rexActivity);
        localStorage.rexActivity = JSON.stringify({tag, at: Date.now()});
    }""")
    await advance(pg, 2)
    await expect(toggle).to_have_attribute("aria-pressed", "false")
    await expect(pg.locator("article.inputLocked")).to_have_count(2)
    await ready(pg, second, True)
    await pg.keyboard.press("Control+Shift+Enter")
    await ready(pg, second, False)
    await expect(toggle).to_have_attribute("aria-pressed", "true")
    await expect(pg.locator("article.inputLocked")).to_have_count(0)
    await pg.evaluate(
        "window.inputBytes = 0; term.onData(data=>window.inputBytes+=data.length)"
    )
    await advance(pg, 16, wake=False)
    await pg.keyboard.press("q")
    await ready(pg, second, True)
    assert await pg.evaluate("inputBytes === 0")

    await pg.click("#machineOpen")
    await pg.click("#securitySettings summary")
    await expect(pg.locator("#idleInput")).to_have_value("15")
    await expect(pg.locator("#idleScreen")).to_have_value("60")
    await pg.fill("#idleInput", "0")
    await pg.fill("#idleScreen", "2")
    await pg.click("#idleForm button")
    await expect(pg.locator("#idleForm output")).to_have_text("Settings saved")
    await pg.click("#machineClose")
    await part(pg, "unlock").click()
    await ready(pg, second, False)
    await part(pg, "draftOpen").click()
    await expect(draft(pg).locator("textarea")).to_have_value("still here")
    await advance(pg, 1)
    await expect(draft(pg)).to_be_visible()
    async with terminal_page(browser) as other:
        await ready(other, first, False)
        async with pg.context.expect_page() as new_page:
            await pg.evaluate("window.open('/', '_blank', 'noopener')")
        sibling = await new_page.value
        await sibling.wait_for_selector("#terminalInputToggle")
        await ready(sibling, second, False)
        await sibling.locator("#terminalInputToggle").press("Space")
        await ready(sibling, second, True)
        await sibling.reload()
        await sibling.wait_for_selector("#terminalInputToggle")
        await ready(sibling, second, True)
        await ready(pg, second, False)
        async with pg.expect_response("**/api/idle"):
            await advance(pg, 2)
        await expect(pg.locator("#idleMessage")).to_be_visible()
        await expect(pg.locator("main")).to_be_hidden()
        await expect(pg.locator("dialog[open]")).to_have_count(0)
        await expect(sibling.locator("#login")).to_be_visible()
        await until(pg, "async()=> (await fetch('/api/auth')).status===401")
        await ready(other, first, False)
        code = secrets.token_urlsafe()
        server.codes[code] = float("inf")
        await pg.fill("#login input", code)
        await pg.click("#login button")
        await ready(pg, second, True)
        await ready(sibling, second, True)
        await sibling.close()
        await expect(pg.locator("article.inputLocked")).to_have_count(2)
        await part(pg, "unlock").click()
        await ready(pg, second, False)
        await part(pg, "draftOpen").click()
        await expect(draft(pg).locator("textarea")).to_have_value("still here")
        await pg.keyboard.press("Escape")
        await pg.reload()
        await pg.wait_for_selector("#terminalInputToggle")
        await ready(pg, second, False)
        await expect(pg.locator("#idleInput")).to_have_value("0")
        await expect(pg.locator("#idleScreen")).to_have_value("2")
    print(
        "Idle input, sleep, lock, shared login, separate device and draft recovery OK"
    )
