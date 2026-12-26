"""An ADE host outage invalidates input on its hidden tabs, even after eviction."""

import asyncio
import json
import tempfile
from pathlib import Path

from playwright.async_api import async_playwright, expect

from machines import Machines
from tests.ade_fixture import host_at, isolated_hc, workspace
from tests.terminal_journey_e2e import launch, received
from tests.ui import (
    browser_env,
    draft,
    enable_restored,
    part,
    ready,
    select_session,
    session_button,
    sign_in,
    tab_buttons,
    until,
)


async def exercise(pg, registry, studio, build, core):
    # Six real tabs leave three parked, two evicted and one active. Both
    # machines have an evicted writer as well as a still-connected viewer.
    paths = [studio, build, studio, build, build, build]
    sessions = []
    tabs = tab_buttons(pg)
    offline = asyncio.Event()

    def response(r):
        if r.url.endswith("/api/studio/overview") and r.status == 503:
            offline.set()

    async with host_at(studio, core, {}):
        for i, root in enumerate(paths):
            cwd = root / str(i)
            sessions.append(await launch(registry.ade[root.name], cwd))
            (cwd / "go").touch()
        await sign_in(pg, "en")
        for i, root in enumerate(paths):
            await select_session(pg, sessions[i], host=root.name)
            await until(pg, "active.owner === 'self'")
            if root == studio:
                await part(pg, "draftOpen").click()
                await draft(pg).locator("textarea").fill(f"draft {i}")
                await pg.keyboard.press("Escape")
        await expect(tabs).to_have_count(6)
        assert (
            await pg.evaluate("[...parked.keys()].map(p => p.target.session_id)")
            == sessions[2:5]
        )
        # A routine refresh deliberately replaces the feed. It must not
        # revoke the hidden tabs' normal return to input.
        await pg.evaluate("refresh()")
        await expect(pg.locator("#hosts [data-host=studio] h3 .online")).to_be_visible()
        await pg.route(
            "**/api/studio/overview",
            lambda route: route.fulfill(status=503, json={"error": "unavailable"}),
            times=1,
        )
        await pg.locator("#overviewRefresh").evaluate("button => button.onclick()")
        assert await pg.evaluate(
            "terminalTabs.slice(0, 5).every(t => resumeInput.has(t.layout.target))"
        )
        pg.on("response", response)

    await asyncio.wait_for(offline.wait(), 8)
    await until(pg, "[...parked.keys()].every(p => p.target.host === 'build')")
    await tabs.nth(3).click()
    await ready(pg, sessions[3], False)
    await pg.keyboard.press("b")
    await received(build / "3", b"b")

    async with host_at(studio, core, {}):
        await pg.click("#refresh")
        await expect(session_button(pg, sessions[0], "studio")).to_be_visible()
        writes = []

        def sent(data):
            if isinstance(data, str):
                kind = json.loads(data)["type"]
                if kind in ("access", "fit", "take", "input"):
                    writes.append(kind)

        pg.on(
            "websocket",
            lambda ws: (
                ws.on("framesent", sent) if "/studio/terminal?" in ws.url else None
            ),
        )
        for i in (0, 2):
            await tabs.nth(i).click()
            await ready(pg, sessions[i], True)
            await expect(part(pg, "unlock")).to_be_visible()
            assert await pg.evaluate("active.draft.read().value") == f"draft {i}"
            await pg.keyboard.press("x")

        # Build's evicted tab still returns writable on the same host instance.
        await tabs.nth(1).click()
        await ready(pg, sessions[1], False)
        await pg.keyboard.press("c")
        await received(build / "1", b"c")
        assert not writes, writes
        assert not any((studio / str(i) / "keys").exists() for i in (0, 2))
        await tabs.first.click()
        await enable_restored(pg, sessions[0])
        await part(pg, "draftOpen").click()
        await expect(draft(pg).locator("textarea")).to_have_value("draft 0")

        # Evict the unlocked tab again. While this page is hidden it stops
        # watching the host, so no offline event can invalidate the grant.
        original = await pg.evaluate_handle("active.target")
        for i in (1, 3, 4, 5):
            await tabs.nth(i).click()
            await ready(pg, sessions[i], False)
        assert await pg.evaluate(
            "[...parked.keys()].every(p => p.target.host === 'build')"
        )
        await pg.evaluate("""() => {
            Object.defineProperty(document, "hidden", {value: true, configurable: true});
            document.dispatchEvent(new Event("visibilitychange"));
        }""")
        offline.clear()
        writes.clear()

    # Same socket, HC, terminal ID and draft. Only the host process changed.
    async with host_at(studio, core, {}):
        async with pg.expect_websocket(
            lambda ws: ws.url.endswith("/api/studio/events")
        ):
            await pg.evaluate("""() => {
                delete document.hidden;
                document.dispatchEvent(new Event("visibilitychange"));
            }""")
        assert not offline.is_set()
        assert await pg.evaluate(
            "t => t === terminalTabs[0].layout.target && resumeInput.has(t)", original
        )
        await tabs.first.click()
        await until(
            pg, "id => current?.session_id === id && active.reusable()", sessions[0]
        )
        assert not writes, writes
        await expect(part(pg, "unlock")).to_be_visible()
        await pg.keyboard.press("x")
        # Cover the auto-fit debounce after a possible stale grant.
        await pg.wait_for_timeout(180)
        assert not writes, writes
        assert not (studio / "0/keys").exists()
        assert await pg.evaluate("active.owner === 'free' && term.options.disableStdin")
        await enable_restored(pg, sessions[0])
        await pg.keyboard.press("d")
        await received(studio / "0", b"d")
        assert "access" not in writes
        await part(pg, "draftOpen").click()
        await expect(draft(pg).locator("textarea")).to_have_value("draft 0")


async def main():
    errors = []
    with tempfile.TemporaryDirectory(prefix="ade-return-", dir="/tmp") as directory:
        root = Path(directory)
        studio, build = root / "studio", root / "build"
        registry = Machines(
            {
                "rex_local": False,
                "ade_hosts": {
                    path.name: {"socket": str(path / "host.sock")}
                    for path in (studio, build)
                },
            },
            root / "machines.json",
        )
        async with (
            isolated_hc() as core,
            isolated_hc() as sibling,
            host_at(build, sibling, {}),
            workspace(registry),
            async_playwright() as p,
            await p.chromium.launch(env=browser_env()) as browser,
            await browser.new_page(viewport={"width": 1440, "height": 864}) as pg,
        ):
            pg.on("pageerror", errors.append)
            pg.set_default_timeout(6000)
            await exercise(pg, registry, studio, build, core)
    assert not errors, errors


if __name__ == "__main__":
    asyncio.run(main())
