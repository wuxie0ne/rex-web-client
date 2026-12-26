// Only the selected tab owns mounted panes. Other tabs retain a split tree
// independently of the short-lived, read-only terminal cache.
let layoutReady = false;
let selectedTab = { layout: {} };
let terminalTabs = [selectedTab];
const tabStrip = $("#terminalTabs");
const unassigned = {
  id: "unassigned",
  tabs: terminalTabs,
  selected: selectedTab,
  members: [],
};
const workspaces = [unassigned];
let currentWorkspace = unassigned;
// Explicit observation and interrupted streams stay protected even while the
// page permits typing. These exceptions are never shared with other clients.
const observeOnly = (() => {
  const saved = storedJSON(sessionStorage.rexObservers);
  const keys = new Set(Array.isArray(saved) ? saved : []);
  function store() {
    if (keys.size) sessionStorage.rexObservers = JSON.stringify([...keys]);
    else sessionStorage.removeItem("rexObservers");
  }
  return {
    has: (target) => keys.has(paneKey(target)),
    add(target) {
      if (!isTerminal(target) || this.has(target)) return;
      keys.add(paneKey(target));
      store();
    },
    delete(target) {
      if (keys.delete(paneKey(target))) store();
    },
    clear() {
      keys.clear();
      store();
    },
  };
})();
// Restore the draft surface and verify host identity after cache eviction.
let resumeInput = new WeakMap();

const paneKey = (t) => JSON.stringify([t.host, t.session_id, t.block_id]);
function tabTitle(tab, target) {
  if (tab.name) return tab.name;
  const info = target && window.workInfo?.(target);
  return terminalName(
    info?.conversation || info?.session || target?.label || tr("终端"),
    info,
  );
}
function openPaneLabels() {
  const opened = new Map();
  for (const group of workspaces) {
    for (const tab of group.tabs) {
      const leaves = tabLeaves(tab.layout);
      const label =
        leaves.length > 1
          ? tabTitle(tab, leaves.find((leaf) => leaf.target)?.target)
          : tab.name || "";
      for (const { target } of leaves)
        if (target) opened.set(paneKey(target), label);
    }
  }
  return opened;
}
function sameSession(a, b) {
  return !!a && !!b && a.host === b.host && a.session_id === b.session_id;
}
function workspaceOf(target) {
  return (
    workspaces.find((group) =>
      group.members.some((t) => sameSession(t, target)),
    ) || unassigned
  );
}
function assignSession(group, { host, session_id }) {
  const t = { host, session_id };
  const owner = workspaceOf(t);
  if (owner === group) return;
  owner.members = owner.members.filter((item) => !sameSession(item, t));
  if (group !== unassigned) group.members.push(t);
}
function emptyTab() {
  return { layout: {} };
}
function ensureSelection(group) {
  if (!group.tabs.length) group.tabs.push(emptyTab());
  if (!group.tabs.includes(group.selected)) group.selected = group.tabs[0];
}
function useWorkspace(group) {
  if (currentWorkspace === group) return;
  tabStrip.replaceChildren();
  currentWorkspace = group;
  terminalTabs = group.tabs;
}
function switchWorkspace(group) {
  if (!layoutReady || !workspaces.includes(group)) return;
  useWorkspace(group);
  if (group.selected !== selectedTab) selectTab(group.selected);
  else navigate("panes");
}

function tabLeaves(node) {
  return node.children ? node.children.flatMap(tabLeaves) : [node];
}
// Replacing a leaf with null collapses its parent, preserving the ratios
// of all the other splits. Build a candidate tree before touching live views.
function mapLayout(node, change) {
  if (!node.children) return change(node);
  const children = node.children
    .map((child) => mapLayout(child, change))
    .filter(Boolean);
  return children.length === 2 ? { ...node, children } : children[0];
}
function tabForTarget(target, group = currentWorkspace) {
  return group.tabs.find((tab) =>
    tabLeaves(tab.layout).some((item) => samePane(item.target, target)),
  );
}
// Session actions can target an unmounted tab even after cache eviction.
function updateBackgroundTabs(matches, label) {
  function update(item) {
    if (!matches(item.target)) return item;
    if (label == null) {
      takeParkedFrame(item.target);
      return null;
    }
    item.target.label = label;
    return item;
  }
  for (const group of workspaces) {
    for (const tab of [...group.tabs]) {
      if (tab === selectedTab) continue;
      const layout = mapLayout(tab.layout, update);
      if (layout) tab.layout = layout;
      else removeTab(tab, group);
    }
    ensureSelection(group);
  }
  saveLayout();
}
function saveLayout({ fromPeer = false, focusOnly = false } = {}) {
  if (!layoutReady || !active || document.readyState === "loading") return;
  window.fitFiles?.();
  function read(el) {
    if (el.matches("article")) {
      const p = [...panels].find((p) => p.root === el);
      if (!p.leaf || p.leaf.target !== p.target) {
        if (
          !p.target &&
          p.leaf?.target &&
          !machine(p.leaf.target.host)?.available
        )
          return p.leaf;
        p.leaf = { target: p.target };
      }
      p.leaf.active = p === active;
      return p.leaf;
    }
    return {
      direction: el.classList.contains("vertical") ? "vertical" : "horizontal",
      ratio: el.firstElementChild.style.flexGrow || "1",
      children: [read(el.firstElementChild), read(el.lastElementChild)],
    };
  }
  selectedTab.layout = read($("#terminalPanel").firstElementChild);
  // File views have no background process. Remove membership once their
  // final leaf has gone, keeping terminal and agent memberships intact.
  for (const group of workspaces) {
    const liveViews = new Set(group.tabs.flatMap((tab) => tabLeaves(tab.layout)
      .map((leaf) => leaf.target?.session_id)));
    group.members = group.members.filter((m) =>
      !m.session_id.startsWith("view:") || liveViews.has(m.session_id));
  }
  currentWorkspace.selected = selectedTab;
  const snapshot = {
    workspaces: workspaces.map((group) => ({
      id: (group.id ??= crypto.randomUUID()),
      name: group.name,
      members: group.members,
      collapsed: !!group.collapsed,
      tabs: group.tabs.map((tab) => ({
        id: (tab.id ??= crypto.randomUUID()),
        layout: tab.layout,
        name: tab.name,
      })),
      selected: group.tabs.indexOf(group.selected),
    })),
    current: workspaces.indexOf(currentWorkspace),
  };
  // Focus is device-local. Preserve the selection immediately without
  // rebuilding every tab, workspace row and shared layout on each Alt+N.
  if (focusOnly) {
    for (const { row, target } of groupedRows.values())
      row.classList.toggle("active", samePane(target, current));
  } else renderTabs();
  paneHistory.sync(fromPeer);
  if (focusOnly) layoutSync.remember(snapshot);
  else layoutSync.save(snapshot);
}
function validLayout(layout) {
  let leaves = 0;
  function valid(node, depth = 0) {
    if (!node || depth > 3 || typeof node !== "object") return false;
    if (!node.children) {
      const t = node.target;
      return ++leaves <= 4 && (!t || validTarget(t));
    }
    return (
      ["horizontal", "vertical"].includes(node.direction) &&
      Number(node.ratio) > 0 &&
      Number(node.ratio) < 2 &&
      Array.isArray(node.children) &&
      node.children.length === 2 &&
      node.children.every((child) => valid(child, depth + 1))
    );
  }
  return valid(layout);
}
function restoreLayout(saved, live = false) {
  if (!saved) return false;
  const entries = Array.isArray(saved.workspaces)
    ? saved.workspaces
    : [Array.isArray(saved.tabs) ? saved : { tabs: [{ layout: saved }] }];
  let initial = unassigned,
    restored = false;
  for (const [index, entry] of entries.entries()) {
    if (
      !Array.isArray(entry?.tabs) ||
      (index && (typeof entry.name !== "string" || !entry.name.trim()))
    )
      continue;
    const tabs = entry.tabs
      .filter((tab) => validLayout(tab?.layout))
      .map(({ id, layout, name }) => ({
        id,
        layout,
        name: typeof name === "string" ? name : undefined,
      }));
    if (!tabs.length) continue;
    localizeResources(tabs);
    restored = true;
    const group = index
      ? { id: entry.id, name: entry.name, members: [] }
      : unassigned;
    if (index) workspaces.push(group);
    group.collapsed = entry.collapsed === true;
    group.tabs = tabs;
    group.selected = tabs[entry.selected] || tabs[0];
    if (index && Array.isArray(entry.members))
      for (const t of entry.members)
        if (typeof t?.host === "string" && typeof t.session_id === "string")
          assignSession(group, t);
    if (index === saved.current) initial = group;
  }
  if (!restored) return false;
  if (!live) normalizeLegacyLayout();
  currentWorkspace = initial;
  terminalTabs = initial.tabs;
  const previous = selectedTab;
  selectedTab = initial.selected;
  if (!live) navigate("panes");
  if (live && previous.layout === selectedTab.layout) return true;
  // A remote layout update is never a local request to resume input.
  if (live)
    for (const leaf of tabLeaves(selectedTab.layout))
      if (leaf.target && ![...panels].some((p) => samePane(p.target, leaf.target)))
        observeOnly.add(leaf.target);
  unzoom();
  mountTab(selectedTab);
  return true;
}

function normalizeLegacyLayout() {
  // Keep one location per Rex block even when an older layout contains
  // repeated views. Retain the selected tab in preference to hidden copies.
  const seen = new Set();
  function unique(item) {
    if (!item.target) return item;
    const key = paneKey(item.target);
    if (seen.has(key)) return null;
    seen.add(key);
    return item;
  }
  for (const group of workspaces) {
    for (const tab of [
      group.selected,
      ...group.tabs.filter((t) => t !== group.selected),
    ]) {
      const layout = mapLayout(tab.layout, (item) =>
        item.target && workspaceOf(item.target) !== group ? null : unique(item),
      );
      if (layout) tab.layout = layout;
      else removeTab(tab, group);
    }
    ensureSelection(group);
  }
}

// Keep the live terminal, draft and input grant together when moving a pane.
// Only views leaving the visible layout go through the read-only cache.
function mountTab(tab, { target: requested, writable, focus, closing } = {}) {
  const leaves = tabLeaves(tab.layout);
  const mounted = new Map();
  const previous = [...panels];
  const container = $("#terminalPanel");
  // Scroll events can lag a frame. Offsets read as zero once detached.
  const restorePositions = window.resources?.savePositions();
  container.replaceChildren();
  panels.clear();
  for (const p of previous) {
    const item = leaves.find(
      (leaf) => leaf === p.leaf || samePane(leaf.target, p.target),
    );
    if (item) mounted.set(item, p);
    else if (
      !closing &&
      p.term &&
      p.reusable({ allowPending: true }) &&
      tabForTarget(p.target, workspaceOf(p.target))
    )
      park(p);
    else p.dispose();
  }
  const chosen =
    focus ||
    leaves.find((item) =>
      requested ? samePane(item.target, requested) : item.active,
    ) ||
    leaves[0];
  let next;
  function load(item) {
    if (item.children) {
      const [left, right] = item.children.map(load);
      return splitGroup(item.direction, left, right, Number(item.ratio));
    }
    const target = item.target;
    let p = mounted.get(item);
    if (p?.target && target && p.target.label !== target.label) {
      p.target.label = target.label;
      p.title();
    }
    if (!p) {
      const cached = [...parked.keys()].find((q) => samePane(q.target, target));
      if (cached && cached.socket?.readyState !== 1) observeOnly.add(target);
      if (cached && !cached.reusable({ allowPending: true })) dropParked(cached);
      if (parked.has(cached)) {
        clearTimeout(parked.get(cached));
        parked.delete(cached);
        p = cached;
      } else p = makePane(clonePane());
      if (target && machine(target.host)?.available) {
        const explicit = samePane(requested, target) && writable !== undefined;
        const enable = explicit ? writable : !observeOnly.has(target);
        const resume =
          !explicit && isHostTerminal(target) ? resumeInput.get(target) : undefined;
        if (explicit && !writable) resumeInput.delete(target);
        if (explicit) target.label = requested.label;
        if (p === cached) {
          p.target.label = target.label;
          p.title();
          p.setParked(false);
          p.permission(enable);
        } else p.open(target, enable, { resume });
      }
    }
    panels.add(p);
    if (item === chosen) next = p;
    p.leaf = item;
    p.root.style.flexGrow = "";
    for (const el of p.root.querySelectorAll("[data-part]")) {
      if (item === leaves[0]) el.id = el.dataset.part;
      else el.removeAttribute("id");
    }
    return p.root;
  }
  container.append(load(tab.layout));
  restorePositions?.();
  for (const p of panels) if (p.term) p.term.refresh?.(0, p.term.rows - 1);
  focusPane(next);
  trimParked(previous.length);
}
function openNewTab(target, writable) {
  const added = { layout: { target, active: true } };
  terminalTabs.push(added);
  selectTab(added, { target, writable });
}

function selectTab(tab, options = {}) {
  if (!layoutReady || !terminalTabs.includes(tab)) return;
  if (tab === selectedTab && !options.rebuild) return;
  navigate("panes");
  window.revealTerminal?.();
  layoutReady = false;
  unzoom();
  selectedTab = tab;
  try {
    mountTab(tab, options);
  } finally {
    layoutReady = true;
  }
  saveLayout();
  revealTab();
  active.focus();
}

function removeTab(tab, group = currentWorkspace) {
  tab.row?.remove();
  group.tabs.splice(group.tabs.indexOf(tab), 1);
}
function closeTab(tab) {
  const index = terminalTabs.indexOf(tab);
  if (index < 0 || !layoutReady) return;
  if (tab === selectedTab && panels.size === 1 && active.target)
    rememberClosedView(active);
  for (const leaf of tabLeaves(tab.layout)) takeParkedFrame(leaf.target);
  removeTab(tab);
  if (tab === selectedTab) {
    if (!terminalTabs.length) terminalTabs.push({ layout: {} });
    selectTab(terminalTabs[Math.min(index, terminalTabs.length - 1)], {
      closing: true,
    });
    if (!active.target) {
      sessionStorage.removeItem("pane");
      toggleSidebar(true);
    }
  } else {
    for (const p of parked.keys())
      if (tabLeaves(tab.layout).some((item) => samePane(item.target, p.target)))
        dropParked(p);
    saveLayout();
  }
}
function moveTab(tab, index) {
  const from = terminalTabs.indexOf(tab);
  if (from < 0 || index < 0 || index >= terminalTabs.length || index === from)
    return;
  terminalTabs.splice(from, 1);
  terminalTabs.splice(index, 0, tab);
  saveLayout();
  revealTab();
}
function revealTab() {
  if (tabStrip.scrollWidth > tabStrip.clientWidth)
    selectedTab.row?.scrollIntoView({ block: "nearest", inline: "nearest" });
}
// Opening the sidebar or the file editor can hide the active tab without
// resizing the browser window. Keep the tab in view without changing focus.
new ResizeObserver(revealTab).observe(tabStrip);
tabStrip.onwheel = (e) => {
  if (
    e.ctrlKey ||
    e.metaKey ||
    e.altKey ||
    e.shiftKey ||
    e.deltaX ||
    !e.deltaY ||
    tabStrip.scrollWidth <= tabStrip.clientWidth
  )
    return;
  e.preventDefault();
  const unit =
    e.deltaMode === 1 ? 32 : e.deltaMode === 2 ? tabStrip.clientWidth : 1;
  tabStrip.scrollLeft += e.deltaY * unit;
};
function adjacentTab(tab, step) {
  const count = terminalTabs.length;
  return terminalTabs[(terminalTabs.indexOf(tab) + step + count) % count];
}
function cycleTab(step) {
  selectTab(adjacentTab(selectedTab, step));
}
function renameTab(tab) {
  tabPreview.hide();
  inlineRename(
    tab.row,
    tab.button,
    tab.button.textContent,
    tr("标签页改名"),
    80,
    (name) => {
      tab.name = name;
      saveLayout();
    },
  );
}
function tabMenu(tab) {
  const index = terminalTabs.indexOf(tab);
  return [
    [tr("标签页改名"), "pencil", () => renameTab(tab)],
    tab.name && [
      tr("恢复自动标题"),
      "refresh",
      () => {
        delete tab.name;
        saveLayout();
      },
    ],
    tab !== selectedTab &&
      tabLeaves(tab.layout).some((item) => item.target) && [
        tr("合并到当前标签页…"),
        "split",
        () => arrangeView({ tab }),
      ],
    terminalTabs.length > 1 && [
      tr("向前移动标签页"),
      "previous",
      index > 0 && (() => moveTab(tab, index - 1)),
    ],
    terminalTabs.length > 1 && [
      tr("向后移动标签页"),
      "next",
      index < terminalTabs.length - 1 && (() => moveTab(tab, index + 1)),
    ],
    null,
    terminalInTab(tab)
      ? [tr("隐藏，保持后台运行"), "minus", () => closeTab(tab)]
      : [tr("关闭标签页，保留会话"), "x", () => closeTab(tab)],
    terminalInTab(tab) && [tr("结束终端…"), "x", () => requestTabClose(tab), true],
  ];
}
let draggingTab,
  nextTabID = 0;
function terminalInTab(tab) {
  const target = tab.layout.target;
  if (tab === selectedTab && active?.missing && samePane(target, active.target)) return null;
  return isHostTerminal(target) ? target : null;
}
function requestTabClose(tab) {
  // A split layout can contain several unrelated hosts and agent sessions.
  // Only a tab representing one terminal has a single destructive target.
  const target = terminalInTab(tab);
  if (target) return endTerminal(target, tab.close);
  closeTab(tab);
}
function buildTab(tab) {
  const row = (tab.row = element("div", "", tabStrip));
  const button = (tab.button = element("button", "", row));
  button.id = "terminalTab" + ++nextTabID;
  button.setAttribute("role", "tab");
  button.setAttribute("aria-controls", "terminalPanel");
  button.setAttribute("aria-haspopup", "menu");
  button.setAttribute("aria-keyshortcuts", "ArrowDown Shift+F10");
  const showMenu = contextActions(row, () => tabMenu(tab));
  const close = (tab.close = element("button", "", row));
  tabPreview.bind(tab);
  icon(close, "x");
  close.onclick = () => requestTabClose(tab);
  button.onclick = () => {
    button.blur();
    if (tab === selectedTab) active.focus();
    else selectTab(tab);
  };
  row.onclick = (e) => {
    if (e.target === row) button.click();
  };
  button.ondblclick = () => renameTab(tab);
  button.onkeydown = (e) => {
    if (e.key === "ArrowDown" && !e.ctrlKey && !e.metaKey && !e.altKey && !e.shiftKey) {
      e.preventDefault();
      return tabPreview.enter(tab);
    }
    // Some browsers deliver Shift+F10 without a contextmenu event.
    if (e.key === "ContextMenu" || (e.shiftKey && e.key === "F10")) {
      e.preventDefault();
      return showMenu();
    }
    const step = { ArrowLeft: -1, ArrowRight: 1 }[e.key];
    if (step) {
      // Focus a background tab's menu without changing the merge destination.
      if (e.ctrlKey || e.metaKey) {
        e.preventDefault();
        return adjacentTab(tab, step).button.focus();
      }
      if (e.shiftKey) {
        e.preventDefault();
        moveTab(tab, terminalTabs.indexOf(tab) + step);
        return button.focus();
      }
      selectTab(adjacentTab(tab, step));
    } else if (e.key === "Home") selectTab(terminalTabs[0]);
    else if (e.key === "End") selectTab(terminalTabs.at(-1));
    else if (e.key === "Delete") requestTabClose(tab);
    else if (e.key === "F2") return renameTab(tab);
    else return;
    e.preventDefault();
    selectedTab.button.focus();
  };
  row.draggable = true;
  row.ondragstart = (e) => {
    if (row.querySelector("input")) return e.preventDefault();
    draggingTab = tab;
    e.dataTransfer.effectAllowed = "move";
    e.dataTransfer.setData("application/x-rex-tab", "tab");
  };
  row.ondragend = () => (draggingTab = null);
  row.ondragover = (e) => {
    if (draggingTab) e.preventDefault();
  };
  row.ondrop = (e) => {
    if (!draggingTab) return;
    e.preventDefault();
    moveTab(draggingTab, terminalTabs.indexOf(tab));
    draggingTab = null;
  };
}
function renderTabs() {
  if (!layoutReady) return;
  terminalTabs.forEach((tab, index) => {
    if (!tab.row) buildTab(tab);
    const { row, button, close } = tab;
    const selected = tab === selectedTab;
    const leaves = tabLeaves(tab.layout);
    const targets = leaves.map((item) => item.target).filter(Boolean);
    const title = tabTitle(tab, targets[0]);
    if (selected) {
      $("#terminalPanel").classList.toggle(
        "sessionInTab",
        leaves.length === 1 && title === targets[0]?.label,
      );
    }
    const records = targets.map((t) => window.workInfo?.(t)).filter(Boolean);
    const state = ["blocked", "error", "working", "done"].find((key) =>
      records.some((record) => record.state === key),
    );
    const status = records.find((record) => record.state === state)?.status;
    row.dataset.state = state || "";
    if (leaves.length > 1) row.dataset.panes = leaves.length;
    else delete row.dataset.panes;
    row.classList.toggle("selected", selected);
    button.setAttribute("aria-selected", selected);
    button.tabIndex = close.tabIndex = selected ? 0 : -1;
    if (button.textContent !== title) button.textContent = title;
    button.setAttribute("aria-description", tabPreview.description(targets));
    button.setAttribute(
      "aria-label",
      [title, leaves.length > 1 && countLabel(leaves.length, " 个窗格"), status]
        .filter(Boolean)
        .join(" · "),
    );
    const ends = terminalInTab(tab);
    close.title = tr(ends ? "结束终端" : "关闭标签页，保留会话");
    close.setAttribute("aria-label", tr(ends ? "结束终端" : "关闭标签页") + " · " + title);
    if (tabStrip.children[index] !== row)
      tabStrip.insertBefore(row, tabStrip.children[index] || null);
  });
  $("#terminalPanel").setAttribute("aria-labelledby", selectedTab.button.id);
  tabPreview.sync();
  renderWorkspaces();
  drawRecent();
}
$("#addTab").onclick = () => createSession(undefined, { newTab: true });
window.addEventListener("rex-language", () => {
  for (const group of workspaces) localizeResources(group.tabs);
  renderTabs();
});
