type PatchRow =
  | { raw: string; kind: "hunk"; start: number; count: number }
  | { raw: string; kind: ""; before?: number; after?: number }
  | { raw: string; kind: "del"; before: number; highlight?: [number, number] }
  | { raw: string; kind: "add"; after: number; highlight?: [number, number] };

function splitPatch(text: string): string[] {
  const lines = text.split("\n");
  if (lines.at(-1) === "") lines.pop();
  return lines;
}

// Single-file unified diffs from the host. Headers, omitted context and Git's
// "\ No newline" markers have no file coordinates. Count both sides so a row
// that looks like a file header can still be source code inside a hunk.
function patchLines(lines: string[]): PatchRow[] {
  let left = 0, right = 0, oldCount = 0, newCount = 0;
  return lines.map((raw) => {
    const header = raw.match(/^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@/);
    if (header) {
      left = Number(header[1]);
      oldCount = Number(header[2] ?? 1);
      right = Number(header[3]);
      newCount = Number(header[4] ?? 1);
      return { raw, kind: "hunk", start: right, count: newCount };
    }
    if (oldCount > 0 && raw[0] === "-") {
      oldCount--;
      return { raw, kind: "del", before: left++ };
    }
    if (newCount > 0 && raw[0] === "+") {
      newCount--;
      return { raw, kind: "add", after: right++ };
    }
    if (oldCount > 0 && newCount > 0 && raw[0] === " ") {
      oldCount--;
      newCount--;
      return { raw, kind: "", before: left++, after: right++ };
    }
    return { raw, kind: "" };
  });
}

// Exclude the +/- marker from the comparison and never split a surrogate pair
// across text nodes. Whole-line additions and deletions already have a color.
function highlightPair(left: PatchRow, right: PatchRow) {
  if (left.kind !== "del" || right.kind !== "add") return;
  const a = left.raw, b = right.raw;
  const min = Math.min(a.length, b.length);
  let start = 1, suffix = 0;
  while (start < min && a[start] === b[start]) start++;
  if (start > 1 && /[\ud800-\udbff]/.test(a[start - 1])) start--;
  while (suffix < min - start && a.at(-1 - suffix) === b.at(-1 - suffix)) suffix++;
  if (suffix && /[\udc00-\udfff]/.test(a[a.length - suffix])) suffix--;
  if (start === 1 && !suffix) return;
  if (a.length - suffix > start) left.highlight = [start, a.length - suffix];
  if (b.length - suffix > start) right.highlight = [start, b.length - suffix];
}

export function reviewPatch(text: string) {
  let inHunk = false;
  const rows = patchLines(splitPatch(text)).filter(({ kind, raw }) => {
    if (kind === "hunk") inHunk = true;
    return inHunk || !/^(?:diff --git |index |--- |\+\+\+ |new file |deleted file )/.test(raw);
  });
  // Pair only adjacent, equally sized blocks of deletions and additions.
  for (let i = 0; i < rows.length; ) {
    if (rows[i].kind !== "del") {
      i++;
      continue;
    }
    let d = i;
    while (rows[d]?.kind === "del") d++;
    let a = d;
    while (rows[a]?.kind === "add") a++;
    if (d - i === a - d)
      for (let k = 0; k < d - i; k++) highlightPair(rows[i + k], rows[d + k]);
    i = a;
  }
  return rows;
}

export function resourcePatch(text: string, interactive: boolean) {
  const lines = splitPatch(text);
  // Reference fingerprints need the entire response. Use a single text node
  // for long references, and bound the number of rows in interactive panes.
  const limit = 4000;
  if (!interactive && lines.length > limit) return null;
  const start = interactive ? Math.max(0, lines.findIndex((line) => line.startsWith("@@ "))) : 0;
  return {
    rows: patchLines(lines.slice(start, start + limit)),
    truncated: lines.length - start > limit,
  };
}
