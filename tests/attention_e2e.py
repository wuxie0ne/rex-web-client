"""Inbox, attention sidebar and waiting-pane shortcuts on an isolated ADE host."""

import asyncio
import shlex

from playwright.async_api import async_playwright, expect

from tests.ade_fixture import web_ade
from tests.ui import browser_env, part, ready, select_session, sign_in, until


async def terminal(pg, root, name):
    await pg.evaluate(
        "options => createSession('studio', options)",
        {"cwd": str(root), "label": name},
    )
    await until(
        pg,
        'name => current?.label === name && active.owner === "self" && !term.options.disableStdin',
        name,
    )
    return await pg.evaluate("current.session_id")


async def status(pg, *states):
    # The standalone host exposes the root OSC 7501 status of the live PTY.
    script = "; ".join(
        rf"printf '\033]7501;state={state}:app=fixture\007'; read -r next"
        for state in states
    )
    await pg.evaluate("cmd => term.input(cmd + '\\r')", "sh -c " + shlex.quote(script))


async def failed_check(pg, name):
    await pg.click(".newCheck")
    await pg.fill("#checkName", name)
    await pg.fill("#checkCommand", "printf 'could not build\\n'; exit 17")
    await pg.click("#checkRun")
    await expect(pg.locator(".checkResult").filter(has_text=name)).to_contain_text(
        "Check failed · 17"
    )


async def counts(pg, total, waiting):
    await expect(pg.locator("#inboxOpen b")).to_have_text(str(total))
    await expect(pg.locator(".attentionCount")).to_have_text(str(total))
    await expect(pg.locator(".attentionRow")).to_have_count(total)
    await expect(pg.locator("#overviewOpen")).to_have_attribute(
        "data-tasks", str(total)
    )
    await expect(pg).to_have_title(f"({total}) Rex · Workspace")
    await expect(pg.locator("#triageWaiting")).to_have_text(f"Awaiting reply {waiting}")


async def attention(browser):
    errors = []
    async with web_ade() as (root, _), await browser.new_page() as pg:
        pg.on("pageerror", errors.append)
        pg.set_default_timeout(7500)
        await sign_in(pg, "en")
        await pg.locator("#newSession:enabled").wait_for()
        question = await terminal(pg, root, "Prompt")
        await status(
            pg,
            "blocked:kind=question",
            "blocked:kind=question:progress=15",
            "blocked:kind=permission",
        )
        await expect(pg.locator(".attentionRow")).to_contain_text("Question")
        await terminal(pg, root, "Detached")
        await status(pg, "error")
        await counts(pg, 2, 1)
        lead = await terminal(pg, root, "Lead")
        await pg.click("#taskAdd")
        await pg.fill("#taskTitle", "Release")
        await pg.fill("#taskGoal", "A long goal.\n" * 30)
        await pg.click("#taskSave")
        await failed_check(pg, "Build")
        await counts(pg, 3, 1)
        await expect(pg.locator(".checkResult")).to_be_in_viewport()
        entry = pg.locator("#hosts .paneRow").filter(has_text="Build")
        await expect(entry.locator("small")).to_have_text(str(root))

        # A single failure opens its output in place, even from the board.
        release = pg.locator(".attentionRow").filter(has_text="Release")
        await release.press("Enter")
        await expect(pg.locator(".checkSnapshot pre")).to_contain_text(
            "could not build"
        )
        await expect(pg.locator(".checkSnapshot .primary")).to_be_disabled()
        await pg.keyboard.press("Escape")
        await expect(release).to_be_focused()

        await pg.keyboard.press("Alt+i")
        await expect(pg.locator(".taskRow")).to_have_count(3)
        # The overview can refresh the inbox between press and release.
        detached = pg.locator(".taskRow").filter(has_text="Detached")
        await detached.hover()
        await pg.mouse.down()
        await pg.evaluate("ade.refresh()")
        await pg.mouse.up()
        await expect(detached).to_have_attribute("aria-current", "true")
        await detached.press("Home")
        await expect(pg.locator(".taskPending")).to_contain_text("Prompt")
        await pg.click(".taskSnooze")
        await counts(pg, 2, 1)
        await expect(pg.locator(".taskRow")).to_have_count(2)
        await pg.keyboard.press("Alt+n")
        await until(pg, "sid => current?.session_id === sid", question)
        await ready(pg, question, True)
        await part(pg, "unlock").click()
        await ready(pg, question, False)
        await pg.evaluate("term.input('next\\r')")
        await until(pg, "workInfo(current)?.records[0]?.progress === 15")
        await counts(pg, 2, 1)
        await pg.evaluate("term.input('next\\r')")
        await counts(pg, 3, 1)

        # A question on the linked pane does not create another task. Both
        # pending targets must precede the long goal in the selected detail.
        await select_session(pg, lead, host="studio")
        await expect(pg.locator("#contextCheck")).to_have_attribute(
            "aria-label", "View check result · Build"
        )
        await status(pg, "blocked:kind=question")
        await counts(pg, 3, 2)
        await expect(release).to_contain_text("2 items")
        await release.press("Enter")
        await expect(pg.locator("#taskDetail h2")).to_have_text("Release")
        await expect(pg.locator(".taskPending")).to_contain_text("Lead")
        await expect(pg.locator(".taskPending ~ .taskChecks .checkAck")).to_have_count(
            1
        )
        await expect(pg.locator(".taskChecks ~ .taskGoal")).to_have_count(1)
        await pg.keyboard.press("Enter")
        await expect(pg.locator(".taskPending .primary")).to_be_focused()

        # A second failing check changes the group even while the question
        # stays first. Resolving it must not reapply the old snooze.
        await pg.click(".taskSnooze")
        await counts(pg, 2, 2)
        await pg.click("#tasksOpen")
        await pg.locator(".taskRow").filter(has_text="Release").click()
        await failed_check(pg, "Lint")
        await counts(pg, 3, 2)
        await expect(release).to_contain_text("3 items")
        await (
            pg.locator(".checkResult")
            .filter(has_text="Lint")
            .locator(".checkAck")
            .click()
        )
        await expect(release).to_contain_text("2 items")
        await counts(pg, 3, 2)
        await pg.locator(".checkAck").click()
        await expect(release).not_to_contain_text("2 items")
        await release.press("Enter")
        await until(pg, "sid => page === 'panes' && current?.session_id === sid", lead)
        await expect(pg.locator("#contextCheck")).to_have_attribute(
            "aria-label", "Run check"
        )
    assert not errors, errors


async def main():
    async with (
        async_playwright() as p,
        await p.chromium.launch(env=browser_env()) as browser,
    ):
        await attention(browser)


if __name__ == "__main__":
    asyncio.run(main())
