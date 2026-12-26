"""Disposable ACP conversations across desktop panes and a touch client."""

import asyncio

from playwright.async_api import async_playwright, expect

from tests.ade_fixture import web_ade
from tests.ui import (
    browser_env,
    create_workspace,
    palette,
    pane_action,
    part,
    phone_back,
    sign_in,
)

AGENTS = "**/api/ade/studio/agents"


def chat(pg):
    return pg.locator("article.focused .agentChat")


async def start(pg, name, root):
    await pg.locator(".agentAdd").click()
    form = pg.locator(".agentDialog")
    await expect(form.get_by_label("Host")).to_have_value("studio")
    await expect(form.get_by_label("Profile")).to_have_value("Echo")
    await form.get_by_label("Name (optional)").fill(name)
    await form.get_by_label("Working directory").fill(str(root))
    await form.get_by_role("button", name="Start agent").click()
    await expect(form).to_have_count(0)
    await expect(chat(pg).locator(".agentWelcome")).to_contain_text(name)
    await expect(chat(pg).locator(".agentMeta strong")).to_have_text("Idle")


async def send(pg, text):
    field = chat(pg).locator("textarea")
    await field.fill(text)
    await expect(chat(pg).locator(".agentSend")).to_be_enabled()
    await field.press("Enter")


async def permissions(pg, phone):
    await send(pg, "permission")
    card = chat(pg).locator(".agentRequest")
    await expect(card).to_contain_text("example.txt")
    await expect(card.locator(".agentScope")).to_contain_text("Studio · /")
    await expect(card.locator("dt")).to_have_text(["File path", "Text"])
    await expect(card.locator("dd")).to_have_text(["./example.txt", "hello"])
    await card.locator("summary").click()
    await expect(card.locator("pre")).to_contain_text('"rawInput"')
    await card.locator("summary").click()
    await expect(card.get_by_role("button")).to_have_count(2)
    await expect(card).not_to_contain_text("Always")
    await expect(chat(pg).locator("[data-kind=tool]")).to_contain_text("Write file")
    # The overview on another device needs only the host's summary stream.
    await sign_in(phone, "zh-CN")
    await expect(phone.locator(".agentToggle")).to_contain_text("待授权")
    await phone.wait_for_function("() => layoutReady")
    if not await phone.locator("#agents").is_visible():
        await phone_back(phone).tap()
    await phone.locator(".agentRow").filter(has_text="Planner").tap()
    pane = chat(phone)
    await expect(pane.locator("textarea")).not_to_be_focused()
    allow = pane.get_by_role("button", name="允许一次")
    await expect(allow).to_be_visible()
    await expect(pane.locator(".agentRequest dt")).to_have_text(
        ["文件路径", "文本内容"]
    )
    assert await allow.evaluate("el => el.clientHeight >= 44")
    await allow.tap()
    await expect(card).to_have_count(0)
    approval = chat(pg).locator("[data-kind=permission] summary")
    await expect(approval).to_contain_text("Allow once")
    await approval.click()
    await expect(chat(pg).locator("[data-kind=permission] pre")).to_contain_text(
        "example.txt"
    )
    await expect(chat(pg).locator("[data-kind=agent]").last).to_have_text("Allowed")
    await expect(pane.locator(".agentRequest")).to_have_count(0)
    await pane.locator("textarea").fill("permission")
    await pane.locator("textarea").press("Enter")
    await expect(pane.locator("textarea")).to_have_value("permission\n")
    await pane.locator("textarea").fill("permission")
    await pane.locator(".agentSend").tap()
    await card.get_by_role("button", name="Deny").click()
    await expect(pane.locator("[data-kind=agent]").last).to_have_text("Rejected")
    await expect(pane.locator("[data-kind=permission]").last).to_contain_text("拒绝")
    await expect(pane.locator(".agentRequest")).to_have_count(0)
    await send(pg, "permission diff")
    await expect(card.locator("dt")).to_have_text(["File path", "Before", "After"])
    await expect(card.locator("dd")).to_have_text(
        ["guide.md", "hello", "<img src=x>\nnew line"]
    )
    await expect(card.locator("img")).to_have_count(0)
    await card.get_by_role("button", name="Deny").click()
    await expect(card).to_have_count(0)
    await send(pg, "permission extra")
    await expect(card.locator("pre")).to_be_visible()
    await expect(card.locator("pre")).to_contain_text('"replaceAll": true')
    await card.get_by_role("button", name="Deny").click()
    await expect(card).to_have_count(0)


async def collaborate(pg, phone, root):
    pane = chat(pg)
    await pane.locator("textarea").fill("planner draft")
    # A collaborator created from the composer is on the lead's host. It
    # becomes the pending recipient, without sending or navigating away.
    await pane.locator(".agentMode").select_option("delegate")
    await pane.locator(".agentAddPeer").click()
    form = pg.locator(".agentDialog")
    await expect(form.get_by_label("Host")).to_be_disabled()
    await expect(form.get_by_label("Working directory")).to_have_value(str(root))
    await form.get_by_label("Name (optional)").fill("Reviewer")
    await form.get_by_role("button", name="Start agent").click()
    await expect(pane.locator(".agentChoose option:checked")).to_contain_text(
        "Reviewer"
    )
    await expect(pane.locator("textarea")).to_have_value("planner draft")
    await pg.locator(".agentRow").filter(has_text="Reviewer").click()
    await expect(pane.locator("textarea")).to_have_value("")
    await pg.locator(".agentRow").filter(has_text="Planner").click()
    await expect(pane.locator("textarea")).to_have_value("planner draft")
    reports = pane.locator("[data-kind=report]")
    for index, mode in enumerate(("delegate", "grant"), start=1):
        await pane.locator(".agentMode").select_option(mode)
        await pane.locator(".agentChoose").select_option(index=1)
        await expect(pane.locator(".agentEffect")).to_contain_text("automatically")
        text = "inspect" if index == 1 else "delegate inspect"
        await send(pg, text)
        await expect(reports).to_have_count(index)
        await expect(reports.last).to_contain_text("Echo: inspect")
        await expect(pane.locator(".agentMode")).to_have_value("prompt")
        await expect(pane.locator(".agentMeta strong")).to_have_text("Idle")
        await expect(pane.locator(".agentTranscript")).to_contain_text(
            "Echo: Summarize this delegated result"
        )
    # No target is remembered for an ordinary turn after a one-use grant.
    await send(pg, "delegate not granted")
    await expect(pane.locator("[data-kind=agent]").last).to_have_text("Denied")
    await expect(reports).to_have_count(2)
    await reports.last.locator(".agentPeer").click()
    await expect(pane.locator("[data-kind=delegate]")).to_have_count(2)
    await expect(pane.locator("[data-kind=delegate]").last).to_contain_text(
        "Assigned by"
    )
    await expect(pane.locator(".agentTranscript")).not_to_contain_text("planner draft")
    await chat(phone).locator(".agentMode").select_option("delegate")
    await chat(phone).locator(".agentChoose").select_option(index=1)
    assert (
        await chat(phone)
        .locator(".agentControls")
        .evaluate("el => el.scrollWidth <= el.clientWidth + 1")
    )
    # A different client advances the selected peer. Never transfer an old
    # grant to a more recent turn just because the worker is idle again.
    await send(pg, "other client")
    await expect(chat(phone).locator(".agentEffect")).to_contain_text("重新选择")
    await chat(phone).locator("textarea").fill("hold")
    await expect(chat(phone).locator(".agentSend")).to_be_disabled()


async def lifecycle(pg):
    pane = chat(pg)
    await send(pg, "wait")
    await expect(pane.locator(".agentTranscript")).to_contain_text("Waiting")
    await part(pg, "closePane").click()
    row = pg.locator(".agentRow").filter(has_text="Reviewer")
    await expect(row).to_contain_text("Running")
    await row.click()
    await pane.locator(".agentStop").click()
    await expect(pane.locator("[data-kind=status]")).to_have_text("Canceled")
    await pane.locator(".agentEnd").click()
    await pg.locator(".confirmation .danger").click()
    await expect(pane.locator(".agentEnd")).to_have_text("Delete conversation")
    await expect(pane.locator(".agentComposer")).to_be_hidden()
    await expect(pane.locator(".agentTranscript")).to_contain_text("Waiting")
    # The server can reply after the user has moved on. Cleanup must target
    # the original background tab and leave the newly selected pane alone.
    started, resume = asyncio.Event(), asyncio.Event()

    async def delay_remove(route):
        if route.request.method == "POST":
            started.set()
            await resume.wait()
        await route.continue_()

    await pg.route(AGENTS, delay_remove)
    try:
        await pane.locator(".agentEnd").click()
        await pg.locator(".confirmation .danger").click()
        await asyncio.wait_for(started.wait(), timeout=5)
        await pg.locator(".agentRow").filter(has_text="Planner").click()
        await pane.locator("textarea").fill("preserved")
        resume.set()
        await expect(row).to_have_count(0)
    finally:
        resume.set()
        await pg.unroute(AGENTS, delay_remove)
    await expect(pane.locator("textarea")).to_have_value("preserved")
    await expect(pg.locator("#terminalTabs [role=tab]")).to_have_count(1)


async def split_and_reload(pg, root):
    await pg.locator(".agentRow").filter(has_text="Planner").click()
    await pg.locator("#splitX").click()
    await start(pg, "Independent", root)
    await send(pg, "second pane")
    await expect(chat(pg).locator("[data-kind=agent]")).to_have_text(
        "Echo: second pane"
    )
    await pg.locator(".agentRow").filter(has_text="Planner").click()
    await expect(chat(pg).locator("textarea")).to_be_focused()
    await expect(chat(pg).locator(".agentTranscript")).not_to_contain_text(
        "second pane"
    )
    await palette(pg, ">Previous pane")
    await expect(chat(pg).locator(".agentTranscript")).to_contain_text("second pane")
    await palette(pg, ">Previous pane")
    await expect(chat(pg).locator(".agentTranscript")).not_to_contain_text(
        "second pane"
    )
    await pg.evaluate("openPresetDialog()")
    await expect(pg.locator("#presetSave")).to_be_disabled()
    await expect(pg.locator("#presetDialog")).to_contain_text(
        "Agent conversations are skipped"
    )
    await pg.locator("#presetDialog .closeTool").click()
    await pg.reload()
    await expect(pg.locator(".agentChat")).to_have_count(2)
    assert await pg.evaluate(
        """() => currentWorkspace.name === 'Design' &&
            currentWorkspace.members.length === 2 &&
            agents.targets().every(t => workspaceOf(t) === currentWorkspace)"""
    )
    await expect(chat(pg).locator(".agentTranscript")).to_contain_text("Rejected")
    await expect(pg.locator("article:not(.focused) [data-kind=agent]")).to_have_text(
        "Echo: second pane"
    )
    # Delete one member of a split while its sibling has unsent work.
    await chat(pg).locator("textarea").fill("keep this draft")
    await pg.locator(".agentRow").filter(has_text="Independent").click()
    for label in ("End agent", "Delete conversation"):
        await chat(pg).get_by_role("button", name=label).click()
        await pg.locator(".confirmation .danger").click()
    await expect(pg.locator("article")).to_have_count(1)
    await expect(chat(pg).locator("textarea")).to_have_value("keep this draft")
    assert await pg.evaluate("() => currentWorkspace.members.length === 1")
    await pg.reload()
    await expect(chat(pg).locator(".agentTranscript")).to_contain_text("Rejected")
    await expect(pg.locator("article")).to_have_count(1)


async def lost_acknowledgement(pg, action="prompt", *, lose_lookup=False):
    calls = []
    release = asyncio.Event()

    async def lose_reply(route):
        if route.request.method != "POST":
            return await route.continue_()
        calls.append(route.request.post_data_json)
        await release.wait()
        response = await route.fetch()
        assert response.ok
        if len(calls) == 2 and not lose_lookup:
            return await route.fulfill(response=response)
        await route.abort()

    await pg.route(AGENTS, lose_reply)
    try:
        pane = chat(pg)
        try:
            await send(pg, "sent once")
            button = pane.locator(".agentSend")
            await expect(button).to_have_text("Sending")
            await expect(button).to_have_attribute("aria-busy", "true")
            await expect(button).to_be_disabled()
            await expect(pane.locator("textarea")).to_have_value("sent once")
            await expect(pane.locator("textarea")).not_to_be_editable()
            await expect(
                pane.locator("[data-kind=user]").filter(has_text="sent once")
            ).to_have_count(0)
        finally:
            release.set()
        await expect(button).to_have_attribute("aria-busy", "false")
        notice = pane.locator(".agentDelivery")
        if lose_lookup:
            await expect(notice).to_contain_text("Delivery unconfirmed")
            await expect(pane.locator(".agentSend")).to_be_disabled()
        else:
            await expect(pane.locator("textarea")).to_have_value("")
            await expect(notice).to_be_hidden()
        await expect(pane.locator(".agentTranscript")).to_contain_text(
            "Echo: sent once"
        )
        if lose_lookup:
            await expect(pane.locator("textarea")).to_have_value("sent once")
        sent, check = calls
        assert sent["action"] == action
        assert check == dict(sent, action="lookup_" + action)
    finally:
        await pg.unroute(AGENTS, lose_reply)


async def conversations(browser):
    errors = []
    async with (
        web_ade() as (root, _),
        await browser.new_page(viewport={"width": 1350, "height": 840}) as pg,
        await browser.new_page(
            viewport={"width": 360, "height": 780},
            is_mobile=True,
            has_touch=True,
            color_scheme="dark",
        ) as phone,
    ):
        for page in (pg, phone):
            page.on("pageerror", errors.append)
            page.set_default_timeout(7500)
        await sign_in(pg, "en", direct_keys=True)
        await pg.locator("#byWorkspace").click()
        await create_workspace(pg, "Design")
        await pg.locator("#byHost").click()
        await start(pg, "Planner", root)
        pane = chat(pg)
        field = pane.locator("textarea")
        text = "<img src=x onerror=alert(1)> 中文"
        await field.fill(text)
        await field.dispatch_event("keydown", {"key": "Enter", "isComposing": True})
        await field.press("Shift+Enter")
        await expect(field).to_have_value(text + "\n")
        await expect(pane.locator("[data-kind=user]")).to_have_count(0)
        await field.press("Control+Shift+Period")
        await expect(pg.locator("#quick")).to_be_hidden()
        await pg.click("#quickOpen")
        await expect(pg.locator("#quick")).to_be_visible()
        await pg.keyboard.press("Escape")
        await expect(field).to_have_value(text + "\n")
        assert await pane.evaluate(
            """el => el.dispatchEvent(new MouseEvent('contextmenu',
                {bubbles:true, cancelable:true}))"""
        )
        await pg.evaluate("() => openDirectoryView(active, 'changes')")
        await expect(pg.locator("article.focused .resourceArea")).to_be_visible()
        await pg.keyboard.press("Alt+1")
        await expect(field).to_be_focused()
        await field.press("Alt+2")
        await expect(field).to_be_focused()
        await palette(pg, ">Previous pane")
        await expect(pg.locator("article.focused .resourceArea")).to_be_focused()
        await pg.keyboard.press("Enter")
        await part(pg, "closePane").click()
        await expect(field).to_have_value(text + "\n")
        await expect(pane.locator("[data-kind=user]")).to_have_count(0)
        # The active conversation rides the list poll. A changed revision
        # must not need a second, unconditional transcript request.
        reads = []

        def record(request):
            if request.method == "GET" and "/api/ade/studio/agents?" in request.url:
                reads.append(request.url)

        pg.on("request", record)
        await send(pg, text)
        await expect(pane.locator("[data-kind=agent]")).to_have_text("Echo: " + text)
        pg.remove_listener("request", record)
        assert reads and all("id=" in url and "detail_since=" in url for url in reads)
        await expect(pane.locator("img")).to_have_count(0)
        await expect(field).to_have_value("")
        await expect(field).to_be_focused()
        await permissions(pg, phone)
        await collaborate(pg, phone, root)
        await lost_acknowledgement(pg)
        await lifecycle(pg)
        await split_and_reload(pg, root)
    assert not errors, errors


async def tasks(browser):
    errors = []
    async with (
        web_ade() as (root, _),
        await browser.new_page(viewport={"width": 1190, "height": 754}) as pg,
        await browser.new_page(
            viewport={"width": 340, "height": 712}, is_mobile=True, has_touch=True
        ) as phone,
    ):
        for page in (pg, phone):
            page.on("pageerror", errors.append)
            page.set_default_timeout(7500)
        await sign_in(pg, "en")
        await pg.locator("#byWorkspace").click()
        await create_workspace(pg, "Team")
        await start(pg, "Coordinator", root)
        await expect(pg.locator(".agentRow")).to_be_hidden()
        await pane_action(pg, "Link to a new task")
        await expect(pg.locator("#taskMode")).to_have_value("link")
        await expect(pg.locator("#taskPrimary option:checked")).to_contain_text(
            "Coordinator"
        )
        await pg.fill("#taskTitle", "Release workflow")
        await pg.fill("#taskGoal", "Check the release before publishing.")
        await pg.locator("#taskSave").click()
        task = pg.locator(".taskTerminal")
        await expect(task).to_contain_text("Primary agent")
        await expect(task.locator(".taskReply,.taskPeek")).to_have_count(0)
        open_chat = task.get_by_role("button", name="Open conversation")
        await open_chat.click()
        field = chat(pg).locator("textarea")
        await field.fill("Notes")
        await pg.locator("#contextGoal").click()
        await expect(field).to_have_value("Notes\nCheck the release before publishing.")
        await expect(chat(pg).locator("[data-kind=user]")).to_have_count(0)
        await pg.click("#contextCheck")
        await pg.fill("#checkName", "Smoke")
        await pg.fill("#checkCommand", "/bin/true")
        await pg.click("#checkRun")
        await expect(pg.locator(".checkResult")).to_contain_text("Passed · 0")
        await open_chat.click()
        await pg.click("#contextTargets")
        await pg.get_by_role("menuitem", name="Add check results to draft").click()
        report = await field.input_value()
        assert report.startswith("Notes\n") and "Passed (0)" in report
        assert "Smoke" in report and "/bin/true" not in report
        await expect(chat(pg).locator("[data-kind=user]")).to_have_count(0)
        await send(pg, "wait")
        await expect(chat(pg).locator(".agentTranscript")).to_contain_text("Waiting")
        await pg.locator("#tasksOpen").click()
        await expect(pg.locator(".taskRow")).to_contain_text("Working")
        await open_chat.click()
        await chat(pg).locator(".agentStop").click()
        await expect(chat(pg).locator("[data-kind=status]")).to_have_text("Canceled")
        await send(pg, "permission")
        await expect(pg.locator("#inboxOpen b")).to_have_text("1")
        await pg.locator("#inboxOpen").click()
        await expect(pg.locator(".taskRow")).to_contain_text("Release workflow")
        await expect(task).to_contain_text("Permission required")
        await open_chat.click()

        # Reopen the same pending conversation from two independent entry
        # points, without duplicate starts or a terminal input grant.
        await part(pg, "closePane").click()
        member = pg.locator(".workspaceSession").filter(has_text="Coordinator")
        await member.locator("button").first.click()
        await expect(chat(pg).locator(".agentRequest")).to_be_visible()
        await part(pg, "closePane").click()
        await palette(pg, "Release workflow")
        await expect(chat(pg).locator(".agentRequest")).to_be_visible()
        await chat(pg).locator("textarea").fill("private draft")
        await pg.locator("#machineOpen").click()
        async with pg.expect_navigation(wait_until="domcontentloaded"):
            await pg.locator("#logout").click()
        await expect(pg.locator("#login")).to_be_visible()
        await expect(pg.locator(".agentRow,.agentChat")).to_have_count(0)
        assert await pg.evaluate(
            "async () => (await fetch('/api/ade/studio/agents')).status === 401"
        )
        await sign_in(pg, "en")
        await expect(chat(pg).locator(".agentRequest")).to_be_visible()
        await expect(chat(pg).locator("textarea")).to_have_value("")

        await sign_in(phone, "zh-CN")
        await expect(phone.locator("#inboxOpen b")).to_have_text("1")
        await phone.wait_for_function("() => layoutReady")
        if not await phone.locator("#inboxOpen").is_visible():
            await phone_back(phone).tap()
        await phone.locator("#inboxOpen").tap()
        await phone.locator(".taskRow").filter(has_text="Release workflow").tap()
        await phone.get_by_role("button", name="打开对话").tap()
        await expect(chat(phone).locator(".agentMeta strong")).to_have_text("等待授权")
        await expect(chat(phone).locator(".agentScope")).to_have_text(
            f"Studio · {root}"
        )
        assert (
            await chat(phone)
            .locator(".agentMeta strong")
            .evaluate(
                "el => el.clientHeight <= Math.ceil(parseFloat(getComputedStyle(el).lineHeight))"
            )
        )
        await chat(phone).get_by_role("button", name="允许一次").tap()
        await expect(chat(pg).locator("[data-kind=agent]").last).to_have_text("Allowed")
        await expect(pg.locator("#inboxOpen b")).to_be_hidden()
        await expect(pg.locator(".agentRow")).to_have_count(1)
    assert not errors, errors


async def inbox(browser):
    """One task, two conversations and an unrelated failed check."""
    errors = []
    async with (
        web_ade() as (root, _),
        await browser.new_page(viewport={"width": 1280, "height": 740}) as pg,
        await browser.new_page() as peer,
    ):
        for page in (pg, peer):
            page.on("pageerror", errors.append)
            page.set_default_timeout(7500)
        await sign_in(pg, "en")
        await start(pg, "Reviewer", root)
        await pg.click("#splitX")
        await start(pg, "Lead", root)
        await pane_action(pg, "Link to a new task")
        await pg.fill("#taskTitle", "Release")
        await pg.fill("#taskGoal", "Check the release.\n" * 15)
        await pg.click("#taskMore summary")
        await pg.locator("#taskOthers label").filter(has_text="Reviewer").click()
        await pg.click("#taskSave")
        cards = pg.locator(".taskTerminal")
        await expect(cards).to_have_count(2)
        await pg.click(".newCheck")
        await pg.fill("#checkName", "Smoke")
        await pg.fill("#checkCommand", "/bin/false")
        await pg.click("#checkRun")
        await expect(pg.locator(".checkResult")).to_contain_text("Check failed")
        await cards.first.locator(".primary").click()
        draft = chat(pg).locator("textarea")
        await draft.fill("Lead draft")
        await sign_in(peer, "en")
        await peer.locator(".agentRow").filter(has_text="Reviewer").click()
        await send(peer, "permission")
        await expect(pg.locator(".attentionRow")).to_contain_text("Reviewer")
        await expect(draft).to_be_focused()
        await pg.click("#inboxOpen")
        row = pg.locator(".taskRow")
        await expect(row).to_contain_text(f"Studio · Reviewer · {root}")
        await expect(row).not_to_contain_text("Smoke")
        await expect(cards.first).to_contain_text("Permission required")
        await expect(cards.last).to_contain_text("Primary agent")
        button = cards.first.locator(".primary")
        await expect(button).to_be_in_viewport()
        await pg.keyboard.press("Enter")
        await expect(button).to_be_focused()

        # The peer resolves the request before we activate it. The next
        # keystroke must never open the primary pane or run a check.
        await chat(peer).get_by_role("button", name="Deny").click()
        await expect(row).to_contain_text("Smoke")
        await expect(pg.locator("#taskDetail")).to_be_focused()
        await row.press("Enter")
        await expect(pg.locator(".taskLocateCheck")).to_be_focused()
        await pg.keyboard.press("Enter")
        await expect(pg.locator(".checkResult")).to_be_focused()
        await pg.click(".checkAck")
        await expect(row).to_have_count(0)
        await send(peer, "permission")
        await expect(row).to_contain_text("Reviewer")
        await row.press("Enter")
        await pg.keyboard.press("Enter")
        await expect(chat(pg).locator(".agentRequest")).to_be_visible()
        await expect(pg.locator("article:not(.focused) .agentInput")).to_have_value(
            "Lead draft"
        )
        await chat(pg).get_by_role("button", name="Deny").click()
        await expect(pg.locator("#inboxOpen b")).to_be_hidden()

        # An unexpected exit stays inspectable after a local acknowledgement.
        await send(pg, "exit")
        await expect(pg.locator("#inboxOpen b")).to_have_text("1")
        await pg.click("#inboxOpen")
        await expect(row).to_contain_text("Reviewer")
        await pg.click(".taskReadFailure")
        await expect(row).to_have_count(0)
        await expect(pg.locator(".attentionRow")).to_have_count(0)
        await expect(peer.locator("#inboxOpen b")).to_have_text("1")
        await pg.reload()
        await pg.click("#tasksOpen")
        await expect(cards.last).to_contain_text("Read")
        await cards.first.locator(".primary").click()
        await chat(pg).locator(".agentEnd").click()
        await pg.locator(".confirmation .danger").click()
        await expect(chat(pg).locator(".agentEnd")).to_have_text("Delete conversation")
        await pg.click("#tasksOpen")
        await expect(cards.first).to_contain_text("Ended")
        await expect(pg.locator("#inboxOpen b")).to_be_hidden()
    assert not errors, errors


async def report_inbox(browser):
    """Reports remain actionable when the lead is hidden or has ended."""
    errors = []
    async with (
        web_ade() as (root, _),
        await browser.new_page() as pg,
        await browser.new_page() as peer,
    ):
        for page in (pg, peer):
            page.on("pageerror", errors.append)
            page.set_default_timeout(7500)
        await sign_in(pg, "en")
        await start(pg, "Analyst", root)
        await start(pg, "Lead", root)
        await sign_in(peer, "zh-CN")
        await peer.locator(".agentRow").filter(has_text="Analyst").click()
        draft = chat(peer).locator("textarea")
        await draft.fill("Working notes")
        await expect(peer.locator("#inboxOpen b")).to_be_hidden()
        pending = "[data-kind=report][data-pending=true]"
        reports = chat(pg).locator(pending)
        for count, task in enumerate(("first pass", "second pass"), start=1):
            await chat(pg).locator(".agentMode").select_option("request_report")
            await chat(pg).locator(".agentChoose").select_option(index=1)
            await send(pg, task)
            await expect(reports).to_have_count(count)
        await expect(peer.locator(".attentionRow")).to_contain_text("报告待审 · 2")
        await expect(draft).to_be_focused()
        await peer.click("#inboxOpen")
        row = peer.locator(".taskRow")
        await expect(row).to_contain_text("Lead")
        await expect(row).to_contain_text("报告待审 · 2")
        await expect(peer.locator(".taskPending .primary")).to_have_text("查看协作报告")
        await row.press("Enter")
        await peer.keyboard.press("Enter")
        first = chat(peer).locator(pending).first
        await expect(first).to_be_focused()
        await expect(first).to_contain_text("Echo: first pass")
        await peer.locator(".agentRow").filter(has_text="Analyst").click()
        await peer.click("#inboxOpen")

        # A fresh permission takes precedence without losing either report.
        await send(pg, "permission")
        await expect(row).to_contain_text("等待授权")
        await expect(peer.locator(".taskPending .primary")).to_have_text("打开对话")
        await chat(pg).get_by_role("button", name="Deny").click()
        await expect(row).to_contain_text("报告待审 · 2")
        await chat(pg).locator(".agentEnd").click()
        await pg.locator(".confirmation .danger").click()
        await expect(peer.locator(".taskPending")).to_contain_text("已结束")
        await row.press("Enter")
        await expect(peer.locator(".taskReport")).to_be_focused()
        await peer.keyboard.press("Enter")
        await expect(first).to_be_focused()
        await expect(first).to_be_in_viewport()
        await expect(first).to_contain_text("Echo: first pass")
        await expect(first.locator(".agentSummarize")).to_be_disabled()
        await first.locator(".agentReview").click()
        await expect(reports).to_have_count(1)
        await pg.locator(".attentionRow").click()
        await expect(reports).to_be_focused()
        await expect(reports).to_contain_text("Echo: second pass")
        await reports.locator(".agentReview").click()
        for page in (pg, peer):
            await expect(page.locator("#inboxOpen b")).to_be_hidden()
            await expect(page.locator(".attentionRow")).to_have_count(0)
        await peer.locator(".agentRow").filter(has_text="Analyst").click()
        await expect(draft).to_have_value("Working notes")
    assert not errors, errors


async def main():
    async with (
        async_playwright() as p,
        await p.chromium.launch(env=browser_env()) as browser,
    ):
        await conversations(browser)
        await tasks(browser)
        await inbox(browser)
        await report_inbox(browser)


if __name__ == "__main__":
    asyncio.run(main())
