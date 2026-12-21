"""Real C upload, using an isolated, randomly named directory."""

import asyncio
import hashlib
import io
import os
import secrets
import tempfile
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from aiohttp.test_utils import TestServer
from PIL import Image
from playwright.async_api import async_playwright, expect

import server
from machines import Machines
from tests.e2e import pause_uploads, until
from tests.latency import remote, test_alias


async def run(pg, url):
    folder = "rw-check-" + secrets.token_hex(10)
    base = "/tmp/" + folder
    await pg.goto(url)
    await pg.select_option("#loginLanguage", "zh-CN")
    await pg.fill("input", next(iter(server.codes)))
    await pg.click("form button")
    await pg.click("#filesButton")
    await pg.select_option("#fileHost", "remote")
    await pg.fill("#target", "/tmp")
    await pg.press("#target", "Enter")
    await expect(pg.locator("#target")).to_have_value("/tmp")
    await expect(pg.locator("#mkdir")).to_be_enabled(timeout=15000)
    tree = pg.locator("#modalBody")
    before = await tree.bounding_box()
    await pg.click("#mkdir")
    await expect(pg.locator("#newFolder input")).to_be_focused()
    assert await tree.bounding_box() == before
    await pg.keyboard.press("Escape")
    await expect(pg.locator("#newFolder")).to_be_hidden()
    await pg.click("#mkdir")
    await pg.fill("#newFolder input", folder)
    await pg.click("#folderAccept")
    await expect(pg.locator("#result")).to_contain_text("已创建", timeout=12000)
    try:
        assert await tree.bounding_box() == before
        await pg.fill("#target", base)
        await pg.press("#target", "Enter")
        await expect(pg.locator("#upload")).to_be_enabled(timeout=15000)

        async def upload(name, data):
            await pg.set_input_files(
                "#pick",
                {"name": name, "mimeType": "application/octet-stream", "buffer": data},
            )

        data = secrets.token_bytes(825354)
        await upload("check.bin", data)
        await expect(pg.locator(".transferItem").first).to_contain_text(
            "上传完成", timeout=12000
        )
        await upload("check.bin", b"changed")
        await expect(pg.locator(".transferItem").first).to_contain_text(
            "未覆盖", timeout=12000
        )
        assert (
            remote("sha256sum", base + "/check.bin").split()[0]
            == hashlib.sha256(data).hexdigest()
        )
        await pause_uploads(pg)
        await upload("cancel.bin", bytes(1 << 20))
        await until(pg, "paused.length===1")
        cancel = pg.locator(".transferItem").filter(has_text="cancel.bin")
        await expect(cancel).to_contain_text("25%")
        await cancel.locator("button").click()
        await expect(cancel).to_contain_text("已取消")
        await pg.evaluate("resumeFiles()")
        await asyncio.sleep(0.6)
        assert remote("ls", "-1A", base).strip() == "check.bin"
        print("C mkdir, upload SHA-256, conflict and cancellation OK")
        for old, new in [("check.bin", "rename.bin"), ("rename.bin", "check.bin")]:
            await (
                pg.locator("#fileTree")
                .get_by_text(old, exact=True)
                .click(button="right")
            )
            await pg.locator("#contextActions").get_by_text("重命名").click()
            await pg.fill("#newFolder input", new)
            await pg.click("#folderAccept")
            await (
                pg.locator("#fileTree")
                .get_by_text(new, exact=True)
                .wait_for(timeout=15000)
            )
        print("SSH rename round trip OK")
        await (
            pg.locator("#fileTree")
            .get_by_text("check.bin", exact=True)
            .click(button="right")
        )
        await pg.locator("#contextActions").get_by_text("删除…").click()
        dialog = pg.get_by_role("alertdialog")
        await expect(dialog).to_contain_text(base + "/check.bin")
        await expect(dialog).to_contain_text("无法撤销")
        await dialog.get_by_text("永久删除", exact=True).click()
        await expect(pg.locator("#result")).to_contain_text("已永久删除", timeout=15000)
        assert remote("ls", "-1A", base).strip() == ""
        print("SSH permanent file removal OK")
        png = io.BytesIO()
        Image.new("RGB", (57, 18), "blue").save(png, "PNG")
        await upload("preview.png", png.getvalue())
        await pg.locator("#fileTree").get_by_text("preview.png", exact=True).click()
        await pg.wait_for_selector("#preview img")
        assert await pg.eval_on_selector("#preview img", "el=>el.naturalWidth") == 57
        print("C uploaded PNG preview OK")
        await upload("draft.txt", b"original")
        await expect(pg.locator(".transferItem").first).to_contain_text(
            "上传完成", timeout=12000
        )
        await pg.locator("#fileTree").get_by_text("draft.txt", exact=True).click()
        editor = pg.locator("#editor .cm-content")
        actions = pg.locator("#contextActions")
        await editor.click(button="right")
        await actions.get_by_text("编辑文件").click()
        await pg.context.grant_permissions(["clipboard-read", "clipboard-write"])
        await pg.evaluate('navigator.clipboard.writeText("浏览器草稿")')
        await editor.click(button="right")
        await actions.get_by_text("全选").click()
        await editor.click(button="right", position={"x": 8, "y": 8})
        await actions.get_by_text("粘贴").click()
        await expect(editor).to_have_text("浏览器草稿")
        print("C editor context menu edit, select all and clipboard paste OK")
        await expect(pg.locator(".fileTab.dirty")).to_have_count(1)
        await pg.click("#machineOpen")
        await pg.select_option("#language", "en")
        await pg.click("#machineClose")
        await expect(editor).to_have_text("浏览器草稿")
        await expect(editor).to_have_attribute("aria-label", "File contents")
        await expect(pg.locator("#fileInfo")).to_contain_text("Unsaved")
        await expect(pg.locator("#save")).to_have_text("Save")
        await pg.click("#machineOpen")
        await pg.select_option("#language", "zh-CN")
        await pg.click("#machineClose")
        await expect(editor).to_have_attribute("aria-label", "文件内容")
        for placement in ("top", "bottom"):
            await pg.click("#machineOpen")
            await pg.select_option("#placement", placement)
            await pg.click("#machineClose")
            await expect(editor).to_have_text("浏览器草稿")
            await expect(pg.locator("#fileTree")).to_be_visible()
            await pg.locator("#fileTree").get_by_text("preview.png", exact=True).click()
            await expect(pg.locator("#preview img")).to_be_visible()
            await pg.locator("#fileTree").get_by_text("draft.txt", exact=True).click()
            await expect(editor).to_have_text("浏览器草稿")
        print("Top and bottom navigation preserve C drafts across tree selections OK")
        await pg.select_option("#fileHost", "local")
        await expect(pg.locator("#fileOrigin")).to_have_text(test_alias())
        remote("printf external > " + base + "/draft.txt")
        await pg.click("#save")
        await expect(pg.locator("#diskText")).to_have_text("external", timeout=12000)
        await expect(editor).to_have_text("浏览器草稿")
        assert remote("cat", base + "/draft.txt") == "external"
        await pg.click("#adopt")
        await editor.click()
        await pg.keyboard.press("Control+a")
        await pg.keyboard.insert_text("external + 浏览器草稿")
        await pg.keyboard.press("Control+s")
        await expect(pg.locator("#fileInfo")).to_contain_text("已保存", timeout=12000)
        assert remote("cat", base + "/draft.txt") == "external + 浏览器草稿"
        await expect(pg.locator(".fileTab.dirty")).to_have_count(0)
        await pg.click("#discard")
        await expect(editor).to_have_text("external + 浏览器草稿", timeout=12000)
        print(
            "C edit, external CLI conflict, draft retention, manual merge and reload OK"
        )
    finally:
        remote(
            "rm",
            "-f",
            "--",
            base + "/check.bin",
            base + "/rename.bin",
            base + "/cancel.bin",
            base + "/draft.txt",
            base + "/preview.png",
        )
        remote("rmdir", "--", base)


async def main():
    with tempfile.TemporaryDirectory() as tmp:
        registry = Machines(
            {"ssh_targets": [test_alias()], "initial_ssh": {"remote": test_alias()}},
            Path(tmp) / "machines.json",
        )
        registry.socket = os.environ.get("REX_TEST_SOCKET", registry.socket)
        with redirect_stdout(None):
            app = TestServer(server.make_app([], registry=registry))
            await app.start_server()
        url = str(app.make_url("/")).rstrip("/")
        try:
            with patch.multiple(server, origin=url, secure=False, cookie="rwp"):
                async with async_playwright() as p:
                    browser = await p.chromium.launch()
                    await run(await browser.new_page(), url)
                    await browser.close()
        finally:
            await app.close()


if __name__ == "__main__":
    asyncio.run(main())
