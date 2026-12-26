import assert from "node:assert/strict";
import test from "node:test";
import { fitsDownload } from "./download.ts";

test("downloads reserve both open streams and unreleased Blob URLs", () => {
  for (const [phone, limit] of [[true, 16 << 20], [false, 64 << 20]] as const) {
    const jobs = [{ file: null, total: limit }, { file: new Blob(), total: limit },
      { file: null, total: limit, done: true }];
    assert.equal(fitsDownload(limit, phone, 0, jobs), true);
    assert.equal(fitsDownload(limit, phone, 1, jobs), false);
    for (const bad of [-1, NaN, 0.5, limit + 1])
      assert.equal(fitsDownload(bad, phone, 0, []), false);
  }
});
