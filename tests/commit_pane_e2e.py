"""Two exact revisions in a disposable host's read-only Git pane."""

import asyncio
import time

from playwright.async_api import async_playwright, expect

from tests.git_fixture import git
from tests.resources_e2e import environment, focused
from tests.ui import browser_env, palette, pane_action, tab_buttons, until


def commits(root):
    base = git(root, "rev-parse", "HEAD")
    git(root, "commit", "-qam", "Increase value")
    return base, git(root, "rev-parse", "HEAD")


async def compare(pg, root, base, *head):
    await pg.evaluate(
        "([root, ...ids]) => openResource(active, 'changes', root, 'studio', ...ids)",
        [str(root), base, *head],
    )


async def preset(pg, name):
    await pg.evaluate("openPresetDialog()")
    await pg.fill("#presetName", name)
    await pg.click("#presetSave")


async def shared_layout(browser):
    async with environment(browser) as (pg, root):
        base, head = await asyncio.to_thread(commits, root)
        await compare(pg, root, base)
        await pg.wait_for_function("() => sessionStorage.rexPendingRevision == null")
        await preset(pg, "Working")
        await pg.keyboard.press("Escape")
        # This browser's old script could read and save the initial layout.
        previous = await pg.evaluate(
            "async () => (await fetch('/api/workspaces')).json()"
        )
        assert (
            previous["workspaces"][0]["tabs"][0]["layout"]["target"]["view"]["base"]
            == base
        )
        await compare(pg, root, base, head)
        await pg.wait_for_function("() => sessionStorage.rexPendingRevision == null")
        await preset(pg, "Pinned")
        await expect(pg.locator(".presetRow b")).to_have_text(["Pinned", "Working"])
        await pg.keyboard.press("Escape")
        # An old tab falls back to these precise storage keys on HTTP failure.
        assert await pg.evaluate(
            """async previous => {
                const read = await fetch('/api/workspaces');
                const write = await fetch('/api/workspaces', {
                    method: 'POST', headers: {'Content-Type':'application/json'},
                    body: JSON.stringify(previous),
                });
                return read.status === 412 && write.status === 412 &&
                    !localStorage.rexLayout && !sessionStorage.layout && !sessionStorage.pane &&
                    JSON.parse(localStorage.rexWorkspacePresets).map(p => p.name).join() === "Working";
            }""",
            previous,
        )
        # A second current browser, with no layout cache, edits the shared
        # tab while the first keeps its selected comparison and presets.
        cookies = await pg.context.cookies()
        async with await browser.new_page(storage_state={"cookies": cookies}) as other:
            await other.goto(pg.url)
            label = f"{base[:10]} → {head[:10]}"
            await expect(other.locator(".resourceRange")).to_have_text(label)
            await tab_buttons(other).first.press("F2")
            await other.locator("#tabBar input").fill("Reviewed")
            await other.keyboard.press("Enter")
            await expect(tab_buttons(pg)).to_have_text("Reviewed")
            await expect(focused(pg).locator(".resourceRange")).to_have_text(label)
        # Early versions saved both preset formats under one key.
        await pg.evaluate(
            """() => {
                const [{index, ...pinned}] = JSON.parse(localStorage.rexCommitPresets);
                const plain = JSON.parse(localStorage.rexWorkspacePresets);
                localStorage.rexWorkspacePresets = JSON.stringify([pinned, ...plain]);
                delete localStorage.rexCommitPresets;
            }"""
        )
        await pg.reload()
        await expect(focused(pg).locator(".resourceRange")).to_have_text(label)
        assert not await pg.evaluate(
            "h => localStorage.rexWorkspacePresets.includes(h)", head
        )
        await pg.evaluate("openPresetDialog()")
        await expect(pg.locator(".presetRow b")).to_have_text(["Pinned", "Working"])
        await pg.keyboard.press("Escape")
        await pg.evaluate("closePane(active)")
        await pg.wait_for_function("() => sessionStorage.rexPendingRevision == null")
        assert await pg.evaluate(
            """async () => !localStorage.rexCommitLayout && !sessionStorage.rexCommitLayout &&
                !!localStorage.rexLayout && !!sessionStorage.layout &&
                (await fetch("/api/workspaces")).ok"""
        )


async def revisions(browser):
    async with environment(browser) as (pg, root):
        base, head = await asyncio.to_thread(commits, root)
        await compare(pg, root, base, head)
        pane = focused(pg)
        label = pane.locator(".resourceRange")
        short = f"{base[:10]} → {head[:10]}"
        await expect(label).to_have_text(short)
        await label.press("Enter")
        await expect(label).to_have_text(f"{base} → {head}")
        await label.press("Enter")
        await expect(label).to_have_text(short)
        rows = pane.locator(".resourceEntry")
        patch = pane.get_by_role("region", name="File diff")
        await expect(rows).to_have_count(1)
        await rows.press("Enter")
        await expect(patch).to_contain_text("+value = 2")
        assert await rows.evaluate(
            "row => row.parentElement.clientHeight < 2 * row.clientHeight"
        )
        original = await pg.evaluate("active.target")
        assert await pg.evaluate("resources.reference(active)") == {
            "kind": "diff",
            "host": "studio",
            "path": str(root),
            "file": "app.py",
            "base": base,
            "head": head,
        }

        # The checked-out branch, index, worktree and untracked files are
        # independent from both commits, even when the pane is refreshed.
        app = root / "app.py"
        app.write_text("value = 3\n")
        git(root, "commit", "-qam", "Advance main")
        latest = git(root, "rev-parse", "HEAD")
        app.write_text("value = 4\n")
        git(root, "add", "app.py")
        app.write_text("value = 5\n")
        (root / "later.txt").write_text("not committed")
        await pane.locator(".resourceRefresh").click()
        await expect(patch).to_contain_text("+value = 2")
        await expect(rows).to_have_count(1)
        await expect(
            pane.locator(
                ".resourceEntry small, .resourcePreview, .resourceQuick, .resourceEdit"
            )
        ).to_have_count(0)
        await rows.press("Space")
        await expect(pg.locator(".quickLook")).to_have_count(0)
        await expect(patch).to_contain_text("+value = 2")
        await pg.wait_for_function(
            """async head => {
                const { workspaces } = await (await fetch('/api/workspaces', {
                    headers: {'X-ADE-Layout': 'commit-ranges'}
                })).json();
                return workspaces?.[0].tabs[0].layout.target?.view?.head === head;
            }""",
            arg=head,
            polling=100,
        )
        await pg.reload()
        await expect(label).to_have_text(short)
        assert await pg.evaluate("active.target") == original
        await rows.click()
        await expect(patch).to_contain_text("+value = 2")
        await compare(pg, root, base, latest)
        await rows.click()
        await expect(patch).to_contain_text("+value = 3")
        await compare(pg, root, base, head)
        assert await pg.evaluate("active.target") == original
        await expect(pg.locator(".resourceRange")).to_have_count(2)

        await preset(pg, "Revisions")
        await expect(pg.locator("#presetList")).to_contain_text(short)
        await pg.click("#presetList .primary")
        await expect(pg.locator(".resourceRange")).to_have_text(
            [short, f"{base[:10]} → {latest[:10]}"]
        )
        assert await pg.evaluate("active.target.block_id") != original["block_id"]
        await compare(pg, root, base)
        await rows.filter(has_text="app.py").click()
        await expect(patch).to_contain_text("+value = 5")
        await expect(pane.locator(".resourcePreview")).to_be_visible()
        await expect(rows.filter(has_text="later.txt")).to_be_visible()


async def working_alongside_review(browser):
    async with environment(browser) as (pg, root):
        base, head = await asyncio.to_thread(commits, root)
        (root / "app.py").write_text("value = 9\n")
        await compare(pg, root, base, head)
        pane = focused(pg)
        file = pane.locator(".resourceEntry").filter(has_text="app.py")
        patch = pane.locator(".resourcePatch")
        await file.click()
        await expect(patch).to_contain_text("+value = 2")
        pinned = await pg.evaluate("current.block_id")
        await pane_action(pg, "Open working tree changes in pane")
        await until(pg, "id => current.block_id !== id", pinned)
        working = await pg.evaluate("current.block_id")
        assert await pg.evaluate("!current.view.base && !current.view.head")
        await file.click()
        await expect(patch).to_contain_text("-value = 2")
        await expect(patch).to_contain_text("+value = 9")
        await pg.keyboard.press("Alt+Backquote")
        await until(pg, "id => current.block_id === id", pinned)
        await expect(patch).to_contain_text("-value = 1")
        await expect(patch).not_to_contain_text("value = 9")
        await palette(pg, ">working tree changes")
        await until(pg, "id => current.block_id === id", working)
        await expect(patch).to_contain_text("+value = 9")
        assert await pg.evaluate("panels.size === 2")


async def revisit(browser):
    async with environment(browser) as (pg, root):
        (root / "other.py").write_text("extra = 42\n")
        git(root, "add", "other.py")
        base, head = await asyncio.to_thread(commits, root)
        reads = 0

        async def delayed(route):
            nonlocal reads
            reads += 1
            await asyncio.sleep(0.12)
            await route.continue_()

        await pg.route("**/files/git-diff?*", delayed)
        await compare(pg, root, base, head)
        pane = focused(pg)
        patch = pane.locator(".resourcePatch")
        app = pane.locator(".resourceEntry").filter(has_text="app.py")
        other = pane.locator(".resourceEntry").filter(has_text="other.py")
        await app.click()
        await expect(patch).to_contain_text("+value = 2")
        await other.click()
        await expect(patch).to_contain_text("+extra = 42")
        assert reads == 2
        start = time.perf_counter()
        await app.press("Enter")
        await expect(patch).to_contain_text("+value = 2")
        elapsed = (time.perf_counter() - start) * 1000
        print(f"Fixed range revisit {elapsed:.0f} ms, {reads} reads", flush=True)
        assert reads == 2
        await pane.locator(".resourceRefresh").click()
        await expect(patch).to_contain_text("+value = 2")
        assert reads == 3


async def unverified(browser):
    async with environment(browser) as (pg, root):
        base, head = await asyncio.to_thread(commits, root)
        common = {"repo": True, "root": str(root), "base": base, "truncated": False}
        status = dict(common, items=[{"path": "unverified.py", "status": "M"}])
        pane = focused(pg)
        error = pane.locator(".resourceError")
        row = pane.locator(".resourceEntry")
        for index, update in enumerate(
            (
                {},  # Old host silently ignores head and returns working changes.
                {"head": head, "root": str(root.parent)},
                {"head": head, "base": head},
                {"head": head, "items": [{"path": "../outside", "status": "M"}]},
            )
        ):
            await pg.route(
                "**/files/git-status?*",
                lambda route, _request, data=status | update: route.fulfill(json=data),
                times=1,
            )
            if not index:
                await compare(pg, root, base, head)
            else:
                await pane.locator(".resourceRefresh").click()
            await expect(error).to_contain_text("Cannot verify the commit range")
            await expect(row).to_have_count(0)

        await pane.locator(".resourceRefresh").click()
        await row.click()
        await expect(pane.locator(".resourcePatch")).to_contain_text("+value = 2")
        assert await pg.evaluate("resources.reference(active).head") == head
        patch = dict(common, file="app.py", diff="unverified")
        for update in (
            {},
            {"head": base},
            {"head": head, "root": str(root.parent)},
            {"head": head, "file": "another.py"},
        ):
            await pg.route(
                "**/files/git-diff?*",
                lambda route, _request, data=patch | update: route.fulfill(json=data),
                times=1,
            )
            await row.click()
            await expect(error).to_contain_text("Cannot verify the commit range")
            await expect(pane.locator(".resourcePatch")).to_have_count(0)
            assert await pg.evaluate("resources.reference(active)") is None
        await row.click()
        await expect(pane.locator(".resourcePatch")).to_contain_text("+value = 2")
        await compare(pg, root, base, "0" * 40)
        await expect(error).to_contain_text("The requested commits are unavailable")
        await compare(pg, root, base, base)
        await expect(pane.locator(".resourceNote")).to_have_text(
            "No changes between these commits"
        )


async def main():
    async with (
        async_playwright() as p,
        await p.chromium.launch(env=browser_env()) as browser,
    ):
        await revisions(browser)
        await shared_layout(browser)
        await working_alongside_review(browser)
        await revisit(browser)
        await unverified(browser)


if __name__ == "__main__":
    asyncio.run(main())
