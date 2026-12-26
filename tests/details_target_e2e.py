"""Copy a terminal's own output without disturbing its PTY or sibling."""

import asyncio
import sys
import uuid

from playwright.async_api import async_playwright, expect

from tests.ade_fixture import paired_ade
from tests.ade_targets_e2e import reviewer
from tests.agents_e2e import chat
from tests.host_client import HostClient
from tests.ui import (
    browser_env,
    delayed,
    palette,
    ready,
    select_session,
    sign_in,
    until,
)

PROGRAM = r"""
import os, select, tty
tty.setraw(0)
def wait(flag):
    while not os.path.exists(flag):
        if select.select([0], [], [], .01)[0]:
            with open("keys", "ab") as f:
                f.write(os.read(0, 4096))
os.write(1, b"Waiting")
wait("history")
cols = os.get_terminal_size().columns
lines = [f"row-{i:04d}" for i in range(2100)]
lines[500:504] = [
    "a" * (cols - 1) + " 中文", "b" * cols, "hard", "c" * (cols - 1) + "中文👩‍💻"
]
os.write(1, ("\r\n".join(lines) + "\r\nDONE").encode())
wait("redraw")
os.write(1, b"\0337\033[HChanged\0338")
wait("alternate")
os.write(1, b"\033[?1049h\033[?1000h\033[?1006h\033[2J\033[HTUI")
wait("stop")
"""
CAPTURE = "**/api/studio/terminal/capture?**"


async def copied(pg):
    before = await pg.evaluate("copies.length")
    await pg.click("#detailsPane [data-capture=copy]")
    await until(pg, "n => copies.length === n + 1", before)
    return await pg.evaluate("copies.at(-1)")


async def downloaded(pg):
    async with pg.expect_download() as pending:
        await pg.click("#detailsPane [data-capture=text]")
    file = await pending.value
    assert file.suggested_filename.endswith(".txt")
    return (await file.path()).read_text()


async def history(pg, path):
    message = pg.locator("#detailsMessage")
    # Without local scrollback, the host supplies a passive screen sample.
    assert await copied(pg) == "Waiting"
    await expect(message).to_contain_text("Current screen only")
    requests = []
    pg.on(
        "request",
        lambda req: requests.append(req) if "/terminal/capture?" in req.url else None,
    )
    # A failed capture must not silently copy a different source.
    before = await pg.evaluate("copies.length")
    await pg.route(CAPTURE, lambda route: route.fulfill(status=502), times=1)
    await pg.click("#detailsPane [data-capture=copy]")
    await expect(message).to_contain_text("Export failed")
    assert await pg.evaluate("copies.length") == before

    (path / "history").touch()
    await until(
        pg,
        """() => {
      const b = term.buffer.active;
      return b.baseY > 2000 && b.getLine(b.baseY + b.cursorY).translateToString(true) === "DONE";
    }""",
    )
    cols, rows, selected = await pg.evaluate("""() => {
      term.selectLines(2, 2);
      return [term.cols, term.rows, term.getSelection()];
    }""")
    text = await copied(pg)
    await expect(message).to_contain_text("Loaded output")
    assert len(text.splitlines()) == rows + 2000 - 2
    # A real final space at a soft wrap, a hard line break at full width
    # and an empty last cell before a wide character are all distinct.
    assert "a" * (cols - 1) + " 中文\n" + "b" * cols + "\nhard" in text
    assert "c" * (cols - 1) + "中文👩‍💻" in text
    assert "row-0000" not in text and text.endswith("DONE")
    assert await downloaded(pg) == text
    await expect(message).to_contain_text("Loaded output")
    assert selected.startswith("row-")
    assert await pg.evaluate("term.getSelection()") == selected

    # Pause one slice. Catch a redraw that changes neither cursor nor grid,
    # then a switch to the alternate buffer. Neither copy can be delivered.
    async def change_during_copy(flag, seen):
        before = await pg.evaluate("""() => {
          delete window.resumeCopy;
          const next = scheduler.yield.bind(scheduler);
          scheduler.yield = () => {
            scheduler.yield = next;
            return new Promise(resolve => window.resumeCopy = resolve);
          };
          return copies.length;
        }""")
        await pg.click("#detailsPane [data-capture=copy]")
        await until(pg, "!!window.resumeCopy")
        (path / flag).touch()
        await until(pg, seen)
        await pg.evaluate("resumeCopy()")
        await expect(message).to_contain_text("Output changed")
        assert await pg.evaluate("copies.length") == before

    await change_during_copy(
        "redraw",
        "term.buffer.active.getLine(term.buffer.active.baseY).translateToString(true).startsWith('Changed')",
    )
    await change_during_copy(
        "alternate",
        "term.buffer.active.type === 'alternate' && term.modes.mouseTrackingMode === 'any'",
    )

    # Neither action may scroll the full-screen mouse-driven app.
    assert await copied(pg) == "TUI"
    await expect(message).to_contain_text("Current screen only")
    assert await downloaded(pg) == "TUI"
    await expect(message).to_contain_text("Current screen only")
    assert len(requests) == 1
    assert not (path / "keys").exists()


async def exercise(pg, root):
    host = HostClient(root / "left" / "host.sock")
    path = root / "terminal"
    path.mkdir()
    row = await host.request(
        "terminals",
        {
            "action": "create",
            "key": str(uuid.uuid4()),
            "cwd": str(path),
            "label": "Origin TUI",
            "argv": [sys.executable, "-I", "-c", PROGRAM],
        },
    )
    sid = "term:" + row["id"]
    await sign_in(pg, "en", direct_keys=True)
    await select_session(pg, sid, host="studio")
    await pg.click("#splitX")
    await reviewer(pg, "build", root / "review")
    await pg.locator("article:not(.focused) .paneHost").click()
    await ready(pg, sid, False)
    await palette(pg, ">Terminal details")
    facts = pg.locator("#detailsPane #terminalFacts")
    await expect(facts).to_contain_text("Studio")
    await expect(facts).to_contain_text("Origin TUI")
    await expect(facts.locator("button")).to_be_enabled()
    network = pg.locator("#terminalNetwork")
    await expect(network.locator("dl")).to_be_hidden()
    await network.locator("summary").press("Enter")
    await expect(network.locator("dl")).to_be_visible()
    await expect(network.locator("dd").first).to_contain_text("ms")
    await expect(network.locator("dd").nth(1)).to_contain_text("B")
    await expect(network.locator("dd").nth(5)).to_have_text("0")
    # Keep the fixture output inside this disposable page.
    await pg.evaluate("""() => {
        window.originPane = active;
        window.copies = [];
        Object.defineProperty(navigator, "clipboard", {value: {
            writeText: async text => copies.push(text)
        }});
    }""")
    async with delayed(pg, CAPTURE) as received:
        await pg.click("#detailsPane [data-capture=copy]")
        await asyncio.wait_for(received.wait(), 5)
        await pg.keyboard.press("Alt+2")
        await expect(chat(pg).locator(".agentInput")).to_have_value("build draft ")
    await until(pg, "!originPane.exporting")
    assert await pg.evaluate("copies.length === 0")
    await expect(facts.filter(has_text="Origin TUI")).to_be_hidden()
    await expect(
        pg.locator(
            "#detailsPane :is([data-capture], #terminalFacts button):visible:enabled"
        )
    ).to_have_count(0)

    await pg.locator("article:not(.focused) .paneHost").click()
    await ready(pg, sid, False)
    await pg.click("#terminalInputToggle")
    await ready(pg, sid, True)
    await palette(pg, ">Terminal details")
    await expect(facts).to_contain_text("Origin TUI")
    await expect(network.locator("dl")).to_be_hidden()
    await pg.click("#detailsPane [data-capture=screen]")
    assert await pg.evaluate("copies") == ["Waiting"]
    await history(pg, path)


async def main():
    errors = []
    async with (
        paired_ade() as (root, _),
        async_playwright() as p,
        await p.chromium.launch(env=browser_env()) as browser,
        await browser.new_page(viewport={"width": 1440, "height": 900}) as pg,
    ):
        pg.on("pageerror", errors.append)
        pg.set_default_timeout(6500)
        await exercise(pg, root)
    assert not errors, errors


if __name__ == "__main__":
    asyncio.run(main())
