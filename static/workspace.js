const $ = (s) => document.querySelector(s);
const icons = {
  tasks: "M9 5h12M9 12h12M9 19h12M2 5l1.5 1.5L6 3M2 12l1.5 1.5L6 10M2 19h4",
  inbox: "M3 12l3-8h12l3 8v7H3zM3 12h5l2 3h4l2-3h5",
  branch: "M6 3v12M18 9a6 6 0 0 1-6 6H6M6 15a3 3 0 1 0 0 6 3 3 0 0 0 0-6M18 3a3 3 0 1 0 0 6 3 3 0 0 0 0-6",
  keyboard:
    "M2 5h20v14H2zM6 9h.4m3.5 0h.4m3.5 0h.4m3.5 0h.4M6 12h.4m3.5 0h.4m3.5 0h.4m3.5 0h.4M8 15h8",
  command:
    "M9 9V6a3 3 0 1 0-3 3h12a3 3 0 1 0-3-3v12a3 3 0 1 0 3-3H6a3 3 0 1 0 3 3Z",
  bell: "M5 10a7 7 0 0 1 14 0c0 4 2 5 2 7H3c0-2 2-3 2-7m5 10a2.5 2.5 0 0 0 4 0",
  next: "M4 12h13m-5-5 5 5-5 5M20 5v14",
  previous: "M4 8h14l-4-4m4 12H4l4 4",
  theme: "M12 3a9 9 0 1 0 0 18 9 9 0 1 0 0-18M12 3v18",
  folderTerm: "M3 5h7l2 3h9v12H3zM7 11l3 3-3 3m6-1h4",
  paperclip:
    "M20 11L11 20a6 6 0 0 1-8-9l9-9a4 4 0 0 1 6 6l-9 9a2 2 0 1 1-3-3l8-8",
  external: "M14 4h6v6M20 4 10 14M10 5H4v15h15v-6",
  right: "m9 5 7 7-7 7",
  left: "M20 12H4m7-7-7 7 7 7",
  replace: "M3 8h17m-4-4 4 4-4 4M21 16H4m4 4-4-4 4-4",
  unlock: "M3 10h14v11H3z M13 10V7a4 4 0 0 1 8 0v1 M10 14v3",
  restore: "M20 10h-6V4m0 6 6-6M4 14h6v6m0-6-6 6",
  network:
    "M12 3a9 9 0 1 0 0 18 9 9 0 1 0 0-18M3 12h18M12 3q-8 9 0 18 8-9 0-18",
  cloud:
    "M7 19h11a4.5 4.5 0 1 0-.75-8.94 6.5 6.5 0 0 0-12.63-1.3A5.25 5.25 0 0 0 7 19Z",
  cube: "M12 2 3 7v10l9 5 9-5V7ZM3 7l9 5 9-5M12 12v10",
  code: "m7 6-6 6 6 6m10-12 6 6-6 6M14 4l-4 16",
  bolt: "M14 2 4 14h7l-1 8 10-12h-7z",
  chip: "M5 5h14v14H5zM9 9h6v6H9zM9 2v3m6-3v3M9 19v3m6-3v3M2 9h3m-3 6h3m14-6h3m-3 6h3",
  info: "M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M12 11v5m0-9v.5",
  error: "M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M12 7v6m0 3v.5",
  trash: "M3 6h18M9 6V3h6v3M6 6l1 15h10l1-15M10 10v7m4-7v7",
  logout: "M10 3H4v18h6 M9 12h12m-5-5 5 5-5 5",
  lock: "M5 10h14v11H5z M8 10V7a4 4 0 0 1 8 0v3 M12 14v3",
  down: "M12 4v16m-7-7 7 7 7-7",
  up: "M12 20V4m-7 7 7-7 7 7",
  check: "M4 12l5 5L20 6",
  pencil: "M4 16L16 4a2.8 2.8 0 0 1 4 4L8 20l-5 1zM14 6l4 4",
  upload: "M12 16V3m-5 5 5-5 5 5M4 15v5h16v-5",
  download: "M12 3v13m-5-5 5 5 5-5M4 16v4h16v-4",
  newDir: "M2 5h7l2 3h10v12H2zM12 11v6m-3-3h6",
  wrap: "M3 6h18M3 11h13a3 3 0 0 1 0 6h-4m2-3-3 3 3 3M3 17h4",
  document: "M5 3h9l5 5v13H5zM14 3v6h5M8 13h8M8 17h6",
  terminal: "M5 6l6 6-6 6m8 0h6",
  search: "M16 16l5 5M18 10a8 8 0 1 1-16 0 8 8 0 1 1 16 0",
  plus: "M5 12h14M12 5v14",
  minus: "M4 12h16",
  x: "M6 6l12 12M18 6 6 18",
  refresh: "M20 10a8 8 0 1 0-1 6M20 4v6h-6",
  activity: "M2 12h5l3-9 4 18 3-9h5",
  folder: "M3 5h7l2 3h9v11H3z",
  settings:
    "M4 7h4m4 0h8M4 17h8m4 0h4M12 7a2 2 0 1 1-4 0 2 2 0 1 1 4 0M16 17a2 2 0 1 1-4 0 2 2 0 1 1 4 0",
  sidebar: "M3 4h18v16H3zM10 4v16",
  pin: "M15 3l6 6m-7-5-6 5-4 1 10 10 1-4 5-6M9 15l-6 6",
  split: "M3 4h18v16H3zM12 4v16",
  rows: "M3 4h18v16H3zM3 12h18",
  fit: "M4 9V4h5M15 4h5v5M20 15v5h-5M9 20H4v-5",
  zoom: "M14 4h6v6m0-6-6 6M4 14v6h6m-6 0 6-6",
  copy: "M8 8h12v12H8zM4 16V4h12",
  host: "M3 4h18v12H3zM8 20h8m-4-4v4",
  remote: "M3 4h18v7H3zM3 14h18v6H3zM6 7h1M6 17h1",
  eye: "M2 12Q12-3 22 12Q12 27 2 12M15 12a3 3 0 1 1-6 0 3 3 0 1 1 6 0",
  more: "M5 12h.5m6.5 0h.5m6.5 0h.5",
  back: "M15 5l-7 7 7 7",
};
function icon(el, key) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("aria-hidden", "true");
  const path = document.createElementNS(svg.namespaceURI, "path");
  path.setAttribute("d", icons[key]);
  svg.append(path);
  el.prepend(svg);
  if (el.title) el.setAttribute("aria-label", el.title);
}
// Keep one polite live region per surface, even when actions repeat quickly.
function renderNotice(line, text, tone) {
  line.dataset.tone = tone;
  line.replaceChildren();
  icon(line, tone);
  const label = document.createElement("span");
  label.textContent = text;
  line.append(label);
}
document
  .querySelectorAll("[data-icon]")
  .forEach((el) => icon(el, el.dataset.icon));
const small = matchMedia(
    "(max-width: 760px), (pointer: coarse) and (max-width: 960px)",
  ),
  dark = matchMedia("(prefers-color-scheme: dark)");
const panels = new Set();
const parked = new Map();
const parkedFrames = new Map();
let active,
  page = "panes";
// A local preference for this browser page, independent of the login shared
// by other tabs. A change of viewport must never unlock a running terminal.
const terminalInput = (() => {
  const button = $("#terminalInputToggle");
  let enabled = sessionStorage.rexTerminalInput == null
    ? !small.matches
    : sessionStorage.rexTerminalInput === "true";
  function place() {
    if (small.matches) $("#refresh").after(button);
    else $("#inspectorActions").before(button);
  }
  function render() {
    button.title = tr(enabled ? "锁定本页终端输入" : "开启本页终端输入");
    button.setAttribute("aria-pressed", String(enabled));
    button.textContent = tr(enabled ? "允许输入" : "输入锁定");
    icon(button, enabled ? "unlock" : "lock");
    button.setAttribute("aria-label", tr("本页终端输入"));
  }
  function set(value) {
    if (enabled === value) return;
    enabled = value;
    sessionStorage.rexTerminalInput = String(enabled);
    render();
    for (const pane of panels) pane.syncInput?.();
    for (const pane of parked.keys()) pane.syncInput?.();
  }
  button.onclick = () => set(!enabled);
  place();
  render();
  small.addEventListener("change", place);
  window.addEventListener("rex-language", render);
  return {
    get enabled() {
      return enabled;
    },
    set,
    reset() {
      sessionStorage.removeItem("rexTerminalInput");
      enabled = !small.matches;
      render();
    },
  };
})();
const defaults = {
  placement: "left",
  density: "normal",
  engine: "ghostty",
  renderer: "auto",
  cursorMotion: "smooth",
  latencyMode: "show",
  theme: "system",
  family: "JetBrains Mono",
  fontSize: 15,
  scrollback: 5000,
  leading: 1.2,
  autoFit: true,
  syncTheme: true,
};
function storedJSON(raw) {
  try {
    return JSON.parse(raw ?? "null");
  } catch {
    return null;
  }
}
function agentTarget(host, id, label) {
  return { host, session_id: "agent:" + id, block_id: id, label };
}
function isAgent(target) {
  return !!target && target.session_id === "agent:" + target.block_id;
}
function isHostTerminal(target) {
  return !!target && target.session_id === "term:" + target.block_id;
}
function validTarget(t) {
  return (
    t &&
    ["host", "session_id", "block_id"].every(
      (key) => typeof t[key] === "string" && t[key].length > 0,
    ) &&
    ((!t.view && !t.session_id.startsWith("view:")) || isResource(t)) &&
    (t.label == null || typeof t.label === "string")
  );
}
for (let i = 11; i <= 24; i++) $("#fontSize").add(new Option(i + " px", i));
for (let i = 10; i <= 16; i++)
  $("#leading").add(new Option((i / 10).toFixed(1), i / 10));
function loadPreferences() {
  const saved = storedJSON(localStorage.rexAppearance);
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
let prefs = loadPreferences();
let iconsReady = false;
let iconsLoading;
function terminalFontFamily(withIcons = iconsReady) {
  const icons = withIcons ? '"Rex Icons", ' : "";
  return `"Rex Symbols", ${icons}"${prefs.family}", "JetBrains Mono", "Microsoft YaHei UI", "PingFang SC", monospace`;
}
function loadTerminalIcons() {
  // Change the stack once the icon face is ready so the first frame does
  // not wait on a large font and existing panes repaint with the new glyphs.
  iconsLoading ??= document.fonts
    .load('15px "Rex Icons"', "\uf120")
    .then((faces) => {
      if (!faces.length) return;
      iconsReady = true;
      for (const pane of [...panels, ...parked.keys()]) {
        if (pane.term) pane.term.options.fontFamily = terminalFontFamily();
      }
    })
    .catch(() => {});
}
function appearance() {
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
    lineHeight: prefs.leading,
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
    minimumContrastRatio: 4.5,
  };
}
function applyPrefs() {
  clearParked();
  const opt = appearance();
  document.body.dataset.placement = prefs.placement;
  document.body.dataset.density = prefs.density;
  document.documentElement.dataset.theme =
    opt.theme.background === "#ffffff" ? "light" : "dark";
  for (const k in prefs) {
    if (typeof prefs[k] === "boolean") $("#" + k).checked = prefs[k];
    else $("#" + k).value = prefs[k];
  }
  for (const id of ["renderer", "cursorMotion", "leading"])
    $("#" + id).closest("label").hidden = prefs.engine !== "xterm";
  Object.assign($("#sample").style, {
    fontFamily: terminalFontFamily(true),
    fontSize: opt.fontSize + "px",
    lineHeight: prefs.engine === "ghostty" ? "normal" : opt.lineHeight,
  });
  for (const p of panels) p.style();
  window.renderWorkspaces?.();
  window.syncFiles?.();
}
for (const k in defaults)
  $("#" + k).onchange = (e) => {
    const el = e.target;
    prefs[k] =
      typeof defaults[k] === "number"
        ? Number(el.value)
        : typeof defaults[k] === "boolean"
          ? el.checked
          : el.value;
    localStorage.rexAppearance = JSON.stringify(prefs);
    applyPrefs();
  };
$("#defaults").onclick = () => {
  prefs = { ...defaults };
  localStorage.removeItem("rexAppearance");
  applyPrefs();
};
dark.onchange = applyPrefs;
applyPrefs();
function toggleSidebar(show) {
  $("aside").hidden = !show;
  $("#sidebar").setAttribute("aria-expanded", show);
  if (!small.matches) localStorage.showSessions = String(show);
  if (small.matches && show) {
    if (page === "panes") active?.cancelInput?.();
    if (page === "taskBoard") window.ade?.leave();
    page = "home";
    document
      .querySelectorAll("#sideActions button")
      .forEach((b) => b.classList.toggle("selected", b.id === "terminalHome"));
    $("#work").hidden = true;
    document.body.dataset.page = page;
  }
}
// Deferred navigation and input grants can finish while the user is already
// navigating tabs, typing in a field or choosing an action.
function canAutoFocusTerminal() {
  return (
    !small.matches &&
    page === "panes" &&
    !document.activeElement?.closest("article.focused :is(.agentScroll, .agentDelivery)") &&
    !document.activeElement?.closest(
      "#terminalTabs, #tabPreview, #contextActions, #filesDialog, dialog, :popover-open, input, [contenteditable=true]:not(.terminalSurface), textarea:not(.terminalInput)",
    )
  );
}
function navigate(id) {
  if (id !== "panes") {
    active?.cancelInput?.();
    tabPreview.hide();
  }
  if (id !== "machines") $("#passwordSettings").open = false;
  if (page === "taskBoard" && id !== page) window.ade?.leave();
  page = id;
  document.body.dataset.page = id;
  $("#work").hidden = false;
  document
    .querySelectorAll(".page")
    .forEach((el) => (el.hidden = el.id !== id));
  if (small.matches) $("aside").hidden = true;
  else if (id !== "panes") $("aside").hidden = false;
  $("#sidebar").setAttribute("aria-expanded", !$("aside").hidden);
  for (const [button, view] of Object.entries({
    machineOpen: "machines",
    overviewOpen: "overview",
    terminalHome: "panes",
  }))
    $("#" + button).classList.toggle("selected", view === id);
  window.syncFiles?.();
  if (id === "panes")
    requestAnimationFrame(() => {
      if (canAutoFocusTerminal() && $("#panes").offsetWidth) active?.focus();
    });
}
function goBack() {
  if (small.matches) toggleSidebar(true);
  else navigate("panes");
}
$("#terminalHome").onclick = () => {
  if (small.matches && !active?.target) return toggleSidebar(true);
  navigate("panes");
  window.revealTerminal?.();
};
function responsive() {
  for (const el of document.querySelectorAll("aside [draggable]"))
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
small.onchange = responsive;
let accelerated;
function hardwareWebGL() {
  if (accelerated !== undefined) return accelerated;
  accelerated = false;
  try {
    const gl = document
      .createElement("canvas")
      .getContext("webgl2", { failIfMajorPerformanceCaveat: true });
    if (gl) {
      const ext = gl.getExtension("WEBGL_debug_renderer_info");
      accelerated =
        !/SwiftShader|llvmpipe|software|Microsoft Basic Render/i.test(
          gl.getParameter(ext?.UNMASKED_RENDERER_WEBGL ?? gl.RENDERER),
        );
      gl.getExtension("WEBGL_lose_context")?.loseContext();
    }
  } catch {}
  return accelerated;
}
function saveActiveTarget(target) {
  // A duplicated tab can inherit the pre-layout fallback, even when it has
  // outdated scripts and cannot read the shared commit comparison.
  if (target.view?.head) sessionStorage.removeItem("pane");
  else sessionStorage.pane = JSON.stringify(target);
}
function focusPane(p) {
  const changed = active !== p;
  // A pointer action or a layout change can select a pane without moving DOM
  // focus. Never leave the old terminal listening for the next keystroke.
  if (changed) {
    active?.cancelInput?.();
    active?.term?.blur();
  }
  active = p;
  window.followFiles?.();
  for (const el of panels) el.root.classList.toggle("focused", el === p);
  if (p.target) saveActiveTarget(p.target);
  if (changed && (isAgent(p.target) || (p.target && p.term && p.socket?.readyState === 1)))
    rememberPane(p.target);
  updateLayoutControls();
  highlight();
  saveLayout({ focusOnly: true });
}
function splitGroup(direction, first, second, ratio = 1) {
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
    group.firstElementChild.style.flexGrow = part;
    group.lastElementChild.style.flexGrow = 2 - part;
  };
  bar.onlostpointercapture = saveLayout;
  bar.ondblclick = () => {
    group.firstElementChild.style.flexGrow =
      group.lastElementChild.style.flexGrow = "1";
    saveLayout();
  };
  group.append(second);
  return group;
}
function splitPane(p, direction, showChoices = true, before = false, ratio = 1) {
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
function clonePane() {
  const root = original.cloneNode(true);
  localizeTemplate(root);
  root.querySelectorAll("[id]").forEach((el) => el.removeAttribute("id"));
  return root;
}
function unzoom() {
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
$("#sidebar").onclick = () => toggleSidebar($("aside").hidden);
$("#splitX").onclick = () => splitPane(active, "horizontal");
$("#splitY").onclick = () => splitPane(active, "vertical");
$("#zoom").onclick = () => {
  $("#panes").classList.toggle("zoomed");
  updateLayoutControls();
  active.focus();
};
window.addEventListener("rex-language", updateLayoutControls);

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
function closePane(p) {
  if (!panels.has(p)) return;
  unzoom();
  if (panels.size === 1) return closeTab(selectedTab);
  if (p.target) rememberClosedView(p);
  const focus = focusAfterClose(p);
  selectedTab.layout = mapLayout(selectedTab.layout, (item) =>
    item === p.leaf ? null : item,
  );
  selectTab(selectedTab, { rebuild: true, focus });
  if (!active.target) sessionStorage.removeItem("pane");
}
const template = $("article");
template.querySelectorAll("[id]").forEach((el) => (el.dataset.part = el.id));
const original = template.cloneNode(true);
// A cache eviction can make even a quick return wait for a new paint.
// Cache only pixels against the exact in-memory target, never VT state.
function takeParkedFrame(target) {
  const frame = parkedFrames.get(target);
  if (!frame) return;
  clearTimeout(frame.timer);
  parkedFrames.delete(target);
  if (Date.now() < frame.expires) return frame.canvas;
}
function rememberParkedFrame(p) {
  const source = p.term.grid?.querySelector("canvas");
  if (!source?.width || !source.height) return;
  const canvas = document.createElement("canvas");
  // At most four megapixels across the desktop cache, one on mobile.
  const scale = Math.min(1, Math.sqrt(1e6 / (source.width * source.height)));
  canvas.width = Math.floor(source.width * scale);
  canvas.height = Math.floor(source.height * scale);
  const ctx = canvas.getContext("2d");
  if (!ctx) return;
  try {
    ctx.drawImage(source, 0, 0, canvas.width, canvas.height);
  } catch {
    // A discarded canvas must not interrupt WebSocket processing.
    return;
  }
  canvas.className = "parkedFrame";
  canvas.setAttribute("aria-hidden", "true");
  const target = p.target;
  takeParkedFrame(target);
  while (parkedFrames.size >= (small.matches ? 1 : 4))
    takeParkedFrame(parkedFrames.keys().next().value);
  parkedFrames.set(target, {
    canvas,
    expires: Date.now() + 90000,
    timer: setTimeout(() => takeParkedFrame(target), 90000),
  });
}

// Keep a bounded set of live read-only terminals outside the layout.
// Disconnected panes are discarded, never restored from stale screen bytes.
function dropParked(p) {
  if (!parked.has(p)) return;
  clearTimeout(parked.get(p));
  parked.delete(p);
  p.dispose();
}
function clearParked() {
  for (const target of parkedFrames.keys()) takeParkedFrame(target);
  for (const p of parked.keys()) dropParked(p);
}
function park(p) {
  if (!observeOnly.has(p.target))
    resumeInput.set(p.target, {
      surface: p.draft.surface(),
      instance: p.hostInstance,
    });
  // An attach restores only the last 1,000 rows. Keep the usual time and
  // count limits when the user left a selection, search or scrolled view.
  const limitOutput = isHostTerminal(p.target) && !p.term.hasSelection() &&
    !p.root.querySelector('[data-part="historyBottom"]:not([hidden]), .terminalFind:not([hidden])');
  p.parkedBytes = limitOutput ? { normal: 0, alternate: 0 } : null;
  p.term.blur();
  p.root.remove();
  p.root.classList.remove("focused");
  parked.set(
    p,
    setTimeout(() => dropParked(p), 90000),
  );
  p.setParked(true);
}
function trimParked(previousCount) {
  // The maximum split is four panes. Do not evict one of them just
  // because the user briefly visited another tab.
  const limit = small.matches ? 1 : Math.max(3, previousCount);
  while (parked.size > limit) {
    const oldest = parked.keys().next().value;
    if (isHostTerminal(oldest.target)) rememberParkedFrame(oldest);
    dropParked(oldest);
  }
}
function samePane(a, b) {
  return (
    !!a &&
    !!b &&
    a.host === b.host &&
    a.session_id === b.session_id &&
    a.block_id === b.block_id &&
    a.view?.kind === b.view?.kind &&
    a.view?.path === b.view?.path &&
    a.view?.base === b.view?.base &&
    a.view?.head === b.view?.head
  );
}
function visitPane(target, writable = false) {
  if (writable && isTerminal(target)) terminalInput.set(true);
  const shown = [...panels].find((p) => samePane(p.target, target));
  if (!writable && shown?.reusable()) {
    focusPane(shown);
    navigate("panes");
    window.revealTerminal?.();
  } else openPane(target, writable);
}
// On a phone the session list doubles as the tab and pane switcher.
// Preserve the lock of an existing view just as a desktop tab switch does.
function chooseSession(target) {
  if (small.matches) {
    const group = workspaceOf(target);
    const tab = tabForTarget(target, group);
    if (tab) {
      useWorkspace(group);
      if (tab !== selectedTab) return selectTab(tab, { target });
      const shown = [...panels].find((p) => samePane(p.target, target));
      if (shown) {
        focusPane(shown);
        navigate("panes");
        return;
      }
    }
  }
  openPane(target);
}
function openPane(target, writable) {
  const match = [...panels].find((p) => samePane(p.target, target));
  if (!match && fillEmptySplit(target, writable)) return;
  // selectTab handles navigation and inspector sync for every tab switch.
  if (!match) {
    const owner = workspaceOf(target);
    const switching = owner !== currentWorkspace;
    useWorkspace(owner);
    const tab = tabForTarget(target);
    if (tab) return selectTab(tab, { target, writable });
    if (switching) {
      const [first] = terminalTabs;
      if (terminalTabs.length === 1 && !first.layout.children && !first.layout.target) {
        first.layout = { target, active: true };
        return selectTab(first, { target, writable });
      }
      return openNewTab(target, writable);
    }
    if (active.target || (small.matches && panels.size > 1))
      return openNewTab(target, writable);
  } else focusPane(match);
  navigate("panes");
  window.revealTerminal?.();
  if (!match) return active.open(target, writable ?? true);
  // Repeated clicks during attachment or an explicit grant must not restart
  // the handshake. A read-only request can still cancel a pending write.
  if (writable !== false && match.pendingWrite && match.socket?.readyState <= 1)
    return match.focus();
  // A pending paste, transfer or rename prevents reusing a pane for a new
  // connection. Returning to the same live pane must keep its grant and stream.
  if (match.socket?.readyState === 1 && match.busy()) return match.focus();
  if (match.reusable()) {
    match.permission(writable);
    match.focus();
    return;
  }
  match.open(target, writable ?? !observeOnly.has(match.target));
}
for (const key of ["term", "current", "generation", "socket"]) {
  Object.defineProperty(window, key, {
    get: () => active?.[key === "current" ? "target" : key],
  });
}
window.activePane = () => active;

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
window.visualViewport?.addEventListener("resize", viewportHeight);
small.addEventListener("change", viewportHeight);
viewportHeight();

function positionPopup(box, x, y, above = y) {
  const top =
    y + box.offsetHeight > innerHeight - 6 && above > box.offsetHeight + 6
      ? above - box.offsetHeight
      : y;
  box.style.left =
    Math.max(6, Math.min(x, innerWidth - box.offsetWidth - 6)) + "px";
  box.style.top =
    Math.max(6, Math.min(top, innerHeight - box.offsetHeight - 6)) + "px";
}
function showPopup(box, anchor, fallback) {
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
function confirmAction(anchor, { title, detail, accept, danger = false, run }) {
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
function askConfirm(anchor, { title, detail, accept, danger = false }) {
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
function focusPaneIndex(index) {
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
function focusPaneDirection(direction) {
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

// Resolve actions at open time, so each menu belongs to the clicked pane or file.
const contextActions = (() => {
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
        e.target.closest("input,select,textarea:not(.terminalInput)")
      )
        return;
      const owner = e.composedPath().find((el) => sources.has(el));
      if (!owner) return;
      open(owner, owner, e);
    },
    true,
  );
  function open(owner, trigger, e) {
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
    const items = [...menu.querySelectorAll("button:enabled")];
    const index = items.indexOf(document.activeElement);
    if (["Escape", "Tab"].includes(e.key)) dismiss(true);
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
        if (!menu.contains(e.target)) dismiss();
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

function inlineRename(row, trigger, value, title, limit, commit) {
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
