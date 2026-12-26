import { test } from "node:test";
import assert from "node:assert/strict";
import { hasCommitRange, LayoutJournal, personalize, sharedLayout } from "./sync.ts";
import { agentTarget, isResource, samePane, validTarget, type Target } from "./target.ts";
import { tabLeaves, type Layout } from "./layout.ts";

const snapshot = (name: string, layout: Layout = {}) => ({
  workspaces: [{ id: "u", members: [], tabs: [{ id: "a", name, layout }] }],
});

test("shared layouts keep both revisions but exclude private state and localized captions", () => {
  const base = "1".repeat(40);
  const head = "2".repeat(40);
  const target: Target = {
    host: "host", session_id: "view:id", block_id: "id", label: "private",
    view: { kind: "changes", path: "/work", base, head },
  };
  const leaf = { active: true, draft: "private", target: { ...target, credentials: "private" } };
  const saved = snapshot("tab", leaf);
  assert.ok(validTarget(target));
  assert.ok(isResource(target));
  assert.ok(!isResource({ ...target, host: undefined }));
  assert.ok(!validTarget({ ...agentTarget("host", "id"), view: 0 }));
  assert.ok(hasCommitRange(saved));
  assert.ok(!validTarget({ ...target, view: { ...target.view, base: undefined } }));
  assert.ok(!samePane(target, { ...target, view: { kind: "changes", path: "/work", base } }));
  const encoded = sharedLayout(saved);
  assert.doesNotMatch(encoded, /private|active/);
  assert.deepEqual(JSON.parse(encoded)[0].tabs[0].layout.target.view, target.view);
});

test("peer reorder preserves local selection by id, focus by target and unchanged live trees", () => {
  const target = agentTarget("host", "id");
  const previous = snapshot("old", { target, active: true });
  const local = { current: 0, workspaces: [{ ...previous.workspaces[0], collapsed: true, selected: 0 }] };
  const peer = snapshot("new", { direction: "vertical", ratio: 1, children: [{}, { target }] });
  const tabs = peer.workspaces[0].tabs;
  tabs.unshift({ id: "b", name: "", layout: {} });
  const parked = { id: "b", layout: { active: true } };
  const result = personalize(peer.workspaces, local, [{ tabs: [parked], selected: parked, members: [] }]);
  assert.equal(result.workspaces[0].selected, 1);
  assert.equal(result.workspaces[0].collapsed, true);
  assert.equal(tabs[0].layout, parked.layout);
  assert.equal(tabLeaves(tabs[1].layout)[1].active, true);
});

test("an acknowledgement cannot erase an edit made in flight or a newer peer notification", () => {
  const journal = new LayoutJournal();
  journal.load({ revision: 0 });
  journal.stage(snapshot(""));
  assert.equal(journal.next(), undefined);
  journal.stage(snapshot("first"));
  const write = journal.next();
  assert.ok(write?.kind === "write");
  journal.notify(3);
  journal.stage(snapshot("second"));
  journal.acknowledge(write, { revision: 1 });
  assert.equal(journal.pendingRevision, 1);
  const read = journal.next();
  assert.ok(read?.kind === "read");
  assert.throws(() => journal.receive({ revision: 2 }, read.minimum));
  assert.equal(journal.receive({ revision: 3, ...snapshot("first") }), undefined);
  assert.deepEqual(journal.next(), {
    kind: "write", revision: 3, sent: sharedLayout(snapshot("second")),
  });
});

test("conflicting save refetches latest revision, then accepts the peer exactly once", () => {
  const journal = new LayoutJournal();
  journal.load({ revision: 2, ...snapshot("base") });
  journal.stage(snapshot("local"));
  const write = journal.next();
  assert.ok(write?.kind === "write");
  journal.acknowledge(write, { revision: 3, ...snapshot("peer") });
  assert.equal(journal.next()?.kind, "read");
  const latest = { revision: 4, ...snapshot("newest") };
  assert.equal(journal.receive(latest)?.conflict, true);
  assert.equal(journal.receive(latest), undefined);
  assert.equal(journal.next(), undefined);
});

test("offline edits retain their pending marker until a known revision confirms the layout", () => {
  const journal = new LayoutJournal();
  journal.stage(snapshot("offline"));
  assert.equal(journal.pendingRevision, undefined);
  assert.equal(journal.next()?.kind, "read");
  journal.receive({ revision: 2, ...snapshot("offline") });
  assert.equal(journal.pendingRevision, null);
});
