"""Return to inline review without mixing panes, edits or revisions."""

import asyncio

from playwright.async_api import async_playwright, expect

from ade.endpoint import Endpoint
from tests.ade_fixture import web_ade
from tests.git_fixture import git, repository
from tests.inspector_e2e import activity, modules
from tests.terminal_journey_e2e import launch, split_grid
from tests.ui import browser_env, ready, select_session, sign_in


async def exercise(pg, root):
    host = Endpoint.from_config({"socket": str(root / "host.sock")})
    repo = root / "project"
    await asyncio.to_thread(repository, repo)
    paths = (repo / "api", repo / "ui")
    sessions = []
    for path in paths:
        sessions.append(await launch(host, path, path.name))
        (path / "go").touch()
    await asyncio.to_thread(modules, repo, paths)
    patch = paths[0] / "app.py"
    patch.write_text("".join(f"row_{n} = {n}\n" for n in range(150)))
    await sign_in(pg, "en")
    await select_session(pg, sessions[0], host="studio")
    await pg.click("#splitX")
    await select_session(pg, sessions[1], host="studio")
    await split_grid(pg, paths)
    before = activity(paths)
    statuses = []
    pg.on(
        "request",
        lambda r: statuses.append(1) if "/files/git-status?" in r.url else None,
    )
    await pg.click("#filesButton")
    changes = pg.locator("#inspectorTabs [data-tab=changes]")
    await changes.click()
    file = pg.locator('#changesList [data-file="api/app.py"]')
    await file.click()
    assert len(statuses) == 1
    lines = pg.locator("#diffLines")
    row = lines.locator(".diffLine.add").nth(100)
    await row.locator(".diffCommentBtn").click()
    note = pg.locator(".diffCommentForm input[type=text]")
    await note.fill("Preserve this comment")
    await pg.fill(".diffEndLine", "105")
    await note.evaluate("el => el.setSelectionRange(9, 13)")
    top = await lines.evaluate("el => el.scrollTop")
    assert top > 0

    async def returned():
        await expect(note).to_have_value("Preserve this comment")
        await expect(pg.locator(".diffEndLine")).to_have_value("105")
        assert await note.evaluate("el => [el.selectionStart, el.selectionEnd]") == [
            9,
            13,
        ]
        assert await lines.evaluate("el => el.scrollTop") == top

    await pg.click("#inspectorTabs [data-tab=files]")
    async with pg.expect_response("**/files/git-diff?*"):
        await changes.click()
    await returned()
    await pg.click('#changesList [data-file="ui/app.py"]')
    await expect(lines).to_contain_text("value = 3")
    await file.click()
    await returned()

    async def switch(index):
        await pg.click("#inspectorClose")
        await pg.keyboard.press(f"Alt+{index + 1}")
        await ready(pg, sessions[index], False)
        await pg.click("#filesButton")
        await changes.click()
        await expect(file).to_be_visible()

    await switch(0)
    await expect(pg.locator("#diffView")).to_be_hidden()
    await file.click()
    await lines.locator(".diffLine.add").first.locator(".diffCommentBtn").click()
    await note.fill("Private to api")
    await note.press("Enter")
    await pg.click("#reviewCount")
    await pg.click("#reviewQueue button[title='Edit']")
    edit = pg.locator("#reviewQueue input")
    await edit.fill("An unfinished edit")
    await expect(pg.locator("#reviewSend")).to_be_disabled()
    await switch(1)
    await returned()
    await expect(pg.locator("#reviewDrafts")).to_be_hidden()
    await expect(pg.locator("#reviewBar")).to_be_hidden()
    await switch(0)
    await pg.click("#reviewCount")
    await expect(edit).to_have_value("An unfinished edit")
    await edit.press("Enter")
    await expect(lines.locator(".diffCommentItem")).to_contain_text(
        "An unfinished edit"
    )
    await expect(pg.locator("#reviewSend")).to_be_enabled()
    await switch(1)
    await returned()
    # A new HEAD can change the patch without changing this file's inode.
    original = patch.stat()
    git(repo, "commit", "-qm", "Advance the comparison", "--", "ui/app.py")
    assert patch.stat().st_mtime_ns == original.st_mtime_ns
    await pg.click("#changesRefresh")
    await expect(note).to_have_count(0)
    await pg.click("#reviewDrafts summary")
    pending = pg.locator("#reviewDrafts input")
    await expect(pending).to_have_value("Preserve this comment")
    await expect(pending).to_have_attribute("readonly", "")
    await expect(pg.locator("#reviewDrafts")).to_contain_text("api/app.py · L101–105")
    await expect(pg.locator("#reviewBar")).to_be_hidden()
    patch.write_text("value = 1\n")
    await pg.click("#changesRefresh")
    await expect(file).to_have_count(0)
    await expect(pending).to_have_value("Preserve this comment")
    await pg.click("#reviewDrafts button")
    await expect(pending).to_have_count(0)
    await pg.get_by_role("button", name="Undo", exact=True).click()
    await expect(pending).to_have_value("Preserve this comment")
    await pg.click("#inspectorClose")
    assert activity(paths) == before


async def main():
    errors = []
    async with (
        web_ade({}) as (root, _),
        async_playwright() as p,
        await p.chromium.launch(env=browser_env()) as browser,
        await browser.new_page(viewport={"width": 1280, "height": 800}) as pg,
    ):
        pg.on("pageerror", errors.append)
        pg.set_default_timeout(7500)
        await exercise(pg, root)
    assert not errors, errors


if __name__ == "__main__":
    asyncio.run(main())
