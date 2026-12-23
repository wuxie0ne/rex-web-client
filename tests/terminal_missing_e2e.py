"""Keep a disconnected terminal's context when a host or its core restarts."""

import asyncio
import tempfile
from pathlib import Path

from playwright.async_api import async_playwright, expect

from machines import Machines
from tests.ade_fixture import host_at, isolated_hc, workspace
from tests.ade_host_e2e import command
from tests.terminal_journey_e2e import launch, received, split_grid
from tests.ui import (
    browser_env,
    draft,
    part,
    ready,
    select_session,
    session_button,
    sign_in,
    until,
)

DRAFT = "Keep this unsent draft"


async def open_split(pg, registry, studio, build):
    editor, monitor = studio / "editor", build / "monitor"
    first = await launch(registry.ade["studio"], editor)
    second = await launch(registry.ade["build"], monitor)
    for path in (editor, monitor):
        (path / "go").touch()
    await sign_in(pg, "en")
    await select_session(pg, first, host="studio")
    await pg.click("#splitX")
    await select_session(pg, second, host="build")
    await pg.keyboard.press("Alt+1")
    await ready(pg, first, False)
    await split_grid(pg, (editor, monitor))
    await pg.evaluate("""() => {
        window.editor = active;
        window.monitor = [...panels].find(p => p !== editor);
        window.siblingStream = monitor.socket;
        window.editorTarget = { ...editor.target };
        window.firstGeneration = editor.generation;
    }""")
    await pg.keyboard.press("a")
    await received(editor, b"a")
    await part(pg, "draftOpen").click()
    await draft(pg).locator("textarea").fill(DRAFT)
    return first, second


async def inspect_missing(pg, recovery):
    await expect(recovery).to_have_attribute("data-state", "missing", timeout=10000)
    await expect(recovery).to_be_visible()
    assert await pg.evaluate("""samePane(active.target, editorTarget) && !active.reusable() &&
        tabLeaves(selectedTab.layout).some(p => samePane(p.target, editorTarget))""")
    await expect(part(pg, "access")).to_be_hidden()
    await pg.keyboard.press("x")
    await recovery.locator(".recoveryDraft").click()
    text = pg.locator(".recoveryPreview textarea")
    await expect(text).to_have_value(DRAFT)
    await expect(text).to_have_js_property("readOnly", True)
    await pg.keyboard.press("Escape")


async def exercise(pg, registry, studio, build):
    editor, monitor = studio / "editor", build / "monitor"
    pane = pg.locator("#terminalPanel article").first
    recovery = pane.locator(".paneRecovery")
    async with isolated_hc() as core:
        async with host_at(studio, core, {}):
            first, second = await open_split(pg, registry, studio, build)

        # Let a real automatic redial fail. The original frame must survive
        # the failed attempt, not just the delay before the first retry.
        await until(
            pg, "editor.generation > firstGeneration && editor.socket?.readyState === 3"
        )
        await expect(recovery).to_have_attribute("data-state", "reconnecting")
        await expect(recovery).to_be_visible()
        canvas = pane.locator("[data-part=screen] canvas").first
        await expect(canvas).to_be_visible()
        # The TUI prints "Waiting" at the origin. A newly cleared canvas
        # would have just one color here, to the left of the cursor.
        assert await canvas.evaluate("""canvas => {
            const pixels = canvas.getContext("2d").getImageData(0, 0, 32, 20).data;
            return new Set(new Uint32Array(pixels.buffer)).size > 1;
        }""")
        assert await pg.evaluate(
            "!editor.reusable() && samePane(editor.target, editorTarget)"
        )
        await pg.keyboard.press("x")
        await pg.keyboard.press("Alt+2")
        await ready(pg, second, False)
        await pg.keyboard.press("b")
        await received(monitor, b"b")

        async with host_at(studio, core, {}):
            await until(pg, "editor.reusable() && editor.term.options.disableStdin")
            await expect(recovery).to_be_hidden()
            assert await pg.evaluate("""active === monitor && monitor.socket === siblingStream &&
                document.activeElement === monitor.term.textarea""")
            await pg.keyboard.press("Alt+1")
            await ready(pg, first, True)
            await pg.keyboard.press("x")
            await pg.keyboard.press("Control+Shift+Enter")
            await ready(pg, first, False)
            await pg.keyboard.press("c")
            await received(editor, b"ac")
            await part(pg, "draftOpen").click()
            await expect(draft(pg).locator("textarea")).to_have_value(DRAFT)

    # Same host registry and socket, but a fresh core has no matching PTY.
    async with isolated_hc() as empty, host_at(studio, empty, {}):
        await inspect_missing(pg, recovery)
        generation = await pg.evaluate("editor.generation")
        await recovery.locator(".recoveryRetry").click()
        await until(pg, "before => editor.generation > before", generation)
        await expect(recovery).to_have_attribute("data-state", "missing")
        assert not (await registry.ade["studio"].request("terminals"))["terminals"]
        await recovery.locator(".recoveryClose").click()
        await ready(pg, second, False)
        notices = pg.locator("#undoNotices")
        await expect(notices).to_contain_text("Closed view")
        await notices.get_by_role("button", name="Undo", exact=True).click()
        await inspect_missing(pg, recovery)
        assert not (await registry.ade["studio"].request("terminals"))["terminals"]
        await expect(part(pg, "closePane")).to_have_attribute("title", "Close view")
        await part(pg, "closePane").click()
        await ready(pg, second, False)
        assert await pg.evaluate("""panels.size === 1 && active === monitor &&
            monitor.socket === siblingStream && monitor.owner === "self" """)
        await pg.keyboard.press("d")
        await received(monitor, b"bd")
        await exited(pg, build)


async def exited(pg, build):
    await pg.context.grant_permissions(["clipboard-read", "clipboard-write"])
    bar = pg.locator("article.focused .paneRecovery")
    for pending in (False, True):
        target = await pg.evaluate("cwd => createSession('build', {cwd})", str(build))
        sid = target["session_id"]
        await ready(pg, sid, False)
        if pending:
            await command(pg, "while [ ! -f finish ]; do sleep 0.03; done; exit 17")
            await part(pg, "draftOpen").click()
            await draft(pg).locator("textarea").fill(DRAFT)
            files = draft(pg).locator(".draftFiles")
            await files.set_input_files(
                {"name": "notes.txt", "mimeType": "text/plain", "buffer": b"unsent"}
            )
            (build / "finish").touch()
        else:
            await command(pg, "exit 17")
        await expect(part(pg, "status")).to_contain_text("Exit code 17")
        if pending:
            await expect(bar).to_have_attribute("data-state", "exited")
            await expect(bar.locator(".recoveryRetry")).to_be_hidden()
            await bar.locator(".recoveryDraft").click()
            preview = pg.locator(".recoveryPreview")
            await preview.locator(".primary").click()
            await until(
                pg, "async s => (await navigator.clipboard.readText()) === s", DRAFT
            )
            async with pg.expect_download() as saved:
                await preview.get_by_role("link", name="notes.txt").click()
            assert (await (await saved.value).path()).read_bytes() == b"unsent"
            await pg.keyboard.press("Escape")
        else:
            await expect(bar).to_be_hidden()
        # An exited terminal still owns its capture. Removing it is explicit.
        await part(pg, "closePane").click()
        await pg.locator(".confirmation .danger").click()
        await expect(session_button(pg, sid, "build")).to_have_count(0)


async def main():
    errors = []
    with tempfile.TemporaryDirectory(prefix="ade-restart-", dir="/tmp") as directory:
        root = Path(directory)
        studio, build = root / "studio", root / "build"
        registry = Machines(
            {
                "rex_local": False,
                "ade_hosts": {
                    name: {"socket": str(path / "host.sock"), "label": name.title()}
                    for name, path in (("studio", studio), ("build", build))
                },
            },
            root / "machines.json",
        )
        async with (
            isolated_hc() as sibling,
            host_at(build, sibling, {}),
            workspace(registry),
            async_playwright() as p,
            await p.chromium.launch(env=browser_env()) as browser,
            await browser.new_page(viewport={"width": 1440, "height": 864}) as pg,
        ):
            pg.on("pageerror", errors.append)
            pg.set_default_timeout(7500)
            await exercise(pg, registry, studio, build)
    assert not errors, errors


if __name__ == "__main__":
    asyncio.run(main())
