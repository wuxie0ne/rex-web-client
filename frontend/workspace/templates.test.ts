import test from "node:test";
import assert from "node:assert/strict";
import type { Layout, Tab } from "./layout.ts";
import { agentTarget, type Target } from "./target.ts";
import { captureTemplate, launchedWorkspace, templateTab, validSlots, validTemplate, workspaceReceipt } from "./templates.ts";

function terminal(id: string): Target {
  return { host: "studio", block_id: id, session_id: "term:" + id };
}

const split = (a: Layout, b: Layout): Layout =>
  ({ direction: "vertical", ratio: "0.7", children: [a, b] });

test("capture skips conversations and empty tabs, preserving nested splits and the pinned range", () => {
  const shell = { target: { ...terminal("source"), command: "never replay" }, active: true };
  const agent = { target: agentTarget("host", "secret") };
  const view = { kind: "changes", path: "/repo", base: "a".repeat(40), head: "b".repeat(40) } as const;
  const changes = { target: { ...terminal("c"), session_id: "view:c", view } };
  const tab = { name: "Check", layout: split(split(agent, shell), split(changes, { target: terminal("second") })) };
  const snapshot = captureTemplate([{layout: {}}, {layout: agent}, {layout: shell}, tab], tab, () => "/repo");
  assert.equal(snapshot.selected, 1);
  assert.equal(snapshot.tabs.length, 2);
  assert.ok(validTemplate(snapshot));
  assert.doesNotMatch(JSON.stringify(snapshot), /secret|source|never replay|session_id/);
  const a = terminal("a"), b = terminal("b");
  const restored = templateTab(snapshot.tabs[1], [a, changes.target, b]);
  assert.deepEqual(restored.layout, split({target: a, active: true},
    split({target: changes.target, active: false}, {target: b, active: false})));
  assert.equal(restored.name, tab.name);
  assert.deepEqual(snapshot.tabs[1].slots[1].view, view);
});

test("reject invalid plans before any shell is created", () => {
  const first = {host: "studio", cwd: "/repo"};
  const second = {...first, parent: 0, split: "vertical", ratio: "1"};
  assert.ok(validSlots([first, second]));
  assert.equal(validSlots([first, ...Array(4).fill(second)]), false);
  for (const extra of [{ratio: 2}, {parent: 1}, {parent: -1}, {split: "diagonal"},
    {cwd: "relative"}, {view: {kind: "preview", path: "/"}}])
    assert.equal(validSlots([first, {...second, ...extra}]), false);
});

test("return uses original workspace, tab and pane identities even for matching labels and directories", () => {
  const tab: Tab = { id: "tab", layout: {target: terminal("a")} };
  const group = { id: "workspace", name: "Build", tabs: [tab], selected: tab, members: [] };
  const receipt = workspaceReceipt(group);
  assert.equal(launchedWorkspace([{...group, id: "other"}], receipt), undefined);
  assert.equal(launchedWorkspace([group], receipt), group);
  tab.layout = {target: terminal("different")};
  assert.equal(launchedWorkspace([group], receipt), undefined);
});
