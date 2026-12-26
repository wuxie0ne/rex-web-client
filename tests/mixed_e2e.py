"""One workspace with a disposable official Rex server and an independent host."""

import asyncio
import tempfile
from pathlib import Path

from playwright.async_api import async_playwright, expect

from machines import Machines
from tests.ade_fixture import host_at
from tests.ade_host_e2e import command
from tests.hc_fixture import isolated_hc
from tests.isolated import daemon, workspace
from tests.ui import browser_env, part, ready, session_button, sign_in, until


async def start(pg, host):
    await pg.locator(f"#hosts > [data-host={host}] h3 button").click()
    await until(
        pg,
        """host => current?.host === host && term?.engine === 'ghostty' &&
        !term.options.disableStdin && active.reusable()""",
        host,
    )
    return await pg.evaluate("current.session_id")


async def exercise(pg, root):
    errors = []
    pg.on("pageerror", errors.append)
    pg.set_default_timeout(8500)
    await sign_in(pg, "en")
    await expect(pg.locator("#hosts h3 .online")).to_have_count(2)
    await expect(pg.locator("#agents .agentAdd")).to_be_enabled()
    await pg.click("#machineOpen")
    await expect(pg.locator("#addMachine")).to_be_visible()
    await expect(pg.locator("#adeHostHint")).to_be_visible()
    await pg.click("#machineClose")
    rex = await start(pg, "local")
    await command(pg, "export WORKER=rex")
    await pg.click("#splitX")
    ade = await start(pg, "agents")
    assert ade.startswith("term:") and not rex.startswith("term:")
    await expect(part(pg, "hidePane")).to_be_visible()
    marker = root / "choice"
    await command(pg, f'export WORKER=studio; printf "%s" "$WORKER" >{marker}')
    async with asyncio.timeout(5):
        while not marker.exists() or marker.read_text() != "studio":
            await asyncio.sleep(0.02)
    await pg.click("#overviewOpen")
    await expect(pg.locator("#overviewGrid")).to_contain_text("herdr-core")
    await expect(pg.locator("#overviewGrid")).to_contain_text("API 31")
    await pg.click("#terminalHome")
    # A single synchronous click must work on both transports even when
    # neither socket can send. A local lock never queues a blocked key.
    assert await pg.evaluate("""() => {
        const streams = [...panels].map(p => p.socket);
        const frames = [];
        const toggle = document.getElementById("terminalInputToggle");
        try {
            for (const ws of streams) ws.send = () => frames.push(1);
            for (const locked of [true, false, true]) {
                toggle.click();
                if (![...panels].every(p => p.term.options.disableStdin === locked))
                    return false;
                if (locked) term.input("x");
            }
            return !frames.length;
        } finally {
            for (const ws of streams) delete ws.send;
        }
    }""")
    await pg.reload()
    await ready(pg, ade, True)
    await until(
        pg,
        """() => panels.size === 2 &&
        [...panels].every(p => p.reusable() && p.term?.options.disableStdin)""",
    )
    await part(pg, "closePane").click()
    await pg.locator(".confirmation .danger").click()
    await expect(session_button(pg, ade, "agents")).to_have_count(0)
    await ready(pg, rex, True)
    await expect(part(pg, "hidePane")).to_be_hidden()
    await pg.click("#terminalInputToggle")
    await ready(pg, rex, False)
    await command(pg, f'printf "%s" "$WORKER" >>{marker}')
    async with asyncio.timeout(5):
        while marker.read_text() != "studiorex":
            await asyncio.sleep(0.02)
    await part(pg, "closePane").click()
    await expect(session_button(pg, rex)).to_be_visible()
    await expect(pg.locator("#agents .agentAdd")).to_be_enabled()
    assert not errors, errors


async def main():
    with tempfile.TemporaryDirectory(prefix="ade-mixed-", dir="/tmp") as tmp:
        root = Path(tmp)
        async with (
            daemon(root / "rex") as rex,
            isolated_hc() as hc,
            host_at(root / "studio", hc) as socket,
        ):
            # "agents" is also an existing control ID. Never let a host name
            # redirect a sidebar refresh or a command to the wrong element.
            registry = Machines(
                {
                    "local_socket": rex,
                    "labels": {"local": "Rex lab"},
                    "ade_hosts": {"agents": {"socket": str(socket), "label": "Studio"}},
                },
                root / "machines.json",
            )
            async with (
                workspace(registry),
                async_playwright() as p,
                await p.chromium.launch(env=browser_env()) as browser,
                await browser.new_page(viewport={"width": 1440, "height": 900}) as pg,
            ):
                await exercise(pg, root)


if __name__ == "__main__":
    asyncio.run(main())
