"""Read-only files, changes and preview panes against a disposable ADE host."""

import asyncio
import base64
from contextlib import asynccontextmanager

from playwright.async_api import async_playwright, expect

from tests.ade_fixture import paired_ade, web_ade
from tests.arrange_e2e import drag
from tests.git_fixture import git, repository
from tests.ui import (
    browser_env,
    create_workspace,
    delayed,
    pane_action,
    phone_back,
    sign_in,
    tab_buttons,
)

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8"
    "/x8AAwMCAO+jRZkAAAAASUVORK5CYII="
)


def samples(root):
    repository(root)
    docs = root / "docs"
    docs.mkdir()
    (docs / "guide.md").write_text(
        "# Review\n\n[Source](source%20file.py)\n\n"
        "<script>window.untrusted=true</script>\n\n"
        "![hidden](https://example.invalid/remote.png)\n"
    )
    (docs / "source file.py").write_text("print('sample')\n")
    (root / "blocked").symlink_to("docs")
    (root / "binary").write_bytes(b"\0\xff")
    (root / "image.png").write_bytes(PNG)
    with (root / "large.png").open("wb") as image:
        image.write(PNG)
        image.truncate((12 << 20) + 1)
    (root / "large.txt").write_text("a" * (128 << 10) + "omitted")


@asynccontextmanager
async def environment(browser, *, touch=False, direct_keys=False):
    errors, streams = [], []
    async with (
        web_ade() as (work, _),
        await browser.new_page(
            viewport={"width": 390 if touch else 1570, "height": 850},
            is_mobile=touch,
            has_touch=touch,
        ) as pg,
    ):
        root = work / "sample"
        await asyncio.to_thread(samples, root)
        pg.set_default_timeout(6500)
        pg.on("pageerror", errors.append)
        pg.on(
            "websocket",
            lambda ws: streams.append(ws.url) if "/terminal?" in ws.url else None,
        )
        await sign_in(pg, "zh-CN" if touch else "en", direct_keys=direct_keys)
        await pg.wait_for_function("() => window.activePane && layoutReady")
        yield pg, root
    assert not errors, errors
    assert not streams, "Opening a resource must not open a PTY"


async def open_pane(pg, kind, path):
    await pg.evaluate(
        "([kind, path]) => openResource(active, kind, path, 'studio')",
        [kind, str(path)],
    )


def focused(pg):
    return pg.locator("article.focused .resourceBody")


async def members(pg, count):
    await expect(pg.locator(".resourceBody")).to_have_count(count)
    assert await pg.evaluate(
        """count => currentWorkspace.name === 'Review' &&
        currentWorkspace.members.length === count &&
        currentWorkspace.members.every(m => m.host === 'studio' &&
          m.session_id.startsWith('view:') &&
          currentWorkspace.tabs.some(t => adeModel.tabLeaves(t.layout).some(l => adeModel.sameSession(l.target, m)))) &&
        workspaces.filter(w => w !== currentWorkspace).every(w => !w.members.length)""",
        count,
    )


async def files_and_reload(browser):
    async with environment(browser) as (pg, root):
        await pg.locator("#byWorkspace").click()
        await create_workspace(pg, "Review")
        await open_pane(pg, "files", root)
        tree = pg.get_by_role("tree")
        await expect(focused(pg).locator(".resourceHost")).to_have_text("Studio")
        await expect(focused(pg).locator(".resourcePath")).to_have_text(str(root))
        await expect(tree.get_by_role("treeitem", name="blocked")).to_be_disabled()
        folder = tree.get_by_role("treeitem", name="docs", exact=True)
        await folder.press("ArrowRight")
        guide = tree.get_by_role("treeitem", name="guide.md")
        await expect(guide).to_be_visible()
        await folder.press("ArrowRight")
        await expect(guide).to_be_focused()
        await guide.press("ArrowLeft")
        await expect(folder).to_be_focused()
        await folder.press("ArrowLeft")
        await expect(guide).not_to_be_visible()
        await folder.press("Enter")
        await guide.press("Enter")
        await expect(focused(pg).get_by_role("heading", name="Review")).to_be_visible()
        rendered = pg.locator(".resourceMarkdown")
        await expect(rendered.locator("img,script")).to_have_count(0)
        assert not await pg.evaluate("Boolean(window.untrusted)")
        await expect(pg.locator("#filesDialog")).to_be_hidden()
        await focused(pg).get_by_role("button", name="Source").click()
        await expect(focused(pg).locator(".cm-content")).to_have_attribute(
            "contenteditable", "false"
        )
        await focused(pg).get_by_role("button", name="Source").click()
        await rendered.get_by_role("link", name="Source").click()
        await expect(focused(pg).locator(".cm-content")).to_contain_text("sample")
        await members(pg, 3)
        panes = pg.locator("article.resourcePane")
        await drag(pg, panes.last.locator(".paneTitle"), panes.first, "Swap panes")
        await expect(panes.first.locator(".cm-content")).to_contain_text("sample")
        await expect(panes.last.get_by_role("tree")).to_be_visible()
        await pg.reload()
        await pg.wait_for_function("() => layoutReady")
        await members(pg, 3)
        await expect(pg.locator(".resourceMarkdown")).to_contain_text("Review")
        await expect(focused(pg).locator(".cm-content")).to_contain_text("sample")
        await pane_action(pg, "Close view")
        await members(pg, 2)
        # Turning the inspector's current file into a pane preserves the tree.
        path = root / "app.py"
        await pg.evaluate("path => openFileAt('studio', path)", str(path))
        await expect(pg.locator("#fileName")).to_have_text(str(path))
        await pg.locator("#inspectorPane").click()
        await expect(focused(pg).locator(".cm-content")).to_contain_text("value = 2")
        await expect(pg.locator("#filesDialog")).to_be_hidden()
        await members(pg, 3)
        await focused(pg).get_by_role("button", name="Open in editor").click()
        await expect(pg.locator("#fileName")).to_have_text(str(path))
        await pg.locator("#edit").click()
        await pg.keyboard.insert_text("draft-")
        await expect(pg.locator("#inspectorPane")).to_be_hidden()
        await focused(pg).get_by_role("button", name="Refresh").click()
        await expect(focused(pg).locator(".cm-content")).to_have_text("value = 2")
        await expect(pg.locator("#editor .cm-content")).to_contain_text("draft-")
        await pg.locator("#discard").click()
        await pg.locator(".confirmation .danger").click()
        await pg.locator("#inspectorPane").click()
        await members(pg, 3)
        for remaining in (2, 1, 0):
            await pane_action(pg, "Close view")
            await members(pg, remaining)


async def file_lines(browser):
    async with environment(browser, direct_keys=True) as (pg, root):
        path = root / "guide.md"
        path.write_text("\n".join(f"Section {i}" for i in range(1, 201)))
        await open_pane(pg, "files", root)

        async def jump(line):
            await pg.evaluate(
                "([path, line]) => resources.openFile(active, 'studio', path, line)",
                [str(path), line],
            )

        async def at(parent, line):
            current = parent.locator(".cm-activeLine")
            await expect(current).to_have_text(f"Section {line}")
            await expect(current).to_be_in_viewport()

        await jump(120)
        pane = focused(pg)
        await at(pane, 120)
        await expect(pane.locator(".resourceSourceToggle")).to_have_attribute(
            "aria-pressed", "true"
        )
        layout = await pg.evaluate("JSON.stringify(terminalTabs)")
        await jump(999)
        await expect(pane.locator(".resourceError")).to_contain_text("outside preview")
        await at(pane, 120)
        await jump(50)
        await expect(pane.locator(".resourceError")).to_have_count(0)
        await at(pane, 50)
        await jump(None)
        await at(pane, 50)
        assert await pg.evaluate("JSON.stringify(terminalTabs)") == layout

        # Pinning the inspector reuses the existing pane at the new location.
        await pg.evaluate("p => openFileAt('studio', p, 160)", str(path))
        editor = pg.locator("#editor")
        await at(editor, 160)
        await pg.click("#inspectorPane")
        await at(pane, 160)
        await expect(pg.locator("article")).to_have_count(2)
        await pg.evaluate("p => openFileAt('studio', p, 0)", str(path))
        await expect(pg.locator("#fileInfo")).to_contain_text("outside preview")
        await at(editor, 160)
        await pg.click("#edit")
        await pg.keyboard.insert_text("draft ")
        await pg.evaluate("p => openFileAt('studio', p, 60)", str(path))
        await at(editor, 60)
        await expect(pg.locator("#inspectorPane")).to_be_hidden()
        await pg.evaluate("p => openFileAt('studio', p, 160)", str(path))
        await expect(editor.locator(".cm-activeLine")).to_have_text("draft Section 160")
        await pg.keyboard.press("Escape")
        await expect(pg.locator("#filesDialog")).to_be_hidden()
        await expect(pane.locator(".resourceArea")).to_be_focused()

        # Escape while a second file is loading, then move to the other pane.
        async with delayed(pg, "**/api/studio/files/preview?*app.py") as held:
            await pg.evaluate(
                "p => { window.reading = openFileAt('studio', p, 1); }",
                str(root / "app.py"),
            )
            await asyncio.wait_for(held.wait(), timeout=5)
            await pg.keyboard.press("Escape")
            await pg.keyboard.press("Alt+1")
            tree = pg.get_by_role("tree")
            await expect(tree).to_be_focused()
        await pg.evaluate("window.reading")
        await expect(tree).to_be_focused()
        await expect(pg.locator("#filesDialog")).to_be_hidden()


async def review(browser):
    async with environment(browser) as (pg, root):
        await open_pane(pg, "changes", root)
        await expect(focused(pg).locator(".resourceRepo")).to_contain_text("main")
        items = focused(pg).locator(".resourceList button")
        app = items.filter(has_text="app.py")
        await app.click()
        diff = focused(pg).get_by_role("region", name="File diff")
        await expect(diff).to_contain_text("-value = 1")
        await expect(diff).to_contain_text("+value = 2")
        await app.press("End")
        await expect(items.last).to_be_focused()
        await expect(app).to_have_attribute("aria-current", "true")
        await pg.keyboard.press("Home")
        await expect(items.first).to_be_focused()
        (root / "app.py").write_text("value = 3\n")
        layout = await pg.evaluate("JSON.stringify(terminalTabs)")
        await app.press("Space")
        quick = pg.locator(".quickLook")
        await expect(quick.locator(".referenceBody")).to_contain_text("value = 3")
        await pg.keyboard.press("Escape")
        await expect(app).to_be_focused()
        await focused(pg).locator(".resourceQuick").click()
        await pg.keyboard.press("ArrowDown")
        await expect(quick.locator(".referenceOrigin")).not_to_contain_text("app.py")
        await pg.keyboard.press("Space")
        await expect(quick).to_have_count(0)
        await expect(diff).to_contain_text("+value = 2")
        assert await pg.evaluate("JSON.stringify(terminalTabs)") == layout
        assert await pg.evaluate("resources.reference(active).file") == "app.py"
        await focused(pg).get_by_role("button", name="Refresh").click()
        await expect(diff).to_contain_text("+value = 3")
        await focused(pg).get_by_role("button", name="Close diff").click()
        await expect(app).to_be_focused()
        await app.press("ArrowDown")
        await expect(items.nth(1)).to_be_focused()
        # Hold an old response across a change of selection. The new diff
        # must win even if the first response has already reached the client.
        async with delayed(pg, "**/api/studio/files/git-diff?*file=app.py") as held:
            await app.click()
            await asyncio.wait_for(held.wait(), timeout=5)
            await items.filter(has_text="docs/guide.md").click()
            await expect(diff).to_contain_text("+# Review")
        await expect(diff).not_to_contain_text("value = 3")
        await focused(pg).get_by_role("button", name="Preview in pane").click()
        await expect(focused(pg).get_by_role("heading", name="Review")).to_be_visible()
        await expect(pg.locator(".resourcePatch")).to_contain_text("+# Review")


async def compare_dialog(browser):
    async with environment(browser) as (pg, root):
        base = git(root, "rev-parse", "HEAD")
        (root / "tests.py").write_text("".join(f"check({i})\n" for i in range(190)))
        git(root, "add", "app.py", "tests.py")
        git(root, "commit", "-qm", "Fix and test")
        head = git(root, "rev-parse", "HEAD")
        (root / "app.py").write_text("value = 9\n")
        await open_pane(pg, "changes", root)
        pane = focused(pg)
        await pane.locator(".resourceEntry").filter(has_text="app.py").click()
        await expect(pane.locator(".resourcePatch")).to_contain_text("+value = 9")
        snapshot = "() => [JSON.stringify(terminalTabs), resources.reference(active)]"
        before = await pg.evaluate(snapshot)

        # A dialog owns its read, even with a different selection in the pane.
        async with delayed(pg, "**/files/git-diff?*file=app.py*") as held:
            await pg.evaluate(
                """range => {
                  const dialog = document.createElement("dialog");
                  dialog.innerHTML = '<div class="resourceBody" style="height:300px;width:490px">' +
                    '<div class="resourceArea"></div></div><button>Pin</button>';
                  document.body.append(dialog);
                  dialog.showModal();
                  const life = new AbortController();
                  const view = resources.compare(dialog.querySelector(".resourceArea"),
                    "studio", range, life.signal);
                  dialog.onclose = () => {
                    life.abort();
                    dialog.remove();
                  };
                  dialog.querySelector("button").onclick = () => {
                    dialog.close();
                    view.open(active, {target: {host: "studio", block_id: "author"}, id: "report"});
                  };
                }""",
                {"source": str(root), "base": base, "head": head},
            )
            await asyncio.wait_for(held.wait(), timeout=5)
            dialog = pg.locator("dialog:modal")
            await expect(dialog.locator(".resourceRepo")).to_be_hidden()
            entries = dialog.locator(".resourceEntry")
            await expect(entries.first).to_have_attribute("aria-current", "true")
            await entries.first.press("ArrowDown")
            await expect(entries.last).to_be_focused()
            await pg.keyboard.press("Enter")
            patch = dialog.locator(".resourcePatch")
            await expect(patch).to_contain_text("+check(189)")
        await expect(patch).not_to_contain_text("value =")
        assert await pg.evaluate(snapshot) == before
        await patch.evaluate("el => el.scrollTop = 320")
        await dialog.get_by_role("button", name="Pin").click()
        await expect(pane.locator(".resourceRange")).to_have_attribute(
            "title", f"{base} → {head}"
        )
        await expect(pane.locator(".resourceName")).to_have_text("tests.py")
        await expect(pane.locator(".resourcePatch")).to_have_js_property(
            "scrollTop", 320
        )
        await expect(pane.locator(".resourceReport")).to_be_visible()
        await pane.locator(".resourceEntry").first.click()
        await expect(pane.locator(".resourcePatch")).to_contain_text("+value = 2")
        await expect(pane.locator(".resourceReport")).to_have_count(1)
        await expect(
            pg.locator("article:not(.focused) .resourcePatch")
        ).to_contain_text("+value = 9")


async def resume_reading(browser):
    async with environment(browser) as (pg, root):
        await open_pane(pg, "files", root)
        tree = pg.get_by_role("tree")
        await tree.get_by_role("treeitem", name="docs", exact=True).click()
        guide = tree.get_by_role("treeitem", name="guide.md")
        await guide.click()
        await focused(pg).locator(".resourceSourceToggle").click()
        await focused(pg).locator(".resourceWrap").click()
        app = root / "app.py"
        body = "".join(f"item_{i} = {i}\n" for i in range(170))
        app.write_text(body)
        await open_pane(pg, "changes", root)
        await focused(pg).locator(".resourceEntry").filter(has_text="app.py").click()
        diff = pg.get_by_role("region", name="File diff")
        await expect(diff).to_contain_text("item_169")
        await diff.evaluate("el => el.scrollTop = 260")
        await expect(diff).to_have_js_property("scrollTop", 260)
        await pane_action(pg, "Move to new tab")
        tabs = tab_buttons(pg)
        await expect(tabs).to_have_count(2)
        await tabs.first.click()
        await expect(guide).to_have_attribute("aria-selected", "true")
        await expect(pg.locator(".resourceSourceToggle")).to_have_attribute(
            "aria-pressed", "true"
        )
        await expect(pg.locator(".resourceWrap")).to_have_attribute(
            "aria-pressed", "true"
        )
        # Fetch current data on return. The saved location contains no diff bytes.
        app.write_text(body + "changed_while_away = True\n")
        await tabs.last.click()
        await expect(diff).to_contain_text("changed_while_away")
        await expect(diff).to_have_js_property("scrollTop", 260)
        await pg.keyboard.press("ArrowDown")
        await expect(
            focused(pg).locator(".resourceEntry[aria-current=true]")
        ).to_be_focused()
        # Another preview has its own position and display preferences.
        await tabs.first.click()
        await open_pane(pg, "preview", root / "app.py")
        await expect(focused(pg).locator(".resourceWrap")).to_have_attribute(
            "aria-pressed", "false"
        )


async def presets(browser):
    async with environment(browser) as (pg, root):
        await open_pane(pg, "files", root)
        await open_pane(pg, "preview", root / "app.py")
        await open_pane(pg, "changes", root)
        await expect(focused(pg).locator(".resourceRepo")).to_contain_text("main")
        await open_pane(pg, "preview", root / "unsupported\\name")
        await expect(pg.locator("#undoNotices")).to_contain_text(
            "Cannot open this path"
        )
        assert await pg.evaluate("panels.size") == 3
        shape = """() => {
            const describe = n => n.children ?
              [n.direction, n.ratio, ...n.children.map(describe)] :
              [n.target.host, n.target.view.kind, n.target.view.path];
            return describe(selectedTab.layout);
        }"""
        original = await pg.evaluate(shape)
        await pg.evaluate("openPresetDialog()")
        await pg.fill("#presetName", "Review files")
        await pg.click("#presetSave")
        await expect(pg.locator("#presetList")).to_contain_text("app.py")
        await pg.click("#presetList .primary")
        await expect(pg.locator("article.resourcePane")).to_have_count(3)
        assert await pg.evaluate(shape) == original
        assert await pg.evaluate(
            """() => new Set(terminalTabs.flatMap(t => adeModel.tabLeaves(t.layout)
            .map(item => item.target.session_id))).size === 6"""
        )
        # Only the raw view descriptor is shared. Another locale can restore it.
        await pg.evaluate("localStorage.porticoLanguage='zh-CN'")
        await pg.reload()
        await expect(pg.locator("article.resourcePane")).to_have_count(3)
        assert await pg.evaluate(shape) == original
        assert await pg.evaluate(
            """() => openResources().filter(row => row.target.label.startsWith('文件树')).length === 2"""
        )


async def phone(browser):
    async with environment(browser, touch=True) as (pg, root):
        await open_pane(pg, "files", root)
        image = pg.get_by_role("treeitem", name="image.png")
        await expect(image).to_be_visible()
        assert await image.evaluate("el => el.clientHeight >= 44")
        await image.tap()
        await expect(focused(pg).locator("img")).to_be_visible()
        await focused(pg).locator(".resourceImage").tap()
        await expect(focused(pg).locator(".resourceImage")).to_have_attribute(
            "aria-pressed", "true"
        )
        refresh = focused(pg).get_by_role("button", name="刷新")
        assert await refresh.evaluate(
            "el => el.clientWidth >= 44 && el.clientHeight >= 44"
        )
        await refresh.tap()
        await expect(focused(pg).locator("img")).to_be_visible()
        await phone_back(pg).tap()
        views = pg.locator("#openViews button")
        await expect(views).to_have_count(2)
        tree = views.filter(has_text="文件树")
        await expect(tree).to_contain_text(str(root))
        assert await tree.evaluate("el => el.clientHeight >= 44")
        await tree.tap()
        await expect(image).to_be_visible()
        await pg.get_by_role("treeitem", name="large.png").tap()
        await expect(focused(pg)).to_contain_text("超过 12 MiB")
        await open_pane(pg, "preview", root / "binary")
        await expect(focused(pg)).to_contain_text("二进制")
        await open_pane(pg, "preview", root / "large.txt")
        await expect(focused(pg)).to_contain_text("仅前 128 KiB")
        await expect(focused(pg).locator(".cm-content")).not_to_contain_text("omitted")
        assert await focused(pg).evaluate("el => el.scrollWidth <= el.clientWidth + 1")


async def quick_look(browser):
    async with environment(browser) as (pg, root):
        await open_pane(pg, "files", root)
        row = pg.get_by_role("treeitem", name="docs", exact=True)
        await row.press("Space")
        guide = pg.get_by_role("treeitem", name="guide.md")
        source = pg.get_by_role("treeitem", name="source file.py")
        preview = pg.locator(".quickLook")
        body = preview.locator(".referenceBody")
        layout = await pg.evaluate("JSON.stringify(terminalTabs)")
        async with delayed(pg, "**/files/preview?*guide.md") as wait:
            await guide.press("Space")
            await asyncio.wait_for(wait.wait(), 5)
            await expect(preview.locator(".quickOpen")).to_be_disabled()
            await pg.keyboard.press("ArrowDown")
            await expect(body).to_contain_text("print('sample')")
        await expect(body).not_to_contain_text("Review")
        await pg.keyboard.press("Space")
        await expect(preview).to_have_count(0)
        await expect(source).to_be_focused()
        await pg.locator(".resourceQuick").click()
        await pg.keyboard.press("ArrowUp")
        await expect(body).to_contain_text("<script>")
        assert await pg.evaluate("!window.untrusted")
        await pg.keyboard.press("Escape")
        await expect(guide).to_be_focused()
        await row.press("ArrowLeft")
        await pg.get_by_role("treeitem", name="image.png", exact=True).press("Space")
        await expect(body.locator("img")).to_be_visible()
        await pg.keyboard.press("ArrowUp")
        await expect(preview.locator(".referenceStatus")).to_have_attribute(
            "data-state", "unavailable"
        )
        await expect(preview.locator(".quickOpen")).to_be_disabled()
        await expect(body.locator("img")).to_have_count(0)
        assert await pg.evaluate("JSON.stringify(terminalTabs)") == layout
        await pg.keyboard.press("ArrowDown")
        await expect(body.locator("img")).to_be_visible()
        await pg.keyboard.press("Enter")
        await expect(preview).to_have_count(0)
        await expect(pg.locator(".resourceBody")).to_have_count(2)
        await expect(focused(pg).locator("img")).to_be_visible()


async def copy_between_hosts(browser):
    async with paired_ade() as (root, _), await browser.new_page(
        viewport={"width": 1536, "height": 900}
    ) as pg:
        pg.set_default_timeout(7500)
        left, right = root / "src", root / "dst"
        left.mkdir()
        right.mkdir()
        target = right / "out"
        target.mkdir()
        source = left / "sample.bin"
        source.write_bytes(bytes(range(256)) * 1100)
        await sign_in(pg, "en")
        await pg.wait_for_function("() => window.activePane && layoutReady")
        await open_pane(pg, "files", left)
        await pg.evaluate("path => openResource(active, 'files', path, 'build')", str(right))
        row = pg.get_by_role("treeitem", name="sample.bin", exact=True)
        folder = pg.get_by_role("treeitem", name="out", exact=True)
        await row.drag_to(folder)
        dialog = pg.get_by_role("alertdialog", name="Copy file between hosts?")
        await expect(dialog).to_contain_text("Studio")
        await expect(dialog).to_contain_text("Build")
        assert not (target / source.name).exists()
        await dialog.get_by_role("button", name="Copy", exact=True).click()
        await expect(pg.locator(".transferItem")).to_have_attribute("data-state", "done")
        assert (target / source.name).read_bytes() == source.read_bytes()
        await folder.click()
        await expect(pg.get_by_role("treeitem", name="sample.bin", exact=True)).to_have_count(2)


async def main():
    async with (
        async_playwright() as p,
        await p.chromium.launch(env=browser_env()) as browser,
    ):
        await copy_between_hosts(browser)
        await files_and_reload(browser)
        await file_lines(browser)
        await quick_look(browser)
        await review(browser)
        await compare_dialog(browser)
        await resume_reading(browser)
        await presets(browser)
        await phone(browser)


if __name__ == "__main__":
    asyncio.run(main())
