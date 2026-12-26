import { reviewingPane } from "./changes.js";
import { $ } from "./dom.js";
import { syncFiles } from "./files.js";
import { tr } from "./i18n.js";
import { displayHost, machine } from "./machines.js";
import { workInfo } from "./overview.js";
import { routeName } from "./session-list.js";
import { active, page, prefs, small } from "./workspace.js";

let syncInspectorActions;

// Files, Git and Details share one inspector and one editor. A short look
// into a split should leave the foreground and background PTY grids alone.
export function inspectorLayout(panel, close) {
  const work = $("#work"), panes = $("#panes"), grid = $("#terminalPanel");
  const dock = $("#inspectorDock"), caption = $("#inspectorOrigin");
  const actions = $("#inspectorActions"), files = $("#filesButton"), git = $("#paneChanges");
  const side = $("#sessionSidebar .brand"), settings = $("#machineOpen");
  let preferred, floating = false, origin, target;

  // Keep one Files control and its live transfer badge. Outside the
  // desktop tab bar the sidebar is still the way to open the inspector.
  syncInspectorActions = () => {
    const desktop = page === "panes" && !small.matches;
    const parent = desktop ? actions : side;
    if (files.parentElement !== parent)
      parent.insertBefore(files, desktop ? git : settings);
    const tab = !panel.hidden && panel.dataset.inspector;
    files.classList.toggle("selected", tab === "files");
    files.setAttribute("aria-pressed", String(tab === "files"));
    git.setAttribute("aria-pressed", String(tab === "changes" && !!reviewingPane?.()));
    const pane = active;
    const host = pane?.target && machine(pane.target.host);
    git.disabled = !host?.available || !host.files || pane.missing;
    const label = tr("查看当前窗格的 Git 变更");
    git.setAttribute("aria-label", label);
    git.title = !host ? label : !host.files ? tr("此主机不提供 Git 变更") :
      [label, routeName(pane.target), workInfo?.(pane.target)?.program].filter(Boolean).join(" · ");
  };

  function neededWidth(node) {
    if (!node?.classList.contains("split")) return 290;
    const left = node.firstElementChild, right = node.lastElementChild;
    const a = neededWidth(left), b = neededWidth(right);
    if (node.classList.contains("vertical")) return Math.max(a, b);
    const ratio = (Number(left.style.flexGrow) || 1) / 2;
    return Math.max(a / ratio, b / (1 - ratio)) + 22;
  }

  function start() {
    if (!panel.hidden || small.matches) return;
    const split = !panes.classList.contains("zoomed") && grid.firstElementChild?.classList.contains("split");
    // Decide once per opening. The tree, reader and tabs must not change
    // the placement underneath a click or in response to a resize.
    floating = preferred ?? (split || work.clientWidth < 900);
  }

  function place() {
    const r = work.getBoundingClientRect();
    const p = origin?.root.getBoundingClientRect();
    const before = p?.width ? p.left - r.left : 0;
    const after = p?.width ? r.right - p.right : 0;
    const space = Math.max(before, after);
    const left = space > 10 ? before > after : prefs.placement === "right";
    const width = space > 10 ? Math.max(320, space - 7) : Math.max(460, r.width * 0.56);
    panel.classList.toggle("inspectorLeft", left);
    panel.style.setProperty("--floatWidth", Math.round(Math.min(width, 980)) + "px");
    panel.style.setProperty("--floatTop", Math.max(0, grid.getBoundingClientRect().top - r.top) + "px");
  }

  function fit() {
    const side = !small.matches && !panel.hidden;
    const overlay = side && floating;
    panel.classList.toggle("floatingInspector", overlay);
    work.classList.toggle("filesOnly", side && !overlay && work.clientWidth < 580);
    if (!side) return;
    if (overlay) return place();
    const minimum = panes.classList.contains("zoomed")
      ? 320 : Math.max(320, neededWidth(grid.firstElementChild));
    const available = Math.floor(work.clientWidth - minimum);
    const cap = available >= 260 ? available : Math.max(260, Math.floor(work.clientWidth - 320));
    panel.style.setProperty("--available", cap + "px");
  }

  function sync(full) {
    syncInspectorActions();
    const overlay = floating && !small.matches && !panel.hidden;
    const pane = overlay ? active : null;
    if (pane !== origin) {
      if (origin) observer.unobserve(origin.root);
      if (pane) observer.observe(pane.root);
      origin = pane;
    }
    target = origin?.target;
    caption.hidden = !target;
    if (target) {
      caption.textContent = [displayHost(target.host), target.label].filter(Boolean).join(" / ");
      caption.title = tr("来源窗格") + " · " + caption.textContent;
    } else caption.textContent = caption.title = "";
    dock.title = tr(overlay ? "停靠在窗格旁" : "浮动查看");
    dock.setAttribute("aria-label", dock.title);
    dock.setAttribute("aria-pressed", String(!overlay));
    panel.classList.toggle("floatExpanded", overlay && full);
    document.body.classList.toggle("fullReader", full && !overlay && !panel.hidden && !small.matches);
    fit();
  }

  dock.onclick = () => {
    preferred = floating = !floating;
    syncFiles();
  };
  const observer = new ResizeObserver(fit);
  observer.observe(work);
  observer.observe(grid);
  new MutationObserver(fit).observe(panes, { attributes: true, attributeFilter: ["class"] });
  panel.addEventListener("keydown", (event) => {
    if (!origin || event.key !== "Escape" || event.defaultPrevented ||
        event.isComposing || event.keyCode === 229 || event.target.matches("select") ||
        document.querySelector(":popover-open, dialog[open]:not(.terminalDraft)")) return;
    event.preventDefault();
    event.stopPropagation();
    close();
  });
  return {
    start, sync, fit,
    get floating() { return floating && !small.matches; },
    moved() {
      return origin && (origin !== active || target !== origin.target);
    },
  };
}

export { syncInspectorActions };
