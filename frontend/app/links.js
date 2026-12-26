import { openFileAt } from "./files.js";
import { tr } from "./i18n.js";
import { terminalDirectory } from "./sessions.js";
import { active, page, small } from "./workspace.js";

let bindTerminalLinks;

export function initLinks() {
  // Wrapped-line-aware terminal path link provider. Normal clicks stay reserved
  // for terminal apps and selection; Ctrl/Cmd + click opens the file in the
  // right-side context inspector.
  bindTerminalLinks = (term, getTarget, getScreen) => {
    if (!term?.registerPathProvider) return;
    const pathRe =
      /(?:^|[\s"'`(\[{])((?:\/|\.\.?\/|[\p{L}\p{N}._-]+\/)[\p{L}\p{M}\p{N}._/@+-]+\.[\p{L}\p{N}]+(?::\d+(?::\d+)?)?)/gu;
    term.registerPathProvider({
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
          rows.push({ row: r, start: full.length, len: seg.length });
          full += seg;
        }
        // Link offsets are UTF-16 units, path ranges are inclusive cell
        // coordinates. A wide glyph can occupy two cells and combined text
        // can share one. Only walk the cells for actual link boundaries.
        const toPoint = (offset, last = false) => {
          const seg = rows.find(
            (row) => offset >= row.start && offset < row.start + row.len,
          );
          if (!seg) return;
          const line = buffer.getLine(seg.row);
          let pos = seg.start;
          for (let x = 0; x < line.length; x++) {
            const cell = line.getCell(x);
            const width = cell.getWidth();
            if (!width) continue;
            pos += cell.getChars().length || 1;
            if (offset < pos)
              return { x: x + (last ? width : 1), y: seg.row + 1 };
          }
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
          const endPt = toPoint(endOffset - 1, true);
          if (!startPt || !endPt) continue;
          if (y < startPt.y || y > endPt.y) continue;
          links.push({
            range: {
              start: startPt,
              end: endPt,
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
            async activate(event, linkText) {
              if (!small.matches && !(event.ctrlKey || event.metaKey)) return;
              const target = getTarget();
              if (!target) return;
              const match = linkText.match(/^(.+?)(?::(\d+)(?::\d+)?)?$/);
              if (!match) return;
              let filePath = match[1];
              const lineNum = match[2] ? Number(match[2]) : undefined;
              if (!filePath.startsWith("/")) {
                const pane = active;
                if (pane?.target !== target) return;
                const generation = pane.generation;
                let cwd;
                try {
                  cwd = await terminalDirectory(
                    target,
                    AbortSignal.timeout(5000),
                  );
                } catch {
                  if (pane === active && getTarget() === target)
                    pane.notice(tr("无法获取当前目录"), "error", 3000);
                  return;
                }
                if (
                  getTarget() !== target ||
                  pane !== active ||
                  generation !== pane.generation ||
                  page !== "panes"
                )
                  return;
                const parts = cwd.split("/").filter(Boolean);
                for (const seg of filePath.split("/")) {
                  if (!seg || seg === ".") continue;
                  if (seg === "..") parts.pop();
                  else parts.push(seg);
                }
                filePath = "/" + parts.join("/");
              }
              openFileAt?.(target.host, filePath, lineNum);
            },
          });
        }
        callback(links.length ? links : undefined);
      },
    });
  };
}

export { bindTerminalLinks };
