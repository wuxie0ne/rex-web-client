import { test } from "node:test";
import assert from "node:assert/strict";
import { nextTransfers, UploadWindow } from "./upload.ts";

test("a reduced window drains outstanding chunks in order and resumes at the same offset", () => {
  const chunk = 262144;
  const state = new UploadWindow(5 * chunk + 13);
  assert.equal(state.available(false), 0);
  state.acknowledge(0);
  for (let i = 0; i < 4; i++) state.sent += state.available(false);
  assert.equal(state.sent, 4 * chunk);
  assert.equal(state.available(false), 0);
  assert.throws(() => state.acknowledge(2 * chunk));
  for (let i = 1; i <= 4; i++) {
    assert.equal(state.available(true), 0);
    state.acknowledge(i * chunk);
  }
  state.sent += state.available(true);
  assert.equal(state.available(true), 0);
  assert.equal(state.available(false), 13);
  state.sent += 13;
  state.acknowledge(5 * chunk);
  state.acknowledge(state.size);
  assert.throws(() => state.acknowledge(state.size));
});

test("empty uploads commit once and unsent bytes cannot be acknowledged", () => {
  const empty = new UploadWindow(0);
  assert.equal(empty.acknowledge(0), 0);
  assert.throws(() => empty.acknowledge(0));
  const state = new UploadWindow(1);
  state.acknowledge(0);
  assert.throws(() => state.acknowledge(1));
});

test("a congested host does not block other hosts or allow conflicting writes", () => {
  const a = { host: "a", path: "/a", file: new Blob(), running: true };
  const jobs = [a, { ...a, running: false }, { ...a, running: false, path: "/b" },
    { ...a, running: false, host: "b" }];
  assert.deepEqual(nextTransfers(jobs, id => id === "a"), [jobs[3]]);
  assert.deepEqual(nextTransfers(jobs, () => false), jobs.slice(2));
});

test("gateway copies reserve both links and leave unrelated hosts available", () => {
  const copy = { host: "b", path: "/x", file: null, running: true,
    source: { host: "a", path: "/x", size: 4 } };
  const write = { host: "a", path: "/x", file: new Blob() };
  const other = { ...write, path: "/y" };
  const read = { host: "b", path: "/x", file: null };
  const free = { ...write, host: "c" };
  const jobs = [copy, write, other, read, free];
  assert.deepEqual(nextTransfers(jobs, id => id === "a"), [free]);
  assert.deepEqual(nextTransfers(jobs, () => false), [other, free]);
});
