"""Run overlapping independent reviews, then summarize only selected reports."""

import asyncio

from playwright.async_api import async_playwright, expect

from tests.ade_fixture import web_ade
from tests.agents_e2e import chat, lost_acknowledgement, send, start
from tests.ui import browser_env, sign_in


def reviewer(pg, name):
    return chat(pg).locator(".agentActivity [data-reviewer]").filter(has_text=name)


async def request(pg, name, cwd, task, *, shared=False):
    pane = chat(pg)
    mode = pane.locator(".agentMode")
    await mode.select_option("request_report")
    recipient = pane.locator(".agentChoose")
    await expect(recipient).to_have_value("")
    await recipient.select_option(label=f"{name} · {cwd}")
    await expect(pane.locator(".agentRecipient")).to_have_text(
        f"Studio · {name} · {cwd}"
    )
    await expect(pane.locator(".agentEffect")).to_contain_text("may incur charges")
    await expect(pane.locator(".agentShared")).to_have_count(int(shared))
    await send(pg, task)
    await expect(mode).to_have_value("prompt")


async def review(browser):
    errors = []
    async with (
        web_ade() as (root, _),
        await browser.new_page() as pg,
        await browser.new_page() as peer,
    ):
        for page in (pg, peer):
            page.on("pageerror", errors.append)
            page.set_default_timeout(7500)
        await sign_in(pg, "en")
        alpha, beta = root / "release A", root / "release B"
        alpha.mkdir()
        beta.mkdir()
        await start(pg, "Alpha", alpha)
        await start(pg, "Beta", beta)
        await start(pg, "Shared", root)
        await start(pg, "Lead", root)
        lead = pg.locator(".agentRow").filter(has_text="Lead")
        pane = chat(pg)
        report = pane.locator("[data-kind=report]")
        answer = pane.locator("[data-kind=agent]")
        mode = pane.locator(".agentMode")
        await request(pg, "Alpha", alpha, "permission")
        await expect(reviewer(pg, "Alpha")).to_contain_text("Approval")
        await expect(mode.locator("[value=delegate]")).to_be_disabled()
        await expect(mode.locator("[value=grant]")).to_be_disabled()
        await request(pg, "Beta", beta, "wait")
        await request(pg, "Shared", root, "permission child", shared=True)
        await expect(pane.locator("[data-reviewer]")).to_have_count(3)
        await expect(mode.locator("[value=request_report]")).to_be_disabled()
        await expect(answer).to_have_count(0)

        # Stop just Beta, then let the third reviewer finish before the first.
        await reviewer(pg, "Beta").press("Enter")
        # An unrelated collaborator update must leave the link back usable.
        await pane.locator(".agentActivity .agentPeer").hover()
        await pg.mouse.down()
        await pg.evaluate("agentStore.hosts.get('studio').update()")
        await pg.mouse.up()
        await reviewer(pg, "Beta").press("Enter")
        await pane.locator(".agentStop").press("Enter")
        await expect(pane.locator("[data-kind=status]")).to_have_text("Canceled")
        await lead.click()
        await expect(pane.locator("[data-reviewer]")).to_have_count(2)
        await reviewer(pg, "Shared").press("Enter")
        await pane.get_by_role("button", name="Allow once").click()
        await lead.click()
        await expect(report).to_contain_text("Review allowed")
        await expect(report.locator(".agentSummarize")).to_be_disabled()
        await request(pg, "Beta", beta, "Leave this one out")
        await expect(report).to_have_count(2)
        await reviewer(pg, "Alpha").press("Enter")
        await pane.get_by_role("button", name="Deny").click()
        await lead.click()
        await expect(report).to_have_count(3)
        await expect(report.last).to_contain_text("Rejected")
        await expect(answer).to_have_count(0)
        # One lead needs attention even with several reports and a cancellation.
        await expect(pg.locator("#inboxOpen b")).to_have_text("1")
        jump = pane.locator(".agentReportJump")
        await expect(jump).to_have_text("Incomplete review · 1")
        await jump.press("Enter")
        issue = pane.locator("[data-kind=report_issue]")
        await expect(issue).to_be_focused()
        await issue.locator(".agentAcknowledge").press("Enter")
        await expect(jump).to_have_text("Report ready · 3")
        await expect(pg.locator("#inboxOpen b")).to_have_text("1")
        await report.first.locator(".agentReview").click()
        await expect(report.first).to_contain_text("Reviewed")
        await pane.locator("textarea").fill("Unsent follow-up")

        # An independent client selects the same source. A successful summary
        # elsewhere invalidates this dialog instead of substituting a report.
        await sign_in(peer, "zh-CN")
        await peer.locator(".agentRow").filter(has_text="Lead").click()
        await chat(peer).locator(".agentSummarize").last.click()
        stale = peer.locator(".agentSummaryDialog")
        await expect(stale.locator(".agentSummaryStart")).to_be_enabled()
        await report.first.locator(".agentSummarize").press("Enter")
        dialog = pg.locator(".agentSummaryDialog")
        await expect(dialog).to_contain_text("Charges may apply")
        await expect(dialog.locator(".agentSummaryTarget")).to_have_text(
            f"Studio · Lead · {root}"
        )
        choices = dialog.locator("section")
        await expect(choices).to_have_count(3)
        await expect(choices.first.locator("input")).to_be_focused()
        await expect(choices.first.locator("input")).to_be_checked()
        await expect(choices.last.locator("input")).not_to_be_checked()
        await expect(choices.last).to_contain_text(str(alpha))
        await choices.first.locator("summary").press("Enter")
        await expect(choices.first.locator("details")).to_contain_text("Review allowed")
        await choices.last.locator("input").press("Space")
        confirm = dialog.locator(".agentSummaryStart")
        await expect(dialog.locator(".agentSummaryNames")).to_have_text(
            "Shared · Alpha"
        )
        await expect(confirm).to_have_text("Summarize selected · 2")
        await confirm.press("Enter")
        await expect(dialog).to_have_count(0)
        await expect(answer).to_contain_text("Echo: Summarize these delegated results")
        await expect(answer).to_contain_text("Review allowed")
        await expect(answer).to_contain_text("Rejected")
        await expect(answer).not_to_contain_text("Leave this one out")
        await expect(report.nth(1)).to_have_attribute("data-pending", "true")
        await expect(report.locator(".agentSummarize")).to_have_count(1)
        await expect(pane.locator("textarea")).to_have_value("Unsent follow-up")
        await expect(stale.locator(".agentSummaryStart")).to_be_disabled()
        await expect(stale.locator("output")).to_contain_text("重新选择")
        await peer.keyboard.press("Escape")
        await expect(chat(peer).locator("textarea")).to_have_value("")
        assert await pg.evaluate("agents.info(current).turn") == 1

        # An inconclusive send can have reached the worker. Keep the task,
        # but do not allow Enter to spend another turn on that recipient.
        await mode.select_option("request_report")
        recipient = pane.locator(".agentChoose")
        await recipient.select_option(label=f"Beta · {beta}")
        await lost_acknowledgement(pg, "request_report", lose_lookup=True)
        await expect(mode).to_have_value("request_report")
        await expect(recipient).to_have_value("")
        await expect(pane.locator(".agentSend")).to_be_disabled()
        await expect(report).to_have_count(4)
        await pane.get_by_role("button", name="Check delivery").click()
        await expect(pane.locator(".agentDelivery")).to_be_hidden()
        await expect(mode).to_have_value("prompt")
        await expect(pane.locator("textarea")).to_have_value("")
        await expect(report).to_have_count(4)
    assert not errors, errors


async def main():
    async with (
        async_playwright() as p,
        await p.chromium.launch(env=browser_env()) as browser,
    ):
        await review(browser)


if __name__ == "__main__":
    asyncio.run(main())
