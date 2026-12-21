"""Run against the example local configuration with NO existing probe/tunnel."""

import asyncio
import os
import secrets
import statistics
import subprocess
import sys
import time
from pathlib import Path

from playwright.async_api import async_playwright

from probe import cli
from server import config

url = "http://127.0.0.1:17832"

# Only the historical two-host test fixtures use B/C socket names.
# Respect explicit legacy overrides, otherwise mirror Machines and tunnel.sh.
_runtime = f"/run/user/{os.getuid()}"
probe_sockets = {
    "B": config.get("B", config.get("local_socket", f"{_runtime}/rex/server.sock")),
    "C": config.get("C", f"{_runtime}/rex-web/c.sock"),
}


async def tunnel():
    proc = await asyncio.to_thread(subprocess.Popen, ["./tunnel.sh"])
    for _ in range(100):
        if proc.poll() is not None:
            raise RuntimeError("tunnel unavailable")
        if Path(probe_sockets["C"]).is_socket():
            return proc
        await asyncio.sleep(0.1)
    proc.terminate()
    raise TimeoutError()


def stop(proc):
    proc.terminate()
    proc.wait(timeout=30)


async def pane_action(pg, label):
    await pg.click("article.focused [data-part=paneMenu]")
    await pg.get_by_role("menuitem", name=label, exact=True).click()


async def until(pg, js, arg=None):
    async with asyncio.timeout(10):
        while not await pg.evaluate(js, arg):
            await asyncio.sleep(0.005)


async def pause_uploads(pg, *, after_first=True):
    """Pause browser reads until resumeFiles(), independent of link speed."""
    await pg.evaluate(
        """afterFirst => {
      const slice=File.prototype.slice;
      window.paused=[];
      File.prototype.slice=function(start,...rest){
        const part=slice.call(this,start,...rest);
        if (afterFirst && start===0) return part;
        return {arrayBuffer:()=>new Promise(resolve=>paused.push(()=>resolve(part.arrayBuffer())))};
      };
      window.resumeFiles=()=>{File.prototype.slice=slice;paused.forEach(f=>f())};
    }""",
        after_first,
    )


ids = {}


def temp(pg, h):
    return pg.locator(f'#{h} button[data-session="{ids[h]}"]')


async def open_pilot(page, host):
    row = page.locator(f"#{host} .paneRow").filter(has_text=host.lower() + "-pilot")
    await row.locator(".more").click()
    await page.get_by_role("menuitem", name="只读打开").click()


async def continuous(page):
    # Start a deterministic, independent producer on C. Refresh mid-output.
    path = probe_sockets["C"]
    sid = cli(
        path,
        "new",
        "sequence-" + secrets.token_hex(5),
        "--shell=none",
        "--",
        "sh",
        "-c",
        "sleep 1; for n in 0 1 2 3 4 5 6 7 8 9; do printf %s $n; sleep .25; done; exec cat",
    )
    try:
        await page.click("#refresh")
        await page.locator(f'#C button[data-session="{sid}"]').click()
        await until(
            page,
            "term && term.buffer.active.getLine(0).translateToString(true)==='012'",
        )
        await page.reload()
        await until(
            page,
            "term && term.buffer.active.getLine(0).translateToString(true)==='0123456789'",
        )
        print("numbered stream across reload OK")
    finally:
        cli(path, "kill", sid)


async def exercise(browser, codes):
    page = await browser.new_page()
    page.set_default_timeout(8000)

    async def login(pg, code):
        await pg.goto(url)
        await pg.select_option("#loginLanguage", "zh-CN")
        await pg.fill("input", code)
        await pg.click("form button")
        await pg.wait_for_selector("#C button")

    async def select(h, writable):
        if writable:
            await temp(page, h).click()
        else:
            await open_pilot(page, h)
        await page.wait_for_selector("#access")
        await until(
            page,
            "!term.options.disableStdin" if writable else "term.options.disableStdin",
        )

    async def enable(pg):
        await pg.click("#access")
        await until(pg, "!term.options.disableStdin")

    async def seen(value, pg=page):
        await until(
            pg,
            """value=>{
            if(!term) return false;
            const buf=term.buffer.active;
            return buf.getLine(0)?.translateToString(true)===value;
        }""",
            arg=value,
        )

    await login(page, codes[0])
    for h in ["B", "C"]:
        await select(h, False)
        assert await page.evaluate("term.options.disableStdin")
        opens = []
        echo = []
        reloads = []
        line = ""
        for i in range(10):
            await select(h, True)
            opens.append(int(await page.get_attribute("#status", "data-ms")))
            key = str(i)
            line += key
            t = time.monotonic()
            await page.keyboard.press(key)
            await seen(line)
            echo.append(round((time.monotonic() - t) * 1000))
            t = time.monotonic()
            await page.reload()
            await seen(line)
            assert await page.evaluate("term.options.disableStdin")
            reloads.append(round((time.monotonic() - t) * 1000))
        await enable(page)
        assert not await page.locator("#keys").is_visible()
        await page.set_viewport_size({"width": 1150, "height": 800})
        await until(page, "term.cols>85 && term.rows>27")
        cols = await page.evaluate("term.cols")
        await page.set_viewport_size({"width": 1420, "height": 900})
        await until(page, "old=>term.cols>old", cols)
        await page.set_viewport_size({"width": 1280, "height": 720})
        for title, values in zip(["open", "echo", "reload"], [opens, echo, reloads]):
            print(h, title, values, statistics.median(values), max(values), flush=True)
    mobile = await browser.new_page(
        viewport={"width": 390, "height": 844}, has_touch=True, is_mobile=True
    )
    await login(mobile, codes[1])
    await temp(mobile, "C").click()
    await seen(line, mobile)
    await until(mobile, "!term.options.disableStdin")
    return page, mobile


async def main():
    assert config["origin"] == url
    ssh = await tunnel()
    srv = None
    try:
        srv = await asyncio.to_thread(
            subprocess.Popen,
            [sys.executable, "server.py", "--temporary", "B", "C"],
            stdout=subprocess.PIPE,
            text=True,
        )
        codes = [srv.stdout.readline().strip().split()[-1] for _ in range(3)]
        for i in range(2):
            _, h, sid = srv.stdout.readline().split()
            ids[h] = sid
        await asyncio.sleep(0.6)
        async with async_playwright() as p:
            browser = await p.chromium.launch()
            page, mobile = await exercise(browser, codes)
            stop(ssh)
            await page.wait_for_selector("#C .off")
            await mobile.wait_for_selector("#C .off", state="attached")
            await mobile.keyboard.press("x")
            await temp(page, "B").click()
            await until(
                page, "document.querySelector('#status').textContent.includes('可输入')"
            )
            await page.keyboard.press("z")
            await until(
                page,
                "term.buffer.active.getLine(0).translateToString(true)==='0123456789z'",
            )
            recovery_start = time.monotonic()
            ssh = await tunnel()
            await until(
                mobile,
                "term && term.buffer.active.getLine(0).translateToString(true)==='0123456789' && socket.readyState===1",
            )
            print("C recovery", round((time.monotonic() - recovery_start) * 1000), "ms")
            await mobile.wait_for_selector("#unlock")
            assert await mobile.evaluate("term.options.disableStdin")
            await mobile.tap("#unlock")
            await until(mobile, "!term.options.disableStdin")
            await mobile.tap("#toggleKeys")
            await mobile.fill("#ime", "q")
            await mobile.tap("#insert")
            await until(
                mobile,
                "term.buffer.active.getLine(0).translateToString(true)==='0123456789q'",
            )
            print("mobile viewport + B isolation + C recovery OK")
            await continuous(page)
            await temp(page, "C").click()
            await until(page, "term && !term.options.disableStdin")
            await page.keyboard.press("Control+u")
            await page.keyboard.press("Control+d")
            await until(
                page, "document.querySelector('#status').textContent==='进程已退出'"
            )
            await page.wait_for_selector("#C .ended")
            assert "在线" in await page.inner_text("#C h3")
            await open_pilot(page, "C")
            await page.wait_for_selector("#access")
            assert await page.evaluate("term.options.disableStdin")
            print("C EOF leaves host online and pilot available")
            await browser.close()
    finally:
        if ssh.poll() is not None:
            recovery_start = time.monotonic()
            ssh = await tunnel()
        if srv:
            stop(srv)
            for line in srv.stdout:
                if "login:" not in line:
                    print(line.strip())
        stop(ssh)


if __name__ == "__main__":
    asyncio.run(main())
