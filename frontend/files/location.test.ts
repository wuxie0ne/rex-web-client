import assert from "node:assert/strict";
import test from "node:test";
import { workingFile, workingRange } from "./location.ts";

const location = { host: "dev", path: "/repo/main", text: "one\ntwo\nthree", start: 1, end: 3 };

test("reverse lookup stays on the originating host and exact worktree path", () => {
  const items = [{ path: "src/main" }, { path: "main" }];
  assert.equal(workingFile(location, "dev", "/repo", items), items[1]);
  assert.equal(workingFile(location, "test", "/repo", items), undefined);
  assert.equal(workingFile(location, "dev", "/repo2", items), undefined);
});

test("quote only verified, contiguous working lines even across a deletion", () => {
  const rows = new Set([1, 2, 3]);
  assert.deepEqual(workingRange(location, "one\r\ntwo\r\nthree", rows), { start: 1, end: 3 });
  assert.equal(workingRange(location, null, rows), undefined);
  assert.equal(workingRange(location, "one\nchanged\nthree", rows), undefined);
  assert.equal(workingRange(location, location.text, new Set([1, 3, 4])), undefined);
});
