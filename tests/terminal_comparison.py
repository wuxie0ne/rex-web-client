"""Compare renderer contracts offline. No Rex session receives the test bytes."""

import argparse
import asyncio
from pathlib import Path

from playwright.async_api import async_playwright

from tests.ui import browser_env

COMPARE = r"""async mode => {
  const ghost = mode === "ghostty";
  if (ghost) await GhosttyWeb.init();
  const TerminalClass = ghost ? GhosttyWeb.Terminal : Terminal;
  const t = new TerminalClass({
    cols: 40, rows: 6, disableStdin: true, allowProposedApi: true
  });
  if (mode === "graphemes")
    t.loadAddon(new UnicodeGraphemesAddon.UnicodeGraphemesAddon());
  t.open(document.body);
  const output = data => new Promise(done => t.write(data, done));
  const events = [];
  t.onData(data => events.push(data));
  async function query() {
    events.length = 0;
    await output("\x1b[6n");
    return events.length;
  }
  const lockedReplies = await query();
  t.options.disableStdin = false;
  const writableReplies = await query();
  events.length = 0;
  // The call used by bindTerminalKeys for Ctrl+V.
  t.input("\x16");
  const ctrlV = events.length === 1 && events[0] === "\x16";
  let byteTitle = false;
  t.onTitleChange(title => { byteTitle = title === "probe"; });
  await output(new TextEncoder().encode("\x1b]2;probe\x07"));
  const widths = {};
  for (const glyph of ["✅", "⌘", "\uf120", "\u{f04c5}", "中", "👩‍💻"]) {
    await output("\r" + glyph);
    widths[glyph] = t.buffer.active.cursorX;
  }
  // Rex writes X in column three, replacing C when the emoji spans two cells.
  await output("\x1b[2J\x1b[H✅C\x1b[3GX");
  const row = t.buffer.active.getLine(0).translateToString(true);
  const userInput = !!t._core?.coreService?.onUserInput;
  const osc = !!t.parser?.registerOscHandler;
  t.dispose();
  return {widths, row, lockedReplies, writableReplies, ctrlV, byteTitle, userInput, osc};
}"""


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ghostty", type=Path, help="Extracted ghostty-web package")
    parser.add_argument(
        "--graphemes", type=Path, help="Extracted xterm graphemes package"
    )
    args = parser.parse_args()
    variants = {"xterm": None}
    if args.graphemes:
        variants["graphemes"] = args.graphemes / "lib/addon-unicode-graphemes.js"
    if args.ghostty:
        variants["ghostty"] = args.ghostty / "dist/ghostty-web.umd.cjs"
    async with (
        async_playwright() as p,
        await p.chromium.launch(env=browser_env()) as browser,
    ):
        for name, script in variants.items():
            async with await browser.new_page() as page:
                if name != "ghostty":
                    await page.add_script_tag(
                        path="node_modules/@xterm/xterm/lib/xterm.js"
                    )
                if script:
                    await page.add_script_tag(path=script)
                print(name, await page.evaluate(COMPARE, name))


if __name__ == "__main__":
    asyncio.run(main())
