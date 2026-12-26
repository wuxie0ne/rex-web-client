import assert from "node:assert/strict";
import test from "node:test";
import { draftReference, joinPath, parentPath, relativePath, resolveFilePath, shellPath } from "./paths.ts";

test("resolve paths from the host folder, home or root", () => {
  assert.equal(resolveFilePath(".././a//b", "/repo/src"), "/repo/a/b");
  assert.equal(resolveFilePath("~/../src", "/repo", "/home/dev"), "/home/src");
  assert.equal(resolveFilePath("src", undefined), "~/src");
  assert.equal(resolveFilePath("/../../a"), "/a");
  assert.equal(joinPath(parentPath("/repo"), "other"), "/other");
  assert.equal(relativePath("/repo", "/repo"), ".");
});

test("draft references quote the path only and reject terminal controls", () => {
  assert.equal(draftReference("/repo", "/repo/-file", 4, 4), "@./-file#L4");
  assert.equal(draftReference("/repo/src", "/repo/a b", 4, 6), "@'../a b'#L4-L6");
  assert.equal(draftReference("/repo", "消息", 0, 6), "@消息");
  assert.equal(shellPath("a'b"), "'a'\\''b'");
  for (const control of ["\n", "\x1b", "\x9b"])
    assert.equal(draftReference("/repo", "a" + control + "b"), null);
});
