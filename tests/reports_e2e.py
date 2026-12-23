"""Inspect a worker's live worktree before spending a turn on the lead."""

import asyncio

from playwright.async_api import async_playwright, expect

from tests.ade_fixture import web_ade
from tests.agents_e2e import chat, send, start
from tests.git_fixture import repository
from tests.ui import browser_env, sign_in


async def review(browser):
    errors = []
    async with (
        web_ade() as (root, _),
        await browser.new_page(viewport={"width": 1480, "height": 880}) as pg,
    ):
        pg.on("pageerror", errors.append)
        pg.set_default_timeout(6000)
        checkout = root / "worker copy"
        await asyncio.to_thread(repository, checkout)
        await sign_in(pg, "en")
        await pg.locator("#byHost").click()
        await start(pg, "Lead", root)
        await start(pg, "Reviewer", checkout)
        await pg.locator(".agentRow").filter(has_text="Lead").click()
        pane = chat(pg)
        await pane.locator(".agentMode").select_option("request_report")
        await pane.locator(".agentChoose").select_option(index=1)
        await expect(pane.locator(".agentEffect")).to_contain_text(
            "Only the collaborator"
        )
        await send(pg, "Check app.py")
        report = pane.locator("[data-kind=report]")
        await expect(report).to_contain_text("Echo: Check app.py")
        await expect(report.locator(".agentScope")).to_contain_text(str(checkout))
        await expect(pane.locator(".agentMode")).to_have_value("prompt")
        await expect(pane.locator("[data-kind=agent]")).to_have_count(0)
        await pane.locator("textarea").fill("my follow-up draft")
        await pane.locator(".agentReportJump").press("Enter")
        await expect(report).to_be_focused()
        await report.locator("summary").press("Enter")
        await expect(report.locator("details")).to_contain_text("Check app.py")
        await report.get_by_role("button", name="View changes").press("Enter")
        changes = pg.locator("article.focused .resourceArea")
        await changes.locator(".resourceList button").filter(has_text="app.py").click()
        await expect(changes.get_by_role("region", name="File diff")).to_contain_text(
            "+value = 2"
        )
        await pg.locator(".agentRow").filter(has_text="Lead").click()
        await expect(pane.locator("textarea")).to_have_value("my follow-up draft")
        await report.get_by_role("button", name="Mark reviewed").press("Enter")
        await expect(report).to_contain_text("Reviewed")
        await expect(pane.locator(".agentReportJump")).to_be_hidden()
        await expect(pane.locator("[data-kind=agent]")).to_have_count(0)
        await report.get_by_role("button", name="Summarize in new turn").press("Enter")
        await expect(report).to_contain_text("Completed")
        await expect(report.locator(".agentSummarize")).to_have_count(0)
        await expect(pane.locator("[data-kind=agent]")).to_contain_text(
            "Echo: Summarize this delegated result"
        )
        await expect(pane.locator("textarea")).to_have_value("my follow-up draft")
        await expect(pane.locator(".agentSend")).to_be_enabled()
        await child_permission(pg)
        await plan_updates(pg)
    assert not errors, errors


async def child_permission(pg):
    # An adapter may project a child into the worker's conversation. Its
    # actions need a visible origin and its answer belongs to the worker.
    pane = chat(pg)
    await pane.locator(".agentMode").select_option("request_report")
    await pane.locator(".agentChoose").select_option(index=1)
    await send(pg, "permission child")
    await pg.locator(".agentRow").filter(has_text="Reviewer").click()
    card = pane.locator(".agentRequest")
    await expect(card.locator(".agentChild")).to_contain_text("Subagent")
    await expect(card.locator(".agentChild bdi")).to_have_text("Reviewer")
    await expect(card).to_contain_text("./child.txt")
    await expect(pane).not_to_contain_text("private-child")
    message = pane.locator("[data-child][data-kind=agent]")
    await expect(message).to_contain_text("Child analysis")
    await expect(message).to_have_accessible_name("Subagent · Reviewer")
    await card.get_by_role("button", name="Allow once").press("Enter")
    await expect(pane.locator("[data-child][data-kind=permission]")).to_contain_text(
        "Allow once"
    )
    await expect(pane.locator("[data-child][data-kind=tool]")).to_contain_text(
        "Completed"
    )
    await pg.locator(".agentRow").filter(has_text="Lead").click()
    report = pane.locator("[data-kind=report][data-pending=true]")
    await expect(report).to_contain_text("Review allowed")
    await expect(report).not_to_contain_text("Child analysis")


async def plan_updates(pg):
    pane = chat(pg)
    await send(pg, "permission plan")
    plan = pane.locator(".agentPlan")
    heading = plan.locator("summary")
    await expect(heading).to_contain_text("Current plan")
    await expect(heading).to_contain_text("1 / 2")
    await expect(heading).to_contain_text("Check tests")
    await heading.press("Enter")
    await expect(plan.locator("li")).to_have_count(2)
    await expect(plan.locator(".agentChild")).to_contain_text("Reviewer")
    await expect(plan.locator("pre")).to_contain_text("<img src=x>")
    await expect(plan.locator("img")).to_have_count(0)
    await expect(plan).not_to_contain_text("private-")
    await pane.locator("textarea").fill("another draft")
    await pane.get_by_role("button", name="Allow once").click()
    await expect(heading).to_contain_text("Last plan")
    await expect(heading).not_to_contain_text("1 / 2")
    await expect(plan.locator(".agentChild")).to_have_count(0)
    await expect(plan.locator("li[data-state=completed]")).to_have_count(2)
    await expect(plan.locator("li").first).to_be_visible()
    await expect(pane.locator("textarea")).to_have_value("another draft")
    await send(pg, "clear plan")
    await expect(plan).to_be_hidden()


async def main():
    async with (
        async_playwright() as p,
        await p.chromium.launch(env=browser_env()) as browser,
    ):
        await review(browser)


if __name__ == "__main__":
    asyncio.run(main())
