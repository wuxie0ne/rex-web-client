import type { makePane } from "./pane.ts";
import { mapLayout } from "../workspace/layout.ts";
import { isAgent, samePane } from "../workspace/target.ts";
import { fillEmptySplit } from "./arrange.ts";
import { $, element, icon, icons, localKey, storedJSON } from "./dom.ts";
import { followFiles, revealTerminal, syncFiles } from "./files.ts";
import { localizeTemplate, tr } from "./i18n.ts";
import { syncInspectorActions } from "./inspector.ts";
import { terminalInput } from "./page-input.ts";
import { paneStart } from "./pane-start.ts";
import { highlight, rememberPane } from "./session-list.ts";
import { rememberClosedView } from "./sessions.ts";
import { tabPreview } from "./tab-preview.ts";
import {
  closeTab,
  currentWorkspace,
  layoutReady,
  locatePane,
  openNewTab,
  saveLayout,
  selectTab,
  selectedTab,
  terminalTabs,
  useWorkspace,
  workspaceOf,
} from "./tabs.ts";
import { ade } from "./tasks.ts";
import { terminalCache } from "./terminal-cache.ts";
import { renderWorkspaces } from "./workspaces.ts";

let small;
let dark;
let prefs;
let template;
let original;
let contextActions;

const panels = new Set<ReturnType<typeof makePane>>();
let active,
  page = "panes";
const defaults = {
  placement: "left",
  density: "normal",
  latencyMode: "show",
  theme: "system",
  family: "JetBrains Mono",
  fontSize: 15,
  scrollback: 5000,
  autoFit: true,
};
function loadPreferences() {
  const saved = storedJSON(localStorage.porticoAppearance);
  const result = { ...defaults };
  for (const key of Object.keys(defaults)) {
    const value = saved?.[key];
    if (typeof value !== typeof defaults[key]) continue;
    if (
      typeof defaults[key] === "boolean" ||
      [...$("#" + key).options].some((o) => o.value === String(value))
    )
      result[key] = value;
  }
  return result;
}
let iconsReady = false;
let iconsLoading;
function terminalFontFamily(withIcons = iconsReady) {
  const icons = withIcons ? '"Portico Icons", ' : "";
  return `"Portico Symbols", ${icons}"${prefs.family}", "JetBrains Mono", "Microsoft YaHei UI", "PingFang SC", monospace`;
}
export function loadTerminalIcons() {
  // Change the stack once the icon face is ready so the first frame does
  // not wait on a large font and existing panes repaint with the new glyphs.
  iconsLoading ??= document.fonts
    .load('15px "Portico Icons"', "\uf120")
    .then((faces) => {
      if (!faces.length) return;
      iconsReady = true;
      for (const pane of [...panels, ...terminalCache]) {
        if (pane.term) pane.term.options.fontFamily = terminalFontFamily();
      }
    })
    .catch(() => {});
}
export function appearance() {
  const night =
    prefs.theme === "dark" || (prefs.theme === "system" && dark.matches);
  return {
    scrollback: [5000, 10000, 50000].includes(prefs.scrollback)
      ? prefs.scrollback
      : 5000,
    smoothScrollDuration:
      small.matches || matchMedia("(prefers-reduced-motion: reduce)").matches
        ? 0
        : 75,
    fontFamily: terminalFontFamily(),
    fontSize: small.matches ? Math.min(14, prefs.fontSize) : prefs.fontSize,
    theme: night
      ? {
          background: "#191a1e",
          foreground: "#e4e5ea",
          cursor: "#96adff",
          selectionBackground: "#474f74",
        }
      : {
          background: "#ffffff",
          foreground: "#272933",
          cursor: "#303447",
          selectionBackground: "#cddfff",
          black: "#171923",
          brightBlack: "#666c79",
          blue: "#214fb6",
          green: "#16734a",
          cyan: "#107381",
          red: "#bc3840",
          yellow: "#926014",
          magenta: "#94459b",
          brightBlue: "#3457cf",
          brightGreen: "#0f8150",
          brightCyan: "#037e98",
          brightRed: "#de4149",
          brightYellow: "#ae6914",
          brightMagenta: "#ad4595",
          white: "#777d88",
          brightWhite: "#626875",
        },
  };
}
function applyPrefs() {
  terminalCache.invalidate();
  const opt = appearance();
  document.body.dataset.placement = prefs.placement;
  document.body.dataset.density = prefs.density;
  document.documentElement.dataset.theme =
    opt.theme.background === "#ffffff" ? "light" : "dark";
  for (const k in prefs) {
    if (typeof prefs[k] === "boolean") $("#" + k).checked = prefs[k];
    else $("#" + k).value = prefs[k];
  }
  Object.assign($("#sample").style, {
    fontFamily: terminalFontFamily(true),
    fontSize: opt.fontSize + "px",
    lineHeight: "normal",
  });
  for (const p of panels) p.style();
  renderWorkspaces?.();
  syncFiles?.();
}
export function placeSettings() {
  const button = $("#machineOpen");
  const inBar = !small.matches && ($("aside").hidden ||
    (page === "panes" && $("main").classList.contains("immersive")));
  const parent = $(inBar ? "#tabBar" : "#sessionSidebar .brand");
  if (button.parentElement !== parent)
    parent.insertBefore(button, inBar ? $("#paneHistory") : null);
}

export function toggleSidebar(show) {
  $("aside").hidden = !show;
  placeSettings();
  $("#sidebar").setAttribute("aria-expanded", show);
  if (!small.matches) localStorage.showSessions = String(show);
  if (small.matches && show) {
    if (page === "panes") active?.cancelInput?.();
    if (page === "taskBoard") ade?.leave();
    page = "home";
    terminalInput.place();
    $("#machineOpen").classList.remove("selected");
    $("#overviewOpen").classList.remove("selected");
    syncInspectorActions?.();
    $("#work").hidden = true;
    document.body.dataset.page = page;
  }
}

// Deferred navigation and input grants can finish while the user is already
// navigating tabs, typing in a field or choosing an action.
export function canAutoFocusTerminal() {
  return (
    !small.matches &&
    page === "panes" &&
    !document.activeElement?.closest("article.focused :is(.agentScroll, .agentDelivery)") &&
    !document.activeElement?.closest(
      "#terminalTabs, #tabPreview, #contextActions, #filesDialog, dialog, :popover-open, input, [contenteditable=true]:not(.terminalSurface), textarea:not(.terminalInput)",
    )
  );
}
export function navigate(id) {
  if (id !== "panes") {
    active?.cancelInput?.();
    tabPreview.hide();
  }
  if (id !== "machines") $("#passwordSettings").open = false;
  if (page === "taskBoard" && id !== page) ade?.leave();
  page = id;
  terminalInput.place();
  document.body.dataset.page = id;
  $("#work").hidden = false;
  document
    .querySelectorAll<HTMLElement>(".page")
    .forEach((el) => (el.hidden = el.id !== id));
  if (small.matches) $("aside").hidden = true;
  else if (id !== "panes" && id !== "machines") $("aside").hidden = false;
  placeSettings();
  $("#sidebar").setAttribute("aria-expanded", !$("aside").hidden);
  for (const [button, view] of Object.entries({
    machineOpen: "machines",
    overviewOpen: "overview",
  }))
    $("#" + button).classList.toggle("selected", view === id);
  syncFiles?.();
  if (id === "panes")
    requestAnimationFrame(() => {
      if (canAutoFocusTerminal() && $("#panes").offsetWidth) active?.focus();
    });
}
export function goBack() {
  if (small.matches) toggleSidebar(true);
  else navigate("panes");
}
function responsive() {
  for (const el of document.querySelectorAll<HTMLElement>("aside [draggable]"))
    el.draggable = !small.matches;
  for (const p of panels) {
    p.root.classList.toggle("focused", active === p);
    if (small.matches) {
      p.term?.blur();
      p.title();
    }
  }
  if (page === "home" && !small.matches) navigate("panes");
  if (small.matches) toggleSidebar(page === "home");
  else toggleSidebar(localStorage.showSessions !== "false");
  applyPrefs();
}
export function focusPane(p) {
  const changed = active !== p;
  // A pointer action or a layout change can select a pane without moving DOM
  // focus. Never leave the old terminal listening for the next keystroke.
  if (changed) {
    active?.cancelInput?.();
    active?.term?.blur();
  }
  active = p;
  terminalInput.place();
  followFiles?.();
  for (const el of panels) el.root.classList.toggle("focused", el === p);
  if (changed && (isAgent(p.target) || (p.target && p.term && p.socket?.readyState === 1)))
    rememberPane(p.target);
  updateLayoutControls();
  highlight();
  saveLayout({ focusOnly: true });
}
export function splitGroup(direction, first, second, ratio = 1) {
  const group = document.createElement("div");
  group.className = "split " + direction;
  first.style.flexGrow = ratio;
  second.style.flexGrow = 2 - ratio;
  group.append(first);
  const bar = element("div", "", group);
  bar.className = "divider";
  bar.onpointerdown = (e) => {
    e.preventDefault();
    bar.setPointerCapture(e.pointerId);
  };
  bar.onpointermove = (e) => {
    if (!bar.hasPointerCapture(e.pointerId)) return;
    const r = group.getBoundingClientRect();
    const fraction =
      direction === "horizontal"
        ? (e.clientX - r.left) / r.width
        : (e.clientY - r.top) / r.height;
    const part = Math.min(1.65, Math.max(0.35, 2 * fraction));
    (group.firstElementChild as HTMLElement).style.flexGrow = String(part);
    (group.lastElementChild as HTMLElement).style.flexGrow = String(2 - part);
  };
  bar.onlostpointercapture = saveLayout;
  bar.ondblclick = () => {
    (group.firstElementChild as HTMLElement).style.flexGrow =
      (group.lastElementChild as HTMLElement).style.flexGrow = "1";
    saveLayout();
  };
  group.append(second);
  return group;
}
export function splitPane(p, direction, showChoices = true, before = false, ratio = 1) {
  if (!layoutReady || small.matches || panels.size >= 4 || !panels.has(p))
    return;
  const blank = {};
  if (showChoices) paneStart.remember(blank, p.target);
  selectedTab.layout = mapLayout(selectedTab.layout, (item) =>
    item !== p.leaf
      ? item
      : {
          direction,
          ratio,
          children: before ? [blank, item] : [item, blank],
        },
  );
  selectTab(selectedTab, { rebuild: true, focus: blank });
  return active;
}
export function clonePane() {
  const root = original.cloneNode(true);
  localizeTemplate(root);
  root.querySelectorAll("[id]").forEach((el) => el.removeAttribute("id"));
  return root;
}
export function unzoom() {
  $("#panes").classList.remove("zoomed");
  updateLayoutControls();
}
function updateLayoutControls() {
  for (const button of [$("#splitX"), $("#splitY")]) {
    button.disabled = panels.size >= 4;
    button.title = tr(
      button.disabled ? "每个标签页最多四个窗格" : button.dataset.msgTitle,
    );
  }
  const zoom = $("#zoom");
  const maximized = $("#panes").classList.contains("zoomed");
  zoom.disabled = panels.size < 2;
  zoom.title = tr(maximized ? "还原窗格" : "最大化窗格");
  zoom.setAttribute("aria-label", zoom.title);
  zoom.setAttribute("aria-pressed", maximized);
  zoom
    .querySelector("path")
    .setAttribute("d", maximized ? icons.restore : icons.zoom);
}

// A resource can move after opening. Keep its origin local to this browser,
// without recording focus hints in the shared split tree.
const resourceOpeners = new WeakMap();
function focusAfterClose(p) {
  if (p !== active) return active.leaf;
  const live = [...panels].filter((q) => q !== p && q.target && !q.missing);
  const source = resourceOpeners.get(p.target);
  const opener = live.find((q) => samePane(q.target, source));
  if (opener) return opener.leaf;

  // The panels are in layout order. Take the nearest occupied sibling
  // before looking outside this split (for example, past an empty pane).
  let child = p.root;
  while (child.parentElement.classList.contains("split")) {
    const group = child.parentElement;
    const peers = live.filter((q) => group.contains(q.root));
    if (peers.length)
      return (child === group.firstElementChild ? peers[0] : peers.at(-1)).leaf;
    child = group;
  }
}
export function closePane(p) {
  if (!panels.has(p)) return;
  unzoom();
  if (panels.size === 1) return closeTab(selectedTab);
  if (p.target) rememberClosedView(p);
  const focus = focusAfterClose(p);
  selectedTab.layout = mapLayout(selectedTab.layout, (item) =>
    item === p.leaf ? null : item,
  );
  selectTab(selectedTab, { rebuild: true, focus });
}

// Only an explicit desktop launch can move an existing view into a blank
// split. Links and the phone session list follow the view to its workspace.
export function openPane(target) {
  return visitPane(target, { fillSplit: !small.matches });
}
export function visitPane(target, { fillSplit = false } = {}) {
  const match = [...panels].find((p) => samePane(p.target, target));
  // selectTab handles navigation and inspector sync for every tab switch.
  if (!match) {
    const owner = workspaceOf(target);
    const location = locatePane(target, owner);
    if (fillSplit && fillEmptySplit(target, owner, location)) return;
    const switching = owner !== currentWorkspace;
    useWorkspace(owner);
    if (location) return selectTab(location.tab, { focus: location.leaf, target });
    if (switching) {
      const [first] = terminalTabs;
      if (terminalTabs.length === 1 && !first.layout.children && !first.layout.target) {
        first.layout = { target, active: true };
        return selectTab(first, { target });
      }
      return openNewTab(target);
    }
    if (active.target || (small.matches && panels.size > 1))
      return openNewTab(target);
  } else focusPane(match);
  navigate("panes");
  revealTerminal?.();
  if (!match) return active.open(target);
  // Repeated clicks must not restart a handshake or interrupt a transfer.
  if ((match.attaching && match.socket?.readyState <= 1) ||
      (match.socket?.readyState === 1 && match.busy()) || match.reusable())
    return match.focus();
  match.open(target);
}
export function currentTarget() { return active?.target; }

// Keep touch controls above the software keyboard without resizing the PTY.
function viewportHeight() {
  const viewport = window.visualViewport;
  document.body.style.height =
    small.matches && viewport?.scale === 1 ? viewport.height + "px" : "";
  document.body.style.setProperty(
    "--visible-height",
    document.body.style.height,
  );
}
export function positionPopup(box, x, y, above = y) {
  const top =
    y + box.offsetHeight > innerHeight - 6 && above > box.offsetHeight + 6
      ? above - box.offsetHeight
      : y;
  box.style.left =
    Math.max(6, Math.min(x, innerWidth - box.offsetWidth - 6)) + "px";
  box.style.top =
    Math.max(6, Math.min(top, innerHeight - box.offsetHeight - 6)) + "px";
}
export function showPopup(box, anchor, fallback?) {
  box.showPopover();
  const place = () => {
    if (!box.matches(":popover-open")) return;
    if (!anchor.isConnected || !anchor.getClientRects().length) {
      if (!fallback?.getClientRects().length) return box.hidePopover();
      const r = box.getBoundingClientRect();
      return positionPopup(box, r.left, r.top);
    }
    const r = anchor.getBoundingClientRect();
    positionPopup(box, r.left, r.bottom + 5, r.top - 5);
  };
  place();
  const observer = new ResizeObserver(place);
  observer.observe(box);
  window.addEventListener("resize", place);
  document.addEventListener("scroll", place, true);
  box.addEventListener(
    "beforetoggle",
    () => {
      observer.disconnect();
      window.removeEventListener("resize", place);
      document.removeEventListener("scroll", place, true);
    },
    { once: true },
  );
}
export function confirmAction(anchor, { title, detail, accept, danger = false, run }) {
  const box = element("div", "", anchor.parentElement);
  box.className = "floating confirmation";
  box.popover = "auto";
  box.setAttribute("role", "alertdialog");
  box.setAttribute("aria-label", title);
  element("strong", title, box);
  element("p", detail, box);
  const error = element("p", "", box);
  error.setAttribute("role", "alert");
  const controls = element("div", "", box);
  const cancel = element("button", tr("取消"), controls);
  const ok = element("button", accept, controls);
  ok.className = danger ? "primary danger" : "primary";
  cancel.onclick = () => box.hidePopover();
  ok.onclick = async () => {
    if (ok.disabled || !anchor.isConnected) return;
    ok.disabled = cancel.disabled = true;
    try {
      await run();
      if (box.matches(":popover-open")) box.hidePopover();
    } catch (e) {
      error.textContent = e.message;
      ok.disabled = cancel.disabled = false;
    }
  };
  box.ontoggle = () => {
    if (!box.matches(":popover-open")) box.remove();
  };
  showPopup(box, anchor);
  cancel.focus({ preventScroll: true });
}
export function askConfirm(anchor, { title, detail = "", accept, danger = false }) {
  return new Promise((resolve) => {
    let settled = false;
    const finish = (value) => {
      if (settled) return;
      settled = true;
      resolve(value);
    };
    const target = anchor?.isConnected ? anchor : document.body;
    const box = element("div", "", document.body);
    box.className = "floating confirmation";
    box.popover = "auto";
    box.setAttribute("role", "alertdialog");
    box.setAttribute("aria-label", title);
    element("strong", title, box);
    if (detail) element("p", detail, box);
    const controls = element("div", "", box);
    const cancel = element("button", tr("取消"), controls);
    const ok = element("button", accept, controls);
    ok.className = danger ? "primary danger" : "primary";
    cancel.onclick = () => {
      finish(false);
      if (box.matches(":popover-open")) box.hidePopover();
    };
    ok.onclick = () => {
      finish(true);
      if (box.matches(":popover-open")) box.hidePopover();
    };
    box.ontoggle = () => {
      if (!box.matches(":popover-open")) {
        finish(false);
        box.remove();
      }
    };
    if (target === document.body) {
      box.showPopover();
      positionPopup(
        box,
        Math.max(6, (innerWidth - box.offsetWidth) / 2),
        Math.max(6, (innerHeight - box.offsetHeight) / 3),
      );
    } else showPopup(box, target);
    cancel.focus({ preventScroll: true });
  });
}
export function focusPaneIndex(index) {
  if (small.matches || page !== "panes" || panels.size < 2) return;
  const order = [...document.querySelectorAll("#terminalPanel article")];
  const target = order[index];
  if (!target) return;
  const p = [...panels].find((item) => item.root === target);
  if (p) {
    focusPane(p);
    p.focus();
  }
}
export function focusPaneDirection(direction) {
  if (small.matches || page !== "panes" || panels.size < 2 || !active) return;
  const origin = active.root.getBoundingClientRect();
  const ox = origin.left + origin.width / 2;
  const oy = origin.top + origin.height / 2;
  let best = null,
    bestScore = Infinity;
  for (const p of panels) {
    if (p === active) continue;
    const r = p.root.getBoundingClientRect();
    if (!r.width || !r.height) continue;
    const dx = r.left + r.width / 2 - ox;
    const dy = r.top + r.height / 2 - oy;
    const matches =
      (direction === "left" && dx < -10) ||
      (direction === "right" && dx > 10) ||
      (direction === "up" && dy < -10) ||
      (direction === "down" && dy > 10);
    if (!matches) continue;
    const primary =
      direction === "left" || direction === "right"
        ? Math.abs(dx)
        : Math.abs(dy);
    const cross =
      direction === "left" || direction === "right"
        ? Math.abs(dy)
        : Math.abs(dx);
    const score = primary + cross * 1.5;
    if (score < bestScore) {
      bestScore = score;
      best = p;
    }
  }
  if (best) {
    focusPane(best);
    best.focus();
  }
}
export function inlineRename(row, trigger, value, title, limit, commit) {
  if (row.querySelector(".rowRename")) return;
  const edit = element("div", "", row);
  edit.className = "rowRename";
  const field = element("input", "", edit);

  field.setAttribute("aria-label", title);
  field.autocomplete = "off";
  field.maxLength = limit;
  field.value = value;
  const save = element("button", "", edit),
    cancel = element("button", "", edit);
  save.title = tr("保存名称");
  cancel.title = tr("取消改名");
  icon(save, "check");
  icon(cancel, "x");
  const close = () => {
    const focused = edit.contains(document.activeElement);
    edit.remove();
    if (focused) trigger.focus({ preventScroll: true });
  };
  save.onmousedown = cancel.onmousedown = (e) => e.preventDefault();
  cancel.onclick = close;
  edit.onfocusout = (e) => {
    if (!save.disabled && !edit.contains(e.relatedTarget)) edit.remove();
  };
  edit.onkeydown = (e) => {
    if (e.isComposing || save.disabled) return;
    if (e.key === "Escape") close();
    if (e.key === "Enter" && e.target === field) save.click();
  };
  field.oninput = () => field.setCustomValidity("");
  save.onclick = async () => {
    const label = field.value.trim();
    if (!label) {
      field.setCustomValidity(tr("请输入名称"));
      field.reportValidity();
      return;
    }
    if (label === value) return close();
    save.disabled = cancel.disabled = field.readOnly = true;
    try {
      await commit(label);
      close();
    } catch (e) {
      save.disabled = cancel.disabled = field.readOnly = false;
      field.setCustomValidity(e.message);
      field.reportValidity();
    }
  };
  field.focus({ preventScroll: true });
  field.select();
}

export function initWorkspace() {
  document
    .querySelectorAll<HTMLElement>("[data-icon]")
    .forEach((el) => icon(el, el.dataset.icon));
  small = matchMedia(
      "(max-width: 760px), (pointer: coarse) and (max-width: 960px)",
    );
  dark = matchMedia("(prefers-color-scheme: dark)");
  for (let i = 11; i <= 24; i++) $("#fontSize").add(new Option(i + " px", String(i)));
  prefs = loadPreferences();
  for (const k in defaults)
    $("#" + k).onchange = (e) => {
      const el = e.target;
      prefs[k] =
        typeof defaults[k] === "number"
          ? Number(el.value)
          : typeof defaults[k] === "boolean"
            ? el.checked
            : el.value;
      localStorage.porticoAppearance = JSON.stringify(prefs);
      applyPrefs();
    };
  $("#defaults").onclick = () => {
    prefs = { ...defaults };
    localStorage.removeItem("porticoAppearance");
    applyPrefs();
  };
  dark.onchange = applyPrefs;
  applyPrefs();
  $("#terminalHome").onclick = () => {
    if (small.matches && !active?.target) return toggleSidebar(true);
    navigate("panes");
    revealTerminal?.();
  };
  small.onchange = responsive;
  $("#sidebar").onclick = () => toggleSidebar($("aside").hidden);
  $("#splitX").onclick = () => splitPane(active, "horizontal");
  $("#splitY").onclick = () => splitPane(active, "vertical");
  $("#zoom").onclick = () => {
    $("#panes").classList.toggle("zoomed");
    updateLayoutControls();
    active.focus();
  };
  window.addEventListener("portico-language", updateLayoutControls);
  template = $("article");
  template.querySelectorAll("[id]").forEach((el) => (el.dataset.part = el.id));
  original = template.cloneNode(true);
  window.visualViewport?.addEventListener("resize", viewportHeight);
  small.addEventListener("change", viewportHeight);
  viewportHeight();

  // Resolve actions at open time, so each menu belongs to the clicked pane or file.
  contextActions = (() => {
    const sources = new WeakMap();
    const menu = document.createElement("div");
    menu.id = "contextActions";
    menu.setAttribute("role", "menu");
    menu.hidden = true;
    menu.tabIndex = -1;
    document.body.append(menu);
    let previous;
    function dismiss(restore = false) {
      if (menu.hidden) return;
      menu.hidden = true;
      menu.replaceChildren();
      if (restore && previous?.isConnected)
        previous.focus({ preventScroll: true });
      previous = null;
    }
    document.addEventListener(
      "contextmenu",
      (e) => {
        dismiss();
        if (
          e.shiftKey ||
          e.pointerType === "touch" ||
          (e.target as Element).closest("input,select,textarea:not(.terminalInput)")
        )
          return;
        const owner = e.composedPath().find((el) => sources.has(el));
        if (!owner) return;
        open(owner, owner, e);
      },
      true,
    );
    function open(owner, trigger, e?) {
      const actions = sources.get(owner)(e);
      if (!actions) return;
      e?.preventDefault();
      e?.stopPropagation();
      if (!actions.length) return;
      previous = document.activeElement;
      let divider = false;
      for (const action of actions) {
        if (action === null) {
          divider = !!menu.childElementCount;
          continue;
        }
        if (!action) continue;
        if (divider) menu.append(document.createElement("hr"));
        divider = false;
        const [label, glyph, run, danger, hint] = action;
        const btn = element("button", label, menu);
        btn.setAttribute("role", "menuitem");
        btn.tabIndex = -1;
        btn.disabled = !run;
        if (hint) {
          btn.dataset.hint = hint;
          btn.setAttribute("aria-label", label);
          btn.setAttribute("aria-description", hint);
        }
        if (danger) btn.className = "danger";
        icon(btn, glyph);
        btn.onclick = (event) => {
          // An outside click would clear the selection just made by Select All.
          event.stopPropagation();
          dismiss(true);
          if (owner.isConnected && owner.getClientRects().length) run();
        };
      }
      menu.hidden = false;
      const rect = trigger.getBoundingClientRect();
      if (e && (e.clientX || e.clientY))
        positionPopup(menu, e.clientX, e.clientY);
      else positionPopup(menu, rect.left, rect.bottom + 4, rect.top - 4);
      menu.focus({ preventScroll: true });
    }
    menu.onkeydown = (e) => {
      // Let the browser continue tabbing from the restored trigger.
      if (e.key === "Tab" && (localKey(e) || localKey(e, "Shift"))) return dismiss(true);
      if (!localKey(e)) return;
      const items = [...menu.querySelectorAll<HTMLButtonElement>("button:enabled")];
      const index = items.indexOf(document.activeElement as HTMLButtonElement);
      if (e.key === "Escape") dismiss(true);
      else if (!items.length) return;
      else if (e.key === "Home") items[0].focus();
      else if (e.key === "End" || (index === -1 && e.key === "ArrowUp"))
        items.at(-1).focus();
      else if (["ArrowUp", "ArrowDown"].includes(e.key))
        items[
          (index + (e.key === "ArrowDown" ? 1 : -1) + items.length) % items.length
        ].focus();
      else return;
      e.preventDefault();
    };
    for (const type of ["pointerdown", "wheel", "focusin"])
      document.addEventListener(
        type,
        (e) => {
          if (!menu.contains(e.target as Node)) dismiss();
        },
        true,
      );
    for (const type of ["resize", "blur"])
      window.addEventListener(type, () => dismiss());
    return (el, get, trigger) => {
      sources.set(el, get);
      const show = () => {
        dismiss();
        open(el, trigger || el);
      };
      if (trigger) {
        trigger.setAttribute("aria-haspopup", "menu");
        trigger.onclick = show;
      }
      return show;
    };
  })();
}

export {
  small,
  panels,
  active,
  page,
  prefs,
  iconsReady,
  iconsLoading,
  resourceOpeners,
  template,
  contextActions,
};
