import { test } from "node:test";
import assert from "node:assert/strict";
import { agentTarget } from "../workspace/target.ts";
import { createTaskState, summarizeChecks } from "./tasks.ts";

const writer = agentTarget("studio", "a");
const reviewer = agentTarget("studio", "b");
const remote = agentTarget("build", "a");
const task = { id: "t", version: 2, targets: [writer, reviewer, remote] };
const launch = { host: writer.host, cwd: "/work", base: "initial", target: writer, state: "ready" };
const check = {
  task_id: task.id, order: 1, name: "Tests", source: writer, cwd: "/work", state: "failed",
  target: { host: writer.host, session_id: "term:c", block_id: "c" },
};

test("a late save or snapshot cannot undo newer task membership", () => {
  const state = createTaskState();
  const older = { ...task, version: 1, targets: [] };
  state.apply({ revision: 1, tasks: { t: task } });
  assert.equal(state.accept(older), false);
  assert.equal(state.find(writer), task);
  const archived = { ...task, version: 3, archived: true };
  assert.equal(state.accept(archived), true);
  state.apply({ revision: 2, tasks: { t: task } });
  assert.equal(state.get(task.id), archived);
  assert.equal(state.find(writer), undefined);
  assert.equal(state.apply({ revision: 1, tasks: {} }), undefined);
  state.clear();
  assert.equal(state.revision, -1);
  assert.deepEqual(state.all(), []);
});

test("a shared baseline must be unique, local and still owned by the task", () => {
  const state = createTaskState();
  state.accept({ ...task, launches: [launch] });
  assert.equal(state.checkout(reviewer, "/work"), launch);
  assert.equal(state.checkout(reviewer), undefined);
  assert.equal(state.checkout(remote, "/work"), undefined);
  state.accept({ ...task, version: 3, launches: [launch, { ...launch, target: undefined }] });
  assert.equal(state.checkout(writer), launch);
  assert.equal(state.checkout(reviewer, "/work"), undefined);
  state.accept({ ...task, version: 4, targets: [reviewer], launches: [launch] });
  assert.equal(state.checkout(reviewer, "/work"), undefined);
});

test("check index repaints changed hosts and keeps closed runs in history", () => {
  const state = createTaskState();
  const snapshot = { revision: 1, tasks: {}, checks: { check } };
  assert.deepEqual(state.apply(snapshot), new Set(["studio"]));
  assert.equal(state.checkFor(check.target), check);
  assert.deepEqual(state.apply({ ...snapshot, revision: 2 }), new Set());
  const newer = { ...check, order: 2, state: "passed", closed: true };
  const closed = { ...check, closed: true };
  assert.deepEqual(state.apply({ ...snapshot, revision: 3, checks: { closed, newer } }), new Set(["studio"]));
  assert.equal(state.checkFor(check.target), undefined);
  const summary = summarizeChecks(state.checks(task.id));
  assert.deepEqual(summary.latest, [newer]);
  assert.deepEqual(summary.older, [closed]);
  assert.equal(summary.alert, undefined);
});

test("review alerts stay scoped to requester and exact range", () => {
  const review = { source: "/work", base: "a", head: "b" };
  const failed = { ...check, review };
  const active = { ...failed, state: "running", review: { ...review, head: "c" } };
  const acknowledged = { ...failed, acknowledged: true, source: reviewer };
  const summary = summarizeChecks([active, acknowledged, failed]);
  assert.equal(summary.running, true);
  assert.deepEqual(summary.alerts, [failed]);
  assert.equal(summary.older.length, 0);
});
