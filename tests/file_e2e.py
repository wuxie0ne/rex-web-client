"""Standalone file access with no Rex session. Optional load test on a configured remote."""

import asyncio
import os
import tempfile
import time
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from aiohttp import ClientSession
from aiohttp.test_utils import TestServer
from PIL import Image
from playwright.async_api import async_playwright, expect

import server
from machines import Machines
from tests.e2e import stop, tunnel, url
from tests.latency import measure, rex_page


async def browse(browser):
    with tempfile.TemporaryDirectory(prefix="rex-test-") as tmp:
        base = Path(tmp)
        registry = Machines(
            {"ssh_targets": [], "local_socket": str(base / "offline.sock")},
            base / "state",
        )
        with redirect_stdout(None):
            runner = TestServer(server.make_app([], registry=registry))
            await runner.start_server()
        url = str(runner.make_url("/")).rstrip("/")
        try:
            with patch.multiple(server, origin=url, secure=False, cookie="rwp"):
                pg = await browser.new_page()
                pg.set_default_timeout(10000)
                await pg.goto(url)
                await pg.fill("form input", next(iter(server.codes)))
                await pg.click("form button")
                await pg.wait_for_selector("#local .off")
                await expect(pg.locator("#fileHost option")).to_have_count(1)
                await pg.click("#filesButton")
                tree = pg.locator("#fileTree")
                target = pg.locator("#target")
                await expect(target).to_have_value(str(Path.home()))
                await target.fill(tmp)
                await target.press("Enter")
                await expect(pg.locator("#upload")).to_be_enabled()
                await pg.set_input_files(
                    "#pick",
                    {"name": "draft.txt", "mimeType": "text/plain", "buffer": b"hello"},
                )
                await tree.get_by_text("draft.txt", exact=True).click()
                await pg.click("#edit")
                editor = pg.locator("#editor .cm-content")
                await editor.click()
                await pg.keyboard.press("Control+a")
                await pg.keyboard.insert_text("new content")
                # Revoking SSH file access must lock any already open draft.
                await pg.evaluate("machine('local').files=false; updateFileHosts()")
                await expect(pg.locator("#save")).to_be_disabled()
                await expect(editor).to_have_attribute("contenteditable", "false")
                await expect(editor).to_have_text("new content")
                assert (base / "draft.txt").read_text() == "hello"
                await pg.evaluate("machine('local').files=true; updateFileHosts()")
                await expect(pg.locator("#save")).to_be_enabled()
                await expect(editor).to_have_attribute("contenteditable", "true")
                print("File access changes lock and restore a dirty draft OK")

                async def action(name, label):
                    await tree.get_by_text(name, exact=True).click(button="right")
                    await (
                        pg.locator("#contextActions")
                        .get_by_text(label, exact=True)
                        .click()
                    )

                async def rename(old, new):
                    await action(old, "Rename")
                    await pg.fill("#newFolder input", new)
                    await pg.press("#newFolder input", "Enter")

                await rename("draft.txt", "draft2.txt")
                await expect(pg.locator("#result")).to_contain_text("related drafts")
                await expect(editor).to_have_text("new content")
                (base / "second.txt").write_text("base")
                await pg.click("#treeReload")
                await tree.get_by_text("second.txt", exact=True).click()
                await pg.click("#edit")
                await editor.click()
                await pg.keyboard.press("Control+a")
                await pg.keyboard.insert_text("draft two")
                server.sessions.clear()
                await pg.evaluate("syncFleet().catch(()=>{})")
                await expect(pg.locator("#login")).to_be_visible()
                (base / "second.txt").write_text("external")
                await pg.fill("#login input", next(iter(server.codes)))
                await pg.click("#login button")
                await expect(pg.locator("#diskText")).to_have_text("external")
                await expect(editor).to_have_text("draft two")
                await expect(pg.locator(".fileTab.dirty")).to_have_count(2)
                await tree.get_by_text("draft.txt", exact=True).click()
                await expect(editor).to_have_text("new content")
                print(
                    "Two in-memory drafts and external conflict restored after expiry"
                )
                await pg.click("#save")
                await expect(pg.locator("#fileInfo")).to_contain_text("Saved")
                assert (base / "draft.txt").read_text() == "new content"
                print(
                    "Local home fallback, absolute path, upload and edit without Rex OK"
                )
                await pg.click("#filterFiles")
                await tree.locator("input").first.fill("draft")
                await expect(tree.get_by_text("second.txt", exact=True)).to_have_count(
                    0
                )
                await rename("draft.txt", "renamed.txt")
                await expect(pg.locator("#fileName")).to_have_text(
                    str(base / "renamed.txt")
                )
                await expect(editor).to_have_text("new content")
                (base / "parent").mkdir()
                await pg.click("#treeReload")
                await action("parent", "New folder")
                await pg.fill("#newFolder input", "child")
                await pg.click("#folderAccept")
                await tree.get_by_text("child", exact=True).wait_for()
                assert (base / "parent/child").is_dir()
                await rename("parent", "renamed")
                await tree.get_by_text("renamed", exact=True).wait_for()
                await action("renamed", "Delete…")
                dialog = pg.get_by_role("alertdialog")
                await expect(dialog).to_contain_text(str(base / "renamed"))
                await dialog.get_by_text("Cancel").click()
                assert (base / "renamed/child").is_dir()

                async def interrupted(route):
                    (base / "refreshed").touch()
                    await route.fulfill(
                        status=412, headers={"X-Delete-State": "partial"}
                    )

                async def network_loss(route):
                    await route.abort()

                for failure in (interrupted, network_loss):
                    await pg.route("**/files/delete?*", failure, times=1)
                    await action("renamed", "Delete…")
                    await dialog.get_by_text("Delete permanently").click()
                    await expect(pg.locator("#result")).to_contain_text(
                        "may have been deleted"
                    )
                    await tree.get_by_text("refreshed", exact=True).wait_for()
                assert (base / "renamed/child").is_dir()
                await action("renamed", "Delete…")
                await expect(dialog).to_contain_text("all its contents")
                await expect(dialog.get_by_text("Cancel")).to_be_focused()
                await dialog.get_by_text("Delete permanently").click()
                await expect(tree.get_by_text("renamed", exact=True)).to_have_count(0)
                assert not (base / "renamed").exists()
                print(
                    "Tree create, rename, draft guard, cancel and permanent nonempty folder removal OK"
                )
                await pg.set_viewport_size({"width": 390, "height": 844})
                assert await pg.locator("#filesDialog").evaluate(
                    "el=>el.scrollWidth<=el.clientWidth"
                )
                with tempfile.TemporaryDirectory(prefix="rw-view-", dir=tmp) as subdir:
                    folder = Path(subdir)
                    path = folder / "example.png"
                    Image.new("RGB", (632, 80), "red").save(path)
                    (folder / "untrusted.md").write_text(
                        "# Example\n<script>window.untrusted=true</script>\n"
                        "[outside](javascript:alert(1))\n"
                        "![external](https://example.invalid/test.png)\n"
                        "[local](example.png)"
                    )
                    await pg.click("#fileBack")
                    await target.fill(folder.name)
                    await target.press("Enter")
                    await tree.get_by_text("untrusted.md", exact=True).click()
                    await pg.wait_for_selector("#preview.markdown h1")
                    assert not await pg.locator(
                        '#preview script,#preview img,#preview [href^="javascript:"]'
                    ).count()
                    assert not await pg.evaluate("!!window.untrusted")
                    assert await pg.evaluate("""async()=>{
                        const lib=await import('/editor.bundle.js');
                        const el=document.createElement("div"), paths=[];
                        lib.render(el,"[ok](../file) [bad](../../notes.txt) [bad2](%2e%2e/%2e%2e/note)", "/a/readme.md",p=>paths.push(p));
                        el.querySelectorAll("a").forEach(a=>a.click());
                        return paths.length===1 && paths[0]==="/file";
                    }""")
                    await pg.locator('#preview a[data-project="example.png"]').click()
                    await pg.wait_for_selector("#preview img")
                    assert (
                        await pg.eval_on_selector("#preview img", "el=>el.naturalWidth")
                        == 632
                    )
                    assert not await pg.locator("#edit").is_visible()
                    async with pg.expect_download() as event:
                        await pg.click("#download")
                    assert (
                        await (await event.value).path()
                    ).read_bytes() == path.read_bytes()
                    # Intercept the handoff, without creating large fixtures.
                    assert await pg.evaluate("""async () => {
                        const links = [], requests = [];
                        const click = HTMLAnchorElement.prototype.click, fetch = window.fetch;
                        try {
                            HTMLAnchorElement.prototype.click = function(){ links.push(this.download); };
                            window.fetch = async (url, opts) => {
                                requests.push(url);
                                return new Response(new ReadableStream({
                                    start(controller) {
                                        opts.signal.addEventListener("abort", () => controller.close());
                                    },
                                }), {headers:{"Content-Length": 12 << 20}});
                            };
                            transfers.download("local", "/large", 17 << 20);
                            for (const path of ["/first","/second","/third"]) {
                                transfers.download("local", path, 12 << 20);
                                await new Promise(resolve=>setTimeout(resolve,0));
                            }
                            return [links, requests.length];
                        } finally {
                            HTMLAnchorElement.prototype.click = click;
                            window.fetch = fetch;
                            transfers.reset();
                        }
                    }""") == [["large", "third"], 2]
                    await pg.click("#fileBack")
                    await pg.click("#rootTarget")
                    await expect(target).to_have_value(tmp)
                    print(
                        "Mobile local Markdown, PNG preview, download and parent navigation OK"
                    )
                await pg.click("#filesClose")
                await pg.set_viewport_size({"width": 1250, "height": 810})

                async def large_tree(route):
                    await route.fulfill(
                        json={
                            "path": tmp,
                            "home": tmp,
                            "items": [
                                {"name": f"sample-{i:05d}", "kind": "file"}
                                for i in range(20000)
                            ],
                        }
                    )

                await pg.route("**/api/local/files/tree?*", large_tree)
                await pg.click("#filesButton")
                await pg.wait_for_selector("#fileTree .pager")
                assert await tree.locator("[data-kind]").count() == 80
                await tree.get_by_text("›", exact=True).click()
                await tree.get_by_text("sample-00080", exact=True).wait_for()
                await tree.locator("input").fill("19999")
                await tree.get_by_text("sample-19999", exact=True).wait_for()
                assert await tree.locator("[data-kind]").count() == 1
                print(
                    "20k synthetic directory, bounded rendering, pagination and filter OK"
                )
                await pg.close()
        finally:
            await runner.close()


async def load_test(browser, path):
    ssh = await tunnel()
    try:
        async with rex_page(browser) as pg:
            cookies = {c["name"]: c["value"] for c in await pg.context.cookies()}
            async with ClientSession(cookies=cookies) as client:
                start = time.monotonic()
                async with client.get(
                    url + "/api/C/files/download", params={"path": path}
                ) as res:
                    res.raise_for_status()

                    async def drain():
                        n = 0
                        async for part in res.content.iter_chunked(65536):
                            n += len(part)
                            await asyncio.sleep(0.015)
                        assert n == res.content_length
                        print(
                            "streamed",
                            n,
                            "bytes in",
                            round(time.monotonic() - start, 2),
                            "s",
                        )

                    async with asyncio.TaskGroup() as tg:
                        download = tg.create_task(drain())
                        await measure(pg, "Rex + download", 40)
                        assert not download.done(), "choose a larger file"
    finally:
        stop(ssh)


async def main():
    async with async_playwright() as p:
        browser = await p.chromium.launch()
        await browse(browser)
        if path := os.environ.get("REX_TEST_DOWNLOAD"):
            await load_test(browser, path)
        await browser.close()


if __name__ == "__main__":
    asyncio.run(main())
