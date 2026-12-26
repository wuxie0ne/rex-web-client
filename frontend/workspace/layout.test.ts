import { test } from "node:test";
import assert from "node:assert/strict";
import { planSplit, tabLeaves, validLayout, type Layout } from "./layout.ts";
import { createWorkspaceModel, reorderTab } from "./model.ts";
import { agentTarget } from "./target.ts";

const split = (a: Layout, b: Layout): Layout => ({
  direction: "horizontal", ratio: "0.7", children: [a, b],
});

test("split plans preserve leaf identity and reject a fifth pane without changing either tab", () => {
  const a = { target: agentTarget("host", "a") };
  const b = { target: agentTarget("host", "b") };
  const tab = { layout: split(a, b) };
  const swap = planSplit({
    from: tab, tab, moving: a, anchor: b, side: "center", wholeTab: false, fromPanel: true,
  });
  assert.ok(swap?.layout);
  assert.equal(tabLeaves(swap.layout)[1], a);
  const large = split(tab.layout, split({}, {}));
  const extra = { target: agentTarget("host", "c") };
  const overflow = planSplit({
    tab: { layout: large }, moving: extra, anchor: a, side: "top", wholeTab: false, fromPanel: false,
  });
  assert.ok(overflow?.error);
  assert.equal(tabLeaves(large)[0], a);
  assert.ok(validLayout(large));
  assert.equal(validLayout(split(large, extra)), false);
  assert.equal(validLayout({ ...large, target: extra.target }), false);
});

test("moving a session partitions only its own host and repairs selection in both groups", () => {
  const model = createWorkspaceModel(() => {});
  const target = agentTarget("one", "id");
  const other = { target: agentTarget("two", "id") };
  const keep = split(other, {});
  const group = model.restore({
    workspaces: [
      { tabs: [{ layout: split(keep, { target }) }, { id: "whole", layout: { target } }] },
      { name: "dst", tabs: [{ layout: {} }] },
    ], current: 1,
  }, true);
  assert.ok(group);
  const whole = model.unassigned.tabs[1];
  model.transfer(target, group);
  assert.deepEqual(model.unassigned.selected.layout, keep);
  assert.equal(group.selected.layout.target, target);
  assert.equal(group.tabs[1], whole);
  assert.ok(reorderTab(group.tabs, whole, 0));
  assert.equal(model.snapshot(group, group.selected).workspaces[1].selected, 1);
  assert.equal(model.workspaceOf(other.target), model.unassigned);
});

test("legacy cache prefers selected copy and rejects malformed trees", () => {
  const model = createWorkspaceModel(() => {});
  const duplicate = { target: agentTarget("one", "id") };
  const layout = split(structuredClone(duplicate), { target: agentTarget("one", "other") });
  const group = model.restore({
    tabs: [
      { layout: duplicate },
      { name: "selected", layout },
      { layout: [] },
      { layout: { active: "false" } },
    ], selected: 1,
  }, false);
  assert.equal(group?.tabs.length, 1);
  assert.equal(group?.selected.name, "selected");
  assert.deepEqual(group?.selected.layout, layout);
});
