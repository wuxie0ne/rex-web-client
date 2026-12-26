"""Persist appearance through gateway restarts with simulated host events."""

import asyncio
import json
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

from playwright.async_api import async_playwright, expect

from tests.gateway import workspace
from tests.ui import browser_env, sign_in


async def exercise(browser, root):
    remote = "build"
    config = {
        "ade_hosts": {
            "local": {"socket": str(root / "local.sock"), "label": "Desktop"},
            remote: {"socket": str(root / "build.sock"), "label": "Build"},
        }
    }
    errors = []
    lists = []

    async def route(request):
        lists.append(urlsplit(request.request.url).path)
        await request.fulfill(status=503)

    async def empty_layout(request):
        # Restore appearance after a restart without opening the desktop's pane.
        revision = int(request.request.method == "POST")
        await request.fulfill(json={"revision": revision, "workspaces": None})

    async def socket(ws):
        if ws.url.endswith("/sync/workspaces/events"):
            ws.send("0")
        elif ws.url.endswith("/events"):
            ws.send(
                json.dumps(
                    {
                        "tree": [
                            {
                                "label": "demo",
                                "session_id": "term:5a185290-45ca-4d6e-a2e7-4b3b961c44c6",
                                "items": [
                                    {
                                        "window": "main",
                                        "label": "Shell",
                                        "block_id": "5a185290-45ca-4d6e-a2e7-4b3b961c44c6",
                                    }
                                ],
                            }
                        ],
                        "version": "1.0.1",
                        "revision": 31,
                        "blocks": [],
                    }
                )
            )

    async def open_page(width):
        pg = await browser.new_page(viewport={"width": width, "height": 850})
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.set_default_timeout(5000)
        await pg.route("**/sessions", route)
        await pg.route("**/api/workspaces", empty_layout)
        await pg.route_web_socket("**/*", socket)
        await pg.add_init_script("""
            sessionStorage.recent = innerWidth > 500 ? "[" : '[null,{"host":"local"}]';
            localStorage.porticoAppearance = innerWidth > 500
              ? '{"family":{},"fontSize":999,"theme":"dark"}' : "{";
        """)
        await sign_in(pg, "en")
        await expect(pg.locator("#hosts [data-host=local] .tile")).to_be_visible()
        assert await pg.evaluate(
            "prefs.fontSize === 15 && !active.target && !recent.length"
        )
        assert await pg.evaluate("prefs.theme") == ("dark" if width > 500 else "system")
        return pg

    async with workspace(root, config, probe=True):
        await desktop(await open_page(1366), lists, remote)
    async with workspace(root, config, probe=True):
        await phone(await open_page(360), remote)
    assert not errors, errors
    print(
        "Host appearance: desktop, mobile, colors, icons, persistence, sidebar, pane and overview OK"
    )


async def bindings(pg):
    toggle = pg.locator("[data-shortcut=switcher]")
    await expect(toggle.locator("kbd")).to_have_text("Ctrl+Shift+.")
    await pg.click("[data-shortcut=zoom]")
    await pg.select_option("#shortcutKey", "Period")
    await expect(pg.locator("#shortcutSave")).to_be_disabled()
    await expect(pg.locator("#shortcutWarning")).to_contain_text("Quick switch")
    await pg.click("#shortcutCancel")
    await toggle.click()
    await pg.select_option("#shortcutModifier", "Alt")
    await pg.select_option("#shortcutKey", "KeyJ")
    await pg.click("#shortcutSave")
    await pg.check("#shortcutChanged")
    await expect(pg.locator("[data-shortcut]")).to_have_count(1)
    await expect(pg.locator("#quickOpen kbd")).to_have_text("Alt+J")
    await pg.locator("#shortcutFilter").press("Alt+j")
    await expect(pg.locator("#quick")).to_be_hidden()
    await toggle.press("Alt+j")
    query = pg.locator("#quickQuery")
    await expect(query).to_be_focused()
    await query.press("Control+Enter")
    await expect(query).to_be_focused()
    await query.press("Escape")
    await toggle.click()
    await pg.click("#shortcutClear")
    await expect(pg.locator("#quickOpen kbd")).to_be_empty()
    await expect(pg.locator("#quickOpen svg")).to_be_visible()
    await toggle.click()
    await pg.click("#shortcutRestore")
    await pg.uncheck("#shortcutChanged")
    await expect(toggle.locator("kbd")).to_have_text("Ctrl+Shift+.")


async def desktop(pg, lists, remote):
    await pg.click("#hosts [data-host=local] .tile")
    await expect(pg.locator(".paneGlyph")).to_have_attribute(
        "data-badge", "slate-remote"
    )
    await pg.evaluate("active.socket.close()")
    await pg.wait_for_function("active.socket.readyState === 3")
    await pg.evaluate("window.dispatchEvent(new Event('online'))")
    await pg.wait_for_function("active.generation === 2", timeout=1000)
    assert not lists, "a pane disconnect should not refresh a healthy activity feed"
    await pg.click("#sidebar")
    await pg.locator("#quickBar").press("Enter")
    await expect(pg.locator("#quickQuery")).to_be_focused()
    await pg.keyboard.press("Escape")
    await expect(pg.locator("#quickBar")).to_be_focused()
    await pg.click("#sidebar")
    await pg.keyboard.press("Control+Shift+Period")
    await pg.fill("#quickQuery", ">keyboard shortcuts")
    await pg.keyboard.press("Enter")
    summary = pg.locator("#shortcutHelp summary")
    await expect(summary).to_be_focused()
    await expect(summary).to_have_text("Keyboard shortcuts")
    await expect(pg.locator("#shortcutGroups")).not_to_contain_text(
        "Toggle terminal input on this page"
    )
    await expect(pg.locator("#shortcutGroups")).to_contain_text("Ctrl+Shift+V")
    await expect(pg.locator("#shortcutGroups")).to_contain_text("Shift+Insert")
    await expect(pg.locator("#shortcutGroups")).not_to_contain_text("Ctrl+Shift+Enter")
    await bindings(pg)
    await summary.press("Enter")
    await expect(pg.locator("#shortcutGroups")).to_be_hidden()
    await expect(pg.locator(".fontPreview")).to_contain_text("Nerd Fonts")
    await expect(pg.locator("#sample")).to_contain_text("⌘C")
    for family in ["Menlo", "Consolas", "Cascadia Mono", "JetBrains Mono"]:
        await pg.select_option("#family", family)
        stack = await pg.locator("#sample").evaluate(
            "el=>getComputedStyle(el).fontFamily"
        )
        assert all(
            name in stack for name in (family, "Portico Symbols", "Portico Icons")
        )
    local = pg.locator(".machineCard[data-host=local]")
    await local.locator(".badgeButton").click()
    await local.locator('[value="teal"]').click()
    await local.locator('[value="chip"]').click()
    await local.get_by_text("Cancel", exact=True).click()
    await expect(local.locator(".hostBadge")).to_have_attribute(
        "data-badge", "slate-remote"
    )
    await local.locator(".badgeButton").click()
    await local.locator('[value="rose"]').click()
    await local.locator('[value="bolt"]').click()
    await local.get_by_text("Save appearance").click()
    await expect(pg.locator("#hosts [data-host=local] .tile")).to_have_attribute(
        "data-badge", "rose-bolt"
    )
    await expect(pg.locator(".paneGlyph")).to_have_attribute("data-badge", "rose-bolt")
    await expect(pg.locator(".machineCard")).to_have_count(2)
    card = pg.locator(".machineCard[data-host=build]")
    await card.locator(".badgeButton").click()
    await card.locator('[value="teal"]').click()
    await card.locator('[value="cube"]').click()
    await card.get_by_text("Save appearance").click()
    await expect(pg.locator(f"#hosts [data-host={remote}] .tile")).to_have_attribute(
        "data-badge", "teal-cube"
    )
    await pg.click("#overviewOpen")
    await expect(
        pg.locator("#overviewGrid [data-host=local] .hostBadge")
    ).to_have_attribute("data-badge", "rose-bolt")
    await expect(
        pg.locator(f"#overviewGrid [data-host={remote}] .hostBadge")
    ).to_have_attribute("data-badge", "teal-cube")
    await pg.close()


async def phone(mobile, remote):
    await expect(
        mobile.locator(f"#hosts [data-host={remote}] .tile")
    ).to_have_attribute("data-badge", "teal-cube")
    await mobile.click("#machineOpen")
    await expect(mobile.locator("#shortcutHelp")).to_be_hidden()
    await mobile.select_option("#language", "zh-CN")
    await expect(mobile.locator(".fontPreview")).to_contain_text("内置 Nerd Fonts")
    assert await mobile.locator(".settingsBody").evaluate(
        "el=>el.scrollWidth<=el.clientWidth+1"
    )
    card = mobile.locator(".machineCard").last
    await card.locator(".badgeButton").click()
    await expect(card.get_by_text("保存外观")).to_be_visible()
    assert await mobile.locator("#machines").evaluate(
        "el=>el.scrollWidth<=el.clientWidth+1"
    )
    await card.locator('[value="cloud"]').click()
    await card.get_by_text("保存外观").click()
    await expect(card.locator(".badgePicker")).to_be_hidden()
    await mobile.click("#machineClose")
    await mobile.click(f"#hosts [data-host={remote}] .tile")
    await expect(mobile.locator(".phoneBack i")).to_be_visible()
    await expect(mobile.locator(".phoneBack i")).to_have_attribute(
        "data-badge", "teal-cloud"
    )
    await mobile.evaluate("""() => {
        for(const id of ["copy","latency"]) document.getElementById(id).hidden=false;
        document.getElementById("latency").textContent="456 ms";
    }""")
    for width in (360, 390, 430):
        await mobile.set_viewport_size({"width": width, "height": 800})
        assert await mobile.locator("nav").evaluate(
            "el=>el.scrollWidth<=el.clientWidth+1"
        ), width
        assert await mobile.locator(".phoneBack i").evaluate("""el=>{
          const a=el.getBoundingClientRect(),b=el.firstChild.getBoundingClientRect();
          return Math.abs(a.left+a.width/2-b.left-b.width/2)<1;
        }""")
    # Verify every picker option against the gateway's allowlist.
    await mobile.evaluate("""async () => {
        const colors = Object.keys(hostColors), icons = Object.keys(hostIcons);
        let {revision} = await machineRequest();
        for (let i = 0; i < Math.max(colors.length, icons.length); ++i) {
            const color = colors[i % colors.length], icon = icons[i % icons.length];
            ({revision} = await machineRequest({action:"appearance", id:"local", color, icon, revision}));
        }
    }""")
    await mobile.close()


async def main():
    with tempfile.TemporaryDirectory() as directory:
        async with async_playwright() as p:
            browser = await p.chromium.launch(env=browser_env())
            await exercise(browser, Path(directory))
            await browser.close()


if __name__ == "__main__":
    asyncio.run(main())
