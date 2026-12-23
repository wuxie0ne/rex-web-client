"""Create task conversations and worktrees on disposable hosts with fake ACP."""

import asyncio
from pathlib import Path
from unittest.mock import patch

from playwright.async_api import async_playwright, expect

from ade.endpoint import Endpoint
from tests.ade_fixture import echo_profiles, paired_ade, web_ade
from tests.ade_targets_e2e import delayed
from tests.agents_e2e import chat, send
from tests.git_fixture import git, repository
from tests.ui import browser_env, ready, sign_in, until


async def new_task(pg, goal):
    await pg.click("#taskAdd")
    await pg.fill("#taskTitle", "Release")
    await pg.fill("#taskGoal", goal)
    await pg.select_option("#taskMode", "launch")
    await expect(pg.locator("#taskTerminalPrograms")).to_have_attribute(
        "label", "Terminal programs"
    )
    await expect(pg.locator("#taskAgentPrograms")).to_have_attribute(
        "label", "ACP conversations"
    )


async def unsent(pg, name, text):
    pane = chat(pg)
    await expect(pane.locator(".agentWelcome")).to_contain_text(name)
    await expect(pane.locator(".agentMeta strong")).to_have_text("Idle")
    await expect(pane.locator("textarea")).to_have_value(text)
    await expect(pane.locator("[data-kind=user]")).to_have_count(0)


async def roles(browser):
    echo = echo_profiles()["Echo"]
    errors = []
    async with (
        web_ade({"Writer": echo, "Reviewer": echo}) as (root, _),
        await browser.new_page() as pg,
        await browser.new_page() as peer,
    ):
        for page in (pg, peer):
            page.set_default_timeout(7500)
            page.on("pageerror", errors.append)
        source = root / "sample repo"
        await asyncio.to_thread(repository, source)
        base = git(source, "rev-parse", "HEAD")
        goal = "Inspect the changes.\nWait for review."
        await sign_in(pg, "en")
        await new_task(pg, goal)
        await pg.select_option("#taskProgram", "acp:Writer")
        await pg.fill("#taskCwd", "relative")
        await pg.click("#taskSave")
        await expect(pg.locator("#taskCwd")).to_be_focused()
        await pg.fill("#taskCwd", str(source))
        await pg.check("#taskIsolate")
        await pg.fill("#taskBranch", "topic/prepare")
        await pg.click("#taskInspect")
        effect = pg.locator("#taskEffect")
        await expect(effect).to_contain_text("Studio · ACP · Writer")
        await expect(effect).to_contain_text(f"{base[:10]} → topic/prepare")
        await expect(effect).to_contain_text(str(source) + "-ade-")
        await expect(effect).to_contain_text("may use paid services")
        await expect(effect).to_contain_text("unsent draft")
        await expect(effect).to_be_in_viewport(ratio=1)
        assert await effect.evaluate("""el => el.scrollHeight <= el.clientHeight &&
            el.getBoundingClientRect().bottom <= document.querySelector('#taskForm footer').getBoundingClientRect().top""")
        await pg.locator("#taskSave").press("Enter")
        await unsent(pg, "Writer", goal)
        task = await pg.evaluate("taskStore.all()[0]")
        launch = task["launches"][0]
        checkout = Path(launch["cwd"])
        assert launch["program"] == "acp" and launch["profile"] == "Writer"
        assert launch["target"] == task["targets"][0]
        assert launch["target"]["label"] == "Writer"
        assert launch["base"] == base
        assert git(checkout, "branch", "--show-current") == "topic/prepare"
        assert (checkout / "app.py").read_text() == "value = 1\n"
        assert (source / "app.py").read_text() == "value = 2\n"
        await chat(pg).locator("textarea").fill("Writer notes")

        # Deferred pane navigation must not route inspector keystrokes to a
        # draft. A misplaced Enter here would submit a real ACP turn.
        await pg.locator("#contextReview").press("Enter")
        inspector = pg.locator("#inspectorTabs [data-tab=changes]")
        await expect(inspector).to_be_visible()
        await pg.evaluate(
            "new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))"
        )
        await expect(inspector).to_be_focused(timeout=900)
        await pg.keyboard.press("Enter")
        await pg.locator("#inspectorClose").press("Enter")
        await expect(chat(pg).locator("textarea")).to_be_focused()
        await unsent(pg, "Writer", "Writer notes")

        # The goal syncs as task data, never as another client's draft.
        await sign_in(peer, "zh-CN")
        await peer.locator(".agentRow").filter(has_text="Writer").click()
        other = chat(peer).locator("textarea")
        await expect(other).to_have_value("")
        await other.fill("对照笔记")

        await pg.click("#contextTask")
        await expect(pg.locator(".taskOrigin")).to_contain_text("ACP · Writer")
        await pg.get_by_role("button", name="Add pane").click()
        await expect(pg.locator("#taskCwd")).to_have_value(str(checkout))
        await pg.select_option("#taskProgram", "acp:Reviewer")
        await pg.click("#taskSave")
        await unsent(pg, "Reviewer", goal)
        await expect(pg.locator("#contextTargets b")).to_have_text("2")
        await chat(pg).locator("textarea").fill("Review notes")
        await pg.click("#contextGoal")
        await unsent(pg, "Reviewer", "Review notes\n" + goal)
        await expect(other).to_have_value("对照笔记")
        await pg.click("#contextTask")
        await pg.locator(".taskTerminal .primary").first.click()
        await unsent(pg, "Writer", "Writer notes")

        # Closing the launch dialog leaves the new pane linked but does not
        # follow it or create a draft on a later manual visit.
        await pg.click("#contextTargets")
        await pg.get_by_role("menuitem", name="Add pane").click()
        await pg.select_option("#taskProgram", "acp:Reviewer")
        async with delayed(pg, "**/api/tasks") as held:
            await pg.click("#taskSave")
            await asyncio.wait_for(held.wait(), 5)
            await pg.click("#taskCancel")
        await until(pg, "!document.querySelector('#taskForm fieldset').disabled")
        await expect(pg.locator("#contextTargets b")).to_have_text("3")
        await unsent(pg, "Writer", "Writer notes")
        await pg.click("#contextTask")
        await pg.locator(".taskTerminal .primary").last.click()
        await unsent(pg, "Reviewer", "")
        await expect(other).to_have_value("对照笔记")
    assert not errors, errors


async def switch_host(browser):
    errors = []
    async with paired_ade() as (root, _), await browser.new_page() as pg:
        pg.on("pageerror", errors.append)
        pg.set_default_timeout(7500)
        await sign_in(pg, "en")
        await new_task(pg, "Cross-host notes")
        await pg.select_option("#taskHost", "studio")
        await pg.select_option("#taskProgram", "acp:Echo")
        await pg.fill("#taskCwd", str(root / "left"))
        await pg.check("#taskIsolate")
        await pg.select_option("#taskHost", "build")
        await expect(pg.locator("#taskProgram")).to_have_value("")
        await expect(pg.locator("#taskCwd")).to_have_value("")
        await expect(pg.locator("#taskIsolate")).not_to_be_checked()
        await expect(pg.locator("#taskSave")).to_be_disabled()
        await pg.select_option("#taskProgram", "acp:Echo")
        await pg.fill("#taskCwd", str(root / "right"))
        await expect(pg.locator("#taskEffect")).to_contain_text("Build · ACP · Echo")
        await pg.click("#taskSave")
        await unsent(pg, "Echo", "Cross-host notes")
        assert await pg.evaluate(
            "current.host === 'build' && agents.targets().length === 1"
        )
        await expect(chat(pg)).to_contain_text(str(root / "right"))
        await pg.click("#contextTask")
        await pg.click(".taskStart")
        await pg.select_option("#taskProgram", "acp:Echo")
        await pg.fill("#taskCwd", str(root / "missing"))
        await pg.click("#taskSave")
        await expect(pg.locator(".taskOperation")).to_contain_text(
            "Check the directory on this host"
        )
        await expect(pg.locator(".taskTerminal")).to_have_count(1)

        # A terminal added to the same task retains the normal read-only
        # opening behavior and the primary-terminal restriction on goals.
        await pg.click(".taskStart")
        await pg.select_option("#taskProgram", "custom")
        await pg.fill("#taskCommand", "/bin/cat")
        await pg.click("#taskSave")
        await expect(pg.locator(".taskTerminal")).to_have_count(2)
        sid = await pg.evaluate("taskStore.all()[0].targets[1].session_id")
        await pg.locator(".taskTerminal .primary").last.click()
        await ready(pg, sid, True)
        await expect(pg.locator("#contextGoal")).to_be_hidden()
    assert not errors, errors


async def review_checkout(browser):
    """A clean worktree can still contain the changes we asked to review."""
    async with (
        web_ade(echo_profiles()) as (root, _),
        await browser.new_page(viewport={"width": 1480, "height": 880}) as pg,
    ):
        pg.set_default_timeout(7500)
        source = root / "code"
        await asyncio.to_thread(repository, source)
        base = git(source, "rev-parse", "HEAD")
        await sign_in(pg, "en")
        await new_task(pg, "Inspect committed changes")
        await pg.select_option("#taskProgram", "acp:Echo")
        await pg.fill("#taskCwd", str(source))
        await pg.check("#taskIsolate")
        await pg.click("#taskInspect")
        await pg.click("#taskSave")
        await unsent(pg, "Echo", "Inspect committed changes")
        checkout = Path(await pg.evaluate("taskStore.all()[0].launches[0].cwd"))
        (checkout / "app.py").write_text("value = 3\n")
        git(checkout, "commit", "-qam", "Change the default")
        assert not git(checkout, "status", "--porcelain")
        # A second conversation using the same checkout can review the
        # writer's committed work from its report, too.
        await pg.click("#contextTask")
        await pg.locator(".taskStart").click()
        await pg.select_option("#taskProgram", "acp:Echo")
        await expect(pg.locator("#taskCwd")).to_have_value(str(checkout))
        await pg.click("#taskSave")
        await unsent(pg, "Echo 2", "Inspect committed changes")
        await pg.click("#contextTask")
        await pg.locator(".taskTerminal .primary").first.click()
        await chat(pg).locator(".agentMode").select_option("request_report")
        await chat(pg).locator(".agentChoose").select_option(index=1)
        await send(pg, "Review the new default")
        await chat(pg).locator(".agentChanges").click()
        comparison = pg.locator(".resourceBody").filter(has_text=base[:10])
        await expect(comparison.locator(".resourceEntry")).to_contain_text("app.py")
        await pg.locator(".agentRow").filter(has_text="Echo").first.click()
        await pg.click("#contextTask")
        await pg.locator(".taskReview").first.click()
        await expect(pg.locator("#reviewContext")).to_contain_text(base[:10])
        await expect(pg.locator("#inspectorPane")).to_be_visible()
        await pg.locator("#inspectorPane").press("Enter")
        await expect(pg.locator("article.focused .resourceBase")).to_have_count(1)
        await expect(comparison.locator(".resourceBase")).to_have_attribute(
            "title", base
        )
        await comparison.locator(".resourceEntry").filter(has_text="app.py").click()
        diff = comparison.get_by_role("region", name="File diff")
        await expect(diff).to_contain_text("-value = 1")
        await expect(diff).to_contain_text("+value = 3")

        # A plain Git pane in this exact directory remains a separate view.
        await pg.evaluate(
            "path => openResource(active, 'changes', path, 'studio')", str(checkout)
        )
        await expect(pg.locator(".resourceBody")).to_have_count(2)
        await expect(pg.locator("article.focused .resourceList")).to_have_count(0)
        await expect(pg.locator("article.focused .resourceNote")).to_have_count(1)
        await expect(diff).to_contain_text("+value = 3")
        await until(pg, "sessionStorage.rexPendingRevision == null")
        await pg.reload()
        await expect(comparison.locator(".resourceEntry")).to_contain_text("app.py")
        await expect(pg.locator(".resourceBody")).to_have_count(2)


async def recover_launch(browser):
    send = Endpoint.request
    calls = []

    async def lose_ack(endpoint, path, body=None, **query):
        result = await send(endpoint, path, body, **query)
        if path == "agents" and body:
            calls.append(body["action"])
            if body["action"] == "create":
                raise TimeoutError()
        return result

    async with (
        web_ade(echo_profiles()) as (root, _),
        await browser.new_page() as pg,
    ):
        pg.set_default_timeout(7500)
        await sign_in(pg, "en")
        await new_task(pg, "Do not replay this goal")
        await pg.select_option("#taskProgram", "acp:Echo")
        await pg.fill("#taskCwd", str(root))
        with patch.object(Endpoint, "request", lose_ack):
            await pg.click("#taskSave")
            recover = pg.get_by_role("button", name="Find and link conversation")
            await expect(recover).to_be_visible()
            await expect(pg.locator(".taskTerminal")).to_have_count(0)
            await recover.press("Enter")
            await expect(recover).to_have_count(0)
            await expect(pg.locator(".taskTerminal")).to_contain_text("Echo")
            assert calls == ["create", "lookup_start"]
            await pg.locator(".taskTerminal .primary").first.click()
            await unsent(pg, "Echo", "")
            assert await pg.evaluate("agents.targets().length === 1")


async def main():
    async with (
        async_playwright() as p,
        await p.chromium.launch(env=browser_env()) as browser,
    ):
        await roles(browser)
        await switch_host(browser)
        await recover_launch(browser)
        await review_checkout(browser)


if __name__ == "__main__":
    asyncio.run(main())
