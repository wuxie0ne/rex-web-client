"""Quote a report into one browser's ACP draft on either disposable host."""

import asyncio
from urllib.parse import urlsplit

from playwright.async_api import async_playwright, expect

from tests.ade_fixture import paired_ade
from tests.agents_e2e import chat, send
from tests.ui import browser_env, sign_in, until

BUILD_AGENTS = "**/api/ade/build/agents*"


async def offline(route):
    await route.abort()


async def setup(pg, root):
    await sign_in(pg, "en")
    await until(
        pg,
        "layoutReady && agents.targets().length === 0 && agentStore.hosts.get('build')?.online",
    )
    # Both hosts deliberately expose the same path and display name.
    await pg.evaluate(
        """async cwd => {
          for (const [server, name] of [['studio', 'Lead'], ['studio', 'Reviewer'],
                                      ['build', 'Reviewer'], ['build', 'Unrelated']])
            await agentStore.post(agentStore.hosts.get(server), {
              action: 'create', profile: 'Echo', cwd, name,
            });
        }""",
        str(root),
    )
    await until(
        pg,
        "agents.targets().length === 4 && agents.targets().every(t => agents.info(t)?.state === 'idle')",
    )
    await pg.evaluate(
        """() => taskStore.save({
          id: crypto.randomUUID(), version: 0, stage: 'review', archived: false,
          title: 'Release', goal: 'Private task goal',
          targets: agents.targets().filter(t => t.label !== 'Unrelated')
        })"""
    )
    await pg.click("#byHost")
    await pg.locator('.agentRow[title^="Reviewer · Echo · Build"]').click()
    await chat(pg).locator("textarea").fill("My original draft")
    await chat(pg).locator(".agentMode").select_option("grant")
    await pg.locator(".agentRow").filter(has_text="Lead").click()
    await chat(pg).locator(".agentMode").select_option("request_report")
    await chat(pg).locator(".agentChoose").select_option(label=f"Reviewer · {root}")
    await send(pg, "Private line\nKeep this finding\n<img src=x>")
    await expect(chat(pg).locator(".agentQuote")).to_be_enabled()
    await chat(pg).locator("textarea").fill("Unsent lead notes")


async def select_excerpt(pg, button, editor):
    body = chat(pg).locator(".agentReportBody")
    full = await body.text_content()
    # The same phrase occurs in the original delegation just above the report.
    for case in ("delegation", "heading", "blank"):
        await body.evaluate(
            """(body, sample) => {
              const other = body.closest(".agentTranscript").querySelector("[data-kind=delegate] .agentTransfer + div");
              const text = (sample === "delegation" ? other : body).firstChild;
              const start = text.data.indexOf("Keep this finding");
              const selection = getSelection();
              if (sample === "heading")
                selection.setBaseAndExtent(body.previousElementSibling, 0, text, start);
              else if (sample === "blank")
                selection.setBaseAndExtent(text, start - 1, text, start);
              else selection.setBaseAndExtent(text, start, text, start + 4);
            }""",
            case,
        )
        await button.click()
        await expect(editor).to_have_value(full)
        await pg.keyboard.press("Escape")

    # Select backwards across an inline link, including both line breaks.
    await body.evaluate("""body => {
      const before = body.firstChild;
      const middle = before.splitText(before.data.indexOf("Keep this finding"));
      const after = middle.splitText("Keep this finding".length);
      const link = document.createElement("a");
      middle.replaceWith(link);
      link.append(middle);
      getSelection().setBaseAndExtent(after, 1, before, before.length - 1);
    }""")
    await button.click()
    await expect(editor).to_have_value("\nKeep this finding\n")


async def quote(pg, root):
    lead = pg.locator(".agentRow").filter(has_text="Lead")
    remote = pg.locator('.agentRow[title^="Reviewer · Echo · Build"]')
    button = chat(pg).locator(".agentQuote")
    dialog = pg.locator(".agentHandoff")
    choose = dialog.locator("select")
    editor = dialog.locator("textarea")
    append = dialog.get_by_role("button", name="Append to draft")
    destination = "Build · Reviewer · Echo"
    await button.press("Enter")
    await expect(editor).to_have_value(
        await chat(pg).locator(".agentReportBody").text_content()
    )
    await expect(choose).to_be_focused()
    await expect(choose).to_have_value("")
    await expect(choose.locator("option")).to_have_count(3)
    await expect(choose).not_to_contain_text("Unrelated")
    await choose.select_option(label=destination)
    await expect(append).to_be_disabled()
    await expect(dialog.locator("output")).to_contain_text("delivery status")
    await pg.keyboard.press("Escape")
    await expect(button).to_be_focused()
    await remote.click()
    await expect(chat(pg).locator("textarea")).to_have_value("My original draft")
    await expect(chat(pg).locator(".agentMode")).to_have_value("grant")
    await chat(pg).locator(".agentMode").select_option("prompt")
    await lead.click()
    await until(pg, "sessionStorage.porticoPendingRevision == null")

    writes = []

    def record(request):
        if request.method not in ("GET", "HEAD") and "/api/" in request.url:
            path = urlsplit(request.url).path
            # The page-wide idle timer reports activity without any event data.
            if path == "/api/idle" and set(request.post_data_json) == {"login", "age"}:
                return
            writes.append(path)

    pg.on("request", record)
    await select_excerpt(pg, button, editor)
    await expect(choose).to_have_value("")
    await expect(append).to_be_disabled()
    await choose.select_option(label=destination)
    await expect(dialog.locator(".handoffOrigin")).to_contain_text(
        f"Studio · Reviewer · {root}"
    )
    await expect(dialog.locator(".handoffTarget")).to_have_text(str(root))
    await expect(dialog.locator(".handoffNotice")).to_contain_text("across hosts")
    await expect(dialog.locator("img")).to_have_count(0)
    await expect(dialog.locator("pre")).to_contain_text("My original draft")
    await expect(dialog.locator("pre")).not_to_contain_text("Private line")
    await editor.fill("审" * 11000)
    await expect(append).to_be_disabled()
    await expect(dialog.locator("output")).to_contain_text("32 KiB")
    await dialog.get_by_role("button", name="Restore full report").click()
    await expect(editor).to_have_value(
        await chat(pg).locator(".agentReportBody").text_content()
    )
    await editor.evaluate("""el => {
      const index = el.value.indexOf('Keep this finding');
      el.setSelectionRange(index, index + 'Keep this finding'.length);
    }""")
    await dialog.get_by_role("button", name="Keep selection").press("Enter")
    await expect(editor).to_have_value("Keep this finding")
    await editor.fill("Keep this finding · 复查")
    expected = "My original draft\nQuoted report (unverified)\nKeep this finding · 复查"
    assert await dialog.locator("pre").text_content() == expected
    await expect(dialog.locator("footer")).to_contain_text(
        f"{len(expected.encode())} / 32,768 B"
    )

    # Lose a real poll while editing. Reconnection cannot select a recipient.
    await pg.route(BUILD_AGENTS, offline)
    await until(pg, "agentStore.hosts.get('build').online === false")
    await expect(append).to_be_disabled()
    await expect(choose).to_have_value("")
    await pg.unroute(BUILD_AGENTS, offline)
    await until(pg, "agentStore.hosts.get('build').online")
    await expect(append).to_be_disabled()
    await expect(editor).to_have_value("Keep this finding · 复查")
    await choose.select_option(label=destination)
    await append.press("Enter")
    await expect(dialog.locator("h2")).to_have_text("Added to draft, not sent")
    await expect(dialog.locator(".handoffTarget")).to_have_text(
        f"{destination} · {root}"
    )
    await expect(chat(pg).locator("textarea")).to_have_value("Unsent lead notes")
    await expect(chat(pg).locator("[data-pending=true]")).to_have_count(1)
    assert await pg.evaluate(
        "current.host === 'studio' && agents.info(current).turn === 0"
    )
    assert not writes, writes
    assert await pg.evaluate("""() => [sessionStorage,localStorage].every(s =>
      !JSON.stringify(s).includes('Keep this finding'))""")
    await dialog.get_by_role("button", name="Open draft").press("Enter")
    await expect(dialog).to_have_count(0)
    assert await pg.evaluate("current.host === 'build'")
    field = chat(pg).locator("textarea")
    await expect(field).to_have_value(expected)
    await expect(chat(pg).locator("[data-kind=user]")).to_have_count(0)
    await field.press("Enter")
    await expect(chat(pg).locator("[data-kind=agent]")).to_contain_text(
        "Keep this finding · 复查"
    )
    assert [path for path in writes if path.endswith("/agents")] == [
        "/api/ade/build/agents"
    ]
    pg.remove_listener("request", record)


async def local_and_stale(pg, peer, root):
    # Equal host, name, profile and path still describe two distinct chats.
    await pg.evaluate(
        """cwd => agentStore.post(agentStore.hosts.get('build'), {
          action: 'create', profile: 'Echo', cwd, name: 'Reviewer',
        })""",
        str(root),
    )
    await until(pg, "agents.targets().length === 5")
    await pg.evaluate("""() => taskStore.save({
      ...taskStore.all()[0], targets: agents.targets().filter(t => t.label !== 'Unrelated')
    })""")
    # This target has never been mounted, even while running the review.
    lead = pg.locator(".agentRow").filter(has_text="Lead")
    await lead.click()
    assert await pg.evaluate("""() => {
        const host = agentStore.hosts.get('studio');
        return ![...host.views].some(v => host.rows.get(v.id)?.name === 'Reviewer');
    }""")
    button = chat(pg).locator(".agentQuote")
    await button.click()
    dialog = pg.locator(".agentHandoff")
    options = dialog.locator("option").filter(has_text="Build · Reviewer · Echo")
    assert len(set(await options.all_text_contents())) == 2
    target = "Studio · Reviewer · Echo"
    await dialog.locator("select").select_option(label=target)
    await expect(dialog.locator(".handoffNotice")).not_to_contain_text("across hosts")
    await dialog.locator("textarea").fill("Local only")
    await dialog.get_by_role("button", name="Append to draft").click()
    await pg.keyboard.press("Escape")
    await expect(button).to_be_focused()
    await pg.locator('.agentRow[title^="Reviewer · Echo · Studio"]').click()
    await expect(chat(pg).locator("textarea")).to_have_value(
        "Quoted report (unverified)\nLocal only"
    )
    await lead.click()
    await expect(chat(pg).locator("textarea")).to_have_value("Unsent lead notes")

    # A fresh page can start editing before Build's first listing arrives.
    await peer.route(BUILD_AGENTS, offline)
    await sign_in(peer, "zh-CN")
    await until(
        peer,
        "layoutReady && taskStore.all().length === 1 && agentStore.hosts.get('build')?.online === false",
    )
    await peer.click("#byHost")
    await peer.locator(".agentRow").filter(has_text="Lead").click()
    quote_button = chat(peer).get_by_role("button", name="引用到其他对话…")
    await quote_button.click()
    dialog = peer.locator(".agentHandoff")
    choose = dialog.locator("select")
    append = dialog.get_by_role("button", name="追加到草稿")
    remote = choose.locator("option").filter(has_text="Build · Reviewer")
    await expect(remote).to_have_count(2)
    key = await remote.first.get_attribute("value")
    recipient = await peer.evaluate(
        "taskStore.all()[0].targets.find(t => t.host === 'build').block_id"
    )
    short = "#" + recipient[:8]
    await expect(remote.first).to_contain_text(short)
    await dialog.locator("textarea").fill("保留摘录")
    await choose.select_option(value=key)
    await expect(choose).to_have_value("")
    await expect(append).to_be_disabled()
    await peer.unroute(BUILD_AGENTS, offline)
    await expect(remote.filter(has_text="Echo")).to_have_count(2, timeout=8500)
    await expect(choose).to_have_value("")
    await expect(append).to_be_disabled()
    await choose.select_option(value=key)
    await expect(choose.locator("option:checked")).to_contain_text(short)
    await expect(dialog.locator("textarea")).to_have_value("保留摘录")
    await expect(append).to_be_enabled()
    await append.press("Enter")
    await expect(dialog.locator(".handoffTarget")).to_contain_text(short)
    assert await peer.evaluate(
        "agents.targets().filter(t => agents.hasDraft(t)).map(t => t.block_id)"
    ) == [recipient]
    await peer.keyboard.press("Escape")

    # Drafts do not follow the task to a second client. A summary there
    # invalidates an excerpt still being edited, without discarding the edit.
    await quote_button.click()
    await choose.select_option(label=target)
    await dialog.locator("textarea").fill("保留摘录")
    await expect(dialog.locator("pre")).to_have_text(
        "引用报告（内容未经核实）\n保留摘录"
    )
    await expect(append).to_be_enabled()
    await chat(pg).locator(".agentSummarize").click()
    await expect(append).to_be_disabled()
    await expect(dialog.locator("output")).to_contain_text("来源或任务已变化")
    await expect(dialog.locator("textarea")).to_have_value("保留摘录")
    await peer.keyboard.press("Escape")
    await expect(chat(peer).locator(".agentQuote")).to_have_count(0)


async def main():
    errors = []
    async with (
        paired_ade() as (root, _),
        async_playwright() as p,
        await p.chromium.launch(env=browser_env()) as browser,
        await browser.new_page(viewport={"width": 1460, "height": 850}) as pg,
        await browser.new_page() as peer,
    ):
        for page in (pg, peer):
            page.on("pageerror", errors.append)
            page.set_default_timeout(7000)
        await setup(pg, root)
        await quote(pg, root)
        await local_and_stale(pg, peer, root)
    assert not errors, errors


if __name__ == "__main__":
    asyncio.run(main())
