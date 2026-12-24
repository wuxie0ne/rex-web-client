"""Two desktop interruptions across workspaces, with a second browser reordering tabs."""

import asyncio
import re
import sys
import uuid

from playwright.async_api import async_playwright, expect

from ade.endpoint import Endpoint
from tests.ade_fixture import paired_ade
from tests.ade_targets_e2e import reviewer
from tests.commit_pane_e2e import commits, compare
from tests.git_fixture import repository
from tests.task_focus_e2e import TUI
from tests.ui import (
    browser_env,
    create_workspace,
    palette,
    pane_action,
    part,
    ready,
    select_session,
    sign_in,
    tab_buttons,
    until,
)


async def exercise(pg, peer, root):
    repo = root / "sample"
    repository(repo)
    (repo / "app.py").write_text("".join(f"value = {i}\n" for i in range(180)))
    base, head = commits(repo)
    remote = Endpoint.from_config({"socket": str(root / "right" / "host.sock")})
    terminal = await remote.request(
        "terminals",
        {
            "action": "create",
            "key": str(uuid.uuid4()),
            "label": "Tests",
            "cwd": str(repo),
            "argv": [sys.executable, "-I", "-c", TUI],
        },
    )
    sid = "term:" + terminal["id"]
    await sign_in(pg, "en")
    await until(pg, "layoutReady")
    back, forward = pg.locator("#paneBack"), pg.locator("#paneForward")
    await compare(pg, repo, base, head)
    await pg.click(".resourceEntry")
    patch = pg.locator(".resourcePatch")
    await expect(patch).to_be_visible()
    await patch.evaluate("el => el.scrollTop = 1240")
    await expect(back).to_be_disabled()
    await expect(forward).to_be_disabled()

    # Another workspace needs a reply, then a second host needs a status check.
    await pg.click("#byWorkspace")
    await create_workspace(pg, "Release")
    await pg.click("#byHost")
    await reviewer(pg, "studio", repo)
    field = pg.locator("article.focused .agentInput")
    await field.evaluate("el => el.setSelectionRange(2,7,'backward')")
    await select_session(pg, sid, host="build")
    await part(pg, "access").click()
    await ready(pg, sid, True)
    await expect(back).to_have_attribute(
        "title", re.compile("Reviewer.*Studio.*Release")
    )
    await pg.evaluate("window.lockedStream = active.socket")
    await until(pg, "sessionStorage.rexPendingRevision == null")

    # Reordering on a peer changes where to find the target, never its
    # position in this client's history. Hovering another tab is local too.
    await sign_in(peer, "en")
    await expect(tab_buttons(peer)).to_have_count(2)
    await expect(peer.locator("#paneBack")).to_be_disabled()
    await peer.evaluate("moveTab(terminalTabs[1],0)")
    await expect(tab_buttons(pg).first).to_contain_text("Tests")
    await tab_buttons(pg).last.hover()
    await expect(pg.locator("#tabPreview")).to_be_visible()
    await expect(back).to_have_attribute("title", re.compile("Reviewer"))
    writes = []
    pg.on(
        "request",
        lambda r: (
            writes.append(r.method)
            if "/api/workspaces" in r.url and r.method != "GET"
            else None
        ),
    )
    await back.click()
    await expect(field).to_be_focused()
    await expect(field).to_have_value("studio draft ")
    selection = "el => [el.selectionStart, el.selectionEnd, el.selectionDirection]"
    assert await field.evaluate(selection) == [2, 7, "backward"]
    await expect(back).to_have_attribute("title", re.compile(head[:10]))
    await palette(pg, ">Go back to pane")
    await expect(pg.locator(".resourceRange")).to_have_attribute(
        "title", f"{base} → {head}"
    )
    await expect(patch).to_be_visible()
    await until(pg, "$('.resourcePatch')?.scrollTop === 1240")
    await expect(back).to_be_disabled()
    await palette(pg, ">Go forward to pane")
    await expect(field).to_be_focused()
    assert await field.evaluate(selection) == [2, 7, "backward"]
    await pg.keyboard.type("X")
    await expect(field).to_have_value("stXdraft ")
    await forward.press("Enter")
    await ready(pg, sid, True)
    assert await pg.evaluate("lockedStream === active.socket")
    await expect(forward).to_be_disabled()
    assert not writes
    assert not (root / "input").exists()

    # A peer removes only the terminal view. It stays alive, but Forward
    # must not recreate the view or put it into a blank split.
    await back.click()
    await expect(field).to_have_value("stXdraft ")
    await expect(forward).to_be_enabled()
    await tab_buttons(peer).first.click()
    await ready(peer, sid, True)
    await pane_action(peer, "Hide and keep running")
    await expect(forward).to_be_disabled()
    await back.click()
    await expect(patch).to_be_visible()
    await expect(tab_buttons(pg)).to_have_count(1)
    await expect(forward).to_be_enabled()
    await pg.click("#splitX")
    await expect(forward).to_be_disabled()
    await back.click()
    await expect(pg.locator("#terminalPanel article")).to_have_count(2)
    await expect(pg.locator("article.focused .resourcePatch")).to_be_visible()
    assert (await remote.request("terminals"))["terminals"][0]["live"]
    assert not (root / "input").exists()


async def main():
    errors = []
    async with (
        paired_ade() as (root, _),
        async_playwright() as p,
        await p.chromium.launch(env=browser_env()) as browser,
        await browser.new_page(viewport={"width": 1366, "height": 816}) as pg,
        await browser.new_page() as peer,
    ):
        for page in (pg, peer):
            page.on("pageerror", errors.append)
            page.set_default_timeout(7200)
        await exercise(pg, peer, root)
    assert not errors, errors


if __name__ == "__main__":
    asyncio.run(main())
