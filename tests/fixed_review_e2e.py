"""Review the same pair of commits in separate task checkouts with fake ACP."""

import asyncio
from pathlib import Path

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


async def setup(pg, root):
    source = root / "sample repo"
    await asyncio.to_thread(repository, source)
    await sign_in(pg, "en")
    author = await checkout(pg, "Author", source)
    work = Path(author["cwd"])
    (work / "app.py").write_text("value = 3\n")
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


async def lose_acknowledgement(pg, worker, *, lose_lookup=False):
    requests = []

    async def interrupt(route):
        if route.request.method == "POST":
            data = route.request.post_data_json
            if data["action"] in ("request_review", "lookup_review"):
                requests.append(data)
                if data["target"] == worker:
                    if data["action"] == "request_review":
                        assert (await route.fetch()).ok
                        return await route.abort()
                    if lose_lookup:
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


async def review(pg, root):
    author, reviewers, head = await setup(pg, root)
    host = Endpoint.from_config({"socket": str(root / "host.sock")})
    work = Path(author["cwd"])
    question = "How does the new default affect existing users?"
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
    await retired.locator(".agentPeer").click()
    await pane.locator(".agentEnd").click()
    await pg.locator(".confirmation .danger").click()
    await expect(pane.locator(".agentEnd")).to_have_text("Delete conversation")
    git(work, "worktree", "remove", reviewers[0]["cwd"])
    assert not Path(reviewers[0]["cwd"]).exists()
    lead = pg.locator(".agentRow").filter(has_text="Author")
    await lead.click()
    file = work / "app.py"
    file.write_text("value = 4\n")
    git(work, "commit", "-qam", "Advance author HEAD")
    file.write_text("value = 5\n")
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
    await summary.locator("input").last.check()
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
    await pane.locator(".agentSend").click()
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
    await expect(pane.locator(".agentError")).to_contain_text("unconfirmed")
    await expect(pane.locator("[data-kind=report]")).to_have_count(2)
    check_receipts(calls, reviewers)
    host = Endpoint.from_config({"socket": str(root / "host.sock")})
    assert await turns(host) == {"Author": 0, "Logic": 1, "Regression": 1}


async def main():
    errors = []
    echo = echo_profiles()["Echo"]
    async with (
        async_playwright() as p,
        await p.chromium.launch(env=browser_env()) as browser,
    ):
        for exercise in (review, uncertain):
            async with (
                web_ade(dict.fromkeys(ROLES, echo)) as (root, _),
                await browser.new_page(viewport={"width": 1440, "height": 880}) as pg,
            ):
                pg.set_default_timeout(7500)
                pg.on("pageerror", errors.append)
                await exercise(pg, root)
    assert not errors, errors


if __name__ == "__main__":
    asyncio.run(main())
