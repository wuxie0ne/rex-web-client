// Plan against the two split trees first. A canceled drag or a full tab must
// leave both the views and the session's workspace untouched.
const positions = {
  left: ["向左分屏", "left"],
  top: ["向上分屏", "up"],
  right: ["向右分屏", "left"],
  bottom: ["向下分屏", "down"],
};
function layoutFocus(layout) {
  const leaves = tabLeaves(layout);
  return leaves.find((item) => item.active) || leaves[0];
}
function paneSource(panel) {
  return { panel, target: panel.target };
}
function planPlacement(source, tab, anchor, side) {
  if (!layoutReady || !form.hidden || !terminalTabs.includes(tab)) return;
  const { panel, target } = source;
  if (!source.tab && (!validTarget(target) || !machine(target.host)?.available))
    return;
  if (panel && (!panels.has(panel) || panel.target !== target)) return;
  if (
    source.tab &&
    (!terminalTabs.includes(source.tab) ||
      source.tab === tab ||
      !tabLeaves(source.tab.layout).some((item) => item.target))
  )
    return;
  const owner = target && workspaceOf(target);
  const from = source.tab || tabForTarget(target, owner);
  const existing =
    from &&
    tabLeaves(from.layout).find((item) => samePane(item.target, target));
  const moving = source.tab?.layout || existing || { target };
  const focus = layoutFocus(moving);
  if (side === "detach") {
    if (!panel || !from || panels.size === 1) return;
    return { label: "移至新标签页", from, moving, focus, side };
  }
  if (!tabLeaves(tab.layout).includes(anchor) || anchor === moving) return;
  if (!anchor.target) side = "center";
  else if (source.tab && side === "center") side = "right";
  // A title dragged onto a pane trades positions. A session from the list
  // replaces just the destination view, keeping the old session alive.
  const swap = side === "center" && anchor.target && (panel || from === tab);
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
  const edit = (item) =>
    item === anchor ? insert : item === moving ? (swap ? anchor : null) : item;
  const layout = mapLayout(tab.layout, edit);
  const label =
    positions[side]?.[0] ||
    (!anchor.target ? "填入窗格" : swap ? "交换窗格" : "替换当前视图");
  if (tabLeaves(layout).length > 4)
    return { label, error: "每个标签页最多四个窗格" };
  return {
    from,
    moving,
    focus,
    layout,
    label,
    side,
    remaining:
      from && from !== tab && !source.tab ? mapLayout(from.layout, edit) : null,
    transfer: owner && owner !== currentWorkspace,
    replaced: side === "center" && !swap && anchor.target,
    writable: source.writable ?? (!existing && !source.tab ? true : undefined),
  };
}

function placeView(source, tab, anchor, side, confirmed = false) {
  const plan = planPlacement(source, tab, anchor, side);
  if (!plan || plan.error) {
    undoNotice(tr(plan?.error || "布局已更改，请重新选择"), null, 3000);
    return;
  }
  const {
    from,
    moving,
    focus,
    layout,
    remaining,
    transfer,
    replaced,
    writable,
  } = plan;
  if (transfer && !confirmed) {
    const destination = currentWorkspace;
    const pane = [...panels].find((p) => p.leaf === anchor);
    confirmAction(pane?.root.querySelector("nav") || tab.button, {
      title: tr("移至工作区") + " · " + workspaceLabel(destination),
      detail:
        routeName(source.target) +
        " · " +
        tr("此会话的所有窗格将一起移入当前工作区。"),
      accept: tr("移动"),
      run: () => {
        if (destination === currentWorkspace)
          placeView(source, tab, anchor, side, true);
      },
    });
    return;
  }
  if (side === "detach") {
    from.layout = mapLayout(from.layout, (item) =>
      item === moving ? null : item,
    );
    tab = { layout: moving };
    terminalTabs.splice(terminalTabs.indexOf(from) + 1, 0, tab);
  } else {
    if (replaced) {
      const displaced = [...panels].find((p) => samePane(p.target, replaced));
      if (displaced) rememberClosedView(displaced);
    }
    if (from && from !== tab) {
      if (remaining) from.layout = remaining;
      else
        removeTab(
          from,
          source.tab ? currentWorkspace : workspaceOf(source.target),
        );
    }
    tab.layout = layout;
    if (transfer) transferSession(source.target, currentWorkspace);
  }
  selectTab(tab, { rebuild: true, focus, target: focus.target, writable });
}

// Keep the pointer and keyboard paths on the same placement rules.
function arrangeView(source) {
  const dialog = $("#arrangeDialog"),
    destination = $("#arrangeDestination");
  const choices = [];
  destination.replaceChildren();
  for (const tab of terminalTabs) {
    if (tab === source.tab || (!source.panel && tab !== selectedTab)) continue;
    for (const item of tabLeaves(tab.layout)) {
      if (samePane(item.target, source.target)) continue;
      const title = item.target ? routeName(item.target) : tr("空窗格");
      const opt = new Option(
        terminalTabs.indexOf(tab) +
          1 +
          " · " +
          (tab.name ? tab.name + " / " : "") +
          title,
      );
      choices.push({ tab, item });
      destination.add(opt);
      if (item === active.leaf) opt.selected = true;
    }
  }
  if (!choices.length) return;
  $("#arrangeTitle").textContent = tr(
    source.tab ? "合并到当前标签页" : "移动窗格",
  );
  $("#arrangeSource").textContent = source.tab
    ? source.tab.button.textContent
    : routeName(source.target);
  const grid = $("#placementGrid");
  function draw() {
    const { tab, item } = choices[destination.selectedIndex];
    grid.replaceChildren();
    let problem = "";
    for (const side of ["top", "left", "center", "right", "bottom"]) {
      const plan = planPlacement(source, tab, item, side);
      if (!plan) continue;
      if (plan.error) problem = tr(plan.error);
      if (
        (side !== "center" && !item.target) ||
        (side === "center" && item.target && source.tab)
      )
        continue;
      const button = element("button", tr(plan.label), grid);
      button.dataset.side = side;
      icon(button, positions[side]?.[1] || "replace");
      button.disabled = !!plan.error;
      button.onclick = () => {
        dialog.close();
        placeView(source, tab, item, side);
      };
    }
    $("#placementHint").textContent = problem;
  }
  destination.onchange = draw;
  draw();
  dialog.showModal();
  destination.focus();
}
$("#arrangeCancel").onclick = () => $("#arrangeDialog").close();

function sessionPlacementAction(target) {
  if (
    !target ||
    small.matches ||
    page !== "panes" ||
    !$("#panes").offsetWidth ||
    samePane(active.target, target)
  )
    return;
  return [tr("移入当前标签页…"), "split", () => arrangeView({ target })];
}
function detachPane(panel) {
  placeView(paneSource(panel), selectedTab, null, "detach");
}
function fillEmptySplit(target, writable) {
  if (
    !layoutReady ||
    small.matches ||
    page !== "panes" ||
    active.target ||
    panels.size === 1 ||
    !$("#panes").offsetWidth
  )
    return false;
  if (workspaceOf(target) === currentWorkspace && !tabForTarget(target))
    return false;
  placeView({ target, writable }, selectedTab, active.leaf, "center");
  return true;
}

(() => {
  const container = $("#panes"),
    preview = $("#paneDropPreview");
  let dragged;
  container.addEventListener("dragstart", (e) => {
    if (!e.target.closest(".paneTitle")) return;
    const p = [...panels].find((p) => p.root.contains(e.target));
    if (!p?.target || small.matches || e.target.closest("input"))
      return e.preventDefault();
    dragged = paneSource(p);
    e.dataTransfer.effectAllowed = "move";
    e.dataTransfer.setData("application/x-rex-pane", "1");
  });
  function sourceFor(e) {
    const types = e.dataTransfer.types;
    if (dragged && types.includes("application/x-rex-pane")) return dragged;
    if (draggingTab && types.includes("application/x-rex-tab"))
      return { tab: draggingTab };
    const target = movingSession || sessionDrag?.target;
    if (target && types.includes("application/x-rex-session"))
      return { target };
  }
  // xterm can replace the element under the pointer between dragover and
  // drop (for example, during a fit). Keep the article itself as the target.
  document.addEventListener("dragstart", (e) => {
    if (!small.matches && sourceFor(e)) container.classList.add("arranging");
  });
  function hit(e, source) {
    const panel = [...panels].find((p) => p.root.contains(e.target));
    if (panel) {
      const rect = panel.root.getBoundingClientRect();
      const x = (e.clientX - rect.left) / rect.width,
        y = (e.clientY - rect.top) / rect.height;
      const edges = { left: x, right: 1 - x, top: y, bottom: 1 - y };
      const nearest = Object.keys(edges).sort((a, b) => edges[a] - edges[b])[0];
      const side = edges[nearest] < 0.26 ? nearest : "center";
      return { tab: selectedTab, item: panel.leaf, side, rect };
    }
    if (source.tab || !e.target.closest("#tabBar")) return;
    const tab = terminalTabs.find((t) => t.row.contains(e.target));
    if (tab) {
      const leaves = tabLeaves(tab.layout);
      if (leaves.some((item) => samePane(item.target, source.target))) return;
      return {
        tab,
        item: leaves.find((item) => !item.target) || layoutFocus(tab.layout),
        side: "right",
        rect: tab.row.getBoundingClientRect(),
      };
    }
    if (
      !source.panel ||
      e.target.closest("#sidebar,#workspacePicker,.layoutActions")
    )
      return;
    return {
      tab: selectedTab,
      side: "detach",
      rect: $("#addTab").getBoundingClientRect(),
    };
  }
  function show(plan, rect, bar) {
    let { left, top, width, height } = rect;
    const side = plan.side;
    if (!bar && !plan.error) {
      if (side === "top" || side === "bottom") height /= 2;
      if (side === "left" || side === "right") width /= 2;
      if (side === "bottom") top += height;
      if (side === "right") left += width;
    }
    const label =
      plan.error || (bar && side !== "detach" ? "移入标签页" : plan.label);
    preview.classList.toggle("invalid", !!plan.error);
    preview.classList.toggle("atBar", bar);
    if (preview.dataset.label !== tr(label)) preview.dataset.label = tr(label);
    Object.assign(preview.style, {
      left: left + "px",
      top: top + "px",
      width: width + "px",
      height: height + "px",
    });
    preview.hidden = false;
  }
  function handle(e) {
    if (small.matches) return;
    const source = sourceFor(e);
    if (!source) return;
    const dest = hit(e, source);
    if (!dest) {
      preview.hidden = true;
      return;
    }
    e.preventDefault();
    e.stopPropagation();
    const plan = planPlacement(source, dest.tab, dest.item, dest.side);
    if (e.type !== "drop") {
      e.dataTransfer.dropEffect = plan && !plan.error ? "move" : "none";
      if (plan) show(plan, dest.rect, !!e.target.closest("#tabBar"));
      else preview.hidden = true;
      return;
    }
    clear();
    movingSession = draggingTab = null;
    clearDrop();
    sessionDrag = null;
    document
      .querySelectorAll("aside .dragging, aside .dropHere")
      .forEach((row) => row.classList.remove("dragging", "dropHere"));
    if (plan && !plan.error) placeView(source, dest.tab, dest.item, dest.side);
  }
  function clear() {
    if (
      !dragged &&
      preview.hidden &&
      !container.classList.contains("arranging")
    )
      return;
    container.classList.remove("arranging");
    preview.hidden = true;
    dragged = null;
  }
  container.addEventListener("dragenter", handle, true);
  container.addEventListener("dragover", handle, true);
  container.addEventListener("drop", handle, true);
  container.addEventListener("dragleave", (e) => {
    if (!container.contains(e.relatedTarget)) preview.hidden = true;
  });
  document.addEventListener("dragend", clear, true);
  document.addEventListener("drop", clear);
  document.addEventListener("pointerdown", clear, true);
  window.addEventListener("blur", clear);
})();
