import {
  captureTemplate, launchedWorkspace, templateTab, validSlots, validTemplate, workspaceReceipt,
} from "../workspace/templates.ts";
import { form } from "./auth.js";
import { $, element, icon, storedJSON } from "./dom.js";
import { countLabel, tr } from "./i18n.js";
import { deniedHosts, displayHost, machine } from "./machines.js";
import { workInfo } from "./overview.js";
import { createShell, undoNotice } from "./sessions.js";
import {
  appendWorkspaceTab, assignSession, currentWorkspace, layoutReady, selectTab, selectedTab,
  switchWorkspace, tabForTarget, unassigned, workspaceOf, workspaces,
} from "./tabs.js";
import { resourceLabel, resourceTarget } from "./views.js";
import { active, small } from "./workspace.js";

export function bindLayoutPresets({ workspaceLabel, showWorkspaceList }) {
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
      if (item) items.splice(item.index, 0, item);
    return items.filter(item => !item?.tabs && validSlots(item?.slots));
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
  const saveAll = element("button", "", saveBtn.parentElement);
  saveAll.type = "button";
  const status = element("p", "", list.parentElement);
  status.setAttribute("role", "status");
  const retry = element("button", "", list.parentElement);
  retry.type = "button";
  const templateKey = "porticoWorkspaceTemplates";
  const receiptKey = item => "porticoWorkspaceRun." + item.id;
  const templates = () => storedPresets(templateKey).filter(item =>
    validTemplate(item) && typeof item.name === "string" && typeof item.id === "string");
  const capture = tabs =>
    captureTemplate(tabs, selectedTab, target => workInfo(target)?.cwd);
  const currentSlots = () => capture([selectedTab]).tabs[0]?.slots || [];
  let launching;
  function available({ host, view }) {
    return machine(host)?.available && !deniedHosts.has(host) && (!view || machine(host).files);
  }
  function mount(item, plan, targets) {
    const tabs = plan.tabs.map(tab => templateTab(tab, tab.slots.map(slot => targets.get(slot))));
    const selected = tabs[plan.selected];
    const group = item.tabs ? { tabs, selected, members: [], name: item.name } : currentWorkspace;
    if (item.tabs) {
      for (let n = 2; workspaces.some(w => workspaceLabel(w) === group.name); n++)
        group.name = item.name + " " + n;
      workspaces.push(group);
    } else appendWorkspaceTab(group, selected);
    for (const target of targets.values()) assignSession(group, target);
    dialog.close();
    if (item.tabs) {
      showWorkspaceList(true);
      switchWorkspace(group);
      sessionStorage[receiptKey(item)] = JSON.stringify(workspaceReceipt(group));
    } else selectTab(selected);
  }
  function launch(item) {
    if (launching || small.matches || !layoutReady) return;
    const plan = item.tabs ? item : { tabs: [{ slots: item.slots }], selected: 0 };
    const slots = plan.tabs.flatMap(tab => tab.slots);
    if (!validTemplate(plan) || !slots.every(available)) {
      status.textContent = tr("预设中的机器或路径不可用");
      return;
    }
    const origin = currentWorkspace, tab = selectedTab, pane = active, epoch = pane.generation;
    const targets = new Map();
    const requests = slots.map(slot => slot.view ? null : crypto.randomUUID());
    const valid = () => launching === run && dialog.open && form.hidden &&
      !small.matches && layoutReady && currentWorkspace === origin && selectedTab === tab &&
      active === pane && pane.generation === epoch && slots.every(available);
    saveBtn.parentElement.hidden = list.hidden = true;
    empty.hidden = true;
    // Keep the key and completed targets when the host succeeds but the
    // response is lost. Closing the dialog stops the next request, never
    // destroys terminals and never moves the user to a different tab.
    async function run() {
      retry.hidden = true;
      while (targets.size < slots.length && valid()) {
        const index = targets.size;
        const slot = slots[index], { host, view } = slot;
        status.textContent = [tr("正在打开布局"), (index + 1) + "/" + slots.length,
          displayHost(host), view ? view.path : slot.cwd].filter(Boolean).join(" · ");
        if (view) {
          targets.set(slot, resourceTarget(host, view.kind, view.path, view.base, view.head));
          continue;
        }
        try {
          const { cwd_verified, ...target } =
            await createShell(host, requests[index], slot.cwd || undefined);
          if (cwd_verified === false) {
            if (launching === run) status.textContent = tr("新终端的工作目录未确认，请在输入前核对");
            return;
          }
          targets.set(slot, { host, ...target });
        } catch (error) {
          if (valid()) {
            const reason = error instanceof TypeError || error instanceof SyntaxError
              ? tr("结果未确认，请先刷新会话列表") : error.message;
            status.textContent += " · " + reason + " " + tr("仅重试当前终端，已创建的终端会保留。");
            retry.hidden = false;
            retry.focus();
            return;
          }
          break;
        }
      }
      if (launching !== run) return;
      // A peer may already have opened a shell from this batch.
      if (!valid() || [...targets.values()].some(target =>
        workspaceOf(target) !== unassigned || tabForTarget(target, unassigned))) {
        status.textContent = tr("启动已停止，已创建的终端可在主机列表中查看。");
        return;
      }
      launching = null;
      mount(item, plan, targets);
    }
    launching = run;
    retry.onclick = run;
    run();
  }
  dialog.addEventListener("close", () => {
    if (dialog.open) return;
    if (launching && form.hidden)
      undoNotice(tr("启动已停止，已创建的终端可在主机列表中查看。"), null, 6000);
    launching = retry.onclick = null;
  });
  function render() {
    const items = [...templates(), ...loadPresets()];
    list.replaceChildren();
    empty.hidden = items.length > 0;
    for (const preset of items) {
      const row = element("div", "", list);
      row.className = "presetRow";
      const meta = element("div", "", row);
      const tabs = preset.tabs || [preset];
      element("b", preset.name, meta);
      if (preset.tabs) {
        const shells = tabs.flatMap(tab => tab.slots).filter(slot => !slot.view).length;
        element("small", countLabel(tabs.length, "标签页") + " · " + countLabel(shells, "终端"), meta);
      }
      for (const tab of tabs) {
        const detail = element("small", [
          tab.name,
          ...tab.slots.map(s => [displayHost(s.host), s.view ? resourceLabel(s.view, true) :
            s.cwd || tr("主机默认目录")].join(" · ")),
        ].filter(Boolean).join(" / "), meta);
        detail.title = detail.textContent;
      }
      if (preset.tabs) {
        const receipt = storedJSON(sessionStorage[receiptKey(preset)]);
        const group = launchedWorkspace(workspaces, receipt);
        if (group) {
          const back = element("button", tr("返回已开工作区"), row);
          back.title = group.name;
          back.onclick = () => {
            const live = launchedWorkspace(workspaces, receipt);
            if (!live) return render();
            dialog.close();
            switchWorkspace(live);
          };
        }
      }
      const apply = element("button", tr(preset.tabs ? "新开工作区" : "应用"), row);
      apply.type = "button";
      apply.className = "primary";
      apply.onclick = () => launch(preset);
      const del = element("button", "", row);
      del.type = "button";
      del.title = tr("删除");
      del.setAttribute("aria-label", del.title);
      icon(del, "trash");
      del.onclick = () => {
        if (preset.tabs) {
          localStorage[templateKey] = JSON.stringify(templates().filter(p => p.id !== preset.id));
          sessionStorage.removeItem(receiptKey(preset));
        } else savePresets(loadPresets().filter(p => p.id !== preset.id));
        render();
      };
    }
  }
  function save(all) {
    const name = nameInput.value.trim();
    if (!name) return nameInput.focus();
    const item = { id: crypto.randomUUID(), name };
    if (all) {
      const plan = capture(currentWorkspace.tabs);
      if (!validTemplate(plan)) return;
      const items = [{ ...item, ...plan }, ...templates()];
      try {
        localStorage[templateKey] = JSON.stringify(items);
      } catch {
        status.textContent = tr("无法在此浏览器中保存模板，请检查存储空间。");
        return;
      }
    } else {
      const slots = currentSlots();
      if (!slots.length) return;
      savePresets([{ ...item, slots }, ...loadPresets()].slice(0, 20));
    }
    status.textContent = "";
    nameInput.value = "";
    render();
  }
  saveBtn.onclick = () => save(false);
  saveAll.onclick = () => save(true);
  dialog.querySelector(".closeTool").onclick = () => dialog.close();
  return (group) => {
    if (group && workspaces.includes(group)) switchWorkspace(group);
    launching = null;
    saveBtn.parentElement.hidden = list.hidden = false;
    retry.hidden = true;
    retry.textContent = tr("重试");
    status.textContent = "";
    saveAll.textContent = tr("保存工作区模板");
    nameInput.placeholder = tr("预设或模板名称");
    render();
    nameInput.value = "";
    saveBtn.disabled = !currentSlots().length;
    saveAll.disabled = !capture(currentWorkspace.tabs).tabs.length;
    dialog.showModal();
    nameInput.focus();
  };
}
