import assert from "node:assert/strict";
import test from "node:test";
import { matchesComparison, readPatchReference } from "./comparison.ts";

test("working references can learn a base but a pinned reference cannot drift", () => {
  const base = "a".repeat(40), head = "b".repeat(40);
  const source = { path: "/repo", file: "app.py" };
  const legacy = { repo: true, root: source.path, file: source.file, diff: "+ok", truncated: false };
  const patch = { ...legacy, base };
  assert.equal(readPatchReference(source, legacy), "unsupported");
  assert.deepEqual(readPatchReference(source, patch), { base, text: "+ok", partial: false });
  for (const update of [{ base: head }, { head }, { root: "/" }, { file: "other.py" },
    { repo: false }, { truncated: 1 }, { diff: null }])
    assert.equal(readPatchReference({ ...source, base }, { ...patch, ...update }), "changed");
  assert.equal(readPatchReference({ ...source, base, head }, patch), "changed");
  assert.equal(readPatchReference(source, { ...patch, diff: "x".repeat(262145) }), "large");
  const list = { repo: true, root: source.path, base, head, truncated: false };
  for (const path of [source.file, ".git/info", "../x", "/etc", ""])
    assert.equal(matchesComparison({ ...list, items: [{ path, status: "M" }] },
      { ...source, base, head }), path === source.file);
});
