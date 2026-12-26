import { mapLayout } from "../workspace/layout.ts";
import { ensureSelection } from "../workspace/model.ts";
import {
  isAgent,
  isResource,
  paneKey,
  samePane,
  sessionKey,
  validResource,
  validTarget,
} from "../workspace/target.ts";
import { agents } from "./agents.js";
import { form } from "./auth.js";
import { $, element, icon, storedJSON } from "./dom.js";
import { gitStatus } from "./git-status.js";
import { tr } from "./i18n.js";
import { deniedHosts, displayHost, machine } from "./machines.js";
import { terminalActivity, workInfo } from "./overview.js";
import { routeName } from "./session-list.js";
import { createSession, filterSessions, sessionActions, undoNotice } from "./sessions.js";
import {
  appendWorkspaceTab,
  assignSession,
  currentWorkspace,
  layoutReady,
  openNewTab,
  openPaneLabels,
  saveLayout,
  selectTab,
  selectedTab,
  switchWorkspace,
  tabForTarget,
  unassigned,
  useWorkspace,
  workspaceModel,
  workspaceOf,
  workspaces,
} from "./tabs.js";
import { openResources, resourceInfo, resourceLabel, resourceRows, resourceTarget } from "./views.js";
import {
  active,
  confirmAction,
  contextActions,
  currentTarget,
  focusPane,
  openPane,
  panels,
  prefs,
  small,
  splitPane,
} from "./workspace.js";

let openPresetDialog;
let workspaceList;
let workspacePicker;

export function transferSession(target, destination) {
  if (layoutReady) return workspaceModel.transfer(target, destination);
}
function moveToWorkspace(target, destination) {
  const source = transferSession(target, destination);
  if (!source) return;
  // Follow the moved block even when the source tab was split or closed.
  let tab = tabForTarget(target, destination);
  if (!tab && validTarget(target)) {
    tab = { layout: { target: { ...target } } };
    appendWorkspaceTab(destination, tab);
  }
  useWorkspace(destination);
  selectTab(tab || destination.selected, { rebuild: true, target });
}
function deleteWorkspace(group) {
  if (group === unassigned || !workspaces.includes(group)) return;
  for (const tab of group.tabs) {
    if (tab.layout.children || tab.layout.target)
      appendWorkspaceTab(unassigned, tab);
  }
  workspaces.splice(workspaces.indexOf(group), 1);
  ensureSelection(unassigned);
  if (currentWorkspace === group) {
    if (unassigned.tabs.includes(selectedTab))
      unassigned.selected = selectedTab;
    useWorkspace(unassigned);
    if (selectedTab !== unassigned.selected)
      return selectTab(unassigned.selected);
  } else if (
    !unassigned.tabs.includes(selectedTab) &&
    currentWorkspace === unassigned
  )
    return selectTab(unassigned.selected);
  saveLayout();
}
const workspaceLabel = (group) => group.name || tr("未分配");
export function showWorkspaceList(show) {
  localStorage.rexSessionView = show ? "workspaces" : "hosts";
  renderWorkspaces();
}
export function workspaceDialog(group, target, initialSession) {
  const dialog = $("#workspaceDialog"),
    name = $("#workspaceName"),
    select = $("#moveDestination");
  const moving = !!target;
  $("#workspaceTitle").textContent = tr(
    moving ? "移至工作区" : group ? "重命名工作区" : "新建工作区",
  );
  $("#workspaceSubmit").textContent = tr(
    moving ? "移动" : group ? "保存" : "创建",
  );
  name.hidden = name.disabled = moving;
  select.hidden = select.disabled = !moving;
  name.value = group?.name || "";
  name.setCustomValidity("");
  name.oninput = () => name.setCustomValidity("");
  if (moving) {
    select.replaceChildren();
    for (const item of workspaces) {
      const opt = new Option(workspaceLabel(item));
      opt.disabled = item === workspaceOf(target);
      select.add(opt);
    }
    select.add(new Option(tr("新建工作区…")));
    select.selectedIndex = [...select.options].findIndex(
      (opt) => !opt.disabled,
    );
  }
  dialog.querySelector("form").onsubmit = (e) => {
    e.preventDefault();
    if (moving) {
      const to = workspaces[select.selectedIndex];
      if (!to) {
        dialog.close();
        return workspaceDialog(null, null, target);
      }
      dialog.close();
      moveToWorkspace(target, to);
      return;
    }
    const label = name.value.trim();
    if (
      !label ||
      workspaces.some(
        (item) => item !== group && workspaceLabel(item) === label,
      )
    ) {
      name.setCustomValidity(tr(label ? "工作区名称已存在" : "请输入名称"));
      name.reportValidity();
      return;
    }
    dialog.close();
    if (group) {
      group.name = label;
      saveLayout();
      return;
    }
    const added = { name: label, members: [], tabs: [] };
    ensureSelection(added);
    workspaces.push(added);
    showWorkspaceList(true);
    if (initialSession) moveToWorkspace(initialSession, added);
    switchWorkspace(added);
  };
  dialog.showModal();
  if (moving) select.focus();
  else name.select();
}
let movingSession;
export function endWorkspaceDrag() {
  movingSession = null;
}
function groupSection(group) {
  const section = element("section", "", workspaceList);
  const heading = element("div", "", section);
  heading.className = "workspaceHeading";
  const toggle = element("button", "", heading);
  toggle.className = "workspaceToggle";
  icon(toggle, "right");
  toggle.onclick = () => {
    group.collapsed = !group.collapsed;
    saveLayout();
  };
  const open = element("button", "", heading);
  open.className = "workspaceOpen";

  const label = element("b", "", open),
    gitBadge = element("small", "", open),
    count = element("span", "", open);
  gitBadge.className = "workspaceGit";
  gitBadge.hidden = true;
  open.onclick = () => {
    if (small.matches) return toggle.click();
    group.collapsed = false;
    switchWorkspace(group);
    saveLayout();
  };
  if (group !== unassigned) {
    const more = element("button", "", heading);
    more.title = tr("管理工作区");
    icon(more, "more");
    contextActions(
      heading,
      () => [
        [tr("重命名工作区"), "pencil", () => workspaceDialog(group)],
        !small.matches && [
          tr("布局预设…"),
          "split",
          () => openPresetDialog?.(group),
        ],
        [
          tr("删除工作区…"),
          "trash",
          () =>
            confirmAction(more, {
              title: tr("删除工作区…") + " " + group.name,
              detail: tr("会话和打开的标签页将移至未分配，程序继续运行。"),
              accept: tr("删除工作区"),
              danger: true,
              run: () => deleteWorkspace(group),
            }),
          true,
        ],
      ],
      more,
    );
  }
  section.ondragover = (e) => {
    if (!movingSession || workspaceOf(movingSession) === group) return;
    e.preventDefault();
    e.dataTransfer.dropEffect = "move";
    section.classList.add("dropHere");
  };
  section.ondragleave = (e) => {
    if (!section.contains(e.relatedTarget))
      section.classList.remove("dropHere");
  };
  section.ondrop = (e) => {
    if (!movingSession) return;
    e.preventDefault();
    const target = movingSession;
    endWorkspaceDrag();
    section.classList.remove("dropHere");
    moveToWorkspace(target, group);
  };
  return { section, open, label, gitBadge, count, toggle };
}
function workspaceRow(target) {
  const row = document.createElement("div");
  row.className = "workspaceSession";
  const open = element("button", "", row);
  open.draggable = !small.matches;
  const title = element("b", "", open),
    detail = element("small", "", open);
  open.ondragstart = (e) => {
    movingSession = target;
    e.dataTransfer.effectAllowed = "move";
    e.dataTransfer.setData("application/x-portico-session", "1");
    row.classList.add("dragging");
  };
  open.ondragend = () => {
    endWorkspaceDrag();
    row.classList.remove("dragging");
    workspaceList
      .querySelectorAll(".dropHere")
      .forEach((el) => el.classList.remove("dropHere"));
    renderWorkspaces();
  };
  open.onclick = () => openPane(target);
  const more = element("button", "", row);
  more.title = tr("管理会话");
  icon(more, "more");
  contextActions(row, () => sessionActions(row, more, { target }), more);
  const status = element("span", "", open);
  status.className = "phoneState";
  return { row, open, title, detail, target, more, status };
}

// Use one membership snapshot for the sidebar and Git badges. An inspector
// request builds its own snapshot, independent of sidebar visibility or search.
function workspaceOwners() {
  const owners = new Map();
  for (const group of workspaces)
    for (const t of group.members) owners.set(sessionKey(t), group);
  return owners;
}
export function workspaceDirectories(owners = workspaceOwners(), views = openResources()) {
  const byGroup = new Map();
  const seen = new Set();
  function add(target, cwd) {
    if (!cwd) return;
    const host = target.host;
    const h = machine(host);
    if (!h?.available || !h.files || deniedHosts.has(host)) return;
    const group = owners.get(sessionKey(target)) || unassigned;
    const key = JSON.stringify([group.id, host, cwd]);
    if (seen.has(key)) return;
    seen.add(key);
    if (!byGroup.has(group)) byGroup.set(group, []);
    byGroup.get(group).push({ host, cwd });
  }
  for (const item of terminalActivity()) add(item, item.cwd);
  for (const target of agents.targets()) add(target, agents.info(target)?.cwd);
  for (const { target } of views) add(target, resourceInfo(target).cwd);
  return byGroup;
}
const primed = new WeakMap();
function primeWorkspaceGit(group, directories) {
  if (!form.hidden || !directories?.length ||
      Date.now() - (primed.get(group) || 0) < 30000) return;
  primed.set(group, Date.now());
  Promise.allSettled(
    directories.slice(0, 3).map(({ host, cwd }) => gitStatus.read(host, cwd)),
  );
}
function paintGitBadge(ui) {
  const git = gitStatus.summary(ui.directories);
  ui.gitBadge.hidden = !git;
  if (!git) return;
  const text = git.branch + (git.count ? " · " + git.count : "");
  if (ui.gitBadge.textContent !== text) {
    ui.gitBadge.textContent = text;
    ui.gitBadge.title = text;
  }
}
const groupedRows = new Map();
export function renderWorkspaces() {
  if (!layoutReady || movingSession) return;
  const horizontal =
    !small.matches && ["top", "bottom"].includes(prefs.placement);
  const canGroup = !horizontal && (!small.matches || workspaces.length > 1);
  const show = canGroup && localStorage.rexSessionView === "workspaces";
  $("#sessionView").hidden = !canGroup;
  $("#byHost").setAttribute("aria-pressed", !show);
  $("#byWorkspace").setAttribute("aria-pressed", show);
  $("#hosts").hidden = show;
  workspaceList.hidden = !show;
  $("#createWorkspace").hidden = !show || small.matches;
  workspacePicker.hidden = workspaces.length === 1;
  const names = workspaces.map(workspaceLabel);
  if (JSON.stringify(names) !== workspacePicker.dataset.labels) {
    workspacePicker.replaceChildren(...names.map((label) => new Option(label)));
    workspacePicker.dataset.labels = JSON.stringify(names);
  }
  workspacePicker.selectedIndex = workspaces.indexOf(currentWorkspace);
  workspacePicker.title = workspaceLabel(currentWorkspace);
  const opened = show || $("#search").value ? openPaneLabels() : undefined;
  filterSessions(opened);
  const views = resourceRows(show);
  if (!show) return;
  const owners = workspaceOwners();
  const directories = workspaceDirectories(owners, views);
  const groups = new Map();
  for (const group of [...workspaces.slice(1), unassigned]) {
    const ui = (group.ui ??= groupSection(group));
    if (workspaceList.children[groups.size] !== ui.section)
      workspaceList.insertBefore(
        ui.section,
        workspaceList.children[groups.size] || null,
      );
    const expanded = !group.collapsed || !!$("#search").value;
    ui.toggle.setAttribute("aria-expanded", expanded);
    ui.toggle.title =
      tr(expanded ? "折叠工作区" : "展开工作区") +
      " · " +
      workspaceLabel(group);
    ui.toggle.setAttribute("aria-label", ui.toggle.title);
    if (small.matches) {
      ui.open.removeAttribute("aria-pressed");
      ui.open.setAttribute("aria-expanded", expanded);
    } else {
      ui.open.removeAttribute("aria-expanded");
      ui.open.setAttribute("aria-pressed", group === currentWorkspace);
    }
    ui.label.textContent = workspaceLabel(group);
    ui.open.title = workspaceLabel(group);
    ui.directories = directories.get(group) || [];
    paintGitBadge(ui);
    if (group !== unassigned) {
      const more = ui.open.nextElementSibling;
      more.title = tr("管理工作区");
      more.setAttribute("aria-label", more.title);
    }
    groups.set(group, { ...ui, ids: new Set(), rows: 0 });
  }
  while (workspaceList.childElementCount > groups.size)
    workspaceList.lastElementChild.remove();
  const seen = new Set();
  const sources = [...document.querySelectorAll("#hosts .paneRow,#agents .agentRow"), ...views];
  for (const source of sources) {
    const btn = source.querySelector?.("button[data-session]");
    const t = source.target || {
      host: source.parentElement.dataset.host,
      session_id: btn.dataset.session,
      block_id: source.dataset.block,
      label: btn.dataset.label,
    };
    if (isAgent(t) && agents.info(t)?.state === "ended" && !opened.has(paneKey(t))) continue;
    const key = paneKey(t);
    const ui = groups.get(owners.get(sessionKey(t)) || unassigned);
    ui.ids.add(sessionKey(t));
    const item = groupedRows.get(key) ?? workspaceRow(t);
    groupedRows.set(key, item);
    seen.add(key);
    const { row, open, title, detail, target } = item;
    item.more.title = tr(isResource(t) ? "管理视图" : "管理会话");
    item.more.setAttribute("aria-label", item.more.title);
    target.label = t.label;
    row.hidden =
      source.hidden || ui.toggle.getAttribute("aria-expanded") === "false";
    row.classList.toggle("active", samePane(t, currentTarget()));
    row.classList.toggle("opened", opened.has(key));
    const info = workInfo?.(t);
    row.dataset.state = info?.state || "";
    if (small.matches) item.status.textContent = info?.progressLabel || "";
    const name = info?.conversation || t.label;
    const tab = opened.get(key);
    const description = [
      displayHost(t.host),
      tab !== name && tab,
      name !== t.label ? t.label : !tab && info?.work !== "~" && info?.work,
      t.view?.path,
    ]
      .filter(Boolean)
      .join(" · ");
    if (title.textContent !== name) title.textContent = name;
    if (detail.textContent !== description) detail.textContent = description;
    open.title = [routeName(t), tab && tr("标签页") + " · " + tab, info?.status]
      .filter(Boolean)
      .join("\n");
    if (ui.section.children[++ui.rows] !== row)
      ui.section.insertBefore(row, ui.section.children[ui.rows] || null);
  }
  for (const [key, item] of groupedRows)
    if (!seen.has(key)) {
      item.row.remove();
      groupedRows.delete(key);
    }
  for (const ui of groups.values()) ui.count.textContent = ui.ids.size;
  if (!small.matches) primeWorkspaceGit(currentWorkspace, directories.get(currentWorkspace));
}

export function initWorkspaces() {
  workspaceList = $("#workspaceList");
  workspacePicker = $("#workspacePicker");
  $("#byHost").onclick = () => showWorkspaceList(false);
  $("#byWorkspace").onclick = () => showWorkspaceList(true);
  workspacePicker.onchange = () =>
    switchWorkspace(workspaces[workspacePicker.selectedIndex]);
  $("#createWorkspace").onclick = () => workspaceDialog();
  $("#workspaceCancel").onclick = () => $("#workspaceDialog").close();
  window.addEventListener("ade-git-status", () => {
    if (!form.hidden || workspaceList.hidden) return;
    for (const { ui } of workspaces) if (ui?.directories) paintGitBadge(ui);
  });
  (() => {
    const dialog = $("#presetDialog"),
      nameInput = $("#presetName"),
      saveBtn = $("#presetSave"),
      list = $("#presetList"),
      empty = $("#presetEmpty");
    function storedPresets(key) {
      const value = storedJSON(localStorage[key]);
      return Array.isArray(value) ? value : [];
    }
    function loadPresets() {
      const items = storedPresets("rexWorkspacePresets");
      for (const item of storedPresets("rexCommitPresets"))
        items.splice(item.index, 0, item);
      return items;
    }
    const pinnedPreset = (item) =>
      Array.isArray(item?.slots) && item.slots.some((slot) => slot?.view?.head);
    function savePresets(items) {
      // Hide only incompatible presets from old pages. Keep the display
      // order without changing the existing format for ordinary presets.
      const plain = [], pinned = [];
      items.forEach((item, index) => {
        if (pinnedPreset(item)) pinned.push({ ...item, index });
        else plain.push(item);
      });
      localStorage.rexWorkspacePresets = JSON.stringify(plain);
      if (pinned.length) localStorage.rexCommitPresets = JSON.stringify(pinned);
      else localStorage.removeItem("rexCommitPresets");
    }
    // Migrate presets saved before the two formats were separated.
    if (storedPresets("rexWorkspacePresets").some(pinnedPreset)) savePresets(loadPresets());
    function currentSlots() {
      const layout = mapLayout(selectedTab.layout, (item) =>
        item.target && !isAgent(item.target) ? item : null,
      );
      if (!layout) return [];
      // Each split creates its right/bottom child first, then the two sides
      // can be split independently. Never replay a process or an ACP turn.
      const slots = [{}];
      function collect(node, index) {
        if (node.children) {
          const next = slots.length;
          slots.push({ parent: index, split: node.direction, ratio: node.ratio });
          collect(node.children[0], index);
          collect(node.children[1], next);
          return;
        }
        const t = node.target;
        slots[index].host = t.host;
        if (isResource(t)) slots[index].view = t.view;
        else slots[index].cwd = workInfo(t)?.cwd || "";
      }
      collect(layout, 0);
      return slots;
    }
    async function applyPreset(preset) {
      dialog.close();
      if (!preset?.slots?.length || small.matches || !layoutReady) return;
      if (preset.slots.some(({host, view}) => !machine(host)?.available ||
        (view && (!machine(host).files || !validResource(view.kind, view.path, view.base, view.head)))))
        return undoNotice(tr("预设中的机器或路径不可用"), null, 4000);
      const group = currentWorkspace, opened = [];
      for (const [index, slot] of preset.slots.entries()) {
        if (currentWorkspace !== group || small.matches || !layoutReady || !form.hidden)
          return;
        const { host, view, ratio } = slot;
        const split = index ? slot.split || "horizontal" : undefined;
        if (index) {
          const parent = opened[slot.parent ?? index - 1];
          const panel = [...panels].find((p) => samePane(p.target, parent));
          if (!panel || panels.size >= 4) return;
          focusPane(panel);
        }
        if (view) {
          const target = resourceTarget(host, view.kind, view.path, view.base, view.head);
          assignSession(group, target);
          if (split) splitPane(active, split, false, false, ratio);
          if (!index && panels.size > 1) openNewTab(target);
          else openPane(target);
          opened.push(target);
        } else {
          const target = await createSession(host, {
            cwd: slot.cwd || undefined, split, ratio, newTab: !index,
          });
          if (!target) return;
          opened.push(target);
        }
      }
    }
    function render() {
      const items = loadPresets();
      list.replaceChildren();
      empty.hidden = items.length > 0;
      for (const preset of items) {
        const row = element("div", "", list);
        row.className = "presetRow";
        const meta = element("div", "", row);
        element("b", preset.name, meta);
        element(
          "small",
          preset.slots
            .map((s) => [
              displayHost(s.host), s.view ? resourceLabel(s.view, true) : tr("终端"), s.cwd,
            ].filter(Boolean).join(" · "))
            .join("  /  "),
          meta,
        );
        const apply = element("button", tr("应用"), row);
        apply.type = "button";
        apply.className = "primary";
        apply.onclick = () => applyPreset(preset);
        const del = element("button", "", row);
        del.type = "button";
        del.title = tr("删除");
        del.setAttribute("aria-label", del.title);
        icon(del, "trash");
        del.onclick = () => {
          savePresets(loadPresets().filter((p) => p.id !== preset.id));
          render();
        };
      }
    }
    saveBtn.onclick = () => {
      const name = nameInput.value.trim();
      const slots = currentSlots();
      if (!name || !slots.length) return;
      const items = loadPresets();
      items.unshift({ id: crypto.randomUUID(), name, slots });
      savePresets(items.slice(0, 20));
      nameInput.value = "";
      render();
    };
    dialog.querySelector(".closeTool").onclick = () => dialog.close();
    openPresetDialog = (group) => {
      if (group && workspaces.includes(group)) switchWorkspace(group);
      render();
      nameInput.value = "";
      saveBtn.disabled = !currentSlots().length;
      dialog.showModal();
      nameInput.focus();
    };
  })();
}

export { openPresetDialog, workspaceLabel, movingSession, groupedRows };
