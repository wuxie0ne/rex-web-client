// Wrapped-line-aware xterm path link provider. Normal clicks stay reserved
// for terminal apps and selection; Ctrl/Cmd + click opens the file in the
// right-side context inspector.
window.bindTerminalLinks = (term, getTarget, getScreen) => {
  if (!term?.registerLinkProvider) return;
  const pathRe =
    /(?:^|[\s"'`(\[{])((?:\/|\.\.?\/|[A-Za-z0-9._-]+\/)[A-Za-z0-9._/@-]+\.[A-Za-z0-9]+(?::\d+(?::\d+)?)?)/g;
  term.registerLinkProvider({
    provideLinks(y, callback) {
      const buffer = term.buffer.active;
      let startRow = y - 1;
      if (!buffer.getLine(startRow)) return callback(undefined);
      while (startRow > 0 && buffer.getLine(startRow)?.isWrapped) startRow--;
      let endRow = startRow;
      while (buffer.getLine(endRow + 1)?.isWrapped) endRow++;
      const rows = [];
      let full = "";
      for (let r = startRow; r <= endRow; r++) {
        const line = buffer.getLine(r);
        const seg = line ? line.translateToString(r === endRow) : "";
        rows.push({ row: r + 1, start: full.length, len: seg.length });
        full += seg;
      }
      const toPoint = (offset) => {
        for (const seg of rows) {
          if (offset < seg.start + seg.len)
            return { x: offset - seg.start + 1, y: seg.row };
        }
        const last = rows.at(-1);
        return { x: last.len + 1, y: last.row };
      };
      const links = [];
      pathRe.lastIndex = 0;
      let m;
      while ((m = pathRe.exec(full)) !== null) {
        const raw = m[1];
        const offset = m.index + m[0].length - raw.length;
        const endOffset = offset + raw.length;
        const before = full.slice(Math.max(0, offset - 8), offset);
        if (/https?:\/\/$|file:\/\/$/i.test(before)) continue;
        const startPt = toPoint(offset);
        const endPt = toPoint(endOffset - 1);
        if (y < startPt.y || y > endPt.y) continue;
        links.push({
          range: {
            start: startPt,
            end: { x: endPt.x + 1, y: endPt.y },
          },
          text: raw,
          hover() {
            const screen = getScreen();
            if (screen) screen.title = tr("Ctrl/⌘ + 点击打开文件");
          },
          leave() {
            const screen = getScreen();
            if (screen) screen.title = "";
          },
          activate(event, linkText) {
            if (!small.matches && !(event.ctrlKey || event.metaKey)) return;
            const target = getTarget();
            if (!target) return;
            const match = linkText.match(/^(.+?)(?::(\d+)(?::\d+)?)?$/);
            if (!match) return;
            let filePath = match[1];
            const lineNum = match[2] ? Number(match[2]) : undefined;
            if (!filePath.startsWith("/")) {
              const cwd = workInfo(target)?.cwd;
              if (!cwd) return;
              const parts = cwd.split("/").filter(Boolean);
              for (const seg of filePath.split("/")) {
                if (!seg || seg === ".") continue;
                if (seg === "..") parts.pop();
                else parts.push(seg);
              }
              filePath = "/" + parts.join("/");
            }
            window.openFileAt?.(target.host, filePath, lineNum);
          },
        });
      }
      callback(links.length ? links : undefined);
    },
  });
};
