export const $ = (s) => document.querySelector(s);

// A modified keystroke must not fall through to a widget's plain-key action.
export function localKey(e: KeyboardEvent, modifier?: "Shift" | "Ctrl" | "Meta" | "Alt" | "Ctrl+Meta") {
  return !e.defaultPrevented && !e.isComposing && e.keyCode !== 229 &&
    !e.getModifierState("AltGraph") && e.key !== "Dead" && e.key !== "Process" &&
    e.shiftKey === (modifier === "Shift") && e.altKey === (modifier === "Alt") &&
    e.ctrlKey === (modifier === "Ctrl" || modifier === "Ctrl+Meta") &&
    e.metaKey === (modifier === "Meta" || modifier === "Ctrl+Meta");
}

export const icons = {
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
  focusMode: "M3 9V4h5m8 0h5v5m0 6v5h-5M8 20H3v-5M8 12h8",
  leaveFocus: "M3 9h5V4m8 0v5h5m0 6h-5v5M8 20v-5H3",
  zoom: "M14 4h6v6m0-6-6 6M4 14v6h6m-6 0 6-6",
  copy: "M8 8h12v12H8zM4 16V4h12",
  host: "M3 4h18v12H3zM8 20h8m-4-4v4",
  remote: "M3 4h18v7H3zM3 14h18v6H3zM6 7h1M6 17h1",
  eye: "M2 12Q12-3 22 12Q12 27 2 12M15 12a3 3 0 1 1-6 0 3 3 0 1 1 6 0",
  more: "M5 12h.5m6.5 0h.5m6.5 0h.5",
  back: "M15 5l-7 7 7 7",
};
export function icon(el, key) {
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
export function renderNotice(line, text, tone) {
  line.dataset.tone = tone;
  line.replaceChildren();
  icon(line, tone);
  const label = document.createElement("span");
  label.textContent = text;
  line.append(label);
}
export function element(name, text, parent) {
  const n = document.createElement(name);
  n.textContent = text;
  parent.append(n);
  return n;
}
export function storedJSON(raw) {
  try {
    return JSON.parse(raw ?? "null");
  } catch {
    return null;
  }
}
