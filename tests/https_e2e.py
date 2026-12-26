"""Exercise a real rev31 Rex through an isolated, mutually authenticated TLS bridge.

No changes to Rex, Tailscale, DNS or system trust. Only the test client sees
the fixture CA and the loopback mapping for the reserved name rex.lab.test.
"""

import asyncio
import json
import os
import secrets
import ssl
import subprocess
import tempfile
from contextlib import asynccontextmanager, nullcontext, redirect_stdout
from pathlib import Path
from unittest.mock import patch

import aiohttp
from aiohttp.test_utils import TestServer
from PIL import Image
from playwright.async_api import async_playwright, expect

import server
from doctor import check
from machines import Machines
from probe import cli
from rexapi import HttpsEndpoint
from tests.native_files_probe import fixture
from tests.ui import draft, pane_action, part, pause_uploads, phone_back, ready, until


class TestResolver(aiohttp.abc.AbstractResolver):
    async def resolve(self, host, port, family):
        assert host in ("rex.lab.test", "wrong.test")
        return [
            {
                "hostname": host,
                "host": "127.0.0.1",
                "port": port,
                "family": family,
                "proto": 0,
                "flags": 0,
            }
        ]

    async def close(self):
        pass


@asynccontextmanager
async def tls_fixture(tmp, socket):
    cert, key = tmp / "cert.pem", tmp / "key.pem"
    await asyncio.to_thread(
        subprocess.run,
        [
            "openssl",
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-days",
            "1",
            "-subj",
            "/CN=rex.lab.test",
            "-addext",
            "subjectAltName=DNS:rex.lab.test",
            "-keyout",
            key,
            "-out",
            cert,
        ],
        check=True,
        stderr=subprocess.DEVNULL,
    )
    tls = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH, cafile=cert)
    tls.load_cert_chain(cert, key)
    tls.verify_mode = ssl.CERT_REQUIRED
    client = ssl.create_default_context(cafile=cert)
    client.load_cert_chain(cert, key)
    peers = set()

    async def proxy(reader, writer):
        async def pump(src, dst):
            while data := await src.read(65536):
                dst.write(data)
                await dst.drain()

        upstream, unix = await asyncio.open_unix_connection(socket)
        peers.add(writer)
        tasks = [
            asyncio.create_task(pump(src, dst))
            for src, dst in ((reader, unix), (upstream, writer))
        ]
        try:
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            peers.discard(writer)
            unix.close()
            writer.close()

    listener = await asyncio.start_server(proxy, "127.0.0.1", 0, ssl=tls)
    port = listener.sockets[0].getsockname()[1]
    factory = aiohttp.TCPConnector

    def connector():
        return factory(ssl=client, resolver=TestResolver())

    async with listener:
        with patch("rexapi.aiohttp.TCPConnector", connector):
            yield f"https://rex.lab.test:{port}", peers


async def pane_transfer(pg, root, native=True):
    bar = pg.locator(".transferBar").first
    name = "quick 中文.bin"
    data = secrets.token_bytes(825354)
    await pane_action(pg, "Download from working directory")
    await expect(bar.locator(".transferLabel")).to_have_text(str(root))
    await bar.locator("input").fill("../escape")
    await bar.locator("input").press("Enter")
    await expect(bar).to_contain_text("without a path")
    await bar.locator("[data-icon=x]").click()

    await pause_uploads(pg)
    async with pg.expect_file_chooser() as chooser:
        await pane_action(pg, "Upload to working directory")
    await (await chooser.value).set_files(
        [
            {"name": n, "mimeType": "application/octet-stream", "buffer": data}
            for n in (name, "second.bin", "third.bin", "fourth.bin")
        ]
    )
    await until(pg, "paused.length===3")
    await expect(pg.locator("#filesButton")).to_have_attribute("data-tasks", "4")
    await expect(pg.locator("#route")).to_be_visible()
    await part(pg, "paneMenu").click()
    await expect(
        pg.get_by_role("menuitem", name="Download from working directory")
    ).to_be_enabled()
    await pg.keyboard.press("Escape")
    await pg.click("#filesButton")
    rows = pg.locator("#transferList .transferItem")
    await expect(rows).to_have_count(4)
    first = rows.filter(has_text="second.bin")
    await expect(first.locator(".transferRate")).to_contain_text("31%")
    await expect(first.locator(".transferRate")).to_contain_text("iB/s")
    await expect(rows.first).to_contain_text("Queued")
    await first.locator("button").click()
    await until(pg, "paused.length===4")
    await expect(first).to_contain_text("Canceled")
    for n in ("third.bin", "fourth.bin"):
        await rows.filter(has_text=n).locator("button").click()
    await pg.click("#clearTransfers")
    await expect(rows).to_have_count(1)
    await pg.click("#inspectorClose")
    await pg.evaluate("resumeFiles()")
    await expect(rows.first).to_contain_text("Uploaded", timeout=15000)
    await pane_action(pg, "Download from working directory")
    await expect(bar.locator("input")).to_be_visible()
    await expect(bar.locator("input")).to_have_value(name)
    assert await bar.evaluate("el=>el.scrollWidth<=el.clientWidth+1")
    if native:
        # Cancel on the first Rex receive notification even on a fast loopback.
        await pg.evaluate("""() => {
            const rate=document.querySelector('#transferList');
            const watcher=new MutationObserver(()=>{
                if (!rate.textContent.includes('iB/s')) return;
                watcher.disconnect();
                rate.querySelector('.transferItem button').click();
                window.canceledRead=true;
            });
            watcher.observe(rate,{childList:true,subtree:true});
        }""")
        await bar.locator("input").press("Enter")
        await until(pg, "!!window.canceledRead")
        await expect(bar).to_be_hidden()
        await pane_action(pg, "Download from working directory")
        await expect(bar.locator("input")).to_be_enabled()
        await expect(bar.locator("input")).to_have_value(name)
    async with pg.expect_download() as handle:
        await bar.locator("input").press("Enter")
    assert (await (await handle.value).path()).read_bytes() == data
    await expect(rows.first).to_contain_text("Downloaded")
    print(
        "Pane cwd, 3 concurrent plus 1 queued, independent cancel, background upload and download OK"
    )


async def native_attachment(pg, host):
    """Run only with a local disposable Rex behind the TLS bridge."""
    label = secrets.token_hex(8)
    uploads = []
    data = secrets.token_bytes(789)

    def monitor(ws):
        if ws.url.endswith(f"/api/{host}/native/write"):
            ws.on(
                "framesent",
                lambda msg: (
                    uploads.append(json.loads(msg)["path"])
                    if isinstance(msg, str) and '"path"' in msg
                    else None
                ),
            )

    await until(pg, "!term.options.disableStdin")
    await part(pg, "draftOpen").click()
    dialog = draft(pg)
    await dialog.locator("textarea").fill("")
    pg.on("websocket", monitor)
    try:
        await dialog.locator(".draftFiles").set_input_files(
            {"name": label + ".txt", "mimeType": "text/plain", "buffer": data}
        )
        await expect(dialog.locator(".draftMessage")).to_contain_text("/var/tmp")
        assert not uploads
        await dialog.locator(".draftInsert").click()
        await expect(dialog).to_be_hidden()
        assert len(uploads) == 1 and Path(uploads[0]).read_bytes() == data
        await until(
            pg,
            """s=>Array.from({length:term.rows},(_,i)=>
            term.buffer.active.getLine(i)?.translateToString(true)).join("").split(s).length===2""",
            arg=label,
        )
    finally:
        pg.remove_listener("websocket", monitor)
        for filename in uploads:
            dest = Path(filename)
            if dest.parent == Path("/var/tmp") and dest.match(
                "rex-*-" + label + ".txt"
            ):
                dest.unlink(missing_ok=True)
    print("HTTPS-only draft uploaded and pasted one native attachment OK")


async def native_image(pg):
    """Use actual browser clipboard, TLS, Rex FS and PTY, simulate foreground identity."""
    paths = []
    original = server.attachments.store

    async def record(endpoint, data, allowed):
        assert isinstance(endpoint, HttpsEndpoint)
        path = Path(await original(endpoint, data, allowed))
        assert path.parent == Path("/var/tmp") and path.match("rex-clip-*.png")
        paths.append(path)
        return str(path)

    await pg.context.grant_permissions(["clipboard-read", "clipboard-write"])
    await pg.evaluate("""async () => {
        const c = document.createElement("canvas");
        c.width=3; c.height=2;
        const png = await new Promise(resolve => c.toBlob(resolve));
        await navigator.clipboard.write([new ClipboardItem({"image/png":png})]);
        term.focus();
    }""")
    screen = """s=>Array.from({length:term.rows},(_,i)=>
        term.buffer.active.getLine(i)?.translateToString(true)).join("").includes(s)"""
    try:
        with (
            patch("server.attachments.store", record),
            patch(
                "server.attachments.recipient",
                side_effect=[
                    ("codex", 41),
                    ("codex", 41),
                    ("codex", 41),
                    ("codex", 42),
                ],
            ),
        ):
            await pg.keyboard.press("Shift+Insert")
            await expect(pg.locator("#pasteStatus")).to_contain_text("codex")
            assert paths[0].stat().st_mode & 0o777 == 0o600
            with Image.open(paths[0]) as image:
                assert image.size == (3, 2)
            await until(pg, screen, arg=paths[0].name)
            await pg.keyboard.press("Shift+Insert")
            await expect(pg.locator("#pasteStatus")).to_contain_text("Paste failed")
            assert len(paths) == 2 and not await pg.evaluate(screen, paths[1].name)
    finally:
        for path in paths:
            path.unlink(missing_ok=True)
    print("HTTPS PNG paste, file mode and foreground change OK")


async def revoke_image(pg):
    # Delay the real FS creation reply. Input and locking must still work, and
    # losing the grant must not orphan a transfer session.
    started, resume, destroyed = asyncio.Event(), asyncio.Event(), asyncio.Event()
    original = server.Rex.call
    session = None

    async def delayed(rex, method, **args):
        nonlocal session
        result = await original(rex, method, **args)
        if method == "session.create" and args.get("label", "").startswith(
            "rex-web-transfer-"
        ):
            session = result["session_id"]
            started.set()
            await resume.wait()
        elif method == "session.destroy" and args.get("session_id") == session:
            destroyed.set()
        return result

    async with asyncio.timeout(10):
        with (
            patch("server.attachments.recipient", return_value=("codex", 41)),
            patch.object(server.Rex, "call", delayed),
        ):
            try:
                await pg.keyboard.press("Shift+Insert")
                await started.wait()
                await pg.keyboard.type("test-during-paste")
                await until(
                    pg,
                    """()=>Array.from({length:term.rows},(_,i)=>
                    term.buffer.active.getLine(i)?.translateToString(true)).join("").includes("test-during-paste")""",
                )
                await pg.click("#terminalInputToggle")
                await expect(pg.locator("#terminalInputToggle")).to_have_attribute(
                    "aria-pressed", "false"
                )
            finally:
                resume.set()
            await destroyed.wait()
    print("Input during PNG upload, lock and transfer session cleanup OK")


async def concurrent_upload(pg, origin, host, path):
    # Independent connections bypass the per-tab transfer queue. Commit only
    # after both payloads have arrived so that the preflight checks compete.
    cookies = {c["name"]: c["value"] for c in await pg.context.cookies(origin)}
    url = origin + "/api/" + host + "/native/write"
    async with (
        asyncio.timeout(30),
        aiohttp.ClientSession(cookies=cookies) as client,
        client.ws_connect(url, origin=origin) as first,
        client.ws_connect(url, origin=origin) as second,
    ):
        for ws, data in ((first, b"a"), (second, b"b")):
            await ws.send_json({"action": "upload", "path": path, "size": 1})
            assert await ws.receive_json() == {"received": 0}
            await ws.send_bytes(data)
            assert await ws.receive_json() == {"received": 1}
        await asyncio.gather(first.send_str("commit"), second.send_str("commit"))
        results = await asyncio.gather(first.receive_json(), second.receive_json())
        assert {"error": 409} in results and {"done": True} in results, results
        return (b"a", b"b")[results.index({"done": True})]


async def exercise(browser, tmp, url, peers, sid, live_files=None, pane_root=None):
    cfg = {
        "https_targets": [url]
        if live_files
        else [
            url.replace("https://rex.lab.test", "*.lab.test"),
            url.replace("rex.lab.test", "wrong.test"),
        ],
    }
    created_sid = None
    state = tmp / "registry.json"
    registry = Machines(cfg, state)
    registry.socket = os.environ.get("REX_TEST_SOCKET", registry.socket)
    with redirect_stdout(None):
        app = TestServer(server.make_app([], registry=registry), shutdown_timeout=2)
        await app.start_server()
    try:
        origin = str(app.make_url("/")).rstrip("/")
        with patch.multiple(server, origin=origin, secure=False, cookie="rwp"):
            pg = await browser.new_page(viewport={"width": 1366, "height": 840})
            pg.set_default_timeout(15000)
            errors = []
            pg.on("pageerror", lambda e: errors.append(str(e)))
            await pg.goto(origin)
            await pg.fill("#login input", next(iter(server.codes)))
            await pg.click("#login button")
            await pg.click("#machineOpen")
            if not live_files:
                await expect(pg.locator("#httpsTarget")).to_be_empty()
            await pg.fill("#httpsTarget", "https://other.test")
            await expect(pg.locator("#machineAdd")).to_be_disabled()
            if not live_files:
                await expect(pg.locator("#httpsPatterns")).to_contain_text("*.lab.test")
                for invalid in (
                    "*.lab.test",
                    "nested.rex.lab.test",
                    "rex.lab.test.other",
                ):
                    await pg.fill("#httpsTarget", url.replace("rex.lab.test", invalid))
                    await expect(pg.locator("#machineCheck")).to_be_disabled()
                    await expect(pg.locator("#machineAdd")).to_be_disabled()
                await pg.fill("#httpsTarget", cfg["https_targets"][1])
                await pg.click("#machineCheck")
                await expect(pg.locator("#checkResult")).to_contain_text("certificate")
            await pg.fill("#httpsTarget", url)
            await pg.click("#machineCheck")
            await expect(pg.locator("#checkResult")).to_contain_text("API 31")
            await pg.fill("#machineLabel", "TLS demo")
            await pg.click("#machineAdd")
            card = pg.locator(".machineCard").filter(has_text="TLS demo")
            h = await card.get_attribute("data-host")
            assert Machines(cfg, state).rows[h]["url"] == url
            assert await check(registry, h)
            await pg.click("#machineClose")
            if sid is None:
                await pg.click("#filesButton")
                await pg.select_option("#fileHost", h)
                await expect(pg.locator("#fileTree")).to_be_hidden()
                await expect(pg.locator("#nativeUpload")).to_be_visible()
                await pg.fill("#nativePath", pane_root + "/nonce")
                async with pg.expect_download() as download:
                    await pg.click("#nativeDownload")
                assert (await (await download.value).path()).read_bytes() == (
                    Path(pane_root) / "nonce"
                ).read_bytes()
                await pg.click("#clearTransfers")
                await pg.click("#nativeTransfer summary")
                created_sid = sid = cli(
                    registry.socket,
                    "new",
                    "tls-" + secrets.token_hex(5),
                    "--cwd",
                    pane_root,
                    "--shell=none",
                    "--",
                    "cat",
                )
                await expect(pg.locator("#fileTree")).to_be_visible(timeout=12000)
                await pg.click("#inspectorClose")
                print(
                    "Path-only download without a terminal and automatic tree on session creation OK"
                )
            await pg.click(f'#{h} button[data-session="{sid}"]')
            await ready(pg, sid, False)
            await pg.keyboard.type("wss-marker")
            await until(
                pg,
                "term.buffer.active.getLine(0).translateToString(true).includes('wss-marker')",
            )
            # The shell running cat must never receive a staged image path.
            await pg.evaluate("socket.send(new Uint8Array([1,2,3]))")
            await expect(pg.locator("#pasteStatus")).to_contain_text("Paste failed")
            old = await pg.evaluate("generation")
            if live_files:
                await pg.evaluate("socket.close()")
            for writer in list(peers):
                writer.transport.abort()
            await until(
                pg,
                "g=>generation>g && term && !term.options.disableStdin && term.buffer.active.getLine(0).translateToString(true).includes('wss-marker')",
                arg=old,
            )
            await expect(pg.locator("#terminalInputToggle")).to_have_attribute(
                "aria-pressed", "true"
            )
            await ready(pg, sid, False)
            await part(pg, "draftOpen").click()
            await pg.fill(".terminalDraft textarea", "expires-unsent")
            await pg.keyboard.press("Escape")
            server.sessions.clear()
            await pg.evaluate("syncFleet().catch(()=>{})")
            await expect(pg.locator("#login")).to_be_visible()
            await pg.fill("#login input", next(iter(server.codes)))
            await pg.click("#login button")
            await ready(pg, sid, False)
            await expect(pg.locator("#terminalInputToggle")).to_have_attribute(
                "aria-pressed", "true"
            )
            await until(
                pg,
                "!term.options.disableStdin && term.buffer.active.getLine(0).translateToString(true).includes('wss-marker')",
            )
            await expect(pg.locator(".terminalDraft textarea")).to_have_value(
                "expires-unsent"
            )
            await pane_transfer(pg, live_files[0] if live_files else pane_root)
            local_bridge = not live_files
            if local_bridge:
                await native_attachment(pg, h)
                await native_image(pg)
                await revoke_image(pg)
            await pg.click("#filesButton")
            await expect(pg.locator("#fileHost")).to_have_value(h)
            await expect(pg.locator("#fileTree")).to_be_visible()
            await expect(pg.locator("#nativeTransfer")).to_be_visible()
            files = nullcontext(live_files) if live_files else fixture()
            async with files as (root, token):
                if local_bridge:
                    Image.new("RGB", (3, 2), "#125684").save(Path(root) / "sample.png")
                await expect(pg.locator("#treeAccess")).to_be_visible()
                await expect(pg.locator("#mkdir")).to_be_visible()
                await expect(pg.locator("#upload")).to_be_visible()
                await pg.fill("#target", root)
                await pg.press("#target", "Enter")
                entry = pg.locator(f'#fileTree button[data-path="{root}/nonce"]')
                await expect(entry).to_be_visible()
                await pg.click("#mkdir")
                await pg.fill("#newFolder input", "native folder")
                await pg.press("#newFolder input", "Enter")
                created = pg.locator(
                    f'#fileTree button[data-path="{root}/native folder"]'
                )
                await expect(created).to_be_visible()
                await created.click(button="right")
                async with pg.expect_file_chooser() as picker:
                    await (
                        pg.locator("#contextActions")
                        .get_by_text("Upload file", exact=True)
                        .click()
                    )
                await (await picker.value).set_files(
                    {"name": "inside.txt", "mimeType": "text/plain", "buffer": token}
                )
                await expect(
                    pg.locator(
                        f'#fileTree button[data-path="{root}/native folder/inside.txt"]'
                    )
                ).to_be_visible()
                if local_bridge:
                    dest = Path(root) / "native folder"
                    assert dest.stat().st_mode & 0o777 == 0o700
                    assert (dest / "inside.txt").read_bytes() == token
                await created.click()
                await entry.click(button="right")
                actions = pg.locator("#contextActions")
                await expect(actions.get_by_text("Rename", exact=True)).to_have_count(0)
                await expect(actions.get_by_text("Delete…", exact=True)).to_have_count(
                    0
                )
                await pg.keyboard.press("Escape")
                await entry.click()
                await expect(pg.locator("#editor .cm-content")).to_have_text(
                    token.decode()
                )
                await expect(pg.locator("#edit")).to_be_hidden()
                async with pg.expect_download(timeout=10000) as saved:
                    await pg.click("#download")
                assert (await (await saved.value).path()).read_bytes() == token
                if local_bridge:
                    await pg.locator(
                        f'#fileTree button[data-path="{root}/sample.png"]'
                    ).click()
                    await expect(pg.locator("#preview img")).to_be_visible()
                    await until(
                        pg, "document.querySelector('#preview img')?.naturalWidth===3"
                    )
                    print("HTTPS-only native image preview OK")
                await pg.click("#nativeTransfer summary")
                await expect(pg.locator("#nativeTransfer")).to_be_visible()
                print("HTTPS-only Rex tree, read-only preview and exact download OK")
                await pg.fill("#nativeDir", root)
                await pg.fill("#nativePath", root + "/nonce")

                async def download():
                    async with pg.expect_download(timeout=10000) as handle:
                        await pg.click("#nativeDownload")
                    return (await (await handle.value).path()).read_bytes()

                assert await download() == token
                destination = root + "/concurrent.bin"
                winner = await concurrent_upload(pg, origin, h, destination)
                await pg.fill("#nativePath", destination)
                assert await download() == winner
                print(
                    "Concurrent native uploads: one success, one conflict, winner intact"
                )
                name = "native 中文.bin"

                async def upload(data):
                    async with pg.expect_file_chooser() as picker:
                        await pg.click("#nativeUpload")
                    await (await picker.value).set_files(
                        {
                            "name": name,
                            "mimeType": "application/octet-stream",
                            "buffer": data,
                        }
                    )

                data = secrets.token_bytes(825354)
                await upload(data)
                await expect(pg.locator(".transferItem").first).to_contain_text(
                    "Uploaded", timeout=15000
                )
                await expect(pg.locator("#nativePath")).to_have_value(root + "/" + name)
                await upload(b"changed")
                await expect(pg.locator(".transferItem").first).to_contain_text(
                    "Nothing overwritten", timeout=15000
                )
                assert await download() == data
                await pg.click("#inspectorClose")
                await pg.set_viewport_size({"width": 390, "height": 844})
                await part(pg, "paneMenu").click()
                await expect(
                    pg.get_by_role("menuitem", name="Download from working directory")
                ).to_have_count(0)
                await pg.keyboard.press("Escape")
                await phone_back(pg).click()
                await pg.click("#filesButton")
                await expect(pg.locator("#nativeUpload")).to_be_visible()
                await expect(pg.locator("#fileTree")).to_be_visible()
                assert await pg.evaluate(
                    "document.documentElement.scrollWidth<=innerWidth"
                )
                await pg.fill("#nativePath", root + "/" + name)
                assert await download() == data
                print("Phone file download through Files OK")
                await pg.click("#filesClose")
                await pg.set_viewport_size({"width": 1366, "height": 840})
                await pg.click("#filesButton")
                await pg.select_option("#fileHost", "local")
                await expect(pg.locator("#nativeTransfer")).to_be_hidden()
                await expect(pg.locator("#target")).to_be_visible()
                await pg.select_option("#fileHost", h)
                await expect(pg.locator("#nativeTransfer")).to_be_visible()
                await expect(pg.locator("#fileTree")).to_be_visible()
                print("Native upload, conflict, byte-exact download and host switch OK")
            assert (
                await pg.evaluate(
                    "h=>fetch('/api/'+h+'/files/tree').then(r=>r.status)", h
                )
                == 403
            )
            await pg.click("#inspectorClose")
            await pg.click("#overviewOpen")
            await expect(pg.locator("#overview" + h)).to_contain_text("TLS demo")
            await pg.click("#machineOpen")
            await pg.set_viewport_size({"width": 390, "height": 844})
            await card.get_by_text("Disable", exact=True).click()
            await expect(card.get_by_text("Enable", exact=True)).to_be_visible()
            assert await pg.evaluate("document.documentElement.scrollWidth<=innerWidth")
            assert not registry.available(h)
            assert not errors, errors
            print(
                "TLS identity, WSS snapshot, input, disconnect, writable return, capability isolation and mobile disable OK"
            )
            await pg.close()
    finally:
        try:
            await browser.close()
            await app.close()
        finally:
            if created_sid:
                cli(registry.socket, "kill", created_sid)


async def main():
    socket = os.environ["REX_TEST_SOCKET"]
    with tempfile.TemporaryDirectory() as tmp:
        async with (
            fixture() as (root, _),
            async_playwright() as p,
            tls_fixture(Path(tmp), socket) as (url, peers),
        ):
            browser = await p.chromium.launch()
            await exercise(browser, Path(tmp), url, peers, None, pane_root=root)


if __name__ == "__main__":
    asyncio.run(main())
