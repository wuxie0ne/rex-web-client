"""Offline browser checks with a temporary registry. No live Web or host connection."""

import asyncio
import json
import tempfile
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qsl, urlsplit

from aiohttp import web
from playwright.async_api import async_playwright, expect

from browser_assets import assets
from machines import COLORS, ICONS, Machines
from tests.ui import browser_env


async def exercise(browser, state):
    remote = "build"
    config = {
        "ade_hosts": {
            "local": {"socket": str(state.parent / "local.sock"), "label": "Desktop"},
            remote: {"socket": str(state.parent / "build.sock"), "label": "Build"},
        }
    }
    registry = Machines(config, state)
    errors = []
    lists = []

    async def route(request):
        url = urlsplit(request.request.url)
        path = url.path
        if path == "/api/machines":
            if request.request.method == "POST":
                data = await registry.update(
                    request.request.post_data_json, lambda: True
                )
            else:
                data = registry.view()
            await request.fulfill(json=data)
        elif path == "/api/auth":
            await request.fulfill(json={})
        elif path == "/api/workspaces":
            revision = int(request.request.method == "POST")
            await request.fulfill(json={"revision": revision, "workspaces": None})
        elif path.endswith("/sessions"):
            lists.append(path)
            await request.fulfill(status=503)
        elif path.startswith("/api/"):
            await request.fulfill(status=404)
        elif path == "/favicon.ico":
            await request.fulfill(status=204)
        else:
            name = path.lstrip("/") or "index.html"
            response = await assets(
                SimpleNamespace(
                    match_info={"name": name},
                    method="GET",
                    query=dict(parse_qsl(url.query)),
                    headers={},
                    if_none_match=None,
                )
            )
            if isinstance(response, web.Response):
                await request.fulfill(
                    body=response.body, content_type=response.content_type
                )
            else:
                await request.fulfill(path=response._path)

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
        await pg.route("**/*", route)
        await pg.route_web_socket("**/*", socket)
        await pg.add_init_script("""
            sessionStorage.recent = innerWidth > 500 ? "[" : '[null,{"host":"local"}]';
            sessionStorage.pane = innerWidth > 500 ? '{"host":"local"}' : "bad";
            localStorage.rexAppearance = innerWidth > 500
              ? '{"obsolete":1,"family":{},"fontSize":999,"theme":"dark"}' : "{";
        """)
        await pg.goto("https://workspace.test/")
        await expect(pg.locator("#hosts [data-host=local] .tile")).to_be_visible()
        assert await pg.evaluate(
            "prefs.fontSize === 15 && !active.target && !recent.length"
        )
        assert await pg.evaluate("prefs.theme") == ("dark" if width > 500 else "system")
        assert await pg.evaluate("prefs.engine") == "ghostty"
        return pg

    pg = await open_page(1366)
    await pg.click("#hosts [data-host=local] .tile")
    await expect(pg.locator(".paneGlyph")).to_have_attribute(
        "data-badge", "slate-remote"
    )
    await pg.evaluate("active.socket.close()")
    await pg.wait_for_function("active.socket.readyState === 3")
    await pg.evaluate("window.dispatchEvent(new Event('online'))")
    await pg.wait_for_function("active.generation === 2", timeout=1000)
    assert not lists, "a pane disconnect should not refresh a healthy activity feed"
    await pg.evaluate("""() => {
      const delays = [];
      const original = window.setTimeout;
      try {
        window.setTimeout = (_, ms) => delays.push(ms);
        for (const attempt of [0,1,2,10]) {
          const cancel = scheduleReconnect(attempt, () => {throw Error("stale retry")});
          cancel();
        }
      } finally { window.setTimeout = original; }
      window.dispatchEvent(new Event("online"));
      if (!(delays[0] < delays[1] && delays[1] < delays[2] && delays[3] <= 30000))
        throw Error("unexpected retry schedule");
    }""")
    await pg.keyboard.press("Control+Shift+p")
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
    await pg.keyboard.press("Enter")
    await expect(pg.locator("#shortcutGroups")).to_be_hidden()
    await expect(pg.locator(".fontPreview")).to_contain_text("Nerd Fonts")
    await expect(pg.locator("#sample")).to_contain_text("⌘C")
    for family in ["Menlo", "Consolas", "Cascadia Mono", "JetBrains Mono"]:
        await pg.select_option("#family", family)
        stack = await pg.locator("#sample").evaluate(
            "el=>getComputedStyle(el).fontFamily"
        )
        assert all(name in stack for name in (family, "Rex Symbols", "Rex Icons"))
    assert await pg.evaluate("Object.keys(hostColors)") == list(COLORS)
    assert await pg.evaluate("Object.keys(hostIcons)") == list(ICONS)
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
    registry = Machines(config, state)
    mobile = await open_page(360)
    await expect(
        mobile.locator(f"#hosts [data-host={remote}] .tile")
    ).to_have_attribute("data-badge", "teal-cube")
    await mobile.click("#machineOpen")
    await mobile.click("#shortcutHelp summary")
    await mobile.select_option("#language", "zh-CN")
    await expect(mobile.locator("#shortcutHelp summary")).to_have_text("键盘快捷键")
    await expect(mobile.locator("#shortcutGroups")).not_to_contain_text(
        "切换本页终端输入"
    )
    await expect(mobile.locator(".fontPreview")).to_contain_text("内置 Nerd Fonts")
    await expect(mobile.locator("#engineHint")).to_contain_text("重新连接")
    assert await mobile.locator(".settingsBody").evaluate(
        "el=>el.scrollWidth<=el.clientWidth+1"
    )
    await mobile.click("#shortcutHelp summary")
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
    assert not errors, errors
    print(
        "Host appearance: desktop, mobile, colors, icons, persistence, sidebar, pane and overview OK"
    )


async def main():
    with tempfile.TemporaryDirectory() as directory:
        async with async_playwright() as p:
            browser = await p.chromium.launch(env=browser_env())
            await exercise(browser, Path(directory) / "machines.json")
            await browser.close()


if __name__ == "__main__":
    asyncio.run(main())
