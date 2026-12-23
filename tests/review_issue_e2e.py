"""An incomplete manual review stays actionable without a summary turn."""

import asyncio

from playwright.async_api import async_playwright, expect

from tests.ade_fixture import web_ade
from tests.agents_e2e import chat, send, start
from tests.ui import browser_env, pane_action, sign_in


async def review(pg, root):
    await sign_in(pg, "en")
    await start(pg, "Reviewer", root)
    pane = chat(pg)
    draft = pane.locator("textarea")
    await draft.fill("Reviewer's own notes")
    await start(pg, "Lead", root)
    await pane_action(pg, "Link to a new task")
    await pg.fill("#taskTitle", "Release")
    await pg.click("#taskSave")
    await pg.get_by_role("button", name="Open conversation").click()
    await pane.locator(".agentMode").select_option("request_report")
    await pane.locator(".agentChoose").select_option(label=f"Reviewer · {root}")
    # Echo emits 150,000 characters. Only the reviewer can inspect that reply.
    await send(pg, "large")
    issue = pane.locator("[data-kind=report_issue]")
    await expect(issue).to_contain_text("Incomplete review")
    await expect(pg.locator("#inboxOpen b")).to_have_text("1")
    await expect(pg.locator(".attentionRow")).to_contain_text("Incomplete review")
    await expect(pg.locator("#triageWaiting")).to_be_hidden()
    await expect(
        pane.locator("[data-kind=report], .agentSummarize, .agentQuote")
    ).to_have_count(0)
    await draft.fill("Unsent follow-up")
    await pane.locator(".agentReportJump").press("Enter")
    await expect(issue).to_be_focused()
    await issue.locator("summary").press("Enter")
    await expect(issue.locator("details")).to_contain_text("large")
    await issue.locator(".agentPeer").press("Enter")
    await expect(draft).to_have_value("Reviewer's own notes")
    await expect(pane.locator("[data-kind=agent]")).to_contain_text("x" * 80)

    await pg.click("#inboxOpen")
    await expect(pg.locator(".taskRow")).to_contain_text("Release")
    inspect = pg.locator(".taskReport")
    await expect(inspect).to_have_text("Inspect incomplete review")
    await inspect.press("Enter")
    await expect(issue).to_be_focused()
    await expect(draft).to_have_value("Unsent follow-up")
    await pane.locator(".agentEnd").click()
    await pg.locator(".confirmation .danger").click()
    await expect(pane.locator(".agentEnd")).to_have_text("Delete conversation")
    await pg.locator(".attentionRow").press("Enter")
    await expect(issue).to_be_focused()
    read = issue.locator(".agentAcknowledge")
    await expect(read).to_have_text("Mark as read")
    await read.press("Enter")
    await expect(pg.locator("#inboxOpen b")).to_be_hidden()
    await expect(pg.locator(".attentionRow")).to_have_count(0)
    await expect(pane.locator(".agentReportJump")).to_be_hidden()
    await expect(draft).to_have_value("Unsent follow-up")
    assert await pg.evaluate(
        "agents.info(current).turn === 0 && agents.info(current).review_issues === 0"
    )


async def main():
    errors = []
    async with (
        async_playwright() as p,
        await p.chromium.launch(env=browser_env()) as browser,
        web_ade() as (root, _),
        await browser.new_page() as pg,
    ):
        pg.set_default_timeout(7500)
        pg.on("pageerror", errors.append)
        await review(pg, root)
    assert not errors, errors


if __name__ == "__main__":
    asyncio.run(main())
