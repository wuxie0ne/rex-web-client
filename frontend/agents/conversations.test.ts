import { test } from "node:test";
import assert from "node:assert/strict";
import {
  agentDisplayName, agentReceiptLookup, agentSnapshot, agentSummariesChanged, remainingReviews,
} from "./conversations.ts";

const row = { id: "abcdef123", name: "Reviewer", revision: 8, state: "running" };
const previous = { id: row.id, revision: 6, messages: [{ kind: "agent", text: "a" }] };
const tail = { id: row.id, base: 6, append: "bc" };
const response = { agents: [row], detail: tail };

test("concurrent polls append once to their own immutable transcript base", () => {
  const first = agentSnapshot(response, row.id, previous);
  const second = agentSnapshot(response, row.id, previous);
  assert.deepEqual(first, second);
  assert.equal(first.detail?.messages[0]?.text, "abc");
  assert.equal(first.detail?.revision, row.revision);
  assert.equal(previous.messages[0]?.text, "a");
  assert.throws(() => agentSnapshot(response, row.id, first.detail));
  const full = agentSnapshot({ agents: [row], detail: previous }, row.id);
  assert.equal(full.detail?.revision, row.revision);
});

test("a transcript cannot be spliced into another conversation or a user message", () => {
  assert.throws(() => agentSnapshot(response, "other", previous));
  assert.throws(() => agentSnapshot(response, row.id, { ...previous, id: "other" }));
  assert.throws(() => agentSnapshot(response, row.id, {
    ...previous, messages: [{ kind: "user", text: "question" }],
  }));
});

test("stream tokens leave picker focus alone but status and membership changes redraw", () => {
  const rows = new Map([[row.id, row]]);
  assert.equal(agentSummariesChanged(rows, [{ ...row, revision: 9 }]), false);
  assert.equal(agentSummariesChanged(rows, [{ ...row, state: "waiting" }]), true);
  assert.equal(agentSummariesChanged(rows, []), true);
  assert.equal(agentSummariesChanged(rows, [{ ...row, permissions: 1 }]), true);
});

test("name disambiguation is host-local and also covers removed peers", () => {
  const rows = new Map([[row.id, row]]);
  assert.equal(agentDisplayName({ rows }, row.id), "Reviewer");
  rows.set("other", { ...row, id: "other" });
  assert.equal(agentDisplayName({ rows }, row.id), "#abcdef12 · Reviewer");
  assert.equal(agentDisplayName({ rows }, "lost", "Peer"), "#lost · Peer");
});

test("lost acknowledgements only allow supported receipt lookups", () => {
  const actions = { action_receipts: true };
  const reviews = { review_receipts: true };
  for (const action of ["prompt", "reply", "delegate", "request_report"]) {
    assert.equal(agentReceiptLookup(action, actions), "lookup_" + action);
    assert.equal(agentReceiptLookup(action, reviews), undefined);
  }
  assert.equal(agentReceiptLookup("request_review", actions), undefined);
  assert.equal(agentReceiptLookup("request_review", reviews), "lookup_review");
  assert.equal(agentReceiptLookup("summarize_checked", reviews), "lookup_summary");
  assert.equal(agentReceiptLookup("lookup_prompt", actions), undefined);
});

test("review capacity counts pending work and unresolved reports separately", () => {
  assert.equal(remainingReviews(), 3);
  assert.equal(remainingReviews({ manual_pending: 3 }), 0);
  assert.equal(remainingReviews({ manual_pending: 1, review_issues: 2, reports: 2 }), 1);
});
