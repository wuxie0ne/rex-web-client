// Single-file unified diffs from the host. Headers, omitted context and Git's
// "\ No newline" markers have no file coordinates. Count both sides so a row
// that looks like a file header can still be source code inside a hunk.
function patchLines(lines) {
  let left, right, oldCount = 0, newCount = 0;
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
