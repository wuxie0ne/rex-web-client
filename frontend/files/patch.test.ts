import assert from "node:assert/strict";
import test from "node:test";
import { resourcePatch, reviewPatch } from "./patch.ts";

test("hunk counts distinguish source text from metadata, including zero-length ranges", () => {
  const marker = "\\ No newline at end of file";
  const rows = reviewPatch([
    "--- old", "+++ new", "@@ -4,2 +5,2 @@", " same", "--- old", marker,
    "+++ new", "+extra", "@@ -12,0 +14 @@", "+tail", "",
  ].join("\n"));
  assert.deepEqual(rows, [
    { kind: "hunk", raw: "@@ -4,2 +5,2 @@", start: 5, count: 2 },
    { kind: "", raw: " same", before: 4, after: 5 },
    { kind: "del", raw: "--- old", before: 5 },
    { kind: "", raw: marker },
    { kind: "add", raw: "+++ new", after: 6 },
    { kind: "", raw: "+extra" },
    { kind: "hunk", raw: "@@ -12,0 +14 @@", start: 14, count: 1 },
    { kind: "add", raw: "+tail", after: 14 },
  ]);
});

test("only paired edits highlight changed text, keeping surrogate pairs whole", () => {
  const rows = reviewPatch("@@ -1,2 +1,2 @@\n-a😀b\n-old\n+a😄b\n+new\n");
  assert.deepEqual(rows.map(row => "highlight" in row ? row.highlight : null),
    [null, [2, 4], null, [2, 4], null]);
  const unequal = reviewPatch("@@ -1 +1,2 @@\n-a1\n+a2\n+a3");
  assert.ok(unequal.every(row => !("highlight" in row)));
});

test("long references fall back to complete text while interactive patches bound DOM work", () => {
  const text = "index ...\n@@ -0,0 +1,4000 @@\n" + "+a\n".repeat(4000);
  assert.equal(resourcePatch(text, false), null);
  const patch = resourcePatch(text, true);
  assert.equal(patch?.rows[0].kind, "hunk");
  assert.equal(patch?.rows.length, 4000);
  assert.equal(patch?.truncated, true);
  assert.equal(resourcePatch("old mode 100644", true)?.rows[0].raw, "old mode 100644");
});
