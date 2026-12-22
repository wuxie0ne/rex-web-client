"""ADE workflows on private Rex sessions, a temporary Git repository and fake agents."""

import asyncio
import os
import subprocess
from pathlib import Path
from unittest.mock import patch

from playwright.async_api import expect

import tasks
from probe import cli
from tests.isolated import run_scenarios
from tests.local_checks import ADE, scenarios
from tests.ui import draft, part, ready, select_session, sign_in, terminal_page, until


def git(root, *args):
    return (
        subprocess.check_output(
            ["git", "-C", root, *args],
            env={
                **os.environ,
                "GIT_CONFIG_GLOBAL": os.devnull,
                "GIT_CONFIG_SYSTEM": os.devnull,
            },
        )
        .decode()
        .strip()
    )


def repository(root):
    root.mkdir()
    git(root, "init", "-q", "-b", "main")
    git(root, "config", "user.name", "Fixture")
    git(root, "config", "user.email", "fixture@example.com")
    (root / "app.py").write_text("value = 1\n")
    git(root, "add", "app.py")
    git(root, "commit", "-qm", "Sample")
    (root / "app.py").write_text("value = 2\n")


async def link(pg, title, goal):
    await pg.click("#taskAdd")
    await expect(pg.locator("#taskTitle")).to_be_focused()
    await pg.fill("#taskTitle", title)
    await pg.fill("#taskGoal", goal)
    await pg.click("#taskSave")
    await expect(pg.locator("#taskDetail h2")).to_have_text(title)


async def triage(pg, browser, path, base, first):
    script = r"""printf '\033]7501;state=blocked:kind=question:app=fixture:id=main\007'
printf 'which device?\n'
read answer
printf '%s' "$answer" >answer
printf '\033]7501;state=done:app=fixture:id=main\007'
read end"""
    waiting = cli(
        path,
        "new",
        "waiting",
        "--cwd",
        str(base),
        "--shell=none",
        "--",
        "sh",
        "-c",
        script,
    )
    await expect(pg.locator("#inboxOpen b")).to_have_text("1")
    await pg.keyboard.press("Alt+i")
    await expect(pg.locator(".taskRow")).to_contain_text("Question")
    await pg.click(".taskPeek")
    await expect(pg.locator(".taskPreview")).to_contain_text("which device?")
    await pg.click(".taskLink")
    await pg.fill("#taskTitle", "Mobile layout")
    await pg.fill("#taskGoal", "Test the phone layout")
    await pg.click("#taskSave")
    await expect(pg.locator("#taskDetail h2")).to_have_text("Mobile layout")
    await pg.click(".taskSnooze")
    await expect(pg.locator("#inboxOpen b")).to_be_hidden()
    await pg.click(".taskSnooze")
    await expect(pg.locator("#inboxOpen b")).to_be_visible()
    await pg.keyboard.press("Escape")
    await ready(pg, first, False)
    await link(pg, "Shell task", "No input yet")
    await pg.keyboard.press("ArrowUp")
    await expect(pg.locator("#taskDetail h2")).to_have_text("Mobile layout")
    await pg.fill("#taskSearch", "shell task")
    await expect(pg.locator(".taskRow")).to_have_count(1)
    await pg.fill("#taskSearch", "")
    await pg.click("#inboxOpen")
    await pg.click(".taskEdit")
    await pg.fill("#taskTitle", "Unsent edit")
    async with await browser.new_page(
        viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True
    ) as phone:
        errors = []
        phone.on("pageerror", errors.append)
        phone.set_default_timeout(8000)
        await sign_in(phone, "zh-CN")
        if not await phone.locator("#inboxOpen").is_visible():
            await phone.locator("article.focused .phoneBack").tap()
        await phone.tap("#inboxOpen")
        await expect(phone.locator(".taskRow")).to_contain_text("Mobile layout")
        assert await phone.evaluate(
            """() => [...document.querySelectorAll('#taskFilters button')].every(b=>b.scrollWidth<=b.clientWidth+1 && b.clientHeight>=40)"""
        )
        await phone.tap(".taskRow")
        await phone.tap(".taskEdit")
        await phone.fill("#taskTitle", "手机布局")
        await phone.tap("#taskSave")
        await expect(phone.locator("#taskDetail h2")).to_have_text("手机布局")
        await pg.click("#taskSave")
        await expect(pg.locator("#taskError")).to_contain_text("Task changed")
        await expect(pg.locator("#taskTitle")).to_have_value("Unsent edit")
        await pg.keyboard.press("Escape")
        await expect(pg.locator("#taskDetail h2")).to_have_text("手机布局")
        await phone.tap(".taskReview")
        await expect(phone.locator("#changesPane")).to_be_visible()
        await expect(phone.locator("#changesNotice")).to_contain_text(
            "当前目录不是 Git 仓库"
        )
        await phone.tap("#inspectorClose")
        await ready(phone, waiting, True)
        await phone.tap("#contextTask")
        await phone.tap(".taskReply")
        await ready(phone, waiting, False)
        await expect(draft(phone).locator("textarea")).to_be_focused()
        await phone.tap("#contextGoal")
        await expect(draft(phone).locator("textarea")).to_have_value(
            "Test the phone layout"
        )
        assert not (base / "answer").exists()
        await draft(phone).locator("textarea").fill("phone")
        await draft(phone).locator("button.primary").tap()
        await expect(pg.locator(".taskRow")).to_contain_text("For review")
        assert (base / "answer").read_text() == "phone"
        assert not errors, errors
    await pg.select_option(".taskTools select", "done")
    await expect(pg.locator("#taskFilters [data-filter=done] b")).to_have_text("1")
    await pg.click("#taskFilters [data-filter=done]")
    await pg.click(".taskArchive")
    await expect(pg.locator("#taskFilters [data-filter=archive] b")).to_have_text("1")
    await pg.click("#taskFilters [data-filter=archive]")
    await pg.click(".taskArchive")
    await pg.click("#taskFilters [data-filter=done]")
    await pg.click(".taskTerminal .primary")
    await ready(pg, waiting, True)
    await pg.reload()
    await ready(pg, waiting, True)
    await expect(pg.locator("#contextTask")).to_contain_text("手机布局")
    print(
        "Inbox, snooze, phone draft, stale edit, reload and archive without closing Rex OK"
    )


async def launch(pg, base):
    root = base / "repo $ data"
    await asyncio.to_thread(repository, root)
    # A unique, temporary program exercises Rex command argv without contacting a model.
    stub = base / "fixture-agent"
    stub.write_text("#!/bin/sh\npwd >started\ncat\n")
    stub.chmod(0o700)
    await pg.click("#taskAdd")
    await pg.fill("#taskTitle", "Separate checkout")
    await pg.fill("#taskGoal", "Never send this automatically")
    await pg.select_option("#taskMode", "launch")
    await pg.eval_on_selector(
        "#taskProgram", "(s,p)=>s.add(new Option('Fixture',p))", str(stub)
    )
    await pg.select_option("#taskProgram", str(stub))
    await pg.fill("#taskCwd", str(root))
    await pg.check("#taskIsolate")
    await pg.fill("#taskBranch", "work/test")
    await pg.click("#taskInspect")
    await expect(pg.locator("#taskEffect")).to_contain_text(str(root) + "-ade-")
    with patch.object(tasks, "PROGRAMS", (*tasks.PROGRAMS, str(stub))):
        await pg.click("#taskSave")
        await expect(pg.locator("#taskDetail h2")).to_have_text("Separate checkout")
    await expect(pg.locator(".taskTerminal .primary")).to_be_visible()
    record = await pg.evaluate("taskStore.all()[0]")
    assert record["launch"]["state"] == "ready", record["launch"]["state"]
    checkout = Path(record["launch"]["cwd"])
    assert (checkout / "started").read_text().strip() == str(checkout)
    assert git(checkout, "branch", "--show-current") == "work/test"
    assert (checkout / "app.py").read_text() == "value = 1\n"
    assert (root / "app.py").read_text() == "value = 2\n"
    await pg.click(".taskTerminal .primary")
    await ready(pg, record["targets"][0]["session_id"], True)
    await part(pg, "unlock").click()
    await ready(pg, record["targets"][0]["session_id"], False)
    await pg.click("#contextGoal")
    await expect(draft(pg).locator("textarea")).to_have_value(record["goal"])
    print("Local Git checkout and agent in exact directory, goal goes only to draft OK")


async def run(case, browser, root, path):
    base = root / "demo & 中文"
    base.mkdir()
    first = cli(path, "new", "fixture", "--cwd", str(base), "--shell=none", "--", "cat")
    async with terminal_page(browser) as pg:
        await select_session(pg, first)
        await until(pg, "() => !!workInfo(current)")
        if case == "tasks":
            await triage(pg, browser, path, base, first)
        elif case == "launch":
            await launch(pg, base)
        else:
            raise ValueError(case)


if __name__ == "__main__":
    asyncio.run(run_scenarios(scenarios(ADE).cases, run))
