"""ADE workflows on private Rex sessions, a temporary Git repository and fake agents."""

import asyncio
import shlex
from pathlib import Path

from playwright.async_api import expect

from probe import cli
from tests.git_fixture import git, repository
from tests.isolated import run_scenarios
from tests.local_checks import ADE, scenarios
from tests.ui import draft, part, ready, select_session, sign_in, terminal_page, until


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
        await expect(phone.locator("#inboxOpen b")).to_have_text("1")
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
    stub = base / "fixture program"
    stub.write_text("#!/bin/sh\npwd >started\nprintf '%s' \"$1\" >arg\ncat\n")
    stub.chmod(0o700)
    await pg.click("#taskAdd")
    await pg.fill("#taskTitle", "Separate checkout")
    await pg.fill("#taskGoal", "Never send this automatically")
    await pg.select_option("#taskMode", "launch")
    await pg.select_option("#taskProgram", "custom")
    argument = "$(touch unrequested) | $HOME"
    await pg.fill("#taskCommand", shlex.join([str(stub), argument]))
    await pg.fill("#taskCwd", str(root))
    await pg.check("#taskIsolate")
    await pg.fill("#taskBranch", "work/test")
    await pg.click("#taskInspect")
    await expect(pg.locator("#taskEffect")).to_contain_text(str(root) + "-ade-")
    await pg.click("#taskSave")
    await expect(pg.locator("#taskDetail h2")).to_have_text("Separate checkout")
    await expect(pg.locator(".taskTerminal .primary")).to_be_visible()
    record = await pg.evaluate("taskStore.all()[0]")
    assert record["launches"][0]["state"] == "ready", record["launches"][0]["state"]
    checkout = Path(record["launches"][0]["cwd"])
    assert (checkout / "started").read_text().strip() == str(checkout)
    assert (checkout / "arg").read_text() == argument
    assert argument not in str(record) and not (checkout / "unrequested").exists()
    assert git(checkout, "branch", "--show-current") == "work/test"
    assert (checkout / "app.py").read_text() == "value = 1\n"
    assert (root / "app.py").read_text() == "value = 2\n"
    await pg.click(".taskTerminal .primary")
    await ready(pg, record["targets"][0]["session_id"], True)
    await part(pg, "unlock").click()
    await ready(pg, record["targets"][0]["session_id"], False)
    await pg.click("#contextGoal")
    await expect(draft(pg).locator("textarea")).to_have_value(record["goal"])
    await pg.keyboard.press("Escape")
    app = checkout / "app.py"
    app.write_text("value = 42\n")
    git(checkout, "add", "app.py")
    git(checkout, "commit", "-qm", "Fixture change")
    await pg.click("#contextReview")
    await expect(pg.locator("#changesScope [data-scope=task]")).to_have_attribute(
        "aria-pressed", "true"
    )
    await pg.click("#changesList [data-file='app.py']")
    await expect(pg.locator("#diffLines")).to_contain_text("value = 42")
    await pg.click("#changesScope [data-scope=pane]")
    await expect(pg.locator("#changesList [data-file='app.py']")).to_have_count(0)
    print("Local checkout, explicit goal draft and post-commit task review OK")


async def review(pg, path, base):
    repo = base / "review"
    await asyncio.to_thread(repository, repo)

    def session(name):
        return cli(path, "new", name, "--cwd", str(repo), "--shell=none", "--", "cat")

    first, second = session("one"), session("two")
    await select_session(pg, first)
    await until(pg, "()=>workInfo(current)?.session==='one'")
    await link(pg, "Review A", "First")
    await pg.click(".taskReview")
    file = pg.locator("#changesList [data-file='app.py']")
    await file.click()
    await pg.click("#diffViewed")
    await expect(file).to_have_class("active viewed")
    (repo / "app.py").write_text("value = 3\n")
    await pg.click("#changesRefresh")
    await expect(file).to_have_class("active revised")
    await expect(pg.locator("#diffLines .add")).to_contain_text("value = 3")
    await pg.click("#sinceViewed")
    await expect(pg.locator("#diffLines .del")).to_contain_text("value = 2")
    await expect(pg.locator("#diffLines .add")).to_contain_text("value = 3")
    await pg.click("#sinceViewed")
    await expect(pg.locator("#diffLines .del")).to_contain_text("value = 1")
    row = pg.locator("#diffLines .diffLine.add")
    await row.hover()
    await row.locator(".diffCommentBtn").click()
    await pg.fill(".diffCommentForm input[type=text]", "Please test this")
    await pg.keyboard.press("Enter")
    await expect(pg.locator("#reviewCount")).to_contain_text("1")
    await pg.click("#reviewCount")
    await expect(pg.locator("#reviewQueue")).to_contain_text("Please test this")
    await select_session(pg, second)
    await until(pg, "()=>workInfo(current)?.session==='two'")
    await link(pg, "Review B", "Second")
    await pg.click(".taskReview")
    await file.click()
    await expect(pg.locator("#diffLines .add")).to_contain_text("value = 3")
    await expect(pg.locator(".diffCommentItem")).to_have_count(0)
    await expect(pg.locator("#reviewBar")).to_be_hidden()
    await select_session(pg, first)
    await file.click()
    await expect(pg.locator("#diffLines .diffCommentItem")).to_have_count(1)
    await pg.click("#reviewSend")
    await expect(draft(pg).locator("textarea")).to_be_visible()
    assert "Please test this" in await draft(pg).locator("textarea").input_value()
    await pg.keyboard.press("Escape")
    await select_session(pg, second)
    await expect(pg.locator("article.focused .terminalDraft textarea")).to_have_value(
        ""
    )
    print("Previous-version diff and review isolation in the same working directory OK")


async def run(case, browser, root, path):
    base = root / "demo & 中文"
    base.mkdir()
    first = cli(path, "new", "fixture", "--cwd", str(base), "--shell=none", "--", "cat")
    async with terminal_page(browser) as pg:
        await select_session(pg, first)
        await until(pg, "() => !!workInfo(current)")
        if case == "tasks":
            await triage(pg, browser, path, base, first)
        elif case == "review":
            await review(pg, path, base)
        elif case == "launch":
            await launch(pg, base)
        else:
            raise ValueError(case)


if __name__ == "__main__":
    asyncio.run(run_scenarios(scenarios(ADE).cases, run))
