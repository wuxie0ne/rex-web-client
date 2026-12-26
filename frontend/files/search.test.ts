import assert from "node:assert/strict";
import test from "node:test";
import { createFileSearch } from "./search.ts";

test("search ranks names first, widens after deletion and preserves literal colons", () => {
  const find = createFileSearch("/repo", [
    "token/work", "src/auth/token.py", "token-test.py", "token", "消息:12", "café",
  ]);
  assert.deepEqual(find("token").rows.map(row => row.path),
    ["token", "src/auth/token.py", "token-test.py", "token/work"]);
  assert.equal(find("token-").count, 1);
  assert.equal(find("token").count, 4);
  assert.equal(find("消息:12").line, undefined);
  assert.equal(find("./CAFE\u0301").count, 1);
  assert.equal(find("/repo2/token").count, 0);
  const result = find("/repo/auth/token:42");
  assert.equal(result.line, 42);
  assert.deepEqual(result.rows.map(row => row.path), ["src/auth/token.py"]);
});

test("only visible results are capped when refining a query", () => {
  const find = createFileSearch("/", Array.from({ length: 100 }, (_, i) => "file" + i));
  const all = find("file");
  assert.equal(all.rows.length, 50);
  assert.equal(all.count, 100);
  assert.equal(find("file99").rows[0].name, "file99");
});
