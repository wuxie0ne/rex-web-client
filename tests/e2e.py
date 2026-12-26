"""Verify output continuity and read-only restoration on a private Rex daemon."""

import asyncio
import secrets

from probe import cli
from tests.isolated import display_workspace
from tests.ui import select_session, sign_in, until


async def main():
    async with display_workspace() as (browser, _, path):
        sid = cli(
            path,
            "new",
            "sequence-" + secrets.token_hex(5),
            "--shell=none",
            "--",
            "sh",
            "-c",
            "stty -echo; read start; for n in 0 1 2 3 4 5 6 7 8 9; do printf %s $n; sleep .15; done; exec cat",
        )
        try:
            page = await browser.new_page()
            await sign_in(page, "en")
            await select_session(page, sid, host="C")
            await page.keyboard.press("Enter")
            await until(
                page,
                "term.buffer.active.getLine(0).translateToString(true).startsWith('012')",
            )
            await page.click("#terminalInputToggle")
            await page.reload()
            await until(
                page,
                "term && term.options.disableStdin && term.buffer.active.getLine(0).translateToString(true)==='0123456789'",
            )
            print("Numbered stream across reload and read-only restore OK")
        finally:
            cli(path, "kill", sid)


if __name__ == "__main__":
    asyncio.run(main())
