import { mapLayout, isSplit, tabLeaves, type Layout, type Tab } from "./layout.ts";
import type { Group } from "./model.ts";
import { isAgent, isResource, paneKey, record, validResource, type Target } from "./target.ts";

// A slot describes a fresh shell or a resource. Never copy the session,
// its command, conversation, draft or permissions into local storage.
type Slot = {
  host: string;
  cwd?: string;
  view?: Target["view"];
  parent?: number;
  split?: "horizontal" | "vertical";
  ratio?: string | number;
  active?: boolean;
};
type TemplateTab = { name?: string; slots: Slot[] };
type Template = { tabs: TemplateTab[]; selected: number };

export function captureTemplate(tabs: Tab[], selected: Tab, directory: (t: Target) => string | undefined) {
  const result: Template = { tabs: [], selected: 0 };
  for (const tab of tabs) {
    const layout = mapLayout(tab.layout, leaf => leaf.target && !isAgent(leaf.target) ? leaf : null);
    if (!layout) continue;
    // Preserve the existing preset order: reserve the right/bottom position
    // before descending into either half of the split.
    const slots: Slot[] = [{ host: "" }];
    function collect(node: Layout, index: number) {
      if (isSplit(node)) {
        const next = slots.length;
        slots.push({ host: "", parent: index, split: node.direction, ratio: node.ratio });
        collect(node.children[0], index);
        collect(node.children[1], next);
        return;
      }
      const target = node.target!;
      const slot = slots[index]!;
      slot.host = target.host;
      if (node.active) slot.active = true;
      if (isResource(target)) {
        const { kind, path, base, head } = target.view;
        slot.view = { kind, path, base, head } as Target["view"];
      } else slot.cwd = directory(target) || "";
    }
    collect(layout, 0);
    if (tab === selected) result.selected = result.tabs.length;
    result.tabs.push({ name: tab.name, slots });
  }
  return result;
}

export function validSlots(slots: unknown): slots is Slot[] {
  return Array.isArray(slots) && slots.length >= 1 && slots.length <= 4 &&
    slots.every((slot, index) => {
      if (!record(slot) || typeof slot.host !== "string" || !slot.host) return false;
      if (slot.active !== undefined && typeof slot.active !== "boolean") return false;
      const parent = slot.parent;
      if (index === 0) {
        if (parent !== undefined || slot.split !== undefined || slot.ratio !== undefined) return false;
      } else {
        if (typeof parent !== "number" || !Number.isInteger(parent) || parent < 0 || parent >= index)
          return false;
        if (slot.split !== "horizontal" && slot.split !== "vertical") return false;
        if (!(typeof slot.ratio === "number" || typeof slot.ratio === "string") ||
          !(Number(slot.ratio) > 0 && Number(slot.ratio) < 2)) return false;
      }
      const view = slot.view;
      if (view !== undefined) return record(view) && slot.cwd === undefined &&
        validResource(view.kind, view.path, view.base, view.head);
      return slot.cwd === undefined || slot.cwd === "" ||
        (typeof slot.cwd === "string" && slot.cwd.startsWith("/") && !slot.cwd.includes("\0"));
    });
}

export function validTemplate(value: unknown): value is Template {
  return record(value) && Array.isArray(value.tabs) &&
    typeof value.selected === "number" && Number.isInteger(value.selected) &&
    value.selected >= 0 && value.selected < value.tabs.length &&
    value.tabs.every(tab => record(tab) && (tab.name === undefined || typeof tab.name === "string")
      && validSlots(tab.slots));
}

// Expand the last split first. Earlier parent indices refer to the original
// leaf even when that side was subsequently split again.
export function templateTab(tab: TemplateTab, targets: Target[]): Tab {
  const focus = tab.slots.findIndex(slot => slot.active);
  const nodes: Layout[] = targets.map((target, i) =>
    ({ target, active: i === (focus < 0 ? targets.length - 1 : focus) }));
  for (let i = nodes.length - 1; i > 0; --i) {
    const slot = tab.slots[i]!, parent = slot.parent!;
    nodes[parent] = { direction: slot.split!, ratio: slot.ratio!, children: [nodes[parent]!, nodes[i]!] };
  }
  return { name: tab.name, layout: nodes[0]! };
}

// Do not infer ownership from a matching directory, label or process.
export function workspaceReceipt(group: Group) {
  return {
    id: group.id,
    tabs: group.tabs.map(tab => ({
      id: tab.id,
      panes: tabLeaves(tab.layout).map(leaf => paneKey(leaf.target!)),
    })),
  };
}

export function launchedWorkspace(groups: Group[], receipt: unknown) {
  if (!record(receipt) || typeof receipt.id !== "string") return;
  const group = groups.find(item => item.id === receipt.id);
  if (!group || !Array.isArray(receipt.tabs) || !receipt.tabs.length) return;
  for (const previous of receipt.tabs) {
    if (!record(previous) || !Array.isArray(previous.panes) || !previous.panes.length) return;
    const tab = group.tabs.find(item => item.id === previous.id);
    if (!tab) return;
    const live = new Set(tabLeaves(tab.layout).flatMap(({ target }) => target ? [paneKey(target)] : []));
    if (!previous.panes.every(pane => live.has(pane))) return;
  }
  return group;
}
