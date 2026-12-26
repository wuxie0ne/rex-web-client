"""One terminal can report several child states without creating ACP actions."""

import asyncio
import base64
import json
import sys
import uuid

from playwright.async_api import async_playwright, expect

from ade.endpoint import Endpoint
from tests.ade_fixture import web_ade
from tests.attention_e2e import counts
from tests.test_ade_status import PROGRAM
from tests.ui import browser_env, ready, select_session, session_button, sign_in


async def exercise(writer, reader, root):
    # Each key from the original writer advances exactly one OSC report.
    # The second browser only inspects and navigates to that same program.
    title = base64.b64encode(b"<b>Deploy</b>").decode()
    reports = [
        "state=working:app=release:progress=37",
        f"state=blocked:kind=permission:id=qa/west:title={title}",
        "state=error:id=lint",
        "state=blocked:kind=permission:id=qa/east",
        "state=blocked:kind=permission:id=qa/east:progress=54",
        "state=clear:id=qa/east",
        "state=clear:id=qa/west",
        "state=clear:id=lint",
        "state=error:id=lint",
        "state=clear:id=lint",
    ]
    host = Endpoint.from_config({"socket": str(root / "host.sock")})
    terminal = await host.request(
        "terminals",
        {
            "action": "create",
            "key": str(uuid.uuid4()),
            "label": "Delivery",
            "cwd": str(root),
            "argv": [sys.executable, "-I", "-c", PROGRAM, *reports],
        },
    )
    tid = terminal["id"]
    sid = "term:" + tid
    await sign_in(writer, "en")
    await select_session(writer, sid, host="studio")
    await writer.evaluate("window.originalStream = active.socket")
    await sign_in(reader, "en")
    await reader.click("#terminalInputToggle")
    badge = session_button(reader, sid, "studio").locator(".activity")
    await expect(badge).to_have_text("37%")
    await expect(reader.locator(".attentionRow")).to_have_count(0)
    advance = writer.locator(".terminalInput")
    await advance.press("n")
    await counts(reader, 1, 1)
    await reader.keyboard.press("Alt+i")
    pane = reader.locator(".taskPending")
    await expect(pane).to_have_attribute("data-block", tid)
    await expect(pane).to_contain_text("<b>Deploy</b>")
    await expect(pane.locator(".taskSignal b")).to_have_count(0)

    # A new sibling error must wake the snoozed pane even though the first
    # permission still outranks it. Neither child counts as a second pane.
    await reader.click(".taskSnooze")
    await expect(reader.locator(".attentionRow")).to_have_count(0)
    await advance.press("n")
    await counts(reader, 1, 1)
    await expect(pane.locator("[data-state=error]")).to_contain_text("lint")
    await advance.press("n")
    signals = pane.locator(".taskSignal")
    await expect(signals).to_have_count(4)
    await expect(reader.locator(".taskRow")).to_have_count(1)
    await expect(pane).to_have_count(1)
    await counts(reader, 1, 1)
    await expect(signals.filter(has_text="Permission required")).to_have_count(2)
    await expect(signals.filter(has_text="qa/east")).to_contain_text("release")
    await expect(pane.locator(".primary")).to_have_text("Open terminal")
    await expect(reader.locator(".agentRequest, .agentPermissions")).to_have_count(0)

    await reader.click("#overviewOpen")
    row = reader.locator("#overviewGrid button[data-session]")
    await expect(row).to_have_attribute("data-session", sid)
    await expect(row.locator(".record")).to_have_count(4)
    await expect(row.locator(".record").filter(has_text="qa/east")).to_contain_text(
        "release"
    )
    await expect(row.locator("progress")).to_have_attribute("value", "37")
    await reader.locator(".attentionRow").press("Enter")
    await expect(reader.locator("#terminalPanel")).to_be_visible()
    await ready(reader, sid, True)
    await ready(writer, sid, False)

    # Progress and clearing known permissions do not unmute the remaining error,
    # even when the most urgent state changes from blocked to error.
    await reader.keyboard.press("Alt+i")
    await reader.click(".taskSnooze")
    await reader.click("#tasksOpen")
    await advance.press("n")
    await expect(pane.locator("[data-state=blocked] progress")).to_have_attribute(
        "value", "54"
    )
    await expect(reader.locator(".attentionRow")).to_have_count(0)
    await advance.press("n")
    await expect(signals).to_have_count(3)
    await expect(pane).not_to_contain_text("qa/east")
    await expect(pane).to_contain_text("Deploy")
    await expect(reader.locator(".attentionRow")).to_have_count(0)
    await expect(reader.locator("#triageWaiting")).to_have_text("Awaiting reply 1")
    await advance.press("n")
    await expect(signals).to_have_count(2)
    await expect(pane).to_have_attribute("data-state", "error")
    await expect(reader.locator(".attentionRow")).to_have_count(0)
    await expect(reader.locator("#triageWaiting")).to_be_hidden()

    async def clear_last_error():
        await advance.press("n")
        await expect(badge).to_have_text("37%")
        await expect(reader.locator(".attentionRow, .taskPending")).to_have_count(0)
        await expect(reader.locator("#inboxOpen b")).to_be_hidden()

    # The identical error after a complete clear is a new interruption.
    await clear_last_error()
    await advance.press("n")
    await expect(reader.locator(".attentionRow")).to_have_count(1)
    await expect(pane).to_have_attribute("data-state", "error")
    await expect(reader.locator("#triageWaiting")).to_be_hidden()
    await clear_last_error()
    await ready(writer, sid, False)
    assert await writer.evaluate("active.socket === originalStream")
    (live,) = (await host.request("terminals"))["terminals"]
    assert live["id"] == tid and live["live"] and not live.get("records")


async def run(browser):
    errors, frames = [], []

    def observe(ws):
        def outgoing(frame):
            if isinstance(frame, str):
                frames.append(json.loads(frame)["type"])

        if "/terminal?" in ws.url:
            ws.on("framesent", outgoing)

    async with (
        web_ade(profiles={}) as (root, _),
        await browser.new_page() as writer,
        await browser.new_page() as reader,
    ):
        for pg in (writer, reader):
            pg.on("pageerror", errors.append)
            pg.set_default_timeout(6500)
        reader.on("websocket", observe)
        await exercise(writer, reader, root)
    assert not errors, errors
    assert not ({"input", "paste", "access"} & set(frames)), frames


async def main():
    async with (
        async_playwright() as p,
        await p.chromium.launch(env=browser_env()) as browser,
    ):
        await run(browser)


if __name__ == "__main__":
    asyncio.run(main())
