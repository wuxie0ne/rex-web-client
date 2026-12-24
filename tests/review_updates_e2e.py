"""Inspect committed fixes and request one more review without resending a draft."""

import asyncio
from pathlib import Path

from playwright.async_api import async_playwright, expect

from ade.endpoint import Endpoint
from tests.ade_fixture import echo_profiles, web_ade
from tests.agents_e2e import chat, send
from tests.fixed_review_e2e import (
    ROLES,
    check_receipts,
    lose_acknowledgement,
    setup,
    turns,
)
from tests.git_fixture import git
from tests.ui import browser_env, delayed


async def reports(host, author):
    data = await host.request("agents", id=author["target"]["block_id"])
    return [m for m in data["detail"]["messages"] if m["kind"] == "report"]


async def review(pg, root):
    author, reviewers, head = await setup(pg, root)
    host = Endpoint.from_config({"socket": str(root / "host.sock")})
    base, work = author["base"], Path(author["cwd"])
    worker = reviewers[0]["target"]["block_id"]
    pane = chat(pg)
    await pane.locator(".agentMode").select_option("fixed_review")
    original = "Which users depend on the old default?"
    await send(pg, original)
    dialog = pg.locator("dialog.agentFixedReview")
    for reviewer in reviewers:
        key = reviewer["target"]["block_id"]
        await dialog.locator(f'.fixedPeer input[value="{key}"]').check()
    preview = dialog.locator(".fixedPreview")
    confirm = dialog.locator(".fixedConfirm")
    await preview.click()
    await confirm.click()
    rows = pane.locator("[data-kind=report]")
    await expect(rows).to_have_count(2)
    logic = rows.filter(has_text="Logic")
    await logic.locator(".agentReview").click()
    await expect(logic.locator(".agentReview")).to_have_count(0)
    before = await reports(host, author)
    previous = next(r for r in before if r["peer"] == worker)
    draft = "Still drafting a separate idea"
    field = pane.locator(".agentInput")
    await field.fill(draft)

    # The reviewed report remains usable even before the first follow-up commit.
    compare = logic.locator(".agentUpdates")
    await compare.press("Enter")
    updates = pg.locator("dialog.agentUpdatesDialog")
    await expect(updates.locator(".updatesNote")).to_contain_text(
        "still at the reviewed commit"
    )
    patch = updates.locator(".resourcePatch")
    await expect(patch).to_have_count(0)
    request = updates.locator(".updatesRequest")
    await expect(request).to_be_hidden()
    await pg.keyboard.press("Escape")

    app = work / "app.py"
    app.write_text("value = 4\n")
    git(work, "commit", "-qam", "Fix the default")
    new = git(work, "rev-parse", "HEAD")
    app.write_text("value = 5\n")
    await compare.click()
    since = updates.locator(".updatesSince")
    full = updates.locator(".updatesAll")
    await expect(since).to_have_attribute("title", f"{head} → {new}")
    await expect(full).to_have_attribute("title", f"{base} → {new}")
    await expect(since).to_have_attribute("aria-pressed", "true")
    await expect(patch).to_contain_text("-value = 3")
    await expect(patch).to_contain_text("+value = 4")
    await expect(patch).not_to_contain_text("value = 5")
    await full.click()
    await expect(full).to_have_attribute("aria-pressed", "true")
    await expect(since).to_have_attribute("aria-pressed", "false")
    await expect(patch).to_contain_text("-value = 1")
    await expect(patch).to_contain_text("+value = 4")
    await expect(request).to_be_disabled()
    await since.click()
    await expect(patch).to_contain_text("-value = 3")
    await since.press("ArrowRight")
    await expect(full).to_be_focused()
    await expect(patch).to_contain_text("-value = 1")
    await full.press("ArrowLeft")
    await expect(patch).to_contain_text("-value = 3")
    await updates.locator(".updatesOriginal summary").click()
    await expect(updates.locator(".updatesOriginal div")).to_have_text(previous["text"])
    # A slow full patch cannot replace the selected range or its pinned pane.
    async with delayed(pg, f"**/api/studio/files/git-diff?**base={base}**") as held:
        await full.click()
        await asyncio.wait_for(held.wait(), timeout=5)
        await since.click()
        await expect(patch).to_contain_text("-value = 3")
    await expect(since).to_have_attribute("aria-pressed", "true")
    await expect(request).to_be_disabled()
    await updates.locator(".updatesOpen").click()
    active = pg.locator("article.focused")
    await expect(active.locator(".resourceRange")).to_have_attribute(
        "title", f"{head} → {new}"
    )
    await expect(active.locator(".resourcePatch")).to_contain_text("-value = 3")
    await expect(active.locator(".resourcePatch")).to_contain_text("+value = 4")
    await active.locator(".resourceReport").press("Enter")
    await expect(logic).to_be_focused()
    await expect(field).to_have_value(draft)
    initial = {"Author": 0, "Logic": 1, "Regression": 1}
    assert await turns(host) == initial
    assert await reports(host, author) == before

    # Only Logic is brought up to the new commit. The old report and author
    # draft must stay out of the outbound prompt unless explicitly included.
    app.write_text("value = 4\n")
    git(reviewers[0]["cwd"], "switch", "--detach", "-q", new)
    await compare.click()
    await request.click()
    question = dialog.locator(".fixedQuestion")
    await expect(question).to_have_value("")
    await dialog.locator(".fixedReuse").click()
    await expect(question).to_have_value(original)
    followup = "Does this fix preserve the upgrade path?"
    await question.fill(followup)
    await question.press("Escape")
    await compare.click()
    await request.click()
    await expect(question).to_have_value(followup)
    await dialog.locator(f'.fixedPeer input[value="{worker}"]').check()
    await preview.click()
    await expect(confirm).to_be_enabled()
    message = dialog.locator(".fixedPrompt")
    prompt = await message.text_content()
    assert f"Base: {head}\nHead: {new}" in prompt and prompt.endswith(followup)
    assert draft not in prompt and original not in prompt

    # Even a change of HEAD with identical files invalidates the preview.
    git(work, "commit", "--allow-empty", "-qm", "Move after preview")
    await confirm.click()
    await expect(confirm).to_be_hidden()
    await expect(dialog.locator(".fixedStatus")).to_contain_text("commit")
    await expect(question).to_have_value(followup)
    assert await turns(host) == initial
    git(work, "switch", "--detach", "-q", new)
    await preview.click()
    await expect(confirm).to_be_enabled()
    await expect(message).to_have_text(prompt)
    calls = await lose_acknowledgement(pg, worker)
    await confirm.click()
    await expect(dialog).to_be_hidden()
    check_receipts(calls, reviewers[:1])
    await expect(rows).to_have_count(3)
    await expect(rows.last.locator(".fixedRange")).to_have_attribute(
        "title", f"{head} → {new}"
    )
    await expect(rows.last).to_contain_text("Echo: " + prompt)
    await expect(field).to_have_value(draft)
    assert await turns(host) == {**initial, "Logic": 2}
    after = await reports(host, author)
    assert after[:2] == before
    assert after[2]["peer"] == worker
    assert after[2]["review"] == {
        **previous["review"],
        "base": head,
        "head": new,
        "followup": {"report": previous["id"], "start": base, "previous": head},
    }
    await rows.last.locator(".previousReport").press("Enter")
    await expect(rows.nth(before.index(previous))).to_be_focused()

    # Create a reviewer for the full change in place. A moved source must
    # fail before creating a checkout or starting another program.
    await rows.nth(before.index(previous)).locator(".agentUpdates").click()
    await full.click()
    await request.click()
    prompt = "Check the full migration."
    await question.fill(prompt)
    old = dialog.locator(f'.fixedPeer input[value="{worker}"]')
    await old.check()
    await dialog.locator(".fixedCreate").click()
    await expect(pg.locator("#taskHost")).to_be_disabled()
    await expect(pg.locator("#taskIsolate")).to_be_disabled()
    await expect(pg.locator("#taskCwd")).not_to_be_editable()
    await pg.select_option("#taskProgram", "acp:Logic")
    git(work, "commit", "--allow-empty", "-qm", "Move before checkout")
    await pg.click("#taskInspect")
    await expect(pg.locator("#taskError")).to_contain_text("Commit mismatch")
    await expect(pg.locator("#taskSave")).to_be_disabled()
    git(work, "switch", "--detach", "-q", new)
    await pg.click("#taskInspect")
    await expect(pg.locator("#taskEffect")).to_have_attribute(
        "title", f"{base} → {new}"
    )
    await pg.click("#taskSave")
    await expect(dialog.locator(".fixedNew")).to_contain_text(new[:10])
    launch = await pg.evaluate("taskStore.all()[0].launches.at(-1)")
    assert launch["source"] == str(work) and launch["base"] == new
    assert git(launch["cwd"], "rev-parse", "HEAD") == new
    key = launch["target"]["block_id"]
    fresh = dialog.locator(f'.fixedPeer input[value="{key}"]')
    await expect(fresh).to_be_focused()
    await expect(fresh).not_to_be_checked()
    await expect(old).to_be_checked()
    await expect(question).to_have_value(prompt)
    await expect(field).to_have_value(draft)
    await pg.keyboard.press("Space")
    await old.uncheck()
    await preview.click()
    await expect(message).to_contain_text(f"Base: {base}\nHead: {new}")
    await expect(message).to_contain_text(prompt)
    peers = (await host.request("agents"))["agents"]
    assert len(peers) == 4 and next(a for a in peers if a["id"] == key)["turn"] == 0
    assert await reports(host, author) == after
    calls = await lose_acknowledgement(pg, key, lose_lookup=True)
    await confirm.click()
    await expect(dialog.locator(".fixedStatus")).to_contain_text("unconfirmed")
    await pg.keyboard.press("Escape")
    await pane.get_by_role("button", name="Check delivery").press("Enter")
    await expect(pane.locator(".deliveryNotice")).to_have_count(0)
    assert len(calls) == 3 and calls[1] == calls[2]
    await expect(rows).to_have_count(4)
    assert (await reports(host, author))[-1]["peer"] == key
    await expect(field).to_have_value(draft)
    await rows.nth(before.index(previous)).locator(".agentUpdates").click()
    await full.click()
    await request.click()
    await expect(question).to_have_value("")
    await pg.keyboard.press("Escape")
    await expect(field).to_have_value(draft)


async def main():
    errors = []
    echo = echo_profiles()["Echo"]
    async with (
        async_playwright() as p,
        await p.chromium.launch(env=browser_env()) as browser,
        web_ade(dict.fromkeys(ROLES, echo)) as (root, _),
        await browser.new_page(viewport={"width": 1280, "height": 800}) as pg,
    ):
        pg.set_default_timeout(7500)
        pg.on("pageerror", errors.append)
        await review(pg, root)
    assert not errors, errors


if __name__ == "__main__":
    asyncio.run(main())
