"""Follow a finding in the original patch without trusting the report as a path."""

import asyncio
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

from playwright.async_api import async_playwright, expect

from ade.endpoint import Endpoint
from tests.ade_fixture import echo_profiles, web_ade
from tests.ade_targets_e2e import delayed
from tests.agents_e2e import chat, send
from tests.fixed_review_e2e import ROLES, retire, setup, turns
from tests.quote_return_e2e import advance
from tests.ui import browser_env, tab_buttons


async def review(pg, root):
    author, reviewers, head = await setup(pg, root, new_text="# proposed\nvalue = 1\n")
    pane = chat(pg)
    await pane.locator(".agentMode").select_option("fixed_review")
    cited = ["app.py:1", "app.py#L1-L2", "missing.py:8", "app.py:77"]
    question = (
        "Check `app.py:1` and app.py#L1-L2. See missing.py:8 or app.py:77\n"
        "Skip ../app.py:1 /other/app.py:1 /etc/passwd:2 https://example.org/app.py:3 "
        ".git/config:1 app.py:0 app.py:8-4 <img src=x>"
    )
    await send(pg, question)
    dialog = pg.locator("dialog.agentFixedReview")
    for choice in await dialog.locator(".fixedPeer input").all():
        await choice.check()
    await dialog.locator(".fixedPreview").click()

    reads = []

    def observed(request):
        url = urlsplit(request.url)
        if "/files/" in url.path and "head=" in url.query:
            reads.append((url.path, dict(parse_qsl(url.query))))

    pg.on("request", observed)
    await dialog.locator(".fixedConfirm").click()
    reports = pane.locator("[data-kind=report]")
    await expect(reports).to_have_count(2)
    await expect(pane.locator(".reportLocation")).to_have_text(cited * 2)
    await expect(pane.locator(".agentReportBody img")).to_have_count(0)
    body = reports.last.locator(".agentReportBody")
    assert (await body.text_content()).endswith(question)
    name = await reports.last.locator(".agentPeer").inner_text()
    worker = dict(zip(ROLES[1:], reviewers, strict=True))[name.strip()]
    await retire(pg, reports.last, Path(author["cwd"]), worker)
    await pane.locator("textarea").fill("Keep this reply")
    assert reads == []

    links = reports.last.locator(".reportLocation")
    look = pg.locator(".quickLook")
    line = look.locator(".reportLine")
    diff = "**/api/studio/files/git-diff?**"
    # No late patch can replace the outcome for the next location. A path
    # absent from the list cannot be used for a file or patch request.
    async with delayed(pg, diff) as held:
        await links.nth(1).press("Enter")
        await asyncio.wait_for(held.wait(), timeout=5)
        await pg.keyboard.press("ArrowDown")
        await expect(look).to_contain_text("not listed")
    query = {"path": author["cwd"], "base": author["base"], "head": head}
    status = ("/api/studio/files/git-status", query)
    assert reads == [
        status,
        ("/api/studio/files/git-diff", dict(query, file="app.py")),
        status,
    ]
    await expect(look.locator(".quickOpen")).to_be_disabled()
    add = look.locator(".quickDraft")
    await expect(add).to_be_disabled()
    await pg.keyboard.press("ArrowDown")
    await expect(look).to_contain_text("outside this patch")
    await expect(line).to_have_count(0)
    await pg.keyboard.press("Escape")
    await expect(links.last).to_be_focused()

    async def stale(route):
        response = await route.fetch()
        data = await response.json()
        data.pop("head")
        await route.fulfill(response=response, json=data)

    await pg.route(diff, stale, times=1)
    await links.first.click()
    await expect(look).to_contain_text("source changed")
    await expect(look.locator(".quickOpen")).to_be_disabled()
    await look.locator(".referenceRefresh").click()
    await expect(line).to_have_text("+# proposed")
    await pg.keyboard.press("ArrowDown")
    await expect(line).to_have_text(["+# proposed", "value = 1"])
    base = look.locator(".reportSides [data-side=before]")
    await expect(base).to_be_disabled()
    await pg.keyboard.press("ArrowUp")
    await base.click()
    await expect(line).to_have_text("value = 1")
    # An insertion moved the old first line to line two on the reviewed side.
    assert await line.evaluate("e => getComputedStyle(e,'::before').content") == '"1"'
    await look.locator(".quickOpen").press("Enter")
    patch = pg.locator("article.focused .resourcePatch")
    await expect(patch.locator(".reportLine")).to_have_text("value = 1")
    await expect(patch).not_to_contain_text("value = 4")
    await expect(patch).not_to_contain_text("value = 5")
    await tab_buttons(pg).nth(1).click()
    await pg.click("#paneBack")
    await expect(patch.locator(".reportLine")).to_have_text("value = 1")
    await pg.locator(".resourceReport").click()
    await expect(reports.last).to_be_focused()

    # Reuse the comparison, but return to the exact report that opened it.
    await reports.first.locator(".reportLocation").first.click()
    await expect(line).to_have_text("+# proposed")
    await pg.keyboard.press("Enter")
    await expect(patch.locator(".reportLine")).to_have_text("+# proposed")
    await expect(pg.locator(".resourceRange")).to_have_count(1)
    await pg.locator(".resourceReport").press("Enter")
    await expect(reports.first).to_be_focused()
    await expect(pane.locator(".agentReview")).to_have_count(2)
    await expect(pane.locator("textarea")).to_have_value("Keep this reply")
    host = Endpoint.from_config({"socket": str(root / "host.sock")})
    assert await turns(host) == {"Author": 0, "Logic": 1, "Regression": 1}

    # Bring a verified location back to this author without copying any
    # report prose or code. Keep the original draft and delivery mode.
    field = pane.locator(".agentInput")
    mode = pane.locator(".agentMode")
    await mode.select_option("request_report")
    await links.first.click()
    await expect(line).to_have_count(1)
    await expect(add).to_be_disabled()
    await pg.keyboard.press("Escape")
    await expect(mode).to_have_value("request_report")
    await mode.select_option("prompt")
    await links.first.click()
    await base.click()
    await add.press("Enter")
    text = f"Keep this reply\napp.py:1 (Base {author['base']})\n"
    await expect(field).to_have_value(text)
    await expect(field).to_be_focused()
    assert await field.evaluate("e => e.selectionStart === e.value.length")
    await expect(pane.locator(".quoteSource")).to_contain_text(name.strip())
    await links.nth(1).click()
    await expect(add).to_be_enabled()
    await add.click()
    text += f"\napp.py:1-2 (Reviewed {head})\n"
    await expect(field).to_have_value(text)
    assert (await turns(host))["Author"] == 0

    # A second client advances this conversation while the preview is open.
    # No stale append, and pressing Enter on the existing draft asks first.
    await links.first.click()
    await expect(add).to_be_enabled()
    await advance(pg, host, author["target"]["block_id"], 0)
    await expect(add).to_be_disabled()
    await pg.keyboard.press("Escape")
    await expect(field).to_have_value(text)
    await field.press("Enter")
    confirm = pg.locator(".quoteReview")
    await expect(confirm).to_contain_text("new messages")
    assert (await turns(host))["Author"] == 1
    await pg.keyboard.press("Escape")
    await expect(field).to_be_focused()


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
