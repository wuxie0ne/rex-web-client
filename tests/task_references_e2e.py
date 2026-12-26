"""Revisit explicit task references without copying content or retargeting reads."""

import asyncio
import sys
import uuid
from urllib.parse import urlsplit

from PIL import Image
from playwright.async_api import async_playwright, expect

from ade.endpoint import Endpoint
from tests.ade_fixture import paired_ade
from tests.git_fixture import git, repository
from tests.resources_e2e import focused
from tests.task_focus_e2e import TUI
from tests.ui import (
    browser_env,
    delayed,
    palette,
    pane_action,
    ready,
    select_session,
    sign_in,
)

ADD = "Add reference to task…"


async def attach(pg, task, *, linked=False):
    if linked:
        await palette(pg, ">Add reference to task")
    else:
        await pane_action(pg, ADD)
    dialog = pg.locator(".referenceDialog")
    await expect(dialog.locator(".referenceStatus")).to_have_attribute(
        "data-state", "ready"
    )
    await expect(dialog.locator(".referenceOrigin strong")).to_have_text(
        "Studio" if linked else "Build"
    )
    choice = dialog.locator(".referenceTask")
    save = dialog.locator(".referenceSave")
    await expect(choice).to_have_value(task if linked else "")
    if not linked:
        await expect(save).to_be_disabled()
        await choice.select_option(task)
    async with pg.expect_response(f"**/api/tasks/{task}/references") as response:
        await save.press("Enter")
    saved = await (await response.value).json()
    await expect(dialog).to_be_hidden()
    return saved["references"][-1]


async def exercise(pg, work):
    repo = work / "project"
    await asyncio.to_thread(repository, repo)
    base = git(repo, "rev-parse", "HEAD")
    log = repo / "report.log"
    log.write_text("PRIVATE_LOG\n" + "x" * (128 << 10) + "OMITTED")
    picture = repo / "screen.png"
    Image.new("RGB", (16, 8), "red").save(picture, compress_level=0)
    size = picture.stat().st_size
    studio = Endpoint.from_config({"socket": str(work / "left" / "host.sock")})
    terminal = await studio.request(
        "terminals",
        {
            "action": "create",
            "key": str(uuid.uuid4()),
            "cwd": str(repo),
            "argv": [sys.executable, "-I", "-c", TUI],
        },
    )
    sid = "term:" + terminal["id"]
    await sign_in(pg, "en")
    await select_session(pg, sid, host="studio")
    await pane_action(pg, "Link to a new task")
    await pg.fill("#taskTitle", "Delivery")
    await pg.click("#taskSave")
    await pg.click(".taskPeek")
    await expect(pg.locator(".taskOutput")).to_contain_text("Screen excerpt")
    await pg.locator(".taskTerminal .primary").click()
    await ready(pg, sid, False)
    task = await pg.evaluate("taskStore.find(current).id")
    screen = await attach(pg, task, linked=True)
    assert screen["source"]["session_id"] == sid and screen["partial"]

    # Both hosts can see the same path. A resource pane has no task owner.
    async def resource(kind):
        await pg.evaluate(
            "([kind,path]) => openResource(active, kind, path, 'build')",
            [kind, str(repo)],
        )

    await resource("files")
    tree = focused(pg).get_by_role("treeitem")
    await tree.filter(has_text=log.name).focus()
    dialog = pg.locator(".referenceDialog")
    async with delayed(pg, "**/api/build/files/preview?*") as held:
        await pane_action(pg, ADD)
        await asyncio.wait_for(held.wait(), 5)
        await pg.keyboard.press("Escape")
        await expect(dialog).to_be_hidden()
    document = await attach(pg, task)
    assert document["source"]["path"] == str(log) and document["partial"]
    await tree.filter(has_text=picture.name).click()
    await expect(focused(pg).locator("img")).to_be_visible()
    image = await attach(pg, task)
    assert image["format"] == "image"
    await pane_action(pg, "Close view")
    await pg.locator("article.resourcePane .paneTitle").click()
    await pane_action(pg, "Close view")
    await resource("changes")
    await focused(pg).locator(".resourceList button").filter(has_text="app.py").click()
    await expect(focused(pg).locator(".resourcePatch")).to_contain_text("+value = 2")
    patch = await attach(pg, task)
    assert patch["source"]["base"] == base
    await pane_action(pg, "Close view")
    await ready(pg, sid, False)
    git(repo, "commit", "-qam", "Advance HEAD")
    recorded = (work / "tasks.json").read_text()
    assert not any(
        s in recorded for s in ("PRIVATE_LOG", "Review fixture", "value = 2", "iVBOR")
    )

    reads = []

    def record(request):
        path = urlsplit(request.url).path
        if "/files/" in path or path.endswith("/terminal/capture"):
            reads.append(path)

    pg.on("request", record)
    await pg.click("#tasksOpen")
    await pg.click(".taskReferences summary")
    await expect(pg.locator(".taskReference")).to_have_count(4)
    await expect(pg.locator(".taskReference").first).to_be_visible()
    assert reads == []
    status = dialog.locator(".referenceStatus")
    body = dialog.locator(".referenceBody")

    async def reopen(ref):
        await pg.locator(f'.taskReference[data-reference="{ref["id"]}"]').press("Enter")
        await expect(status).to_have_attribute("data-state", "same")

    await reopen(screen)
    await expect(status).to_contain_text("last 60 lines")
    await expect(body).to_contain_text("Review fixture")
    assert reads.pop() == "/api/studio/terminal/capture"
    # If the host cannot supply a current screen sample, do not show
    # an old sample as current or a misleading Git upgrade suggestion.
    await pg.route(
        "**/api/studio/terminal/capture?**",
        lambda route: route.fulfill(status=501),
        times=1,
    )
    await dialog.locator(".referenceRefresh").click()
    await expect(status).to_have_attribute("data-state", "unavailable")
    await expect(status).to_contain_text("Could not read this reference")
    await expect(body).to_be_empty()
    assert reads.pop() == "/api/studio/terminal/capture"
    await pg.keyboard.press("Escape")
    await reopen(patch)
    await expect(dialog.locator(".referenceMeta")).to_contain_text(base)
    await expect(body).to_contain_text("-value = 1")
    await expect(body).to_contain_text("+value = 2")
    await pg.keyboard.press("Escape")
    await reopen(image)
    await expect(body.locator("img")).to_be_visible()
    Image.new("RGB", (16, 8), "blue").save(picture, compress_level=0)
    assert picture.stat().st_size == size
    await dialog.locator(".referenceRefresh").click()
    await expect(status).to_have_attribute("data-state", "changed")
    await pg.keyboard.press("Escape")
    await reopen(document)
    await expect(status).to_contain_text("previewed portion")
    await expect(body).to_contain_text("PRIVATE_LOG")
    await expect(body).not_to_contain_text("OMITTED")
    await pg.route("**/api/build/files/preview?*", lambda route: route.abort())
    await dialog.locator(".referenceRefresh").click()
    await expect(status).to_have_attribute("data-state", "unavailable")
    await expect(body).not_to_contain_text("PRIVATE_LOG")
    await dialog.locator(".referenceRemove").click()
    await expect(dialog).to_be_hidden()
    await expect(pg.locator(".taskReference")).to_have_count(3)
    assert document["id"] not in (work / "tasks.json").read_text()
    assert reads and all(path.startswith("/api/build/files/") for path in reads)
    assert log.exists() and not (work / "input").exists()


async def main():
    errors = []
    async with (
        paired_ade() as (root, _),
        async_playwright() as p,
        await p.chromium.launch(env=browser_env()) as browser,
        await browser.new_page(viewport={"width": 1480, "height": 860}) as pg,
    ):
        pg.on("pageerror", errors.append)
        pg.set_default_timeout(6500)
        await exercise(pg, root)
    assert not errors, errors


if __name__ == "__main__":
    asyncio.run(main())
