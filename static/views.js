// Terminals, conversations and host resources share layout and focus. Only
// terminal targets may ever open the terminal stream or request an input grant.
const resourceKinds = {
  files: ["文件树", "folder"],
  changes: ["Git 变更", "branch"],
  preview: ["文件预览", "eye"],
};
// Match the host file API and the shared layout validator. One unsupported
// filename must not prevent every subsequent workspace update from syncing.
function validResource(kind, path, base, head) {
  const commit = (id) => typeof id === "string" && /^[0-9a-f]{40}(?:[0-9a-f]{24})?$/.test(id);
  return Object.hasOwn(resourceKinds, kind) &&
    (base === undefined ? head === undefined : kind === "changes" && commit(base) &&
      (head === undefined || (commit(head) && head.length === base.length))) &&
    typeof path === "string" && path.startsWith("/") &&
    !/[\\\0]/.test(path) && new TextEncoder().encode(path).length <= 4095 &&
    (path === "/" || path.slice(1).split("/").every((part) =>
      part && part !== "." && part !== ".."));
}
function isResource(t) {
  return !!t && t.session_id === "view:" + t.block_id && !!t.view &&
    validResource(t.view.kind, t.view.path, t.view.base, t.view.head);
}
function isTerminal(t) {
  return !!t && !isAgent(t) && !isResource(t);
}
function resourceInfo(t) {
  const { path, kind } = t.view;
  const cwd = kind === "preview" ? path.slice(0, path.lastIndexOf("/")) || "/" : path;
  return { ...t, cwd, session: t.label, records: [], state: "unknown" };
}
function resourceRevision(base, head) {
  return [base, head].filter((id) => typeof id === "string")
    .map((id) => id.slice(0, 10)).join(" → ");
}
function resourceLabel({ kind, path, base, head }, fullPath = false) {
  const name = fullPath ? path : path.split("/").filter(Boolean).at(-1) || "/";
  return !fullPath && kind === "preview" ? name :
    [tr(head ? "提交比较" : resourceKinds[kind][0]), name, resourceRevision(base, head)]
      .filter(Boolean).join(" · ");
}
function localizeResources(tabs) {
  for (const tab of tabs)
    for (const { target } of tabLeaves(tab.layout))
      if (isResource(target)) target.label = resourceLabel(target.view);
}

function openResources() {
  const rows = [];
  for (const group of workspaces) {
    for (const tab of group.tabs) {
      for (const { target } of tabLeaves(tab.layout)) {
        if (!isResource(target) || !machine(target.host)?.available) continue;
        const detail = [displayHost(target.host), group.name, target.view.path]
          .filter(Boolean).join("  /  ");
        rows.push({ target, detail });
      }
    }
  }
  return rows;
}

// On a phone the sidebar replaces the desktop tab strip. Include open
// resources even when the host has no active terminals or conversations.
const phoneViews = new Map();
function resourceRows(grouped) {
  const section = $("#openViews");
  section.hidden = true;
  if (!grouped && !small.matches) return [];
  const query = $("#search").value.trim().toLowerCase();
  const rows = openResources();
  const live = new Set();
  for (const row of rows) {
    const { target, detail } = row;
    row.hidden = ![target.label, detail].join(" ").toLowerCase().includes(query);
    if (grouped || row.hidden) continue;
    const key = paneKey(target);
    live.add(key);
    let button = phoneViews.get(key);
    if (!button) {
      button = element("button", "", section);
      element("b", "", button);
      element("small", "", button);
      phoneViews.set(key, button);
      button.onclick = () => chooseSession(button.target);
    }
    button.target = target;
    button.classList.toggle("active", samePane(target, current));
    button.querySelector("b").textContent = target.label;
    button.querySelector("small").textContent = detail;
    if (section.children[live.size - 1] !== button)
      section.insertBefore(button, section.children[live.size - 1] || null);
    section.hidden = false;
  }
  for (const [key, button] of phoneViews) {
    if (!live.has(key)) {
      phoneViews.delete(key);
      button.remove();
    }
  }
  return rows;
}

// Keep a useful terminal width. Stack views in a tall side pane and open a
// tab when another split would leave neither view enough room to work.
function placeResource(panel, kind) {
  const empty = !active?.target && panels.has(active)
    ? active : [...panels].find((p) => !p.target);
  if (empty || small.matches || panels.size >= 4) return empty;
  const { width, height } = panel.root.getBoundingClientRect();
  const files = kind === "files";
  const tree = panel.target?.view?.kind === "files";
  const oldMin = tree ? 240 : isTerminal(panel.target) ? 420 : 316;
  const newMin = files ? 244 : 332;
  if (height >= 600 && (width < oldMin + newMin || width < height * 0.9))
    return splitPane(panel, "vertical", false);
  if (width >= oldMin + newMin) {
    const preferred = tree ? 0.65 : files ? 1.35 : 1.12;
    const ratio = Math.max(2 * oldMin / width, Math.min(preferred, 2 - 2 * newMin / width));
    return splitPane(panel, "horizontal", false, false, ratio);
  }
}

function resourceTarget(host, kind, path, base, head) {
  const id = crypto.randomUUID();
  const view = { kind, path, base, head };
  return {
    host, session_id: "view:" + id, block_id: id,
    label: resourceLabel(view), view,
  };
}
function openResource(panel, kind, path, host = panel?.target?.host, base, head) {
  if (!layoutReady || !form.hidden || !panels.has(panel) || !machine(host)?.files)
    return;
  if (!validResource(kind, path, base, head))
    return undoNotice(tr("无法打开此路径"), null, 3500);
  // Focus the same file in this workspace without replacing any other
  // user's view, in-progress editor, terminal, or pending permission request.
  for (const tab of terminalTabs) {
    for (const { target } of tabLeaves(tab.layout)) {
      if (isResource(target) && target.host === host &&
          target.view.kind === kind && target.view.path === path &&
          target.view.base === base && target.view.head === head)
        return visitPane(target);
    }
  }
  const target = resourceTarget(host, kind, path, base, head);
  navigate("panes");
  const destination = placeResource(panel, kind);
  if (destination) focusPane(destination);
  assignSession(currentWorkspace, target);
  if (destination) {
    if (panel.target) resourceOpeners.set(target, panel.target);
    destination.open(target);
    destination.focus();
  } else openNewTab(target, false);
}

// The menu and the palette must agree about the comparison they will open.
function directoryCommands(panel) {
  const { target, generation } = panel;
  if (!target || !machine(target.host)?.files) return [];
  const commands = [];
  const open = (kind) => () => {
    if (active === panel && panel.generation === generation && panel.target === target)
      openDirectoryView(panel, kind);
  };
  if (target.view?.kind !== "files")
    commands.push(["在窗格中打开文件树", "folder", open("files")]);
  if (target.view?.kind !== "changes" || target.view.base)
    commands.push([target.view?.base ? "在窗格中打开当前工作树变更" : "在窗格中打开 Git 变更",
      "branch", open("changes")]);
  return commands;
}

// Resolve a directory only after the gesture and discard late replies if the
// user switched views. A pane is pinned to this host and this absolute path.
async function openDirectoryView(panel, kind) {
  const { target, generation } = panel;
  const valid = () => active === panel && panels.has(panel) && panel.target === target &&
    panel.generation === generation && form.hidden && page === "panes";
  if (!target || !machine(target.host)?.files) return;
  try {
    const directory = await terminalDirectory(target, AbortSignal.timeout(6000));
    if (valid() && directory.startsWith("/")) openResource(panel, kind, directory);
  } catch {
    if (valid()) undoNotice(tr("无法获取当前目录"), null, 3500);
  }
}
