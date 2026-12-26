"""Copy two identical-looking line pairs before and after Ghostty reattaches."""

import asyncio
import sys
import uuid

from playwright.async_api import async_playwright

from ade.endpoint import Endpoint
from tests.ade_fixture import ade_registry, host_at
from tests.hc_client import HcClient
from tests.hc_fixture import isolated_hc
from tests.isolated import workspace
from tests.ui import browser_env, ready, select_session, sign_in, until

PROGRAM = r"""
import os, tty
tty.setraw(0)
os.write(1, b'READY')
while data := os.read(0, 1024):
    with open('keys', 'ab') as keys:
        keys.write(data)
    if data == b'w':
        cols = os.get_terminal_size(0).columns
        base = b'a' * cols
        # The third sample needs both the column-edge space and a wide glyph.
        rows = [base + b'END', base, b'END', base[:-1] + ' 中文'.encode(), b'DONE']
        os.write(1, b'\x1b[H\x1b[2J' + b'\r\n'.join(rows))
"""


async def selections(pg):
    await until(
        pg,
        """() => {
        const b = term.buffer.active;
        return b.getLine(b.baseY + 6)?.translateToString(true) === 'DONE';
    }""",
    )
    x, y, w, h = await pg.evaluate("""() => {
        window.copied = [];
        Object.defineProperty(navigator, "clipboard", {
            value: { writeText: async text => copied.push(text) }, configurable: true
        });
        const rect = term.grid.querySelector("canvas").getBoundingClientRect();
        const m = term.renderer.getMetrics();
        return [rect.left, rect.top, m.width, m.height];
    }""")
    for i in (0, 2, 4):
        await pg.mouse.move(x + 0.1 * w, y + (i + 0.5) * h)
        await pg.mouse.down()
        await pg.mouse.move(x + 18 * w, y + (i + 1.5) * h, steps=5)
        await pg.mouse.up()
        await pg.keyboard.press("Meta+c")
    return await pg.evaluate("copied")


async def main():
    errors = []
    async with (
        isolated_hc() as core,
        HcClient(core) as hc,
        host_at(root := core.parent / "web", core, {}) as socket,
        workspace(ade_registry(root, socket)),
        async_playwright() as p,
        await p.chromium.launch(env=browser_env()) as browser,
        await browser.new_page(viewport={"width": 1440, "height": 900}) as pg,
    ):
        pg.on("pageerror", errors.append)
        row = await Endpoint.from_config({"socket": str(socket)}).request(
            "terminals",
            {
                "action": "create",
                "key": str(uuid.uuid4()),
                "argv": [sys.executable, "-I", "-c", PROGRAM],
                "cwd": str(root),
            },
        )
        sid = "term:" + row["id"]
        await sign_in(pg, "en")
        await select_session(pg, sid, host="studio")
        await until(
            pg,
            """active.owner === 'self' && term.cols > 80 &&
            term.cols === term.proposeDimensions().cols""",
        )
        cols = await pg.evaluate("term.cols")
        base = "a" * cols
        expected = [base + "END", base + "\nEND", base[:-1] + " 中文"]
        await pg.keyboard.press("w")
        assert await selections(pg) == expected
        await pg.click("#terminalInputToggle")
        await pg.reload()
        await ready(pg, sid, True)
        replay = await selections(pg)
        assert await pg.evaluate("term.options.disableStdin && term.cols") == cols
        if "size_control" in hc.features:
            assert replay == expected
        else:
            # 0.1.23 turns both line pairs into hard breaks on repaint. A
            # width heuristic would corrupt the intentional newline too.
            assert replay[1] == expected[1]
            assert replay[0].replace("\n", "") == expected[0]
        assert (root / "keys").read_bytes() == b"w"
        assert not errors, errors
        print("Reattached selection preserved soft wraps:", replay == expected)


if __name__ == "__main__":
    asyncio.run(main())
