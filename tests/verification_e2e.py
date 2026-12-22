"""Checks on two independent Rex hosts, including the HTTPS transport."""

import asyncio
import json
import shlex

from playwright.async_api import expect

from probe import cli
from tests.ui import draft, part, ready, select_session, sign_in, until


async def close_check(pg, row):
    await row.locator(".checkClose").click()
    await pg.locator(".confirmation .danger").click()
    await expect(row.locator(".checkClose")).to_have_count(0)


async def verification(browser, sockets, root):
    print("Checking verification", flush=True)
    homes = {h: root / ("work " + h + " ' $(literal)") for h in sockets}
    ids = {}
    for host, cwd in homes.items():
        cwd.mkdir(parents=True)
        ids[host] = cli(
            sockets[host],
            "new",
            "verify-" + host,
            "--cwd",
            str(cwd),
            "--shell=none",
            "--",
            "sh",
            "-c",
            "read line; echo input >unexpected; cat",
        )
    (homes["B"] / "ready").touch()
    errors = []
    async with await browser.new_page(viewport={"width": 1310, "height": 850}) as pg:
        pg.set_default_timeout(7000)
        pg.on("pageerror", errors.append)
        await sign_in(pg, "en")
        await select_session(pg, ids["B"], host="B")
        await until(pg, "()=>allActivity().some(i=>i.session==='verify-C')")
        await pg.click("#taskAdd")
        await pg.fill("#taskTitle", "Portable checks")
        await pg.click("#taskMore summary")
        await (
            pg.locator("#taskOthers label")
            .filter(has_text="verify-C")
            .locator("input")
            .check()
        )
        await pg.click("#taskSave")
        await expect(pg.locator(".taskTerminal")).to_have_count(2)
        await pg.click(".newCheck")
        await pg.fill("#checkName", "Compatibility")
        await pg.fill(
            "#checkCommand",
            "printf 'all passed\\n'; echo checked >>runs; test -f ready || exit 17",
        )
        boxes = pg.locator("#checkTargets input[type=checkbox]")
        await expect(boxes.first).to_be_checked()
        await expect(boxes.last).not_to_be_checked()
        await boxes.last.check()
        for i, cwd in enumerate(homes.values()):
            await expect(pg.locator("#checkTargets div > input").nth(i)).to_have_value(
                str(cwd)
            )
        await pg.click("#checkRun")
        await expect(pg.locator("#checkDialog")).to_be_hidden()
        results = pg.locator(".checkResult")
        local = results.filter(has_text="Studio")
        remote = results.filter(has_text="Build")
        await expect(local).to_contain_text("Passed · 0")
        await expect(remote).to_contain_text("Check failed · 17")
        await expect(pg.locator(".taskRow[aria-current=true]")).to_contain_text(
            "Check failed"
        )
        await remote.locator(".checkPeek").click()
        await expect(remote.locator(".taskPreview")).to_contain_text("all passed")
        await expect(local.locator(".taskPreview")).to_have_count(0)
        async with pg.expect_download() as download:
            await remote.locator(".taskExport").click()
        assert "all passed" in (await (await download.value).path()).read_text()
        await pg.click(".taskOutput [aria-label=Close]")
        await expect(pg.locator(".taskOutput")).to_have_count(0)
        entry = pg.locator("#C .paneRow").filter(has_text="Compatibility")
        await expect(entry).to_contain_text("Check failed")
        await entry.locator("button[data-session]").click()
        await expect(remote.locator(".taskPreview")).to_contain_text("all passed")
        state = root / "tasks.json"
        assert "all passed" not in state.read_text()
        snapshot = json.loads(state.read_text())
        assert len(snapshot["checks"]) == 2
        for cwd in homes.values():
            assert (cwd / "runs").read_text() == "checked\n"
        await pg.reload()
        await pg.click("#inboxOpen")
        await expect(remote).to_contain_text("17")
        (homes["C"] / "ready").touch()
        async with await browser.new_page(
            viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True
        ) as phone:
            phone.set_default_timeout(7000)
            phone.on("pageerror", errors.append)
            await sign_in(phone, "zh-CN")
            await expect(phone.locator("#inboxOpen b")).to_have_text("1")
            if not await phone.locator("#inboxOpen").is_visible():
                await phone.locator("article.focused .phoneBack").tap()
            await phone.tap("#inboxOpen")
            assert await phone.evaluate(
                "()=>$('#taskFilters').scrollWidth <= $('#taskFilters').clientWidth + 1"
            )
            await phone.locator(".taskRow").filter(has_text="Portable checks").tap()
            failed = phone.locator(".checkResult[data-state=failed]")
            await expect(failed).to_contain_text("验证失败")
            await failed.locator(".checkRepeat").tap()
            await expect(phone.locator("#checkCommand")).to_have_value("")
            await expect(phone.locator("#checkTargets input:checked")).to_have_count(1)
            await expect(
                phone.locator("#checkTargets label:has(input:checked)")
            ).to_contain_text("Build")
            await phone.fill("#checkCommand", "echo checked >>runs; test -f ready")
            await phone.check("#checkRemember")
            assert await phone.evaluate(
                "()=>['#checkForm','#checkTargets','#checkDialog'].every(id=>$(id).scrollWidth<=$(id).clientWidth+1)"
            )
            await phone.tap("#checkRun")
            await expect(
                phone.locator(".checkResult[data-state=passed]")
            ).to_have_count(2)
            await expect(
                phone.locator(".taskChecks details .checkResult")
            ).to_have_count(1)
            await expect(
                pg.locator(".taskRow").filter(has_text="Portable checks")
            ).to_have_count(0)
        assert (homes["C"] / "runs").read_text() == "checked\nchecked\n"
        assert (homes["B"] / "runs").read_text() == "checked\n"
        await pg.click("#tasksOpen")
        await pg.locator(".taskRow").filter(has_text="Portable checks").click()
        saved = pg.locator(".taskChecks > .checkResult").filter(has_text="Build")
        await saved.locator(".checkRepeat").click()
        await expect(pg.locator("#checkCommand")).to_have_value(
            "echo checked >>runs; test -f ready"
        )
        await pg.keyboard.press("Escape")
        await saved.locator(".checkForget").click()
        await pg.click(".confirmation .primary")
        await expect(saved.locator(".checkForget")).to_have_count(0)
        assert "echo checked" not in state.read_text()
        await pg.click(".taskChecks summary")
        for i in range(3):
            await close_check(pg, results.nth(i))
        await pg.locator(".taskTerminal .primary").first.click()
        await ready(pg, ids["B"], True)
        await part(pg, "unlock").click()
        await ready(pg, ids["B"], False)
        await pg.click("#contextTargets")
        await pg.get_by_role("menuitem", name="Add check results to draft").click()
        report = await draft(pg).locator("textarea").input_value()
        assert report.count("Passed (0)") == 2 and "echo checked" not in report
        await pg.keyboard.press("Escape")
        await pg.click("#contextCheck")
        await pg.fill("#checkName", "Long running")
        await pg.fill("#checkCommand", "sleep 60")
        await pg.click("#checkRun")
        long = results.filter(has_text="Long running")
        await expect(long).to_contain_text("Checking")
        await close_check(pg, long)
        await expect(long).to_contain_text("Stopped")
        await pg.click(".newCheck")
        await pg.fill("#checkName", "Invalid directory")
        escaped = root / "wrong-directory"
        await pg.fill("#checkCommand", f"touch {shlex.quote(str(escaped))}")
        await pg.fill("#checkTargets div:first-child > input", str(root / "missing"))
        await pg.click("#checkRun")
        invalid = results.filter(has_text="Invalid directory")
        await expect(invalid).to_contain_text("Check failed · 125")
        assert not escaped.exists()
        await invalid.locator(".checkAck").click()
        await expect(invalid.locator(".checkAck")).to_have_count(0)
        await close_check(pg, invalid)
        await pg.click(".newCheck")
        await pg.fill("#checkName", "Offline result")
        await pg.fill(
            "#checkCommand",
            "while [ ! -f release ]; do sleep 0.1; done; echo finished >done; exit 23",
        )
        await pg.click("#checkRun")
        offline = results.filter(has_text="Offline result")
        await expect(offline).to_contain_text("Checking")
        url = pg.url
        await pg.goto("about:blank")
        (homes["B"] / "release").touch()
        async with asyncio.timeout(5):
            while not (homes["B"] / "done").exists():
                await asyncio.sleep(0.05)
        await pg.goto(url)
        await pg.click("#inboxOpen")
        await expect(offline).to_contain_text("Check failed · 23")
        await close_check(pg, offline)
        for cwd in homes.values():
            assert not (cwd / "unexpected").exists()
        assert not errors, errors
    print(
        "Cross-host exit codes, phone rerun, retained output and single-block stop OK",
        flush=True,
    )


async def collaboration(browser, sockets, root):
    print("Checking collaboration", flush=True)
    errors = []
    async with await browser.new_page(viewport={"width": 1310, "height": 850}) as pg:
        pg.on("pageerror", errors.append)
        pg.set_default_timeout(8000)
        await sign_in(pg, "en")
        await pg.wait_for_selector("#B .online")
        await pg.wait_for_selector("#C .online")
        await pg.click("#taskAdd")
        await pg.fill("#taskTitle", "Service integration")
        await pg.fill("#taskGoal", "Keep this draft on Studio")
        await pg.select_option("#taskMode", "plan")
        await pg.click("#taskSave")
        await expect(pg.locator(".taskStart")).to_contain_text("Start a terminal")
        for index, host in enumerate(sockets):
            directory = root / host
            directory.mkdir()
            await pg.click(".taskStart")
            await expect(pg.locator("#taskHost")).to_be_focused()
            await pg.select_option("#taskHost", host)
            await pg.select_option("#taskProgram", "custom")
            await pg.fill("#taskCwd", str(directory))
            await pg.fill(
                "#taskCommand",
                shlex.join(["/bin/sh", "-c", 'read line; echo "$line" >answer; cat']),
            )
            await pg.click("#taskSave")
            await expect(pg.locator(".taskTerminal .primary")).to_have_count(index + 1)
        data = await pg.evaluate("taskStore.all()[0]")
        assert len(data["launches"]) == 2
        assert all(x["state"] == "ready" for x in data["launches"])
        first, second = data["targets"]
        assert first["host"] == "B" and second["host"] == "C"
        assert first["label"] != second["label"]
        await pg.locator(".taskTerminal .primary").first.click()
        await ready(pg, first["session_id"], True)
        await part(pg, "unlock").click()
        await ready(pg, first["session_id"], False)
        await pg.click("#contextGoal")
        await expect(draft(pg).locator("textarea")).to_have_value(data["goal"])
        await pg.keyboard.press("Escape")
        await pg.click("#contextTask")
        await pg.click(".taskTogether")
        await pg.locator(".confirmation button").first.click()
        assert await pg.evaluate("panels.size===1")
        await pg.click(".taskTogether")
        await pg.click(".confirmation .primary")
        await ready(pg, first["session_id"], False)
        await until(pg, "()=>panels.size===2&&[...panels].every(p=>p.reusable())")
        assert await pg.evaluate("[...panels].map(p=>p.term.options.disableStdin)") == [
            False,
            True,
        ]
        started, release = asyncio.Event(), asyncio.Event()

        async def hold_directory(route):
            started.set()
            await release.wait()
            await route.continue_()

        await pg.route("**/B/cwd?**", hold_directory)
        await pg.evaluate(
            "path => { window.pendingQuote = quoteFileToDraft('B', path) }",
            str(root / "B" / "late.txt"),
        )
        await asyncio.wait_for(started.wait(), 3)
        await pg.click("#contextTargets")
        await pg.keyboard.press("ArrowDown")
        await pg.keyboard.press("ArrowDown")
        await pg.keyboard.press("Enter")
        await ready(pg, second["session_id"], True)
        release.set()
        await pg.evaluate("pendingQuote")
        await pg.unroute("**/B/cwd?**", hold_directory)
        await expect(draft(pg)).to_have_count(0)
        await expect(pg.locator("#contextGoal")).to_be_hidden()
        async with await browser.new_page(
            viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True
        ) as phone:
            phone.on("pageerror", errors.append)
            phone.set_default_timeout(7500)
            await sign_in(phone, "zh-CN")
            await expect(phone.locator("#contextTargets b")).to_have_text("2")
            await until(phone, "()=>taskStore.all()[0].targets.every(t=>workInfo(t))")
            await phone.tap("#contextTargets")
            await phone.get_by_role("menuitem", name="Build / " + second["label"]).tap()
            await ready(phone, second["session_id"], True)
            await phone.tap("#contextTask")
            await expect(phone.locator(".taskTogether")).to_have_count(0)
            await phone.locator(".taskReply").last.tap()
            await ready(phone, second["session_id"], False)
            (root / "C" / "examples").mkdir()
            (root / "C" / "examples" / "远程文件.txt").touch()
            await draft(phone).locator("textarea").fill("@examples/")
            option = draft(phone).locator(".draftAtMenu button").first
            await expect(option).to_contain_text("远程文件.txt")
            assert (await option.bounding_box())["height"] >= 44
            await option.tap()
            await expect(draft(phone).locator("textarea")).to_have_value(
                "examples/远程文件.txt "
            )
            await draft(phone).locator("textarea").fill("only-build")
            await draft(phone).locator("button.primary").tap()
            async with asyncio.timeout(5):
                while not (root / "C" / "answer").exists():
                    await asyncio.sleep(0.05)
            assert (root / "C" / "answer").read_text().strip() == "only-build"
            assert not (root / "B" / "answer").exists()
            await phone.reload()
            await ready(phone, second["session_id"], True)
            await phone.tap("#contextTargets")
            await phone.get_by_role("menuitem", name="Studio / " + first["label"]).tap()
            await ready(phone, first["session_id"], True)
            assert await phone.evaluate(
                "()=>$('#taskContext').scrollWidth <= $('#taskContext').clientWidth+1"
            )
        await pg.click("#contextTargets")
        await pg.get_by_role("menuitem", name="Studio / " + first["label"]).click()
        await ready(pg, first["session_id"], False)
        await pg.keyboard.press("Control+Shift+m")
        await expect(draft(pg).locator("textarea")).to_have_value(data["goal"])
        await pg.reload()
        await ready(pg, first["session_id"], True)
        await until(
            pg,
            "()=>panels.size===2&&[...panels].every(p=>p.reusable()&&p.term.options.disableStdin)",
        )
        assert not errors, errors
    print(
        "Plan to CLI on two hosts, shared splits, phone input isolation and reconnect OK",
        flush=True,
    )
