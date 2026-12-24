"""Review the same pair of commits in separate task checkouts with fake ACP."""

import asyncio
from pathlib import Path
from uuid import uuid4

from playwright.async_api import async_playwright, expect

from ade.endpoint import Endpoint
from tests.ade_fixture import echo_profiles, web_ade
from tests.agents_e2e import chat, send
from tests.git_fixture import git, repository
from tests.task_agent_e2e import new_task, unsent
from tests.ui import browser_env, sign_in

GOAL = "Prepare the new default"
ROLES = ("Author", "Logic", "Regression")


async def checkout(pg, role, source):
    if role == "Author":
        await new_task(pg, GOAL)
    else:
        await pg.click("#contextTask")
        await pg.click(".taskStart")
    await pg.select_option("#taskProgram", "acp:" + role)
    await pg.fill("#taskCwd", str(source))
    await pg.check("#taskIsolate")
    await pg.click("#taskInspect")
    await pg.click("#taskSave")
    await unsent(pg, role, GOAL)
    return await pg.evaluate("taskStore.all()[0].launches.at(-1)")


async def setup(pg, root, *, new_text="value = 3\n"):
    source = root / "sample repo"
    await asyncio.to_thread(repository, source)
    await sign_in(pg, "en")
    author = await checkout(pg, "Author", source)
    work = Path(author["cwd"])
    (work / "app.py").write_text(new_text)
    git(work, "commit", "-qam", "Change the default")
    head = git(work, "rev-parse", "HEAD")
    reviewers = [await checkout(pg, role, work) for role in ROLES[1:]]
    assert all(reviewer["base"] == head for reviewer in reviewers)
    assert len({row["cwd"] for row in [author, *reviewers]}) == 3
    await pg.click("#contextTask")
    await pg.locator(".taskTerminal .primary").first.click()
    await unsent(pg, "Author", GOAL)
    return author, reviewers, head


async def turns(host):
    return {a["name"]: a["turn"] for a in (await host.request("agents"))["agents"]}


async def lose_acknowledgement(pg, worker, *others, lose_lookup=False):
    requests = []
    workers = {worker, *others}
    drop = workers.copy() if lose_lookup else set()

    async def interrupt(route):
        if route.request.method == "POST":
            data = route.request.post_data_json
            if data["action"] in ("request_review", "lookup_review"):
                requests.append(data)
                if data["target"] in workers:
                    if data["action"] == "request_review":
                        assert (await route.fetch()).ok
                        return await route.abort()
                    if data["target"] in drop:
                        drop.remove(data["target"])
                        return await route.abort()
        await route.continue_()

    await pg.route("**/api/ade/*/agents", interrupt)
    return requests


def check_receipts(requests, reviewers):
    sent = [r for r in requests if r["action"] == "request_review"]
    assert len(sent) == len(reviewers)
    for row in reviewers:
        worker = row["target"]["block_id"]
        original = next(r for r in sent if r["target"] == worker)
        attempts = [r for r in requests if r["target"] == worker]
        if row == reviewers[0]:
            assert attempts == [original, dict(original, action="lookup_review")]
        else:
            assert attempts == [original]


async def retire(pg, report, work, reviewer):
    pane = chat(pg)
    await report.locator(".agentPeer").click()
    await pane.locator(".agentEnd").click()
    await pg.locator(".confirmation .danger").click()
    await expect(pane.locator(".agentEnd")).to_have_text("Delete conversation")
    git(work, "worktree", "remove", reviewer["cwd"])
    assert not Path(reviewer["cwd"]).exists()
    lead = pg.locator(".agentRow").filter(has_text="Author")
    await lead.click()
    file = work / "app.py"
    file.write_text("value = 4\n")
    git(work, "commit", "-qam", "Advance author HEAD")
    file.write_text("value = 5\n")
    return lead


async def review(pg, root):
    author, reviewers, head = await setup(pg, root)
    host = Endpoint.from_config({"socket": str(root / "host.sock")})
    work = Path(author["cwd"])
    question = (
        "How does the new default affect existing users? Check the upgrade path "
        "from a previous release with a locally configured default.\n\n"
        "Explain any difference for users installing the application for the first time."
    )
    pane = chat(pg)
    await pane.locator(".agentMode").select_option("fixed_review")
    await send(pg, question)
    dialog = pg.locator("dialog.agentFixedReview")
    for reviewer in reviewers:
        key = reviewer["target"]["block_id"]
        await dialog.locator(f'.fixedPeer input[value="{key}"]').check()
    preview = dialog.locator(".fixedPreview")
    confirm = dialog.locator(".fixedConfirm")
    message = dialog.locator(".fixedPrompt")
    await preview.press("Enter")
    await expect(message).to_be_focused()
    await pg.keyboard.press("Enter")
    await expect(confirm).to_be_enabled()
    prompt = await message.text_content()
    assert author["base"] in prompt and head in prompt and prompt.endswith(question)
    assert await turns(host) == dict.fromkeys(ROLES, 0)

    # Both reviewers depend on this checkout. A failed check must not spend
    # either turn or leave a confirmation that can send without a new preview.
    scratch = work / "untracked"
    scratch.touch()
    await confirm.press("Enter")
    await expect(dialog.locator(".fixedStatus")).to_contain_text("uncommitted")
    await expect(confirm).to_be_hidden()
    await expect(preview).to_be_enabled()
    assert await turns(host) == dict.fromkeys(ROLES, 0)
    scratch.unlink()
    await preview.click()
    await expect(confirm).to_be_visible()
    await expect(message).to_have_text(prompt)
    calls = await lose_acknowledgement(pg, reviewers[0]["target"]["block_id"])
    await confirm.click()
    await expect(dialog).to_be_hidden()
    check_receipts(calls, reviewers)
    reports = pane.locator("[data-kind=report]")
    await expect(reports).to_have_count(2)
    for report in await reports.all():
        await expect(report).to_contain_text("Echo: " + prompt)
        await expect(report.locator(".fixedSource")).to_have_text(
            f"Author worktree · Studio · {work}"
        )
        await expect(report.locator(".fixedRange")).to_have_attribute(
            "title", f"{author['base']} → {head}"
        )
    assert await turns(host) == {"Author": 0, "Logic": 1, "Regression": 1}

    # Free one reviewer's checkout, then advance the author past the review.
    retired = reports.filter(has_text="Logic")
    lead = await retire(pg, retired, work, reviewers[0])
    await retired.locator(".agentCommittedChanges").press("Enter")
    entries = pg.locator("article.focused .resourceEntry")
    async with pg.expect_response("**/api/studio/files/git-diff?**") as pending:
        await entries.filter(has_text="app.py").click()
    patch = await (await pending.value).json()
    assert patch["root"] == author["cwd"]
    assert patch["base"] == author["base"] and patch["head"] == head
    diff = pg.get_by_role("region", name="File diff")
    await expect(diff).to_contain_text("-value = 1")
    await expect(diff).to_contain_text("+value = 3")
    await expect(diff).not_to_contain_text("value = 4")
    await expect(diff).not_to_contain_text("value = 5")

    # The other action still opens the worker's current changes since H.
    await lead.click()
    (Path(reviewers[1]["cwd"]) / "app.py").write_text("value = 6\n")
    await reports.filter(has_text="Regression").locator(".agentChanges").click()
    await expect(pg.locator("article.focused .resourceBase")).to_have_attribute(
        "title", head
    )
    await entries.filter(has_text="app.py").click()
    live = pg.locator("article.focused .resourcePatch")
    await expect(live).to_contain_text("-value = 3")
    await expect(live).to_contain_text("+value = 6")
    await lead.click()
    await reports.first.locator(".agentSummarize").click()
    summary = pg.locator(".agentSummaryDialog")
    choices = summary.locator(".agentReportChoices")
    rows = choices.locator("section")
    await expect(rows.first.locator("input")).to_be_focused()
    for role in ROLES[1:]:
        preview = rows.locator("label").filter(has_text=role)
        await expect(preview.locator(".fixedRange")).to_have_text(
            f"{author['base'][:10]} → {head[:10]}"
        )
        await expect(preview.locator(".agentReportQuestion")).to_have_text(question)
        await expect(preview.locator(".agentReportReply")).to_have_text(
            "Echo: " + prompt
        )
    assert await choices.evaluate(
        "el => el.scrollWidth <= el.clientWidth && el.scrollHeight <= el.clientHeight"
    )
    await rows.first.locator("summary").press("Enter")
    original = rows.first.locator("details > div")
    assert await original.all_text_contents() == [prompt, "Echo: " + prompt]
    await rows.first.locator("summary").press("Enter")
    await rows.last.locator("input").press("Space")
    await summary.locator(".agentSummaryStart").press("Enter")
    await expect(pane.locator("[data-kind=agent]")).to_contain_text(
        "Echo: Summarize these delegated results"
    )
    assert await turns(host) == dict.fromkeys(ROLES, 1)


async def uncertain(pg, root):
    author, reviewers, _ = await setup(pg, root)
    pane = chat(pg)
    question = "Compare behavior before and after the commit."
    await pane.locator(".agentMode").select_option("fixed_review")
    await send(pg, question)
    dialog = pg.locator(".agentFixedReview")
    await dialog.locator(".fixedCreate").click()
    await expect(pg.locator("#taskIsolate")).to_be_checked()
    await expect(pg.locator("#taskCwd")).to_have_value(author["cwd"])
    await expect(pg.locator("#taskProgram")).to_have_value("")
    await pg.keyboard.press("Escape")
    await expect(pane.locator("textarea")).to_have_value(question)
    await expect(dialog.locator(".fixedCreate")).to_be_focused()
    for reviewer in reviewers:
        key = reviewer["target"]["block_id"]
        await dialog.locator(f'.fixedPeer input[value="{key}"]').check()
    calls = await lose_acknowledgement(
        pg, reviewers[0]["target"]["block_id"], lose_lookup=True
    )
    await dialog.locator(".fixedPreview").click()
    await dialog.locator(".fixedConfirm").click()
    await expect(dialog.locator(".fixedStatus")).to_contain_text("unconfirmed")
    await expect(dialog.locator(".fixedConfirm")).to_be_hidden()
    await expect(dialog.locator(".fixedPreview")).to_be_hidden()
    await pg.keyboard.press("Escape")
    await expect(pane.locator("textarea")).to_have_value(question)
    notice = pane.locator(".deliveryNotice")
    await expect(notice).to_have_count(1)
    await expect(notice.locator("summary")).to_contain_text("Logic")
    await notice.locator("summary").click()
    await expect(notice).to_contain_text(reviewers[0]["cwd"])
    await expect(notice.locator("pre")).to_contain_text(question)
    await pane.locator("textarea").press("Enter")
    await expect(pane.locator(".agentSend")).to_be_disabled()
    await expect(dialog).to_be_hidden()
    await expect(pane.locator("[data-kind=report]")).to_have_count(2)
    check_receipts(calls, reviewers)
    await pg.locator(".agentRow").filter(has_text="Regression").click()
    await expect(notice).to_have_count(0)
    # Incoming reports and an unknown delivery share one attention entry.
    alert = pg.locator(".attentionRow")
    await expect(alert).to_have_count(1)
    await expect(alert).to_contain_text("Delivery unconfirmed")
    await alert.click()
    await expect(notice.locator("summary")).to_be_focused()
    await notice.get_by_role("button", name="Check delivery").press("Enter")
    await expect(notice).to_have_count(0)
    await expect(alert).to_contain_text("Report ready")
    await expect(pane.locator("textarea")).to_have_value("")
    await expect(pane.locator(".agentMode")).to_have_value("prompt")
    assert len(calls) == 4 and calls[-1] in calls[:-1]
    host = Endpoint.from_config({"socket": str(root / "host.sock")})
    assert await turns(host) == {"Author": 0, "Logic": 1, "Regression": 1}

    # Resolve two uncertain recipients independently. A manual dismissal does
    # not prove delivery, even if the other receipt eventually arrives.
    await pane.locator(".agentMode").select_option("fixed_review")
    await send(pg, question)
    workers = [r["target"]["block_id"] for r in reviewers]
    for worker in workers:
        await dialog.locator(f'.fixedPeer input[value="{worker}"]').check()
    calls = await lose_acknowledgement(pg, *workers, lose_lookup=True)
    await dialog.locator(".fixedPreview").click()
    await dialog.locator(".fixedConfirm").click()
    await expect(dialog.locator(".fixedStatus")).to_contain_text("unconfirmed")
    await pg.keyboard.press("Escape")
    await expect(notice).to_have_count(2)
    await notice.filter(has_text="Logic").get_by_text("I’ve checked").click()
    await expect(notice).to_have_count(1)
    await expect(pane.locator(".agentSend")).to_be_disabled()
    await notice.get_by_role("button", name="Check delivery").click()
    await expect(notice).to_have_count(0)
    await expect(pane.locator("textarea")).to_have_value(question)
    assert len(calls) == 5 and calls[-1]["target"] == workers[1]
    assert calls[-1] in calls[:-1]
    assert await turns(host) == {"Author": 0, "Logic": 2, "Regression": 2}


async def namesakes(pg, root):
    _, reviewers, _ = await setup(pg, root)
    host = Endpoint.from_config({"socket": str(root / "host.sock")})
    first = reviewers[0]["target"]["block_id"]
    cwd = reviewers[0]["cwd"]
    pane = chat(pg)
    mode = pane.locator(".agentMode")
    choose = pane.locator(".agentChoose")
    await mode.select_option("request_report")
    await choose.select_option(label=f"Logic · {cwd}")
    # A second client starts a namesake while the first recipient is selected.
    duplicate = await host.request(
        "agents",
        {
            "action": "create",
            "key": str(uuid4()),
            "name": "Logic",
            "profile": "Logic",
            "cwd": cwd,
        },
    )
    second = duplicate["id"]
    await expect(pane.locator(".agentRecipient")).to_contain_text(first[:8])
    await expect(choose).to_have_value(first)
    for key in (first, second):
        await expect(choose.locator(f'option[value="{key}"]')).to_contain_text(key[:8])
        await expect(
            pg.locator(".agentRow bdi").filter(has_text=key[:8])
        ).to_be_visible()
    await pg.click("#byWorkspace")
    for key in (first, second):
        await expect(
            pg.locator(".workspaceSession b").filter(has_text=key[:8])
        ).to_be_visible()
    await pg.click("#byHost")
    await expect(pg.locator(".agentRow bdi").filter(has_text="Author")).to_have_text(
        "Author"
    )
    assert (
        await pg.evaluate("agents.targets().filter(t => t.label === 'Logic').length")
        == 2
    )

    await mode.select_option("fixed_review")
    await send(pg, "Check compatibility")
    dialog = pg.locator(".agentFixedReview")
    for key in (first, second):
        peer = dialog.locator(f'.fixedPeer:has(input[value="{key}"])')
        await expect(peer).to_contain_text(key[:8])
        await peer.locator("input").check()
    await expect(dialog.locator(".fixedPreview")).to_be_disabled()
    await dialog.locator(f'.fixedPeer input[value="{first}"]').uncheck()
    await dialog.locator(".fixedPreview").click()
    await expect(dialog.locator(".fixedConfirm")).to_be_visible()
    await expect(dialog.locator(".fixedPeer:visible")).to_contain_text(second[:8])
    await dialog.locator(".fixedConfirm").press("Enter")
    reports = pane.locator("[data-kind=report] .agentPeer")
    await expect(reports).to_contain_text(second[:8])
    counts = {a["id"]: a["turn"] for a in (await host.request("agents"))["agents"]}
    assert counts[first] == 0 and counts[second] == 1

    # Only the first namesake is a destination on this task.
    await pane.locator(".agentQuote").click()
    handoff = pg.locator(".agentHandoff")
    await expect(handoff.locator(".handoffOrigin")).to_contain_text(second[:8])
    option = handoff.locator("option").filter(has_text=first[:8])
    await expect(option).to_contain_text(cwd)
    await pg.keyboard.press("Escape")

    await mode.select_option("request_report")
    await choose.select_option(first)
    await send(pg, "Independent assessment")
    await expect(reports).to_have_count(2)
    await pane.locator(".agentSummarize").last.click()
    summary = pg.locator(".agentSummaryDialog")
    previews = summary.locator(".agentReportPreview")
    await expect(previews.first).to_contain_text(second[:8])
    await expect(previews.last).to_contain_text(first[:8])
    await expect(previews.last.locator(".fixedRange")).to_have_count(0)
    await expect(previews.last.locator(".agentReportQuestion")).to_have_text(
        "Independent assessment"
    )
    await expect(previews.last.locator(".agentReportReply")).to_have_text(
        "Echo: Independent assessment"
    )
    await expect(summary.locator(".agentSummaryNames")).to_contain_text(first[:8])
    await summary.locator("input").first.check()
    await expect(summary.locator(".agentSummaryNames")).to_contain_text(second[:8])
    await pg.keyboard.press("Escape")
    for count, action, key, text in (
        (3, "grant", first, "delegate Check coverage"),
        (4, "delegate", second, "Check again"),
    ):
        await mode.select_option(action)
        await choose.select_option(key)
        await expect(choose.locator("option:checked")).to_contain_text(key[:8])
        await send(pg, text)
        await expect(reports).to_have_count(count)
        await expect(reports.last).to_contain_text(key[:8])
        await expect(pane.locator(".agentMeta")).to_have_attribute("data-state", "idle")
    await reports.last.press("Enter")
    await expect(pane.locator(".agentMeta")).to_contain_text(second[:8])
    await expect(pane.locator("[data-kind=delegate]").last).to_contain_text(
        "Check again"
    )


async def main():
    errors = []
    echo = echo_profiles()["Echo"]
    async with (
        async_playwright() as p,
        await p.chromium.launch(env=browser_env()) as browser,
    ):
        for exercise in (review, uncertain, namesakes):
            async with (
                web_ade(dict.fromkeys(ROLES, echo)) as (root, _),
                await browser.new_page(viewport={"width": 1280, "height": 800}) as pg,
            ):
                pg.set_default_timeout(7500)
                pg.on("pageerror", errors.append)
                await exercise(pg, root)
    assert not errors, errors


if __name__ == "__main__":
    asyncio.run(main())
