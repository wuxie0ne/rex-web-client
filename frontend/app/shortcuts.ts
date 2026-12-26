import {
  actions, allowed, codes, conflict, defaults, groups, ids, label, modifiers,
  restore, serialize, stroke, type Action, type Config,
} from "../keyboard/bindings.ts";
import { $, element, localKey } from "./dom.ts";
import { tr } from "./i18n.ts";
import { askConfirm } from "./workspace.ts";

export const mac = /Mac|iPad|iPhone/.test(navigator.platform);
const storageKey = "portico.shortcuts." + (mac ? "mac" : "pc");
const base = defaults(mac);
let config = restore(null, mac);
export const hint = (id: Action) => label(config.keys[id]);

export function shortcut(e: KeyboardEvent) {
  if (e.defaultPrevented || !(e.ctrlKey || e.metaKey || e.altKey)) return;
  const key = stroke(e, mac);
  if (!key || (config.passthrough && e.target instanceof Element &&
    e.target.closest(".terminalSurface, .terminalInput"))) return;
  return ids.find(id => config.keys[id] === key);
}

export function initShortcuts(refresh: () => void) {
  config = restore(localStorage.getItem(storageKey), mac);
  const list = $("#shortcutBindings"), pass = $("#shortcutPass"), reset = $("#shortcutReset");
  const filter = $("#shortcutFilter"), changed = $("#shortcutChanged"), status = $("#shortcutStatus");
  const editor = $("#shortcutEditor"), modifier = $("#shortcutModifier"), code = $("#shortcutKey");
  const restoreOne = $("#shortcutRestore"), clear = $("#shortcutClear"), save = $("#shortcutSave");
  let editing: Action | undefined;
  const modified = (id: Action) => config.keys[id] !== base[id];
  const chord = () => modifier.value + "+" + code.value;
  const buttonFor = (id: Action) => list.querySelector(`[data-shortcut="${id}"]`);

  function close() {
    if (!editing) return;
    const button = buttonFor(editing);
    button.setAttribute("aria-expanded", "false");
    editor.hidden = true;
    if (editor.contains(document.activeElement)) button.focus();
    editing = undefined;
  }

  function check() {
    const key = chord();
    const owner = conflict(config.keys, editing, key);
    const reserved = !allowed(key, mac);
    save.disabled = !!owner || reserved || key === config.keys[editing];
    const warning = $("#shortcutWarning");
    warning.classList.toggle("error", !!owner || reserved);
    warning.textContent = owner ? tr("快捷键已被占用") + " · " + tr(actions[owner])
      : reserved ? tr("此组合键已保留，请换一组")
      : /^(Ctrl|Cmd)\+Shift\+Key[KPM]$/.test(key)
        ? tr("部分浏览器将此组合键用于隐私窗口、开发工具或切换用户，建议选择其他键位。")
        : tr("部分快捷键可能被浏览器或系统占用。");
  }

  function edit(id: Action, button: HTMLButtonElement) {
    const opened = editing === id;
    close();
    status.textContent = "";
    if (opened) return;
    editing = id;
    const current = config.keys[id] || base[id];
    modifier.value = current ? current.slice(0, current.lastIndexOf("+")) : modifiers(mac)[0];
    code.value = current ? current.slice(current.lastIndexOf("+") + 1) : "KeyA";
    $("#shortcutEditing").textContent = tr(actions[id]);
    clear.disabled = !config.keys[id];
    restoreOne.disabled = !modified(id);
    check();
    button.setAttribute("aria-expanded", "true");
    button.after(editor);
    editor.hidden = false;
    modifier.focus();
  }

  function render() {
    close();
    pass.checked = config.passthrough;
    reset.disabled = !config.passthrough && !ids.some(modified);
    const query = filter.value.trim().toLowerCase();
    const fragment = document.createDocumentFragment();
    for (const [group, items] of Object.entries(groups)) {
      const visible = items.filter(id => (!changed.checked || modified(id)) &&
        [tr(group), tr(actions[id]), actions[id], hint(id), config.keys[id]]
          .some(value => value.toLowerCase().includes(query)));
      if (!visible.length) continue;
      const section = element("div", "", fragment);
      element("h3", tr(group), section);
      for (const id of visible) {
        const button = element("button", "", section);
        button.dataset.shortcut = id;
        button.setAttribute("aria-controls", "shortcutEditor");
        button.setAttribute("aria-expanded", "false");
        element("span", tr(actions[id]), button);
        if (modified(id)) element("small", tr("已修改"), button);
        element("kbd", hint(id) || tr(base[id] ? "已停用" : "未绑定"), button);
        button.onclick = () => edit(id, button);
      }
    }
    // Keep the shared editor alive when filtering out its current action.
    list.before(editor);
    list.replaceChildren(fragment);
    $("#shortcutEmpty").hidden = !!list.childElementCount;
  }

  function update(next: Config) {
    const current = editing;
    try {
      localStorage.setItem(storageKey, serialize(next, mac));
    } catch {
      status.textContent = tr("无法保存快捷键");
      pass.checked = config.passthrough;
      return;
    }
    config = next;
    render();
    refresh();
    status.textContent = tr("快捷键已保存");
    if (current) (buttonFor(current) || filter).focus();
    else if (reset.disabled && !pass.matches(":focus")) filter.focus();
  }

  function bind(key: string) {
    if (!editing || (key && !allowed(key, mac))) return;
    const owner = conflict(config.keys, editing, key);
    if (owner) {
      status.textContent = tr("快捷键已被占用") + " · " + tr(actions[owner]);
      return;
    }
    update({ ...config, keys: { ...config.keys, [editing]: key } });
  }

  for (const name of modifiers(mac)) modifier.add(new Option(label(name), name));
  for (const name of codes) code.add(new Option(label(name), name));
  modifier.onchange = code.onchange = check;
  save.onclick = () => bind(chord());
  clear.onclick = () => bind("");
  restoreOne.onclick = () => bind(base[editing]);
  $("#shortcutCancel").onclick = close;
  editor.onkeydown = (e: KeyboardEvent) => {
    if (e.key !== "Escape" || !localKey(e)) return;
    e.preventDefault();
    e.stopPropagation();
    close();
  };
  pass.onchange = () => update({ ...config, passthrough: pass.checked });
  reset.onclick = async () => {
    const previous = config;
    const confirmed = await askConfirm(reset, {
      title: tr("恢复所有工作台快捷键和终端选项的默认值？"), accept: tr("恢复默认"),
    });
    if (confirmed && config === previous) update({ keys: base, passthrough: false });
  };
  changed.onchange = filter.oninput = render;
  render();
  window.addEventListener("portico-language", () => {
    status.textContent = "";
    render();
  });
  window.addEventListener("storage", e => {
    if (e.key !== storageKey && e.key !== null) return;
    config = restore(localStorage.getItem(storageKey), mac);
    render();
    refresh();
    status.textContent = tr("其他页面已更改快捷键");
  });
}
