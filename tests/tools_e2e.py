"""Run independently selectable workflows with a fresh browser context and Rex."""

import argparse
import asyncio
from unittest.mock import patch

from playwright.async_api import expect

from probe import cli
from rexapi import TERM, Rex, attach
from tests import draft_checks, ghostty_checks, idle_checks, tab_checks
from tests.git_fixture import git
from tests.isolated import run_scenarios
from tests.local_checks import TOOLS, scenarios
from tests.ui import (
    enable_restored,
    palette,
    pane_action,
    part,
    ready,
    select_session,
    session_button,
    terminal_page,
    until,
)


async def ports(pg, path, base):
    port_file = base / "port"
    script = """import socket,sys
from pathlib import Path
s=socket.socket()
s.bind(('127.0.0.1',0))
s.listen()
Path('port').write_text(str(s.getsockname()[1]))
input()
s.close()
print('closed')
input()
sys.exit(7)
"""
    sid = cli(
        path,
        "new",
        "web-fixture",
        "--cwd",
        str(base),
        "--shell=none",
        "--",
        "/usr/bin/python3",
        "-u",
        "-c",
        script,
    )
    async with asyncio.timeout(5):
        while not port_file.exists():
            await asyncio.sleep(0.02)
    address = "127.0.0.1:" + port_file.read_text()
    await select_session(pg, sid)
    button = part(pg, "panePorts")
    await expect(button).to_have_attribute("data-count", "1")
    await button.click()
    await expect(pg.locator("#portsPopover")).to_be_visible()
    await expect(pg.locator("#terminalPorts")).to_contain_text(address)
    await expect(pg.locator("#terminalPorts button")).to_have_count(1)
    await pg.context.grant_permissions(["clipboard-read", "clipboard-write"])
    await pg.locator("#terminalPorts button").click()
    await until(pg, "async s=>(await navigator.clipboard.readText())===s", address)
    async with Rex(path) as r:
        ref = await attach(r, sid)
        await r.call(TERM + ".write", **ref, args={"data": "\n"})
        await expect(button).to_be_hidden(timeout=10000)
        await expect(pg.locator("#terminalPorts")).to_contain_text("No listening ports")
        await expect(pg.locator("#portsPopover")).to_be_visible()
        await pg.keyboard.press("Escape")
        await expect(pg.locator("#portsPopover")).to_be_hidden()
        await palette(pg, ">Terminal details")
        await expect(pg.locator("#detailsPane")).to_be_visible()
        await expect(pg.locator("#terminalDetails")).to_be_hidden()
        await pg.click('#inspectorTabs [data-tab="changes"]')
        await expect(pg.locator("#changesPane")).to_be_visible()
        await expect(pg.locator("#changesNotice")).to_contain_text(
            "Not a Git repository"
        )
        await pg.click("#inspectorClose")

        def init_git():
            git(base, "init", "-q", "-b", "main")
            git(base, "config", "user.email", "t@example.com")
            git(base, "config", "user.name", "T")
            (base / "hello.py").write_text("a = 1\n")
            git(base, "add", "hello.py")
            git(base, "commit", "-qm", "init")
            (base / "hello.py").write_text("a = 2\n")

        await asyncio.to_thread(init_git)
        await pg.evaluate("window.openInspector('changes')")
        await expect(
            pg.locator('#inspectorTabs [data-tab="changes"]')
        ).to_have_attribute("data-count", "2")
        await pg.locator('#changesList button[data-file="hello.py"]').click()
        await expect(pg.locator("#diffView")).to_be_visible()
        await pg.click("#diffViewed")
        await expect(pg.locator("#diffViewed")).to_have_attribute(
            "aria-pressed", "true"
        )
        await expect(
            pg.locator('#changesList button[data-file="hello.py"]')
        ).to_have_class("active viewed")
        row = pg.locator("#diffLines .diffLine.add").first
        await row.hover()
        await row.locator(".diffCommentBtn").click()
        await pg.locator(".diffCommentForm .diffEndLine").fill("3")
        await pg.locator(".diffCommentForm input[type=text]").fill("Rename variable")
        await pg.locator(".diffCommentForm input[type=text]").press("Enter")
        await expect(pg.locator("#reviewBar")).to_be_visible()
        await expect(pg.locator("#reviewCount")).to_contain_text("1")
        await pg.locator(".diffCommentItem button[title='Edit']").click()
        await pg.locator(".diffCommentItem input").fill("Use clear name")
        await pg.locator(".diffCommentItem input").press("Enter")
        assert await pg.evaluate(
            "JSON.parse(sessionStorage.rexReviewComments || '[]').some(c=>c.endLine===3 && c.text==='Use clear name')"
        )
        await pg.click("#changesScope [data-scope='workspace']")
        await expect(pg.locator("#changesList .changesRepoHead")).to_be_visible()
        await pg.click("#changesScope [data-scope='pane']")
        await pg.locator('#changesList button[data-file="hello.py"]').click()
        await pg.click("#reviewSend")
        await expect(pg.locator(".terminalDraft[open] textarea")).to_have_value(
            "Please address these review comments:\n- @hello.py#L1-L3: Use clear name\n"
        )
        await pg.keyboard.press("Escape")
        await pg.locator("#diffLines .diffLine.add .diffNum").nth(1).click()
        await expect(pg.locator("#filesPane")).to_be_visible()
        await expect(pg.locator("#fileName")).to_contain_text("hello.py")
        await pg.click("#inspectorClose")
        await palette(pg, ">Workspace layout presets")
        await expect(pg.locator("#presetDialog")).to_be_visible()
        await pg.fill("#presetName", "Dev pair")
        await pg.click("#presetSave")
        await expect(pg.locator("#presetList .presetRow")).to_have_count(1)
        await expect(pg.locator("#presetList")).to_contain_text("Dev pair")
        await pg.locator("#presetList .presetRow button[title='Delete']").click()
        await expect(pg.locator("#presetEmpty")).to_be_visible()
        await pg.keyboard.press("Escape")
        await r.call(TERM + ".write", **ref, args={"data": "\n"})
    await expect(part(pg, "status")).to_contain_text("Exit code 7")
    print("Listening port popover, inspector tabs, loopback copy and exit code OK")
    await pg.evaluate(
        "() => createSession('local',{cwd:'/tmp/missing-'+crypto.randomUUID()})"
    )
    await until(pg, "active.reusable() && !term.options.disableStdin")
    await expect(pg.locator("#undoNotices")).to_contain_text("Check the new terminal")
    print("Missing directory falls back with a warning OK")


async def check_theme(pg):
    await pane_action(pg, "Fit to window")
    await until(pg, "active.owner==='self'")
    palette_changes = []
    call = Rex.call

    async def observe(r, method, **payload):
        result = await call(r, method, **payload)
        if method == TERM + ".set_theme":
            palette_changes.append(payload["args"]["scheme"])
        return result

    with patch.object(Rex, "call", observe):
        await pg.click("#machineOpen")
        await pg.uncheck("#syncTheme")
        await pg.select_option("#theme", "light")
        await pg.select_option("#theme", "dark")
        await pg.click("#machineClose")
        await pane_action(pg, "Fit to window")
        await pg.click("#terminalInputToggle")
        await until(pg, "active.reusable() && term.options.disableStdin")
        assert not palette_changes, palette_changes
        assert await pg.evaluate("active.owner === 'self'")
        await pg.click("#machineOpen")
        await pg.check("#syncTheme")
        await pg.select_option("#theme", "light")
        await pg.click("#machineClose")
        await pg.click("#terminalInputToggle")
        await until(pg, "active.reusable() && !term.options.disableStdin")
        await pane_action(pg, "Fit to window")
        async with asyncio.timeout(5):
            while not palette_changes:
                await asyncio.sleep(0.02)
        assert palette_changes == ["light"], palette_changes
    print("Opt-out, read-only theme change, size grant and one theme sync OK")


async def inspect(pg, other, first):
    await pane_action(pg, "Fit to window")
    await until(pg, "active.owner==='self'")
    await other.emulate_media(color_scheme="dark")
    await enable_restored(other, first)
    await until(other, "active.owner==='other'")
    await pane_action(other, "命令面板")
    await other.fill("#quickQuery", ">终端详情")
    await other.press("#quickQuery", "Enter")
    changes = []
    call = Rex.call

    async def track_theme(r, method, **payload):
        result = await call(r, method, **payload)
        if method == TERM + ".set_theme":
            changes.append(payload["args"]["scheme"])
        return result

    with patch.object(Rex, "call", track_theme):
        await other.get_by_role("button", name="接管尺寸").click()
        await until(other, "active.owner==='self'")
        await until(pg, "active.owner==='other'")
        await other.get_by_role("button", name="交还尺寸").click()
        # Rex returns the claim to the previous owner when it is still queued.
        await until(other, "active.owner==='other'")
        await other.keyboard.press("Escape")
        await until(pg, "active.owner==='self'")
        async with asyncio.timeout(3):
            while len(changes) < 2:
                await asyncio.sleep(0.02)
        assert changes == ["dark", "light"], changes
    print("Explicit size takeover and release OK")


async def network(pg, path, sid):
    original = Rex.stream
    streams = []

    async def stream(r, ref, offset=None):
        reply = await original(r, ref, offset)
        if ref["session_id"] == sid:
            streams.append((r, offset))
        return reply

    def abort(ws):
        # Force loss at the transport layer without sending a normal CLOSE.
        ws._response.connection.transport.abort()

    async def exactly_once(marker):
        await until(
            pg,
            """marker=>Array.from({length:term.buffer.active.length},(_,i)=>
              term.buffer.active.getLine(i)?.translateToString(true)).join("").split(marker).length===2""",
            marker,
        )

    # A fit in flight can legitimately make Rex require a fresh snapshot.
    # Keep the size fixed for the two byte-level resumption checks.
    auto_fit = await pg.evaluate("prefs.autoFit")
    await pg.evaluate("prefs.autoFit=false")
    notice = pg.locator("#pasteStatus")
    with patch.object(Rex, "stream", stream):
        await pane_action(pg, "Reconnect")
        await ready(pg, sid, False)
        rex = streams[-1][0]
        generation = await pg.evaluate("generation")
        await part(pg, "draftOpen").click()
        await pg.fill(".terminalDraft textarea", "not sent")
        await pg.keyboard.press("Escape")
        for n in range(2):
            if n:
                await ready(pg, sid, False)
                await pg.evaluate("term.input('prior-data-key')")
                await exactly_once("prior-data-key")
            if not n:
                # Delay the recovery acknowledgement until the user locks the page.
                await pg.evaluate("""() => {
                    const receive = socket.onmessage;
                    socket.onmessage = event => {
                        if (typeof event.data !== "string" ||
                            JSON.parse(event.data).type !== "access") return receive(event);
                        socket.onmessage = receive;
                        window.finishResume = () => receive(event);
                    };
                }""")
            abort(rex.data)
            async with asyncio.timeout(5):
                while len(streams) < n + 2:
                    await asyncio.sleep(0.03)
            assert streams[-1][1] and streams[-1][0] is rex
            if not n:
                await until(pg, "!!window.finishResume")
                assert await pg.evaluate(
                    "term.options.disableStdin && !active.reusable()"
                )
                await pg.evaluate("term.input('offline-key')")
                await pg.click("#terminalInputToggle")
                await pg.evaluate("finishResume()")
                await ready(pg, sid, True)
                await pg.click("#terminalInputToggle")
            await ready(pg, sid, False)
            assert await pg.evaluate("generation") == generation
            await expect(notice).to_contain_text(
                "Check your last input" if n else "Output restored"
            )
            marker = "resume-sentinel-" + str(n)
            async with Rex(path) as sender:
                ref = await attach(sender, sid)
                await sender.call(TERM + ".write", **ref, args={"data": marker})
            await exactly_once(marker)
            assert await pg.evaluate("""!Array.from({length:term.buffer.active.length},(_,i)=>
                term.buffer.active.getLine(i)?.translateToString(true)).join("").includes("offline-key")""")
        await ready(pg, sid, False)
        await pg.evaluate("term.input('prior-control-key')")
        await exactly_once("prior-control-key")
        # The first TCP dial after an outage can fail before any welcome.
        # It must not consume the short-lived token or switch client identity.
        original_connect = Rex.connect
        dial_failed = False

        async def flaky_connect(r, *args, **kwargs):
            nonlocal dial_failed
            if not dial_failed and r.reconnect_token == rex.reconnect_token:
                dial_failed = True
                raise ConnectionError("test dial failed")
            return await original_connect(r, *args, **kwargs)

        with patch.object(Rex, "connect", flaky_connect):
            abort(rex.ws)
            await until(pg, "old=>generation>old && active.reusable()", generation)
        assert dial_failed
        await ready(pg, sid, False)
        assert streams[-1][1] is None and streams[-1][0].resumed
        assert streams[-1][0].client_id == rex.client_id
        await expect(notice).to_contain_text("Check your last input")
        for marker in ("prior-data-key", "prior-control-key"):
            await exactly_once(marker)
        await pg.evaluate("value=>prefs.autoFit=value", auto_fit)
        await ready(pg, sid, False)
        await part(pg, "draftOpen").click()
        await expect(pg.locator(".terminalDraft textarea")).to_have_value("not sent")
        await pg.keyboard.press("Escape")
        print(
            "Two data resumptions, fresh control snapshot, identity, draft and writable return OK"
        )


async def activity(pg, path, base):
    await pg.evaluate("""() => {
      window.reports=[];
      window.Notification=class {
        static permission="granted";
        static async requestPermission(){return this.permission}
        constructor(title,args){reports.push([title,args]);}
      };
      window.background=false;
      Object.defineProperty(document,"hidden",{get:()=>background,configurable:true});
    }""")
    script = r"""read start
printf '\033]9;4;1;47\007'
read wait
printf '\033]7501;state=blocked:kind=question:app=fixture:id=sub\007'
read duplicate
printf '\033]7501;state=blocked:kind=question:app=fixture:id=sub:progress=48\007'
read another
printf '\033]7501;state=blocked:kind=question:app=fixture:id=sub:progress=49\007'
read done
printf '\033]9;4;0\007\033]7501;state=done:app=fixture:id=sub\007'
read bell
printf '\033]9;private test body\007\007'
read end"""
    sid = cli(
        path,
        "new",
        "event-source",
        "--cwd",
        str(base),
        "--shell=none",
        "--",
        "sh",
        "-c",
        script,
    )
    row = session_button(pg, sid)
    badge = row.locator(".activity")
    await expect(row).to_be_visible()
    await pg.click("#overviewOpen")
    await pg.click("#notifyToggle")
    await expect(pg.locator("#notifyToggle")).to_have_attribute("aria-pressed", "true")
    await pg.evaluate(
        "background=true; document.dispatchEvent(new Event('visibilitychange'))"
    )
    async with Rex(path) as r:
        ref = await attach(r, sid)

        async def advance():
            await r.call(TERM + ".write", **ref, args={"data": "go\n"})

        await advance()
        await expect(badge).to_have_text("47%")
        async with pg.expect_response("**/api/local/overview"):
            await pg.click("#overviewRefresh")
        await until(
            pg,
            """() => !supportsTerminal('local','nonexistent') &&
            document.querySelector('#overviewGrid').textContent.includes('47%')""",
        )
        await expect(badge).to_have_text("47%")
        await advance()
        await expect(badge).to_have_text("Blocked")
        await expect(pg.locator("#overviewOpen")).to_have_attribute("data-tasks", "1")
        await expect(pg.locator("#triageWaiting")).not_to_have_js_property(
            "hidden", True
        )
        await expect(pg.locator("#attentionBox")).to_be_visible()
        await pg.locator("#attentionBox .attentionPeek").first.click()
        await expect(pg.locator("#attentionBox .attentionSnippet")).to_be_visible()
        await pg.locator("#attentionBox .attentionPeek").first.click()
        await expect(pg.locator("#attentionBox .attentionSnippet")).to_have_count(0)
        assert await pg.title() == "(1) Rex · Workspace"
        await pg.click("#activityFilters [data-state=blocked]")
        await expect(
            pg.locator("#overviewGrid button[data-session]:visible")
        ).to_have_count(1)
        await expect(pg.locator("#overviewGrid")).to_contain_text("Question")
        await pg.click('#activityGroup [data-group="workspace"]')
        await expect(pg.locator("#overviewGrid")).to_contain_text("Unassigned")
        await pg.click('#activityGroup [data-group="priority"]')
        await expect(pg.locator("#overviewGrid")).to_contain_text("By priority")
        # A progress frame arrives while the user is opening the preview.
        await pg.locator("#overviewGrid .overviewPreview").hover()
        await pg.mouse.down()
        try:
            await advance()
            await expect(pg.locator("#overviewGrid")).to_contain_text("48%")
        finally:
            await pg.mouse.up()
        await expect(pg.locator("#overviewDetail")).to_be_visible()
        await expect(pg.locator(".overviewDetailRecords")).to_contain_text("48%")
        await pg.click('#activityGroup [data-group="host"]')
        await expect(pg.locator("#overviewGrid")).to_contain_text("48%")
        assert await pg.evaluate("reports.length===1")
        # The host view must keep the main button usable during updates too.
        await pg.locator("#overviewGrid .overviewName b").hover()
        await pg.mouse.down()
        try:
            await advance()
            await expect(pg.locator("#overviewGrid")).to_contain_text("49%")
        finally:
            await pg.mouse.up()
        await ready(pg, sid, False)
        await pg.click("#overviewOpen")
        await pg.click("#nextWaiting")
        await ready(pg, sid, False)
        await expect(pg.locator("#triageWaiting")).to_be_visible()
        await pg.keyboard.press("Control+Shift+k")
        await pg.fill("#quickQuery", "!")
        await expect(pg.locator("#quickResults [role=option]")).to_have_count(1)
        await pg.keyboard.press("Escape")
        await pg.keyboard.press("Alt+n")
        await ready(pg, sid, False)
        await advance()
        await expect(badge).to_have_text("Done")
        await advance()
        await until(pg, "reports.length===3")
        assert await pg.evaluate(
            "!JSON.stringify(reports).includes('private') && !JSON.stringify(reports).includes('event-source')"
        )
    await pg.evaluate(
        "background=false; document.dispatchEvent(new Event('visibilitychange'))"
    )
    await expect(pg).to_have_title("Rex · Workspace")
    print(
        "OSC progress, child priority, notification privacy, no duplicate transitions and next waiting OK"
    )


async def history(pg, path):
    await pg.context.grant_permissions(["clipboard-read", "clipboard-write"])
    await pg.keyboard.type("demo")
    await until(
        pg, "term.buffer.active.getLine(0).translateToString(true).includes('demo')"
    )
    await palette(pg, ">Export history")
    await expect(pg.locator("#terminalPorts")).to_contain_text("No listening ports")
    for fmt in ["text", "html", "vt"]:
        async with pg.expect_download() as saved:
            await pg.click("#captureActions [data-capture=" + fmt + "]")
        data = (await (await saved.value).path()).read_bytes()
        assert b"demo" in data
        if fmt == "html":
            assert b"Content-Security-Policy" in data
    await pg.keyboard.press("Escape")
    print("Port inspection and three history formats OK")

    # More than one format RPC, but within the fixture's scrollback.
    line = "中测文" * 10 + "✅"
    sid = cli(
        path,
        "new",
        "long-history",
        "--shell=none",
        "--",
        "/usr/bin/python3",
        "-u",
        "-c",
        "import sys;print('\\n'.join(f'{i:04d}-'+sys.argv[1] for i in range(4400)));print('history-ready');input()",
        line,
    )
    await pg.click("#terminalInputToggle")
    await session_button(pg, sid).click()
    await ready(pg, sid, True)
    await until(
        pg,
        """()=>Array.from({length:term.rows},(_,i)=>
        term.buffer.active.getLine(term.buffer.active.baseY+i)?.translateToString(true)).includes("history-ready")""",
    )
    await palette(pg, ">Export history")
    await pg.click("#clipboardHelp summary")
    await expect(pg.locator("#clipboardHelp")).to_contain_text("Ctrl+Insert")
    async with pg.expect_download() as saved:
        await pg.click("#captureActions [data-capture=text]")
    data = (await (await saved.value).path()).read_bytes()
    assert len(data) > 256 << 10
    expected = [f"{i:04d}-{line}" for i in range(4400)] + ["history-ready"]
    assert data.decode().rstrip().splitlines() == expected
    await pg.click("#captureActions [data-capture=copy]")
    await expect(pg.locator("#detailsMessage")).to_contain_text("Copied")
    assert (
        await pg.evaluate("navigator.clipboard.readText()")
    ).rstrip().splitlines() == expected
    await pg.keyboard.press("Escape")
    print("Read-only history export and clipboard with 4,400 Unicode lines OK")


async def run(case, browser, root, path):
    base = (root / "home" if case in ("paths", "links") else root) / "demo & 中文"
    base.mkdir()
    if case in ("paths", "drafts"):
        (base / "folder").mkdir()
        (base / "folder" / "it's 中文.js").write_text("42")
        (base / "hello world.txt").write_text("sample")

    def create(name, *command):
        return cli(
            path, "new", name, "--cwd", str(base), "--shell=none", "--", *command
        )

    if case == "ghostty":
        first = create("native", "/usr/bin/python3", "-c", ghostty_checks.PROGRAM)
        second = create("other", "cat")
        async with terminal_page(browser) as pg:
            return await ghostty_checks.exercise(pg, first, second, base)
    if case == "links":
        first = create(
            "fixture-a",
            "sh",
            "-c",
            r"""stty -echo; while IFS= read -r line; do printf '\033[2J\033[H%s' "$line"; done""",
        )
    elif case == "paths":
        first = create(
            "fixture-a",
            "sh",
            "-c",
            'IFS= read -r line; printf \'%s\' "$line" > "$1"; cat',
            "paths",
            str(base.parent / "received"),
        )
    else:
        first = create("fixture-a", "cat")
    if case in ("workspaces", "idle", "tabs", "navigation", "drafts"):
        second = create("fixture-b", "sh", "-c", "read line")
    async with terminal_page(browser) as pg:
        if case == "sync":
            return await tab_checks.sync(browser, pg, first)
        if case == "theme":
            # Locking keeps size ownership, so the initial applied theme
            # must differ from the one we expect after the manual fit.
            await pg.emulate_media(color_scheme="dark")
            await until(pg, 'document.documentElement.dataset.theme === "dark"')
        await select_session(pg, first)
        if case == "idle":
            await idle_checks.exercise(browser, pg, first, second)
        elif case == "workspaces":
            await tab_checks.workspaces(pg, first, second)
        elif case == "tabs":
            await tab_checks.workspace_tabs(pg, first, second)
        elif case == "navigation":
            await tab_checks.navigation(pg, first, second)
        elif case == "drafts":
            await draft_checks.drafts(pg, first, second)
            async with terminal_page(browser, 375, "zh-CN") as other:
                await enable_restored(other, first)
                await draft_checks.narrow_draft(other)
        elif case == "paths":
            await draft_checks.paths(pg, base)
        elif case == "links":
            await draft_checks.links(pg, base)
        elif case == "theme":
            await check_theme(pg)
            async with terminal_page(browser, 375, "zh-CN") as other:
                await inspect(pg, other, first)
        elif case == "sessions":
            await tab_checks.sessions(pg, path, first, base)
        elif case == "reconnect":
            await network(pg, path, first)
        elif case == "notifications":
            await activity(pg, path, base)
        elif case == "ports":
            await ports(pg, path, base)
        elif case == "history":
            await history(pg, path)
        else:
            raise ValueError(case)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--browser", choices=("chromium", "firefox", "webkit"), default="chromium"
    )
    args = scenarios(TOOLS, parser)
    asyncio.run(run_scenarios(args.cases, run, args.browser))
