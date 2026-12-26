"""Resolve a passage against the working side of a real Git patch."""

import asyncio

from playwright.async_api import async_playwright, expect

from tests.ade_fixture import web_ade
from tests.git_fixture import git, repository
from tests.host_client import HostClient
from tests.inspector_e2e import activity
from tests.terminal_journey_e2e import launch, split_grid
from tests.ui import browser_env, draft, palette, select_session, sign_in


def setup(repo):
    repository(repo)
    (repo / ".git/info/exclude").write_text("go\nsizes\nkeys\n")
    (repo / "removed.py").write_text("gone = True\n")
    path = repo / "src/catalog.py"
    path.parent.mkdir()
    lines = [f"value_{n} = {n}\n" for n in range(1, 151)]
    lines[-1] = "-- old header"
    path.write_text("".join(lines))
    git(repo, "add", "src", "removed.py")
    git(repo, "commit", "-qm", "Catalog")
    (repo / "removed.py").unlink()
    lines[2:2] = [f"extra_{n} = 1\n" for n in range(8)]
    lines[50:80] = [f"discount_{n} = 2\n" for n in range(30)]
    lines[121:124] = ["tax = 3\n", "fee = 4\n", "total = tax + fee\n"]
    lines[-1] = "++ new header"
    path.write_text("".join(lines))
    return path


async def line_links(pg):
    await pg.click("#paneChanges")
    await pg.click('#changesList [data-file="removed.py"]')
    lines = pg.locator("#diffLines")
    await expect(lines.locator(".del")).to_contain_text("gone")
    await expect(lines.locator(".diffHunk button")).to_have_count(0)
    await expect(pg.locator("#diffOpenFile")).to_be_disabled()
    await expect(pg.locator("#diffQuoteFile")).to_be_disabled()
    await pg.click('#changesList [data-file="src/catalog.py"]')
    # This addition starts with "+++ " and follows a no-newline marker.
    last = lines.locator(".add").filter(has_text="new header")
    await expect(last.locator(".diffNum")).to_have_text(["", "158"])
    # Old 114 is deleted. Old 117 survives at new 125 after an insertion.
    old = lines.locator(".del").filter(has_text="value_114 =").locator(".diffNum").first
    await old.click()
    await expect(pg.locator("#changesPane")).to_be_visible()
    await expect(old).not_to_have_attribute("title", "Jump to line in editor")
    row = lines.locator(".diffLine").filter(has_text="value_117 =")
    await row.locator(".diffNum").first.click()
    await expect(pg.locator("#editor .cm-activeLine")).to_have_text("value_117 = 117")
    await pg.keyboard.press("Shift+ArrowDown")
    await palette(pg, ">show selected lines")
    await expect(lines.locator("[data-referenced]")).to_have_attribute(
        "data-after", "125"
    )
    await expect(lines.locator(".del[data-referenced]")).to_have_count(0)


async def exercise(pg, root):
    host = HostClient(root / "host.sock")
    repo = root / "sample"
    await asyncio.to_thread(setup, repo)
    paths = (repo / "api", repo / "ui")
    sessions = []
    for path in paths:
        sessions.append(await launch(host, path, path.name))
        (path / "go").touch()
    await sign_in(pg, "en")
    await select_session(pg, sessions[0], host="studio")
    await pg.click("#splitX")
    await select_session(pg, sessions[1], host="studio")
    await split_grid(pg, paths)
    before = activity(paths)
    await line_links(pg)
    await pg.click("#diffQuoteFile")
    await expect(draft(pg).locator("textarea")).to_have_value("@../src/catalog.py#L125 ")
    assert activity(paths) == before


async def main():
    errors = []
    async with (
        web_ade({}) as (root, _),
        async_playwright() as p,
        await p.chromium.launch(env=browser_env()) as browser,
        await browser.new_page(viewport={"width": 1440, "height": 900}) as pg,
    ):
        pg.on("pageerror", errors.append)
        pg.set_default_timeout(6000)
        await exercise(pg, root)
    assert not errors, errors


if __name__ == "__main__":
    asyncio.run(main())
