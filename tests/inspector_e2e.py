"""Inspect files and Git from either side of a live terminal split."""

import asyncio

from playwright.async_api import async_playwright, expect

from tests.ade_fixture import web_ade
from tests.git_fixture import git, repository
from tests.host_client import HostClient
from tests.terminal_journey_e2e import launch, received, split_grid
from tests.ui import browser_env, draft, part, ready, select_session, sign_in, until


def modules(repo, paths):
    # The two working directories deliberately contain different app.py files.
    (repo / ".git/info/exclude").write_text("go\nkeys\nsizes\n")
    for path in paths:
        (path / "app.py").write_text("value = 1\n")
    git(repo, "add", "--", "*.py")
    git(repo, "commit", "-qm", "Add both modules")
    for i, path in enumerate(paths):
        (path / "app.py").write_text(f"value = {i + 2}\n")


def activity(paths):
    return [
        (
            (p / "sizes").read_bytes(),
            (p / "keys").read_bytes() if (p / "keys").exists() else b"",
        )
        for p in paths
    ]


async def inspect(pg, paths, index, label):
    await split_grid(pg, paths)
    await until(pg, "sessionStorage.porticoPendingRevision == null")
    before = activity(paths)
    writes = []

    def observe(request):
        if request.url.endswith("/api/workspaces") and request.method == "POST":
            writes.append(request.method)

    pg.on("request", observe)
    files = pg.locator("#tabBar #filesButton")
    changes = pg.locator("#tabBar #paneChanges")
    await expect(changes).to_be_enabled()
    await expect(changes).to_have_accessible_name(
        "Inspect Git changes for current pane"
    )
    assert label in await changes.get_attribute("title")
    await files.click()
    await expect(files).to_have_attribute("aria-pressed", "true")
    await expect(changes).to_have_attribute("aria-pressed", "false")
    await expect(pg.locator("#filesClose")).to_be_hidden()
    panel = pg.locator("#filesDialog.floatingInspector")
    await expect(panel).to_be_visible()
    origin = panel.locator("#inspectorOrigin")
    await expect(origin).to_be_visible()
    await expect(origin).to_contain_text("Studio")
    await expect(origin).to_contain_text(label)
    assert await origin.evaluate("el => el.scrollWidth <= el.clientWidth")
    await expect(panel.locator("#inspectorTabs [data-tab=files]")).to_be_focused()
    await expect(pg.locator("#readerGrip")).to_be_hidden()
    # Leave the source visible. The opposite terminal's title must not look
    # like the heading of these files, even when opening from the right.
    assert await panel.evaluate("""el => {
        const box = el.getBoundingClientRect();
        const src = document.querySelector("article.focused").getBoundingClientRect();
        const title = document.querySelector("article:not(.focused) .paneTitle").getBoundingClientRect();
        return (box.right <= src.left + 1 || box.left >= src.right - 1) &&
            el.contains(document.elementFromPoint(title.x + title.width/2, title.y + title.height/2));
    }""")
    tree = pg.locator("#fileTree")
    row = tree.get_by_text("app.py", exact=True)
    await expect(row).to_be_visible()
    # Let the terminal's debounced fit run with the tree and with a file open.
    await pg.wait_for_timeout(180)
    await row.click()
    editor = pg.locator("#editor .cm-content")
    expected = f"value = {index + 2}"
    await expect(editor).to_be_visible()
    await expect(editor).to_contain_text(expected)
    await pg.wait_for_timeout(180)
    back = pg.locator("#fileBack")
    compact = pg.viewport_size["width"] <= 1280
    if compact:
        await expect(tree).to_be_hidden()
        await expect(back).to_be_visible()
    else:
        await expect(tree).to_be_visible()
        await expect(back).to_be_hidden()
        left, right = await tree.bounding_box(), await editor.bounding_box()
        assert left["x"] + left["width"] <= right["x"]

    await changes.click()
    await expect(files).to_have_attribute("aria-pressed", "false")
    await expect(changes).to_have_attribute("aria-pressed", "true")
    await expect(pg.locator("#inspectorTabs [data-tab=changes]")).to_be_focused()
    file = paths[index].name + "/app.py"
    await pg.locator(f'#changesList button[data-file="{file}"]').click()
    await expect(pg.locator("#diffView")).to_contain_text(expected)
    await pg.wait_for_timeout(180)
    await pg.locator("#inspectorTabs [data-tab=files]").press("Enter")
    await expect(editor).to_be_visible()
    if compact:
        await back.click()
        await expect(row).to_be_visible()
    # Don't let the test move focus for the user after Back hides itself.
    await expect(panel.locator(":focus")).to_be_visible()
    await pg.keyboard.press("Escape")
    await expect(pg.locator("#filesDialog")).to_be_hidden()
    await expect(pg.locator("article.focused .terminalInput")).to_be_focused()
    await pg.wait_for_timeout(350)
    pg.remove_listener("request", observe)
    assert not writes
    assert activity(paths) == before
    await pg.keyboard.press("k")
    await received(paths[index], before[index][1] + b"k")
    assert activity(paths)[1 - index] == before[1 - index]


async def toolbar(pg, paths):
    await pg.click("#sidebar")
    await expect(pg.locator("#sessionSidebar")).to_be_hidden()
    await split_grid(pg, paths)
    before = activity(paths)
    await pg.click("#paneChanges")
    await expect(pg.locator("#changesPane")).to_be_visible()
    await pg.click("#paneChanges")
    await expect(pg.locator("#filesDialog")).to_be_hidden()
    await expect(pg.locator("article.focused .terminalInput")).to_be_focused()
    await pg.keyboard.press("Control+Shift+Period")
    await pg.fill("#quickQuery", ">inspect git")
    await pg.keyboard.press("Enter")
    await expect(pg.locator("#inspectorTabs [data-tab=changes]")).to_be_focused()
    await expect(pg.locator("#changesList")).to_contain_text("api/app.py")
    await pg.keyboard.press("Escape")
    await expect(pg.locator("article.focused .terminalInput")).to_be_focused()
    assert activity(paths) == before
    await pg.click("#sidebar")


async def edit_beside_four(pg, host, paths):
    for index, label in enumerate(("logs", "watch")):
        path = paths[0].parent / label
        sid = await launch(host, path, label)
        (path / "go").touch()
        await pg.keyboard.press(f"Alt+{1 + index * 2}")
        await pg.click("#splitY")
        await select_session(pg, sid, host="studio")
        paths += (path,)
    await pg.keyboard.press("Alt+1")
    await part(pg, "draftOpen").click()
    text = draft(pg).locator("textarea")
    await text.fill("draft")
    await text.evaluate("el => el.setSelectionRange(1, 3)")
    await split_grid(pg, paths)
    before = activity(paths)
    await pg.click("#filesButton")
    await expect(pg.locator("#inspectorOrigin")).to_contain_text("server")
    await pg.locator("#fileTree").get_by_text("app.py", exact=True).click()
    await pg.click("#edit")
    editor = pg.locator("#editor .cm-content")
    await editor.press("Control+a")
    await pg.keyboard.insert_text("Unsent edit")
    await expect(pg.locator("#save")).to_be_enabled()
    await pg.click("#expandReader")
    await pg.wait_for_timeout(180)
    await pg.click("#expandReader")
    await pg.keyboard.press("Escape")
    await expect(pg.locator("#filesDialog")).to_be_hidden()
    await expect(text).to_be_focused()
    await pg.keyboard.press("x")
    await expect(text).to_have_value("dxft")
    await pg.click("#filesButton")
    await expect(editor).to_have_text("Unsent edit")
    await expect(pg.locator("#save")).to_be_enabled()
    await pg.click("#paneChanges")
    await expect(pg.locator("#changesPane")).to_be_visible()
    await pg.keyboard.press("ArrowLeft")
    await expect(editor).to_have_text("Unsent edit")
    assert activity(paths) == before
    await pg.click("#inspectorDock")
    await expect(pg.locator("#readerGrip")).to_be_visible()
    await expect(editor).to_have_text("Unsent edit")
    assert (paths[0] / "app.py").read_text() == "value = 2\n"


async def exercise(pg, root):
    host = HostClient(root / "host.sock")
    repo = root / "project"
    await asyncio.to_thread(repository, repo)
    paths = (repo / "api", repo / "ui")
    labels = ("server", "tests")
    sessions = []
    for path, label in zip(paths, labels, strict=True):
        sessions.append(await launch(host, path, label))
        (path / "go").touch()
    await asyncio.to_thread(modules, repo, paths)
    await sign_in(pg, "en", direct_keys=True)
    await select_session(pg, sessions[0], host="studio")
    await pg.click("#splitX")
    await select_session(pg, sessions[1], host="studio")
    await inspect(pg, paths, 1, labels[1])
    await pg.set_viewport_size({"width": 980, "height": 690})
    await inspect(pg, paths, 1, labels[1])
    await toolbar(pg, paths)
    await pg.set_viewport_size({"width": 1920, "height": 1080})
    await pg.keyboard.press("Alt+1")
    await ready(pg, sessions[0], False)
    await inspect(pg, paths, 0, labels[0])
    await edit_beside_four(pg, host, paths)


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
