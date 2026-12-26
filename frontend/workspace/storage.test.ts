import test from "node:test";
import assert from "node:assert/strict";
import { importWorkspaceData } from "./storage.ts";

function storage(data: Record<string, string>) {
  return {
    getItem(key: string) { return data[key] ?? null; },
    setItem(key: string, value: string) { data[key] = value; },
    removeItem(key: string) { delete data[key]; },
  };
}

test("import current layouts, review state and pinned presets without overwriting later edits", () => {
  const device = storage({
    rexLayout: "earlier", rexCommitLayout: "pinned",
    rexWorkspacePresets: '[{"id":"a"}]', rexCommitPresets: '[{"index":0,"id":"b"}]',
  });
  const tab = storage({ rexReviewComments: "draft", rexTerminalInput: "false", layout: "selection" });
  importWorkspaceData(device, tab);
  assert.equal(device.getItem("porticoLayout"), "pinned");
  assert.equal(device.getItem("porticoWorkspacePresets"), '[{"id":"b"},{"id":"a"}]');
  assert.equal(tab.getItem("porticoReviewComments"), "draft");
  assert.equal(tab.getItem("porticoTerminalInput"), "false");
  assert.equal(tab.getItem("porticoLayout"), "selection");
  device.setItem("porticoLayout", "newer");
  importWorkspaceData(device, tab);
  assert.equal(device.getItem("porticoLayout"), "newer");
  assert.equal(device.getItem("rexCommitLayout"), null);
});
