"""Inspect a recorded review after the execution host has lost its agents."""

import asyncio
import re
import tempfile
from contextlib import AsyncExitStack
from pathlib import Path

from playwright.async_api import async_playwright, expect

from tests.ade_fixture import ade_registry, echo_profiles, host_at
from tests.ade_targets_e2e import delayed
from tests.agents_e2e import chat
from tests.fixed_review_e2e import ROLES, setup
from tests.git_fixture import git, repository
from tests.hc_fixture import isolated_hc
from tests.isolated import workspace
from tests.review_checks_e2e import reports
from tests.ui import browser_env, pane_action

NOTE = "The original check printed 3"


async def record(pg, root):
    author, reviewers, head = await setup(pg, root)
    work = Path(author["cwd"])
    summary = await reports(pg, reviewers[:1])
    app = work / "app.py"
    app.write_text("value = 4\n")
    git(work, "commit", "-qam", "Advance beyond the reviewed commit")
    app.write_text("value = 5\n")

    await summary.locator(".reviewVerify").press("Enter")
    form = pg.locator("dialog.reviewRun")
    await form.locator(".reviewLocation").select_option("new")
    checkout = Path(await form.locator(".reviewPath").text_content())
    await form.locator(".reviewCommand").fill("cat app.py; exit 17")
    await expect(form.locator(".reviewStart")).to_be_enabled()
    await form.locator(".reviewStart").press("Enter")
    results = summary.locator(".reviewResults")
    await results.select_option(index=1)
    run = await results.input_value()
    await expect(summary.locator(".reviewNow")).to_contain_text("Clean")
    await summary.locator(".reviewNote").fill(NOTE)
    await pg.keyboard.press("Escape")
    await expect(summary).to_have_count(0)
    (checkout / "app.py").write_text("value = 9\n")
    return run, work, checkout, author["base"], head


async def inspect(pg, run, work, checkout, base, head):
    await expect(chat(pg).locator(".agentMeta strong")).to_have_text(
        "This conversation was removed.", timeout=20000
    )
    await pg.click("#tasksOpen")
    check = pg.locator(f'.checkResult[data-run="{run}"]')
    review = check.locator(".checkReview")
    await review.locator(".checkInspect").press("Enter")
    status = review.locator(".checkObservation")
    await expect(status).to_contain_text("uncommitted")
    await expect(review.locator(".checkInspect")).to_be_focused()
    await expect(review.locator(".checkRequester")).to_have_count(0)
    await check.locator(".checkPeek").press("Enter")
    await expect(check.locator(".taskOutput pre")).to_contain_text("value = 3")
    await review.locator(".checkLocalNote summary").press("Enter")
    note = review.locator(".checkLocalNote textarea")
    await expect(note).to_have_value(NOTE)
    await expect(note).to_have_js_property("readOnly", True)
    await note.press("Control+a")
    assert await note.evaluate("e => e.selectionEnd - e.selectionStart") == len(NOTE)

    # A slow inspection must not open a new split after the user has left.
    async with delayed(pg, "**/api/tasks/*/checks") as waiting:
        await review.locator(".checkDiff").press("Enter")
        await asyncio.wait_for(waiting.wait(), 5)
        await pg.click("#taskClose")
        await expect(pg.locator("#taskBoard")).to_be_hidden()
    await expect(pg.locator('.checkReview[aria-busy="true"]')).to_have_count(0)
    await expect(pg.locator(".resourceBody[data-kind=changes]")).to_have_count(0)
    await pg.click("#tasksOpen")

    async def open_view(button, kind, path):
        await review.locator(button).press("Enter")
        pane = pg.locator(f'article.focused .resourceBody[data-kind="{kind}"]')
        location = pane.locator(".resourcePath")
        await expect(location).to_have_attribute("title", str(path))
        return pane

    async def compare(path):
        pane = await open_view(".checkDiff", "changes", path)
        async with pg.expect_response("**/api/studio/files/git-diff?**") as response:
            await pane.locator(".resourceEntry").filter(has_text="app.py").click()
        patch = await (await response.value).json()
        assert (patch["root"], patch["base"], patch["head"]) == (str(path), base, head)
        diff = pane.get_by_role("region", name="File diff")
        await expect(diff).to_contain_text("-value = 1")
        await expect(diff).to_contain_text("+value = 3")
        await expect(diff).not_to_contain_text(re.compile("value = [459]"))
        await pane_action(pg, "Close view")
        await pg.click("#tasksOpen")

    # The same commits remain available in the detached verification worktree.
    await compare(work)
    moved = work.with_name("retired-author")
    git(checkout, "worktree", "move", str(work), str(moved))
    await compare(checkout)

    # A replacement repository at the recorded path must not open in Files.
    await open_view(".checkFiles", "files", checkout)
    await pane_action(pg, "Close view")
    await pg.click("#tasksOpen")
    git(moved, "worktree", "move", str(checkout), str(work.with_name("old-check")))
    await asyncio.to_thread(repository, checkout)
    await review.locator(".checkFiles").press("Enter")
    await expect(status).to_contain_text("unavailable in the check folder")
    await expect(review).to_be_visible()
    await expect(pg.locator(".resourceBody[data-kind=files]")).to_have_count(0)


async def run(root):
    errors = []
    profiles = dict.fromkeys(ROLES, echo_profiles()["Echo"])
    async with isolated_hc() as hc, AsyncExitStack() as host:

        async def restart():
            await host.aclose()
            return await host.enter_async_context(host_at(root, hc, profiles))

        socket = await restart()
        async with (
            workspace(ade_registry(root, socket)),
            async_playwright() as p,
            await p.chromium.launch(env=browser_env()) as browser,
            await browser.new_page(viewport={"width": 1280, "height": 800}) as pg,
        ):
            pg.on("pageerror", errors.append)
            pg.set_default_timeout(7500)
            saved = await record(pg, root)
            await restart()
            await inspect(pg, *saved)
    assert not errors, errors


async def main():
    with tempfile.TemporaryDirectory(prefix="ade-review-record-", dir="/tmp") as tmp:
        await run(Path(tmp))


if __name__ == "__main__":
    asyncio.run(main())
