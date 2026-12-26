import { record, validTarget, type Target } from "./target.ts";

export type Leaf = { target?: Target | null; active?: boolean; children?: never };
export type Split = {
  direction: "horizontal" | "vertical";
  ratio: number | string;
  children: [Layout, Layout];
  target?: never;
};
export type Layout = Leaf | Split;
export type Tab = { id?: string; name?: string; layout: Layout };

const maxPanes = 4;

export function validLayout(layout: unknown): layout is Layout {
  let leaves = 0;
  function valid(node: unknown, depth: number): boolean {
    if (!record(node) || depth >= maxPanes) return false;
    if (node.active !== undefined && typeof node.active !== "boolean") return false;
    if (node.children === undefined)
      return ++leaves <= maxPanes && (node.target == null || validTarget(node.target));
    return node.target === undefined &&
      (node.direction === "horizontal" || node.direction === "vertical") &&
      (typeof node.ratio === "string" || typeof node.ratio === "number") &&
      Number(node.ratio) > 0 && Number(node.ratio) < 2 &&
      Array.isArray(node.children) && node.children.length === 2 &&
      node.children.every(child => valid(child, depth + 1));
  }
  return valid(layout, 0);
}

export function isSplit(node: Layout): node is Split {
  return !!node.children;
}

export function tabLeaves(node: Layout): Leaf[] {
  return isSplit(node) ? node.children.flatMap(tabLeaves) : [node];
}

export function layoutFocus(layout: Layout): Leaf {
  const leaves = tabLeaves(layout);
  return leaves.find(item => item.active) ?? leaves[0]!;
}

// Collapsing a branch preserves the identity of surviving panes and their drafts.
export function mapLayout(node: Layout, change: (leaf: Leaf) => Layout | null): Layout | null {
  if (!isSplit(node)) return change(node);
  const first = mapLayout(node.children[0], change);
  const second = mapLayout(node.children[1], change);
  if (!first || !second) return first ?? second;
  return { ...node, children: [first, second] };
}

type Placement = {
  from?: Tab;
  moving: Layout;
  tab: Tab;
  anchor: Leaf;
  side: "top" | "bottom" | "left" | "right" | "center";
  wholeTab: boolean;
  fromPanel: boolean;
};

// Both keyboard and pointer input preview the same plan before changing either tree.
export function planSplit({ from, moving, tab, anchor, side, wholeTab, fromPanel }: Placement) {
  if (!tabLeaves(tab.layout).includes(anchor) || anchor === moving) return;
  if (!anchor.target) side = "center";
  else if (wholeTab && side === "center") side = "right";
  const swap = side === "center" && anchor.target && (fromPanel || from === tab);
  let insert = moving;
  if (side !== "center") {
    const horizontal = side === "left" || side === "right";
    const before = side === "left" || side === "top";
    insert = {
      direction: horizontal ? "horizontal" : "vertical",
      ratio: 1,
      children: before ? [moving, anchor] : [anchor, moving],
    };
  }
  const edit = (item: Leaf) =>
    item === anchor ? insert : item === moving ? (swap ? anchor : null) : item;
  const layout = mapLayout(tab.layout, edit)!;
  const operation = side !== "center" ? side : !anchor.target ? "fill" : swap ? "swap" : "replace";
  if (tabLeaves(layout).length > maxPanes)
    return { operation, error: "capacity" } as const;
  return {
    from, moving, focus: layoutFocus(moving), layout, operation, side,
    remaining: from && from !== tab && !wholeTab ? mapLayout(from.layout, edit) : null,
    replaced: side === "center" && !swap && anchor.target,
  };
}
