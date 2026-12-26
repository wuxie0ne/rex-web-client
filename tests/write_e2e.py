"""Exercise local file writes inside a disposable directory, without a terminal."""

import asyncio
import io
import json
import secrets

from PIL import Image
from playwright.async_api import async_playwright, expect

from tests.ade_fixture import web_ade
from tests.ui import browser_env, pause_uploads, sign_in, until


async def run(pg, root):
    folder = "new folder"
    base = root / folder
    await sign_in(pg, "zh-CN")
    await pg.click("#filesButton")
    await pg.fill("#target", str(root))
    await pg.press("#target", "Enter")
    await expect(pg.locator("#target")).to_have_value(str(root))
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
    assert await tree.bounding_box() == before
    await pg.fill("#target", str(base))
    await pg.press("#target", "Enter")
    await expect(pg.locator("#upload")).to_be_enabled(timeout=15000)

    async def upload(name, data):
        await pg.set_input_files(
            "#pick",
            {"name": name, "mimeType": "application/octet-stream", "buffer": data},
        )

    # Hold the first four chunk replies. A stop-and-wait sender would stall.
    held = []
    lose_commit_reply = False

    def delay_acks(ws):
        peer = ws.connect_to_server()
        if lose_commit_reply:

            async def disconnect(message):
                if json.loads(message).get("done"):
                    await ws.close()
                else:
                    ws.send(message)

            peer.on_message(disconnect)
            return
        if held:
            return

        def downstream(message):
            if len(held) < 4 and json.loads(message).get("received"):
                held.append(message)
                if len(held) == 4:
                    for reply in held:
                        ws.send(reply)
            else:
                ws.send(message)

        peer.on_message(downstream)

    await pg.route_web_socket("**/files/write", delay_acks)
    data = secrets.token_bytes(5 * 262144 + 13)
    await upload("check.bin", data)
    await expect(pg.locator(".transferItem").first).to_contain_text(
        "上传完成", timeout=12000
    )
    assert len(held) == 4
    await upload("check.bin", b"changed")
    await expect(pg.locator(".transferItem").first).to_contain_text(
        "未覆盖", timeout=12000
    )
    assert (base / "check.bin").read_bytes() == data
    await pause_uploads(pg)
    await upload("cancel.bin", bytes(1 << 20))
    await until(pg, "paused.length===1")
    cancel = pg.locator(".transferItem").filter(has_text="cancel.bin")
    await expect(cancel).to_contain_text("25%")
    await cancel.locator("button").click()
    await expect(cancel).to_contain_text("已取消")
    await pg.evaluate("resumeFiles()")
    await asyncio.sleep(0.6)
    assert list(base.iterdir()) == [base / "check.bin"]
    print("Local mkdir, upload, conflict and cancellation OK")
    for old, new in [("check.bin", "rename.bin"), ("rename.bin", "check.bin")]:
        await pg.locator("#fileTree").get_by_text(old, exact=True).click(button="right")
        await pg.locator("#contextActions").get_by_text("重命名").click()
        await pg.fill("#newFolder input", new)
        await pg.click("#folderAccept")
        await (
            pg.locator("#fileTree").get_by_text(new, exact=True).wait_for(timeout=15000)
        )
    print("Local rename round trip OK")
    await (
        pg.locator("#fileTree")
        .get_by_text("check.bin", exact=True)
        .click(button="right")
    )
    await pg.locator("#contextActions").get_by_text("删除…").click()
    dialog = pg.get_by_role("alertdialog")
    await expect(dialog).to_contain_text(str(base / "check.bin"))
    await expect(dialog).to_contain_text("无法撤销")
    await dialog.get_by_text("永久删除", exact=True).click()
    await expect(pg.locator("#result")).to_contain_text("已永久删除", timeout=15000)
    assert not any(base.iterdir())
    print("Local permanent file removal OK")
    # An empty upload goes directly from the initial acknowledgement to commit.
    # Lose only its final receipt, after the host has created the file.
    lose_commit_reply = True
    await upload("unknown.bin", b"")
    await expect(pg.locator(".transferItem").first).to_contain_text(
        "连接中断，请刷新核对结果", timeout=12000
    )
    assert (base / "unknown.bin").read_bytes() == b""
    lose_commit_reply = False
    png = io.BytesIO()
    Image.new("RGB", (57, 18), "blue").save(png, "PNG")
    await upload("preview.png", png.getvalue())
    await pg.locator("#fileTree").get_by_text("preview.png", exact=True).click()
    await pg.wait_for_selector("#preview img")
    assert await pg.eval_on_selector("#preview img", "el=>el.naturalWidth") == 57
    print("Local uploaded PNG preview OK")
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
    print("Local editor context menu edit, select all and clipboard paste OK")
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
    print("Top and bottom navigation preserve drafts across tree selections OK")
    await expect(pg.locator("#fileOrigin")).to_have_text("Studio")
    (base / "draft.txt").write_text("external")
    await pg.click("#save")
    await expect(pg.locator("#diskText")).to_have_text("external", timeout=12000)
    await expect(editor).to_have_text("浏览器草稿")
    assert (base / "draft.txt").read_text() == "external"
    await pg.click("#adopt")
    await editor.click()
    await pg.keyboard.press("Control+a")
    await pg.keyboard.insert_text("external + 浏览器草稿")
    await pg.keyboard.press("Control+s")
    await expect(pg.locator("#fileInfo")).to_contain_text("已保存", timeout=12000)
    assert (base / "draft.txt").read_text() == "external + 浏览器草稿"
    await expect(pg.locator(".fileTab.dirty")).to_have_count(0)
    await pg.click("#discard")
    await expect(editor).to_have_text("external + 浏览器草稿", timeout=12000)
    print(
        "Local edit, external write conflict, draft retention, manual merge and reload OK"
    )


async def main():
    async with (
        web_ade() as (root, _),
        async_playwright() as p,
        await p.chromium.launch(env=browser_env()) as browser,
    ):
        await run(await browser.new_page(), root)


if __name__ == "__main__":
    asyncio.run(main())
