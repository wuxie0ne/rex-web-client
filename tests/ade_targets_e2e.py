"""Keep inspector actions, drafts and late directory replies on the right host."""

import asyncio

from playwright.async_api import async_playwright, expect

from tests.ade_fixture import paired_ade
from tests.agents_e2e import chat
from tests.git_fixture import repository
from tests.resources_e2e import focused
from tests.ui import browser_env, delayed, pane_action, sign_in


def conversation(pg, root):
    return pg.locator(".agentChat").filter(has_text=str(root))


async def reviewer(pg, host, root):
    root.mkdir(exist_ok=True)
    (root / f"{host}.txt").write_text(f"{host} contents\n")
    await pg.click(".agentAdd")
    form = pg.locator(".agentDialog")
    await form.get_by_label("Host").select_option(host)
    await expect(form.get_by_label("Profile")).to_have_value("Echo")
    await form.get_by_label("Working directory").fill(str(root))
    await form.get_by_label("Name (optional)").fill("Reviewer")
    await form.get_by_role("button", name="Start agent").click()
    await expect(chat(pg).locator(".agentMeta strong")).to_have_text("Idle")
    pane = conversation(pg, root)
    await pane.locator("textarea").fill(f"{host} draft ")
    return pane


async def inspector(pg, studio, build):
    # The same display name on each host must never select the recipient.
    left = await reviewer(pg, "studio", studio)
    await pg.click("#filesButton")
    tree = pg.locator("#fileTree")
    await expect(tree).to_contain_text("studio.txt")
    await expect(pg.locator("#target")).to_have_value(str(studio))
    async with delayed(pg, "**/api/studio/files/tree?*") as held:
        await pg.click("#treeReload")
        await asyncio.wait_for(held.wait(), 5)
        await pg.click("#inspectorClose")
        await pg.click("#splitX")
        right = await reviewer(pg, "build", build)
        await right.locator(".agentMode").select_option("delegate")
        await expect(right.locator(".agentChoose option")).to_have_count(1)
        await expect(right.locator(".agentSend")).to_be_disabled()
        await right.locator(".agentMode").select_option("prompt")
        await pane_action(pg, "Open file tree in pane")
        await expect(focused(pg).get_by_role("treeitem")).to_have_text("build.txt")
        await focused(pg).get_by_role("button", name="Open in editor").click()
        # Dock the editor so we can keep reading Build while selecting Studio.
        await expect(pg.locator("#filesDialog.floatingInspector")).to_be_visible()
        await pg.click("#inspectorDock")
        await expect(pg.locator("#editor .cm-content")).to_contain_text(
            "build contents"
        )
        await expect(tree).to_contain_text("build.txt")

    await expect(pg.locator("#fileHost")).to_have_value("build")
    await expect(pg.locator("#fileOrigin")).to_have_text("Build")
    await expect(pg.locator("#target")).to_have_value(str(build))
    await expect(pg.locator("#fileName")).to_have_text(str(build / "build.txt"))
    await expect(tree).to_contain_text("build.txt")
    await expect(tree).not_to_contain_text("studio.txt")
    await pg.click("#mkdir")
    await pg.fill("#newFolder input", "artifacts")
    async with pg.expect_websocket() as write:
        await pg.click("#folderAccept")
    assert (await write.value).url.endswith("/api/build/files/write")
    await expect(tree).to_contain_text("artifacts")
    assert (build / "artifacts").is_dir()
    assert not (studio / "artifacts").exists()

    # The inspector follows pane focus, while the open editor keeps its host.
    await left.locator("textarea").click()
    await expect(tree).to_contain_text("studio.txt")
    await expect(pg.locator("#fileOrigin")).to_have_text("Build")
    await pg.click("#quoteToDraft")
    await expect(pg.locator("#result")).to_contain_text("target host")
    await expect(left.locator("textarea")).to_have_value("studio draft ")
    await expect(right.locator("textarea")).to_have_value("build draft ")
    await right.locator("textarea").press("End")
    await pg.click("#quoteToDraft")
    await expect(right.locator("textarea")).to_have_value("build draft @build.txt ")
    await expect(right.locator("textarea")).to_be_focused()
    await pg.keyboard.press("Enter")
    await expect(right.locator("[data-kind=agent]")).to_have_text(
        "Echo: build draft @build.txt"
    )
    await expect(left.locator("[data-kind=user]")).to_have_count(0)
    await expect(left.locator("textarea")).to_have_value("studio draft ")


async def workspace_changes(pg, studio):
    # The same checkout is visible through both test hosts. It belongs to
    # Studio via the agent and to Build only via this new resource pane.
    await pg.click("#hideReader")
    await pg.fill("#target", str(studio))
    await pg.press("#target", "Enter")
    await expect(pg.locator("#fileTree")).to_contain_text("studio.txt")
    await pg.click("#inspectorPane")
    await expect(focused(pg).locator(".resourceHost")).to_have_text("Build")
    await expect(focused(pg).locator(".resourcePath")).to_have_text(str(studio))
    await pg.click("#filesButton")
    changes = pg.locator("#inspectorTabs [data-tab=changes]")
    await changes.click()
    await pg.click("#changesScope [data-scope=workspace]")
    headers = pg.locator("#changesList .changesRepoHead")
    await expect(headers).to_have_count(2)
    for host in ("Studio", "Build"):
        await expect(headers.filter(has_text=host)).to_contain_text(
            "main · project (2)"
        )
    await expect(changes).to_have_attribute("data-count", "4")
    # Showing the sidebar reuses the inspector reads. Changing both hosts
    # invalidates both badges, even if the last event is from the other pane.
    requests = []

    def capture(request):
        if "/files/git-status?" in request.url:
            requests.append(request.url)

    pg.on("request", capture)
    await pg.evaluate("showWorkspaceList(true)")
    badge = pg.locator(".workspaceGit")
    await expect(badge).to_have_text("main · 4")
    extra = studio / "extra.txt"
    extra.touch()
    await pg.evaluate("""() => {
        notifyWorkChanged("build");
        notifyWorkChanged("studio");
    }""")
    await expect(badge).to_be_hidden()
    await expect(changes).to_have_attribute("data-count", "6")
    await expect(badge).to_have_text("main · 6")
    # The build agent also has its own non-repository directory.
    assert len(requests) == len(set(requests)) == 3
    pg.remove_listener("request", capture)
    extra.unlink()
    await pg.evaluate('notifyWorkChanged("studio")')
    await expect(changes).to_have_attribute("data-count", "4")
    await expect(badge).to_have_text("main · 4")
    await pg.evaluate("showWorkspaceList(false)")
    # Later status reads at the root must also update suggestions from a
    # subdirectory on that host. Build still has the older snapshot.
    sub = studio / "src"
    sub.mkdir(exist_ok=True)
    await pg.evaluate(
        'path => gitStatus.read("studio", path, new AbortController().signal)',
        str(sub),
    )
    extra.touch()
    await pg.click("#changesRefresh")
    await expect(changes).to_have_attribute("data-count", "6")
    extra.unlink()
    await pg.evaluate(
        'path => gitStatus.read("studio", path, new AbortController().signal)',
        str(studio),
    )
    assert await pg.evaluate(
        """path => ["studio", "build"].map(h => gitStatus.recent(h, path).length)""",
        str(sub),
    ) == [2, 3]
    await pg.click("#changesList [data-host=studio][data-file='app.py']")
    viewed = pg.locator("#diffViewed")
    await viewed.click()
    await expect(viewed).to_have_attribute("aria-pressed", "true")
    await pg.click("#changesList [data-host=build][data-file='app.py']")
    await expect(viewed).to_be_enabled()
    await expect(viewed).to_have_attribute("aria-pressed", "false")
    await headers.filter(has_text="Studio").click()
    await expect(pg.locator("#changesList [data-file='app.py']")).to_have_count(1)
    # The tab-bar shortcut always means this pane, even after browsing the
    # same absolute path in a multi-machine workspace.
    shortcut = pg.locator("#paneChanges")
    await expect(shortcut).to_have_attribute("aria-pressed", "false")
    assert "Build" in await shortcut.get_attribute("title")
    await shortcut.click()
    await expect(pg.locator("#changesScope [data-scope=pane]")).to_have_attribute(
        "aria-pressed", "true"
    )
    await expect(headers).to_have_count(0)
    await expect(
        pg.locator("#changesList [data-host=build][data-file='app.py']")
    ).to_be_visible()
    await expect(pg.locator("#changesList [data-host=studio]")).to_have_count(0)
    await expect(shortcut).to_have_attribute("aria-pressed", "true")
    await pg.click("#inspectorClose")
    await pane_action(pg, "Close view")


async def shared_layout(pg, browser, studio):
    # A second client may rearrange the shared split while this one types.
    field = conversation(pg, studio).locator("textarea")
    await field.press("End")
    await field.press("ArrowLeft")
    for _ in "draft":
        await pg.keyboard.press("Shift+ArrowLeft")
    selection = "el => [el.selectionStart, el.selectionEnd, el.selectionDirection]"
    assert await field.evaluate(selection) == [7, 12, "backward"]
    async with await browser.new_page() as peer:
        err = []
        peer.on("pageerror", err.append)
        peer.set_default_timeout(7500)
        await sign_in(peer, "en")
        other = conversation(peer, studio).locator("textarea")
        await expect(other).to_have_value("")
        await other.click()
        await pane_action(peer, "Open file tree in pane")
        # On wide panes the host appears in the title instead of the path bar.
        added = pg.locator("article.resourcePane").filter(
            has=pg.locator(".resourceHost").filter(has_text="Studio")
        )
        await expect(added.get_by_role("treeitem", name="studio.txt")).to_be_visible()
        await expect(
            added.locator(".paneHost:visible, .resourceHost:visible")
        ).to_have_text("Studio")
        await expect(field).to_be_focused()
        assert await field.evaluate(selection) == [7, 12, "backward"]
        await pg.keyboard.type("notes")
        await expect(field).to_have_value("studio notes ")
        await field.press("ArrowLeft")
        await pane_action(peer, "Close view")
        await expect(added).to_have_count(0)
        await expect(field).to_be_focused()
        assert (await field.evaluate(selection))[:2] == [11, 11]
        await expect(other).to_have_value("")
        assert not err, err


async def late_open(pg, studio):
    # Use a real terminal directory request, since an agent already knows its cwd.
    await pg.click("#splitX")
    await pg.evaluate("cwd => createSession('studio', {cwd})", str(studio))
    await pg.wait_for_function("() => active?.term && active.reusable()")
    field = conversation(pg, studio).locator("textarea")
    draft = await field.input_value()
    async with delayed(pg, "**/api/studio/cwd?*") as held:
        await pane_action(pg, "Open file tree in pane")
        await asyncio.wait_for(held.wait(), 5)
        await field.click()
        await expect(field).to_be_focused()
    await expect(field).to_be_focused()
    await expect(field).to_have_value(draft)
    await expect(pg.locator(".resourceHost")).to_have_text("Build")


async def main():
    async with (
        paired_ade() as (root, _),
        async_playwright() as p,
        await p.chromium.launch(env=browser_env()) as browser,
        await browser.new_page(viewport={"width": 1650, "height": 840}) as pg,
    ):
        errors = []
        pg.on("pageerror", errors.append)
        pg.set_default_timeout(7500)
        await sign_in(pg, "en")
        await expect(pg.locator(".agentAdd")).to_be_visible()
        await pg.wait_for_function("() => layoutReady")
        studio = root / "project"
        await asyncio.to_thread(repository, studio)
        await inspector(pg, studio, root / "release")
        await workspace_changes(pg, studio)
        await shared_layout(pg, browser, studio)
        await late_open(pg, studio)
        assert not errors, errors


if __name__ == "__main__":
    asyncio.run(main())
