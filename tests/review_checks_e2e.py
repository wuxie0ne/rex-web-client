"""Resolve two reviews against their original commit without changing the author."""

import asyncio
import re
from pathlib import Path
from unittest.mock import patch

from playwright.async_api import async_playwright, expect

from ade.endpoint import Endpoint
from tests.ade_fixture import echo_profiles, web_ade
from tests.agents_e2e import chat, send
from tests.fixed_review_e2e import ROLES, setup, turns
from tests.git_fixture import git
from tests.ui import browser_env


async def reports(pg, reviewers):
    pane = chat(pg)
    await pane.locator(".agentMode").select_option("fixed_review")
    await send(pg, "Which version changes the default?")
    dialog = pg.locator(".agentFixedReview")
    for reviewer in reviewers:
        key = reviewer["target"]["block_id"]
        await dialog.locator(f'.fixedPeer input[value="{key}"]').check()
    await dialog.locator(".fixedPreview").press("Enter")
    await expect(dialog.locator(".fixedConfirm")).to_be_enabled()
    await dialog.locator(".fixedConfirm").press("Enter")
    rows = pane.locator("[data-kind=report]")
    await expect(rows).to_have_count(len(reviewers))
    await pane.locator(".agentInput").fill("Still drafting")
    await rows.first.locator(".agentSummarize").press("Enter")
    summary = pg.locator(".agentSummaryDialog")
    if len(reviewers) > 1:
        await summary.locator(".agentReportChoices input").last.check()
    await expect(summary.locator(".reviewVerify")).to_be_enabled()
    return summary


async def dropped_summary(pg):
    attempts = []

    async def intercept(route):
        if route.request.method == "POST":
            body = route.request.post_data_json
            if body["action"] in ("summarize_checked", "lookup_summary"):
                attempts.append(body)
                if body["action"] == "summarize_checked":
                    assert (await route.fetch()).ok
                    return await route.abort()
        await route.continue_()

    await pg.route("**/api/ade/*/agents", intercept)
    return attempts


async def verify(pg, root):
    author, reviewers, head = await setup(pg, root)
    host = Endpoint.from_config({"socket": str(root / "host.sock")})
    work = Path(author["cwd"])
    summary = await reports(pg, reviewers)
    app = work / "app.py"
    app.write_text("value = 4\n")
    git(work, "commit", "-qam", "Newer default")
    app.write_text("value = 5\n")
    await summary.locator(".reviewVerify").press("Enter")
    form = pg.locator("dialog.reviewRun")
    await expect(form.locator(".reviewInspection")).to_contain_text("different commit")
    command = form.locator(".reviewCommand")
    await expect(command).to_be_focused()
    await command.fill("cat app.py; echo private-output; exit 17")
    start = form.locator(".reviewStart")
    await expect(start).to_be_disabled()
    await form.locator(".reviewLocation").select_option("new")
    checkout = Path(await form.locator(".reviewPath").text_content())
    assert not checkout.exists()
    await expect(start).to_be_enabled()
    await start.press("Enter")
    await expect(form).to_have_count(0)
    results = summary.locator(".reviewResults")
    await expect(results).to_be_visible()
    await expect(results).to_have_value("")
    await summary.locator(".reviewPeek").press("Enter")
    await expect(pg.locator(".reviewOutput textarea")).to_have_value(
        re.compile("value = 3")
    )
    await expect(pg.locator(".reviewExcerpt")).to_be_hidden()
    await pg.keyboard.press("Escape")
    await expect(results).to_have_value("")
    assert git(checkout, "rev-parse", "HEAD") == head
    assert app.read_text() == "value = 5\n"
    assert await turns(host) == {"Author": 0, "Logic": 1, "Regression": 1}

    # Reuse the detached checkout. A later same-name success cannot silently
    # replace the first result or the excerpt the reviewer wants to send.
    await results.select_option(index=1)
    failed = await results.input_value()
    await expect(summary.locator(".reviewNow")).to_contain_text("Clean")
    await summary.locator(".reviewVerify").press("Enter")
    await form.locator(".reviewLocation").select_option(str(checkout))
    await expect(form.locator(".reviewReuse")).to_contain_text("ignored files")
    await expect(form.locator(".reviewInspection")).to_contain_text("Clean")
    await command.fill("exit 0")
    await start.press("Enter")
    await expect(results.locator("option")).to_have_count(3)
    await expect(results).to_have_value(failed)
    assert list(work.parent.glob(work.name + "-check-*")) == [checkout]

    # The result survives subsequent edits. Show the current state separately.
    (checkout / "extra").touch()
    await results.select_option(index=0)
    await results.select_option(failed)
    await expect(summary.locator(".reviewNow")).to_contain_text("uncommitted")
    await summary.locator(".reviewView").press("Enter")
    log = pg.locator("dialog.reviewOutput textarea")
    await expect(log).to_have_value(re.compile("value = 3.*private-output", re.DOTALL))
    await log.evaluate(
        "e => {const i=e.value.indexOf('value = 3');e.setSelectionRange(i,i+9)}"
    )
    excerpt = pg.locator(".reviewExcerpt")
    await expect(excerpt).to_be_enabled()
    await excerpt.click()
    await expect(summary.locator(".reviewNote")).to_have_value("value = 3")
    await expect(summary.locator(".reviewNote")).to_be_focused()
    attempts = await dropped_summary(pg)
    await summary.locator(".agentSummaryStart").press("Enter")
    await expect(summary).to_have_count(0)
    pane = chat(pg)
    output = pane.locator("[data-kind=agent]")
    await expect(output).to_contain_text(re.compile(r'"exit_code":\s*17\b'))
    await expect(output).to_contain_text(re.compile(r'"user_note":\s*"value = 3"'))
    await expect(output).not_to_contain_text("private-output")
    await expect(output).not_to_contain_text("Still drafting")
    await expect(pane.locator(".agentInput")).to_have_value("Still drafting")
    assert await turns(host) == dict.fromkeys(ROLES, 1)
    assert len(attempts) == 2 and attempts[1] == dict(
        attempts[0], action="lookup_summary"
    )
    assert isinstance(attempts[0]["check"], str) and "exit_code" not in attempts[0]
    await pg.click("#contextTask")
    await expect(pg.locator(".checkLocalNote")).to_have_count(0)
    await expect(pg.locator(".checkReviewRange").first).to_have_attribute(
        "title", f"{author['base']} → {head}"
    )
    await expect(pg.locator(".checkRepeat")).to_have_count(0)
    await pg.locator(".checkFiles").first.press("Enter")
    await expect(
        pg.locator("article.focused .resourceEntry").filter(has_text="extra")
    ).to_be_visible()
    assert await pg.evaluate("current.view.path") == str(checkout)


async def recover(pg, root):
    author, reviewers, _ = await setup(pg, root)
    summary = await reports(pg, reviewers[:1])
    await summary.locator(".reviewVerify").press("Enter")
    form = pg.locator("dialog.reviewRun")
    await expect(form.locator(".reviewInspection")).to_contain_text("Clean")
    await form.locator(".reviewCommand").fill("printf run >> marker")
    original = Endpoint.request
    actions = []

    async def interrupt(endpoint, path, body=None, **query):
        result = await original(endpoint, path, body, **query)
        if path == "review-checks":
            actions.append(body["action"])
            if body["action"] == "run":
                raise TimeoutError
        return result

    with patch.object(Endpoint, "request", interrupt):
        await form.locator(".reviewStart").press("Enter")
        await expect(form).to_have_count(0)
        await expect(summary.locator(".reviewProgress")).to_contain_text("unconfirmed")
        await expect(summary.locator(".reviewFind")).to_be_visible()
        await pg.keyboard.press("Escape")
        await expect(summary).to_have_count(0)
        await pg.click("#contextTask")
        await pg.locator(".checkRecover").press("Enter")
        await expect(pg.locator(".checkResult").first).to_contain_text("Passed")
        await pg.locator(".checkRequester").first.press("Enter")
        await expect(chat(pg).locator(".agentInput")).to_have_value("Still drafting")
        assert (Path(author["cwd"]) / "marker").read_text() == "run"
        assert actions == ["run", "lookup"]


async def note_recovery(pg, root):
    _, reviewers, _ = await setup(pg, root)
    host = Endpoint.from_config({"socket": str(root / "host.sock")})
    summary = await reports(pg, reviewers[:1])
    await summary.locator(".reviewVerify").press("Enter")
    form = pg.locator("dialog.reviewRun")
    await form.locator(".reviewCommand").fill("true")
    await expect(form.locator(".reviewStart")).to_be_enabled()
    await form.locator(".reviewStart").press("Enter")
    results = summary.locator(".reviewResults")
    await expect(results).to_be_visible()
    await results.select_option(index=1)
    run = await results.input_value()
    note = summary.locator(".reviewNote")
    await note.fill("my local observations")
    await pg.keyboard.press("Escape")
    await expect(summary).to_have_count(0)
    assert "my local observations" not in (root / "tasks.json").read_text()
    assert await pg.evaluate(
        "!JSON.stringify([localStorage,sessionStorage]).includes('my local observations')"
    )
    pane = chat(pg)
    local = pg.locator(".checkLocalNote")
    await pg.click("#contextTask")
    await local.locator("summary").click()
    await expect(local.locator("textarea")).to_have_value("my local observations")
    await local.get_by_role("button", name="Clear local note").press("Enter")
    await local.locator(".confirmation .primary").press("Enter")
    await expect(local).to_have_count(0)
    await expect(pg.locator(".checkReviewRange")).to_be_focused()
    await pg.locator("#taskClose").press("Enter")
    await pane.locator(".agentSummarize").press("Enter")
    await results.select_option(run)
    await expect(note).to_have_value("")
    await note.fill("my local observations")
    await pg.keyboard.press("Escape")
    await expect(summary).to_have_count(0)
    requests = []

    async def interrupt(route):
        if route.request.method == "POST":
            body = route.request.post_data_json
            if body["action"] in ("summarize_checked", "lookup_summary"):
                requests.append(body)
                if len(requests) == 1:
                    return await route.fulfill(status=409, json={"error": "stale"})
                if len(requests) < 4:
                    assert (await route.fetch()).ok
                    return await route.abort()
        await route.continue_()

    await pg.route("**/api/ade/*/agents", interrupt)
    for attempt in range(2):
        await pane.locator(".agentSummarize").press("Enter")
        await expect(results).to_have_value("")
        await expect(results.locator("option").last).to_contain_text("Local note")
        await results.select_option(run)
        await expect(note).to_have_value("my local observations")
        await expect(summary.locator(".agentSummaryStart")).to_be_enabled()
        await summary.locator(".agentSummaryStart").press("Enter")
        await expect(summary).to_have_count(0)
        if not attempt:
            await expect(pane.locator(".agentSummarize")).to_be_enabled()
            assert (await turns(host))["Author"] == 0
    await expect(pane.locator("[data-kind=agent]")).to_contain_text(
        "my local observations"
    )
    await expect(pane.locator(".agentInput")).to_be_editable()
    await expect(pane.locator(".agentInput")).to_have_value("Still drafting")
    await pg.click("#contextTask")
    await local.locator("summary").click()
    await expect(local.locator("textarea")).to_have_value("my local observations")
    await local.locator(".checkFindSummary").click()
    await expect(local).to_have_count(0)
    assert len(requests) == 4
    assert requests[1]["key"] != requests[0]["key"]
    assert requests[2] == requests[3] == dict(requests[1], action="lookup_summary")
    assert (await turns(host))["Author"] == 1


async def main():
    errors = []
    echo = echo_profiles()["Echo"]
    async with (
        async_playwright() as p,
        await p.chromium.launch(env=browser_env()) as browser,
    ):
        for scenario in (verify, recover, note_recovery):
            async with (
                web_ade(dict.fromkeys(ROLES, echo)) as (root, _),
                await browser.new_page(viewport={"width": 1280, "height": 800}) as pg,
            ):
                pg.set_default_timeout(7500)
                pg.on("pageerror", errors.append)
                await scenario(pg, root)
    assert not errors, errors


if __name__ == "__main__":
    asyncio.run(main())
