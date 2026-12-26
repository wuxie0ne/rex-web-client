import { mapLayout, tabLeaves, validLayout, type Leaf, type Tab } from "./layout.ts";
import { paneKey, record, sameSession, sessionKey, type Session } from "./target.ts";

export type Group = {
  id?: string;
  name?: string;
  tabs: Tab[];
  selected: Tab;
  members: Session[];
  collapsed?: boolean;
};

export function ensureSelection(group: Group) {
  if (!group.tabs.length) group.tabs.push({ layout: {} });
  if (!group.tabs.includes(group.selected)) group.selected = group.tabs[0]!;
}

export function reorderTab(tabs: Tab[], tab: Tab, index: number) {
  const from = tabs.indexOf(tab);
  if (from < 0 || index < 0 || index >= tabs.length || index === from) return false;
  tabs.splice(from, 1);
  tabs.splice(index, 0, tab);
  return true;
}

export function blankTab(tab: Tab) {
  return !tab.name && !tab.layout.children && !tab.layout.target;
}

function readTab(tab: unknown): Tab[] {
  if (!record(tab) || !validLayout(tab.layout)) return [];
  return [{
    id: typeof tab.id === "string" ? tab.id : undefined,
    layout: tab.layout,
    name: typeof tab.name === "string" ? tab.name : undefined,
  }];
}

export function createWorkspaceModel(onRemove: (tab: Tab) => void) {
  const selected: Tab = { layout: {} };
  const unassigned: Group = { id: "unassigned", tabs: [selected], selected, members: [] };
  const workspaces = [unassigned];

  function workspaceOf(target: Session) {
    return workspaces.find(group => group.members.some(t => sameSession(t, target))) ?? unassigned;
  }

  function assignSession(group: Group, { host, session_id }: Session) {
    const t = { host, session_id };
    const owner = workspaceOf(t);
    if (owner === group) return;
    owner.members = owner.members.filter(item => !sameSession(item, t));
    if (group !== unassigned) group.members.push(t);
  }

  function remove(tab: Tab, group: Group) {
    const index = group.tabs.indexOf(tab);
    if (index < 0) return;
    onRemove(tab);
    group.tabs.splice(index, 1);
  }

  function appendWorkspaceTab(group: Group, tab: Tab) {
    const only = group.tabs[0];
    if (only && group.tabs.length === 1 && blankTab(only)) remove(only, group);
    group.tabs.push(tab);
  }

  // Whole tabs keep their identity. Moving part of a split creates a fresh tab.
  function transfer(target: Session, destination: Group) {
    const source = workspaceOf(target);
    if (source === destination || !workspaces.includes(destination)) return;
    destination.collapsed = false;
    assignSession(destination, target);
    for (const tab of [...source.tabs]) {
      const moving = mapLayout(tab.layout, item => sameSession(item.target, target) ? item : null);
      if (!moving) continue;
      const remaining = mapLayout(tab.layout, item => sameSession(item.target, target) ? null : item);
      if (remaining) {
        tab.layout = remaining;
        appendWorkspaceTab(destination, { layout: moving });
      } else {
        remove(tab, source);
        appendWorkspaceTab(destination, tab);
      }
    }
    ensureSelection(source);
    ensureSelection(destination);
    return source;
  }

  // Select the visible copy when importing older caches with duplicate views.
  function normalizeLegacyLayout() {
    const seen = new Set<string>();
    for (const group of workspaces) {
      const unique = (item: Leaf) => {
        if (!item.target) return item;
        if (workspaceOf(item.target) !== group) return null;
        const key = paneKey(item.target);
        if (seen.has(key)) return null;
        seen.add(key);
        return item;
      };
      for (const tab of [group.selected, ...group.tabs.filter(t => t !== group.selected)]) {
        const layout = mapLayout(tab.layout, unique);
        if (layout) tab.layout = layout;
        else remove(tab, group);
      }
      ensureSelection(group);
    }
  }

  function restore(saved: unknown, live: boolean) {
    if (!record(saved)) return;
    const entries: unknown[] = Array.isArray(saved.workspaces)
      ? saved.workspaces
      : [Array.isArray(saved.tabs) ? saved : { tabs: [{ layout: saved }] }];
    let initial = unassigned;
    let restored = false;
    for (const [index, entry] of entries.entries()) {
      if (!record(entry) || !Array.isArray(entry.tabs)) continue;
      const tabs = entry.tabs.flatMap(readTab);
      if (!tabs.length) continue;
      let group = unassigned;
      if (index) {
        if (typeof entry.name !== "string" || !entry.name.trim()) continue;
        group = {
          id: typeof entry.id === "string" ? entry.id : undefined,
          name: entry.name, members: [], tabs, selected: tabs[0]!,
        };
        workspaces.push(group);
        if (Array.isArray(entry.members)) {
          for (const t of entry.members) {
            if (record(t) && typeof t.host === "string" && typeof t.session_id === "string")
              assignSession(group, { host: t.host, session_id: t.session_id });
          }
        }
      }
      restored = true;
      group.collapsed = entry.collapsed === true;
      group.tabs = tabs;
      group.selected = tabs[typeof entry.selected === "number" ? entry.selected : 0] ?? tabs[0]!;
      if (index === saved.current) initial = group;
    }
    if (!restored) return;
    if (!live) normalizeLegacyLayout();
    return initial;
  }

  function snapshot(current: Group, selected: Tab) {
    current.selected = selected;
    return {
      workspaces: workspaces.map(group => {
        // Resource membership ends with the last view. PTYs and agents can stay parked.
        const views = new Set(group.tabs.flatMap(tab =>
          tabLeaves(tab.layout).flatMap(({ target }) => target ? [sessionKey(target)] : [])));
        group.members = group.members.filter(m =>
          !m.session_id.startsWith("view:") || views.has(sessionKey(m)));
        return {
          id: (group.id ??= crypto.randomUUID()),
          name: group.name,
          members: group.members,
          collapsed: !!group.collapsed,
          tabs: group.tabs.map(tab => ({
            id: (tab.id ??= crypto.randomUUID()), layout: tab.layout, name: tab.name,
          })),
          selected: group.tabs.indexOf(group.selected),
        };
      }),
      current: workspaces.indexOf(current),
    };
  }

  return { workspaces, unassigned, workspaceOf, assignSession, remove,
    appendWorkspaceTab, transfer, restore, snapshot };
}
