import { layoutFocus, tabLeaves, validLayout, type Layout, type Tab } from "./layout.ts";
import { blankTab, type Group } from "./model.ts";
import { isResource, samePane, type Target } from "./target.ts";

type StoredTab = Tab & { id: string };
type StoredGroup = Omit<Group, "id" | "selected" | "tabs"> & {
  id: string;
  selected?: number;
  tabs: StoredTab[];
};
type Snapshot = { workspaces: StoredGroup[]; current?: number };

// Whitelist shared fields. Never serialize pane state, grants, drafts or local focus.
function sharedTree(node: Layout): Layout {
  if (node.children)
    return {
      direction: node.direction,
      ratio: Number(node.ratio),
      children: [sharedTree(node.children[0]), sharedTree(node.children[1])],
    };
  if (!node.target) return {};
  const { host, session_id, block_id, label } = node.target;
  const target: Target = { host, session_id, block_id, label: label ?? undefined };
  if (isResource(node.target)) {
    delete target.label;
    const { kind, path, base, head } = node.target.view;
    target.view = kind === "changes" && base !== undefined
      ? { kind, path, base, head }
      : { kind, path };
  }
  return { target };
}

// Use identical field order for server and local structures.
export function sharedLayout(snapshot: Snapshot) {
  return JSON.stringify(snapshot.workspaces.map(({ id, name, members, tabs }) => ({
    id,
    name,
    members: members.map(({ host, session_id }) => ({ host, session_id })),
    tabs: tabs.map(tab => ({
      id: tab.id, name: tab.name, layout: sharedTree(tab.layout),
    })),
  })));
}

export function hasCommitRange(snapshot: Snapshot) {
  return snapshot.workspaces.some(group =>
    group.tabs.some(tab => tabLeaves(tab.layout).some(leaf => leaf.target?.view?.head)));
}

// Reorders and renames preserve selection. Reuse unchanged trees so parked
// panes retain their local state, but never carry it across a changed target.
export function personalize(groups: StoredGroup[], local?: Snapshot | null, live: Group[] = []) {
  const old = Array.isArray(local?.workspaces)
    ? local.workspaces.filter(g => Array.isArray(g?.tabs))
    : [];
  const previous = new Map(old.map(g => [g.id, g]));
  const tabs = new Map(old.flatMap(g => g.tabs.flatMap(t => t?.id ? [[t.id, t] as const] : [])));
  const current = groups.findIndex(g => g.id === old[local?.current ?? 0]?.id);
  const layouts = new Map(live.flatMap(group => group.tabs.map(tab => [tab.id, tab.layout] as const)));
  for (const group of groups) {
    const before = previous.get(group.id);
    group.collapsed = before?.collapsed;
    const selected = before?.tabs[before.selected ?? 0]?.id;
    group.selected = Math.max(0, group.tabs.findIndex(t => t.id === selected));
    for (const tab of group.tabs) {
      const layout = layouts.get(tab.id);
      if (layout && JSON.stringify(sharedTree(layout)) === JSON.stringify(sharedTree(tab.layout))) {
        tab.layout = layout;
        continue;
      }
      const prev = tabs.get(tab.id);
      if (!prev || !validLayout(prev.layout)) continue;
      const focus = layoutFocus(prev.layout);
      const leaves = tabLeaves(tab.layout);
      const match = focus.target
        ? leaves.find(leaf => samePane(leaf.target, focus.target))
        : leaves[tabLeaves(prev.layout).indexOf(focus)];
      if (match) match.active = true;
    }
  }
  return { workspaces: groups, current: Math.max(0, current) };
}

type Remote = { revision: number; workspaces?: StoredGroup[] };
type Write = { kind: "write"; revision: number; sent: string };

// Separate the in-flight payload from the most recent local edit. Notifications
// can overtake a POST, and a second local edit can land before its acknowledgement.
export class LayoutJournal {
  private revision?: number;
  private base?: string;
  private desired?: string;
  private latest = 0;

  get pendingRevision() {
    return this.desired === this.base ? null : this.revision;
  }

  load(snapshot: Remote) {
    this.revision = snapshot.revision;
    if (snapshot.workspaces) this.base = sharedLayout({ workspaces: snapshot.workspaces });
    return this.base;
  }

  stage(snapshot: Snapshot) {
    const next = sharedLayout(snapshot);
    if (next === this.desired) return false;
    const [first] = snapshot.workspaces;
    // An empty new device must not claim the initial import.
    if (!this.base && !this.desired && snapshot.workspaces.length === 1 &&
        first.tabs.length === 1 && blankTab(first.tabs[0])) this.base = next;
    this.desired = next;
    return true;
  }

  notify(revision: number) {
    this.latest = Math.max(this.latest, revision);
  }

  next(): Write | { kind: "read"; minimum: number } | undefined {
    if (this.revision == null || this.latest > this.revision) return { kind: "read", minimum: this.latest };
    if (this.desired !== undefined && this.desired !== this.base)
      return { kind: "write", revision: this.revision, sent: this.desired };
  }

  acknowledge(request: Write, response: Remote) {
    if (response.workspaces) this.notify(response.revision);
    else {
      this.revision = response.revision;
      this.base = request.sent;
    }
  }

  receive(snapshot: Remote, minimum = 0) {
    // Delay a retry if a proxy serves an older document. A notification
    // received during this GET is handled by the next read.
    if (!Number.isSafeInteger(snapshot.revision) || snapshot.revision < minimum)
      throw Error("Stale workspace snapshot");
    const previous = this.revision;
    this.revision = snapshot.revision;
    if (previous === snapshot.revision || !snapshot.workspaces) return;
    const incoming = sharedLayout({ workspaces: snapshot.workspaces });
    if (incoming === this.desired) {
      this.base = incoming;
      return;
    }
    if (incoming === this.base) return;
    const conflict = this.desired !== this.base;
    this.base = this.desired = incoming;
    return { conflict, workspaces: snapshot.workspaces };
  }
}
