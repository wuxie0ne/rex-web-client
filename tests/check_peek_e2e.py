"""Review a remote check from a live split without resizing or writing to it."""

import asyncio
import uuid

from playwright.async_api import async_playwright, expect

from ade.endpoint import Endpoint
from tests.ade_fixture import paired_ade
from tests.ade_targets_e2e import reviewer
from tests.agents_e2e import chat
from tests.git_fixture import repository
from tests.ui import (
    browser_env,
    delayed,
    draft,
    pane_action,
    part,
    ready,
    select_session,
    sign_in,
)


async def exercise(pg, root):
    host = Endpoint.from_config({"socket": str(root / "left" / "host.sock")})
    repo = root / "project"
    await asyncio.to_thread(repository, repo)
    result = await host.request(
        "terminals", {"action": "create", "key": str(uuid.uuid4()), "cwd": str(repo)}
    )
    sid = "term:" + result["id"]
    await sign_in(pg, "en")
    await select_session(pg, sid, host="studio")
    await pg.click("#splitX")
    build = root / "build"
    await reviewer(pg, "build", build)
    await pg.locator("article:not(.focused) .paneHost").click()
    await ready(pg, sid, False)
    await pane_action(pg, "Link to a new task")
    await pg.fill("#taskTitle", "Release")
    await pg.click("#taskMore summary")
    await pg.locator("#taskOthers label").filter(has_text="Reviewer").click()
    await pg.click("#taskSave")
    await pg.click(".newCheck")
    await pg.fill("#checkName", "Smoke")
    await pg.fill("#checkCommand", "echo once >> calls; echo LOG_ONLY; exit 17")
    boxes = pg.locator("#checkTargets input[type=checkbox]")
    await boxes.first.uncheck()
    await boxes.last.check()
    await expect(pg.locator("#checkTargets div > input").last).to_have_value(str(build))
    await pg.click("#checkRun")
    result = pg.locator(".checkResult")
    await expect(result).to_contain_text("Check failed · 17")
    run_id = await result.get_attribute("data-run")
    await pg.locator(".taskTerminal .primary").first.click()
    await ready(pg, sid, False)
    await part(pg, "draftOpen").click()
    await draft(pg).locator("textarea").fill("Terminal notes")
    await pg.keyboard.press("Escape")
    await pg.evaluate("""() => {
        window.sourcePane = active;
        window.stream = active.socket;
        window.sent = [];
        const send = stream.send.bind(stream);
        stream.send = data => {
          if (typeof data === 'string') sent.push(JSON.parse(data).type);
          send(data);
        };
    }""")
    peek = pg.locator(".checkSnapshot:popover-open")
    button = pg.locator("#contextCheck")
    await expect(button).to_have_attribute("aria-label", "View check result · Smoke")
    await button.press("Enter")
    await expect(peek).to_have_attribute("data-run", run_id)
    await expect(peek.locator("pre")).to_contain_text("LOG_ONLY")
    await expect(peek.locator("pre")).to_be_focused()
    await expect(peek.locator(".checkSource")).to_contain_text("Build · " + str(build))
    await expect(peek.locator("footer")).to_contain_text("Studio")
    await pg.keyboard.press("Escape")
    await expect(peek).to_have_count(0)
    await expect(button).to_be_focused()
    await part(pg, "viewport").click(position={"x": 1, "y": 1})
    assert await pg.evaluate("document.activeElement === active.term.textarea")
    await button.click()
    await expect(peek.locator("pre")).to_be_focused()
    await pg.keyboard.press("Escape")
    assert await pg.evaluate("document.activeElement === active.term.textarea")
    await button.click()
    await peek.locator(".primary").click()
    text = await draft(pg).locator("textarea").input_value()
    assert text.startswith("Terminal notes\nCheck results · Release")
    assert f"Smoke · Build · {build} · Check failed (17)" in text
    assert "LOG_ONLY" not in text and "calls" not in text
    await pg.keyboard.press("Escape")

    # The same live terminal can own an inspector. Return to that exact
    # comment and selection after each interruption, never to the PTY.
    await pg.click("#paneChanges")
    await pg.click("#changesList [data-file='app.py']")
    line = pg.locator("#diffLines .diffLine.add").first
    await line.hover()
    await line.locator(".diffCommentBtn").click()
    comment = pg.locator(".diffCommentForm input[type=text]")
    await comment.fill("Review this line")
    await comment.evaluate("el => el.setSelectionRange(7, 11)")
    alert = pg.locator(".attentionRow").filter(has_text="Smoke")
    await alert.click()
    await expect(peek.locator("pre")).to_be_focused()
    await pg.keyboard.press("Escape")
    await expect(comment).to_be_focused()
    await button.click()
    await peek.locator("header button").click()
    await expect(comment).to_be_focused()
    await pg.keyboard.press("x")
    await expect(comment).to_have_value("Review x line")
    await pg.click("#inspectorClose")
    # An external layout change can select a different pane while the
    # popover still holds focus. Browser focus restoration must not undo it.
    assert await pg.evaluate("document.activeElement === active.term.textarea")
    await alert.click()
    await expect(peek.locator("pre")).to_be_focused()
    await pg.evaluate("focusPane([...panels].find(p => p !== active))")
    await pg.keyboard.press("Escape")
    await expect(pg.locator("#inboxOpen")).to_be_focused()
    await expect(chat(pg).locator(".agentInput")).to_have_value("build draft ")
    await pg.keyboard.press("Alt+1")
    await ready(pg, sid, False)
    assert await pg.evaluate("""() => stream === active.socket && active === sourcePane &&
        !sent.some(type => ["access","input","resize","paste"].includes(type))""")
    # No automatic takeover, even when a ready result is visible beside a locked terminal.
    await pg.click("#terminalInputToggle")
    await ready(pg, sid, True)
    await button.click()
    await expect(peek.locator(".primary")).to_be_disabled()
    await expect(peek.locator("footer")).to_contain_text("Enable input on this page")
    await pg.keyboard.press("Escape")
    await ready(pg, sid, True)
    # A capture returned after switching to the remote agent cannot affect its draft.
    async with delayed(pg, "**/api/build/terminal/capture?**") as received:
        await button.click()
        await asyncio.wait_for(received.wait(), 5)
        await pg.locator("article.agentPane .paneHost").click()
        await expect(peek).to_have_count(0)
    await expect(chat(pg).locator(".agentInput")).to_have_value("build draft ")
    await button.click()
    await expect(peek.locator("pre")).to_contain_text("LOG_ONLY")
    await expect(peek.locator("footer")).to_contain_text("Build / Reviewer")
    await peek.locator(".primary").press("Enter")
    agent = chat(pg)
    await expect(agent.locator(".agentInput")).to_be_focused()
    assert (await agent.locator(".agentInput").input_value()).startswith(
        "build draft \nCheck results · Release"
    )
    await expect(agent.locator("[data-kind=user]")).to_have_count(0)
    await pg.click("#contextTargets")
    await pg.get_by_role("menuitem", name="Run check").click()
    await expect(pg.locator("#checkDialog")).to_be_visible()
    await pg.keyboard.press("Escape")
    field = agent.locator(".agentInput")
    await field.focus()
    await field.evaluate("el => el.setSelectionRange(0, 5)")
    await alert.click()
    await peek.get_by_role("button", name="Mark as read").click()
    await expect(peek).to_have_count(0)
    await expect(field).to_be_focused()
    assert await field.evaluate("el => [el.selectionStart, el.selectionEnd]") == [0, 5]
    await expect(button).to_have_attribute("aria-label", "Run check")
    assert (build / "calls").read_text() == "once\n"


async def main():
    errors = []
    async with (
        paired_ade() as (root, _),
        async_playwright() as p,
        await p.chromium.launch(env=browser_env()) as browser,
        await browser.new_page(viewport={"width": 1480, "height": 840}) as pg,
    ):
        pg.on("pageerror", errors.append)
        pg.set_default_timeout(6500)
        await exercise(pg, root)
    assert not errors, errors


if __name__ == "__main__":
    asyncio.run(main())
