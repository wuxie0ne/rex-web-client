import { isHostTerminal } from "../workspace/target.ts";
import { agents } from "./agents.ts";
import { form, login } from "./auth.ts";
import { $, element, icon } from "./dom.ts";
import { updateFileHosts } from "./files.ts";
import { countLabel, gatewayMessage, setMessage, tr } from "./i18n.ts";
import { updateActivity } from "./overview.ts";
import { reviewNotes } from "./review-notes.ts";
import { drawRecent, sessionHeader } from "./session-list.ts";
import { createSession, updateNewSession } from "./sessions.ts";
import { updateBackgroundTabs } from "./tabs.ts";
import { terminalCache } from "./terminal-cache.ts";
import { forgetTerminalDrafts } from "./terminal.ts";
import { confirmAction, goBack, inlineRename, navigate, page, panels } from "./workspace.ts";

let notice;

// IDs come from the server. The server validates every HTTPS origin before connecting.
interface Host {
  id: string;
  label: string;
  address?: string;
  url?: string;
  runtime: string;
  enabled: boolean;
  available: boolean;
  fixed: boolean;
  files: boolean;
  color: string;
  icon: string;
}
interface Fleet {
  hosts: Host[];
  revision?: string;
  nextColor?: string;
  adePairing?: boolean;
}
let fleet: Fleet = { hosts: [] };
const machine = (id) => fleet.hosts.find((h) => h.id === id);

// Operator-defined host names can also be control IDs such as "agents".
const hostSection = (id) => document.querySelector<HTMLElement>(
  '#hosts > section[data-host="' + CSS.escape(id) + '"]',
);
const displayHost = (id) => machine(id)?.label || tr("已移除");
const activeHosts = () => fleet.hosts.filter((h) => h.available);
export function clearHostPreviews(id) {
  terminalCache.clearFrames(target => target.host === id);
}

// A rejected credential pauses this page's automatic connections. Disabling
// a host in the registry would remove its layout in every browser.
const deniedHosts = new Set();
export function setHostDenied(id, denied) {
  const h = machine(id);
  if (!form.hidden || !h?.available || h.runtime !== "ade" || deniedHosts.has(id) === denied) return;
  if (denied) {
    deniedHosts.add(id);
    terminalCache.invalidate(target => target.host === id);
  } else deniedHosts.delete(id);
  for (const p of panels) if (p.target?.host === id) p.hostAccessChanged?.();
  sessionHeader(id);
  const card = machineCard(id);
  if (card) paintCredentials(card, h);
  window.dispatchEvent(new CustomEvent("ade-host-access", { detail: id }));
}
export function hostVersion(data) {
  const version = data.server_version ? "ADE " + data.server_version : "ADE";
  return version + " · herdr-core " + data.version;
}
let checkNumber = 0;
let editRevision;
export async function machineRequest(body?) {
  const tested = body?.action === "check" && machine(body.id);
  const rechecking = tested && deniedHosts.has(tested.id);
  const res = await fetch(
    "/api/machines",
    body
      ? {
          method: "POST",
          redirect: "manual",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        }
      : {},
  );
  const contentType = res.headers.get("Content-Type")?.split(";")[0].trim().toLowerCase();
  if (res.type === "opaqueredirect" || (contentType === "text/html" &&
      [200, 401, 403].includes(res.status))) {
    throw Error(tr("访问代理要求验证，请重新登录后刷新主机列表。"));
  }
  if (res.status === 401) {
    login();
    throw Error(tr("登录已失效"));
  }
  if (tested && machine(tested.id) === tested) {
    if (res.ok && rechecking) setHostDenied(tested.id, false);
    else if (res.headers.get("X-ADE-Error") === "credentials")
      setHostDenied(tested.id, true);
  }
  if (!res.ok && contentType === "text/plain") {
    const message = gatewayMessage((await res.text()).trim());
    if (message) throw Error(message);
  }
  if (!res.ok || contentType !== "application/json") {
    const reason = body?.action === "pair"
      ? "未收到配对确认，请先刷新主机列表，再检查网关与远端的连接。"
      : "未收到网关的有效响应，请检查代理和网关。";
    throw Error(tr(reason) + " (HTTP " + res.status + ")");
  }
  return res.json();
}
let requestNumber = 0;
export function setFleet(data) {
  requestNumber++;
  const priorHosts = fleet.hosts;
  fleet = data;
  for (const id of deniedHosts) if (!machine(id)?.available) deniedHosts.delete(id);
  $("#pairOpen").hidden = !data.adePairing;
  $("#adeHostHint").hidden = !data.hosts.some((h) => h.runtime === "ade");
  agents?.watch?.();
  const root = $("#hosts");
  const previous = new Map([...root.children].map((el) => [el.dataset.host, el]));
  for (const [index, h] of data.hosts.entries()) {
    const box = previous.get(h.id) || element("section", "", root);
    previous.delete(h.id);
    if (root.children[index] !== box)
      root.insertBefore(box, root.children[index] || null);
    box.dataset.host = h.id;
    if (h.available) sessionHeader(h.id);
    else {
      box.replaceChildren();
      const title = element("h3", h.label, box);
      hostBadge(element("i", "", title), h);
      const state = element("span", "", title);
      state.className = "off";
      setMessage(state, h.enabled ? "未授权" : "已停用");
    }
  }
  for (const el of previous.values()) el.remove();
  for (const p of panels) {
    if (p.target && !machine(p.target.host)?.available)
      p.reset("机器已停用或移除");
    else p.title();
  }
  updateBackgroundTabs((target) => target && !machine(target.host)?.available);
  for (const prior of priorHosts) {
    const next = machine(prior.id);
    if (prior.runtime === "ade" && (next?.runtime !== prior.runtime)) {
      reviewNotes.forgetHost(prior.id);
    }
  }
  // Resetting the pane above detaches its draft. A temporary disable keeps
  // the pairing. A verified credential rotation also keeps the same host.
  forgetTerminalDrafts((target) => {
    const host = machine(target.host);
    if (!isHostTerminal(target)) return !host?.available;
    const prior = priorHosts.find((h) => h.id === target.host);
    if (prior?.runtime !== host?.runtime)
      return true;
    const paused = host?.runtime === "ade" && host.address && host.enabled === false;
    return !host?.available && !paused;
  });
  updateFileHosts?.();
  updateNewSession?.();
  drawRecent();
  updateActivity?.();
}
export async function syncFleet(force = false) {
  const n = ++requestNumber;
  const data = await machineRequest();
  if (n === requestNumber && (force || data.revision !== fleet.revision))
    setFleet(data);
}
let disconnectedFleet;
export function refreshDisconnectedFleet() {
  disconnectedFleet ??= syncFleet()
    .catch(() => {
      // The periodic overview poll also retries the registry after network loss.
    })
    .finally(() => {
      disconnectedFleet = null;
    });
}
function report(text, bad = false) {
  notice.textContent = text;
  notice.classList.toggle("off", bad);
}
async function change(body) {
  const rev = editRevision;
  try {
    report(tr("保存中…"));
    const data = await machineRequest({ ...body, revision: rev });
    setFleet(data);
    renderManager();
    if (body.action !== "remove") report(tr("配置已保存"));
    else if (data.revoked) report(tr("已移除主机并撤销此网关的访问权限，远端进程继续运行"));
    else report(tr("已移除本地连接，无法确认远端撤销结果。请在远端检查授权设备。") + " ~/.local/bin/ade-server devices", true);
    return true;
  } catch (e) {
    report(e.message, true);
    return false;
  }
}
function describeHostMetrics({cpu_percent, memory_used_bytes, memory_total_bytes, disk_used_bytes, disk_total_bytes, git_version}) {
  const usage = (used, total) => [used, total].map(bytes => (bytes / 2 ** 30).toFixed(1)).join(" / ") + " GiB";
  return [
    cpu_percent != null && "CPU " + Math.round(cpu_percent) + "%",
    memory_total_bytes && tr("内存") + " " + usage(memory_used_bytes, memory_total_bytes),
    disk_total_bytes && tr("磁盘") + " " + usage(disk_used_bytes, disk_total_bytes),
    git_version && "Git " + git_version,
  ].filter(Boolean).join(" · ");
}
async function check(button, out, params) {
  const seq = String(++checkNumber);
  out.dataset.seq = seq;
  button.disabled = true;
  out.textContent = tr("正在验证 ADE 主机…");
  out.classList.remove("off");
  try {
    const result = await machineRequest({ action: "check", ...params });
    if (out.dataset.seq === seq)
      out.textContent =
        hostVersion(result) +
        "  ·  " +
        countLabel(result.count, " 个会话") +
        "  ·  RPC " +
        result.rpcMs +
        " ms" +
        (result.metrics ? " · " + describeHostMetrics(result.metrics) : "");
  } catch (e) {
    if (out.dataset.seq === seq) {
      out.textContent = e.message;
      out.classList.add("off");
    }
  } finally {
    if (out.dataset.seq === seq) button.disabled = false;
  }
}
const hostColors = {
  slate: ["#53627d", "石板灰"],
  violet: ["#7558dd", "紫罗兰"],
  teal: ["#098780", "青绿"],
  blue: ["#2f68d7", "蓝色"],
  orange: ["#cd5c18", "橙色"],
  rose: ["#c73f65", "玫红"],
  green: ["#48832d", "绿色"],
  cyan: ["#087f9c", "青色"],
  pink: ["#b54099", "粉色"],
  indigo: ["#454fc4", "靛蓝"],
  amber: ["#ae740a", "琥珀"],
  emerald: ["#158253", "翡翠"],
  red: ["#cb383b", "红色"],
  sky: ["#2189cf", "天蓝"],
  purple: ["#9142c5", "紫色"],
  olive: ["#777e22", "橄榄绿"],
  brown: ["#976049", "棕色"],
  graphite: ["#353744", "石墨"],
};
const hostIcons = {
  host: "电脑",
  remote: "服务器",
  terminal: "终端",
  cloud: "云端",
  cube: "立方体",
  code: "代码",
  bolt: "闪电",
  chip: "芯片",
};
export function hostBadge(el, h) {
  const color = Object.hasOwn(hostColors, h?.color)
    ? h.color
    : h?.fixed
      ? "slate"
      : "violet";
  const glyph = Object.hasOwn(hostIcons, h?.icon)
    ? h.icon
    : !h
      ? "terminal"
      : h.fixed
        ? "host"
        : "remote";
  const key = h ? color + "-" + glyph : "empty";
  if (el.dataset.badge === key) return;
  el.dataset.badge = key;
  el.classList.toggle("hostBadge", !!h);
  el.style.setProperty("--host-color", h ? hostColors[color][0] : "");
  el.replaceChildren();
  icon(el, glyph);
}
function appearancePicker(head, container, host) {
  const trigger = element("button", "", head);
  head.prepend(trigger);
  trigger.className = "badgeButton";
  trigger.title = tr("机器外观");
  trigger.setAttribute(
    "aria-label",
    trigger.title + (host ? " · " + host.label : ""),
  );
  trigger.setAttribute("aria-expanded", "false");
  const badge = element("i", "", trigger);
  const original = host || { color: fleet.nextColor, icon: "remote" };
  const style = { color: original.color, icon: original.icon };
  hostBadge(badge, style);
  if (!host) element("span", tr("机器外观"), trigger);
  const editor = element("div", "", container);
  editor.className = "badgePicker";
  editor.hidden = true;
  let save;
  function preview() {
    hostBadge(badge, style);
    for (const btn of editor.querySelectorAll("button[data-choice]"))
      btn.setAttribute(
        "aria-pressed",
        String(style[btn.dataset.choice] === btn.value),
      );
    if (save)
      save.disabled =
        style.color === original.color && style.icon === original.icon;
  }
  function choices(key, label, options) {
    const group = element("div", "", editor);
    group.className = key + "Choices";
    group.setAttribute("role", "group");
    group.setAttribute("aria-label", tr(label));
    for (const [id, option] of Object.entries(options)) {
      const btn = element("button", "", group);
      btn.dataset.choice = key;
      btn.value = id;
      btn.title = tr(key === "color" ? option[1] : option);
      btn.setAttribute("aria-label", btn.title);
      if (key === "color") {
        btn.style.setProperty("--host-color", option[0]);
        icon(btn, "check");
      } else icon(btn, id);
      btn.onclick = () => {
        style[key] = id;
        preview();
      };
    }
  }
  function toggle(open) {
    editor.hidden = !open;
    trigger.setAttribute("aria-expanded", String(open));
    if (!open && host) {
      style.color = original.color;
      style.icon = original.icon;
      preview();
    }
  }
  trigger.onclick = () => toggle(editor.hidden);
  editor.onkeydown = (e) => {
    if (e.key === "Escape") {
      toggle(false);
      trigger.focus();
    }
  };
  if (host) container.insertBefore(editor, head.nextSibling);
  choices("color", "机器颜色", hostColors);
  choices("icon", "机器图标", hostIcons);
  if (host) {
    const controls = element("div", "", editor);
    controls.className = "badgeActions";
    element("button", tr("取消"), controls).onclick = () => toggle(false);
    save = element("button", tr("保存外观"), controls);
    save.className = "primary";
    save.onclick = async () => {
      editor.inert = trigger.disabled = true;
      if (!(await change({ action: "appearance", id: host.id, ...style }))) {
        editor.inert = trigger.disabled = false;
        preview();
      }
    };
  }
  preview();
  return style;
}
function machineStatus(h) {
  return tr(h.enabled ? "ADE 主机" : "已停用");
}
function machineCard(id) {
  return document.querySelector('.machineCard[data-host="' + CSS.escape(id) + '"]');
}
function paintCredentials(card, host) {
  const denied = deniedHosts.has(host.id);
  const start = card.querySelector(".hostStart");
  if (start) start.disabled = denied;
  const hint = card.querySelector(".credentialHint");
  hint.hidden = !denied;
  if (denied) setMessage(hint, host.address
    ? "凭证被拒，已暂停重连。请检测连接。若已撤销授权，请选择重新配对以保留工作区。"
    : "凭证被拒，已暂停重连。请检查网关与主机的凭证配置，再检测连接。");
}
function renderManager() {
  editRevision = fleet.revision;
  const grid = $("#machineGrid");
  grid.replaceChildren();
  for (const h of fleet.hosts) {
    const card = element("div", "", grid);
    card.className = "machineCard";
    card.dataset.host = h.id;
    const head = element("div", "", card);
    element("strong", h.label, head);
    element("small", machineStatus(h), head);
    if (h.address) element("code", h.address, card);
    element("p", "", card).className = "credentialHint off";
    const controls = element("div", "", card);
    controls.className = "machineControls";
    const output = element("output", "", card);
    if (h.address && h.available) {
      const start = element("button", tr("新建终端"), controls);
      start.className = "hostStart";
      start.onclick = () => createSession(h.id, { newTab: true });
    }
    paintCredentials(card, h);
    const test = element("button", tr("检测"), controls);
    test.className = "hostCheck";
    test.disabled = !h.available;
    test.onclick = () => check(test, output, { id: h.id });
    if (h.address && fleet.adePairing) {
      const renew = element("button", tr("重新配对"), controls);
      renew.onclick = () => openPairing(h);
    }
    const rename = element("button", tr("改名"), controls);
    head.className = "machineName";
    if (fleet.nextColor) appearancePicker(head, card, h);
    rename.onclick = () =>
      inlineRename(head, rename, h.label, tr("机器名称"), 40, async (label) => {
        if (!(await change({ action: "rename", id: h.id, label })))
          throw Error(notice.textContent);
      });
    if (h.fixed) continue;
    const enable = element(
      "button",
      h.enabled ? tr("停用") : tr("启用"),
      controls,
    );
    enable.onclick = () =>
      change({ action: h.enabled ? "disable" : "enable", id: h.id });
    const remove = element("button", tr("移除"), controls);
    remove.className = "danger";
    remove.onclick = () =>
      confirmAction(remove, {
        title: tr("移除连接 · ") + h.label,
        detail: tr(h.address
          ? "移除会撤销此网关的访问权限，远端进程保留。要保留配对，请选择停用。"
          : "所有设备都会断开此连接，远端进程保留。"),
        accept: tr("确认移除"),
        danger: true,
        run: () => change({ action: "remove", id: h.id }),
      });
  }
}
async function reloadManager() {
  try {
    report(tr("读取配置…"));
    await syncFleet();
    if (editRevision !== fleet.revision) renderManager();
    report("");
  } catch (e) {
    report(e.message, true);
  }
}
export async function openMachines(id?) {
  navigate("machines");
  await reloadManager();
  if (id && page === "machines") machineCard(id)?.querySelector<HTMLButtonElement>(".hostCheck")?.focus();
}
let openPairing;

export function initMachines() {
  notice = $("#machineNotice");
  $("#machineOpen").onclick = () => openMachines();
  $("#machineReload").onclick = reloadManager;
  $("#machineClose").onclick = () => goBack();
  window.addEventListener("portico-language", () => {
    if (page !== "machines") {
      editRevision = undefined;
      return;
    }
    renderManager();
    report("");
  });

  // A pairing invitation is short-lived. Keep it out of URLs, drafts and storage.
  (() => {
    const dialog = $("#pairDialog"), start = $("#pairOpen"), form = $("#pairForm");
    const url = $("#pairUrl"), code = $("#pairCode"), label = $("#pairLabel");
    const submit = $("#pairSubmit"), cancel = $("#pairCancel"), result = $("#pairResult");
    function status(text, bad = false) {
      result.textContent = text;
      result.classList.toggle("off", bad);
    }
    function update() {
      const address = url.value.trim().replace(/\/$/, "");
      label.placeholder = address.replace(/^https:\/\//i, "").split(/[.:/]/)[0].slice(0, 40) || tr("机器名称");
      submit.disabled = !address || !code.value.trim() || start.disabled;
      status("");
    }
    function fill(line) {
      const match = /^(\S+)\s+([A-Z2-9]{4}(?:-?[A-Z2-9]{4}){3})$/i.exec(line.trim());
      if (!match) return false;
      url.value = match[1];
      code.value = match[2];
      update();
      label.focus();
      return true;
    }
    for (const input of [url, code]) {
      input.onpaste = (event) => {
        if (fill(event.clipboardData?.getData("text/plain") || "")) event.preventDefault();
      };
      input.oninput = () => {
        if (!fill(input.value)) update();
      };
    }
    let replacing;
    start.onclick = () => openPairing();
    openPairing = (host) => {
      if (!fleet.adePairing || start.disabled) return;
      form.reset();
      replacing = host;
      setMessage(form.querySelector("p"), host ? "在原主机上生成新配对码，5 分钟内粘贴最后一行。若地址变更，请使用新地址。" : "在远端运行对应架构的安装包（下例为 x86-64）。5 分钟内粘贴最后一行。");
      form.querySelector("code").textContent = host
        ? "~/.local/bin/ade-server pair --url " + host.address
        : "./ade-server-linux-amd64 install --tailscale";
      setMessage($("#pairTitle"), host ? "重新配对" : "添加 ADE 主机");
      if (host) {
        url.value = host.address;
        label.value = host.label;
      }
      update();
      // The command palette can open this dialog without a click in Settings.
      // Give Escape a visible control to return to when the dialog closes.
      if (!host) start.focus();
      dialog.showModal();
    };
    cancel.onclick = dialog.querySelector(".closeTool").onclick = () => dialog.close();
    dialog.onclose = () => {
      form.reset();
      status("");
    };
    $("#pairCopy").onclick = async () => {
      const command = dialog.querySelector("code");
      try {
        await navigator.clipboard.writeText(command.textContent);
        status(tr("已复制"));
      } catch {
        window.getSelection().selectAllChildren(command);
      }
    };
    form.onsubmit = async (event) => {
      event.preventDefault();
      if (start.disabled || submit.disabled) return;
      const body = {
        action: "pair", id: replacing?.id, revision: fleet.revision,
        url: url.value.trim().replace(/\/$/, ""), code: code.value.trim(),
        label: label.value.trim() || label.placeholder,
      };
      code.value = "";
      for (const el of [start, submit, url, label, code]) el.disabled = true;
      setMessage(cancel, "后台继续");
      status(tr("正在验证 ADE 主机…"));
      try {
        const data = await machineRequest(body);
        if (!$("#login").hidden) return;
        const host = data.hosts.find((h) => h.label === body.label);
        setFleet(data);
        renderManager();
        if (body.id) {
          setHostDenied(body.id, false);
          report(tr(data.revoked ? "已更新配对" : "配对已更新，旧凭据撤销结果未确认"), !data.revoked);
        } else report(tr("已添加主机 · ") + body.label);
        if (dialog.open) {
          dialog.close();
          if (host && page === "machines") {
            const card = machineCard(host.id);
            card?.scrollIntoView({ block: "nearest" });
            card?.querySelector<HTMLButtonElement>(".machineControls button:not(:disabled)")?.focus();
          }
        }
      } catch (error) {
        const message = error instanceof TypeError
          ? tr("配对结果未确认，请先刷新主机列表再重试")
          : error.message;
        if (dialog.open) status(message, true);
        else if ($("#login").hidden) report(message, true);
      } finally {
        for (const el of [start, url, label, code]) el.disabled = false;
        setMessage(cancel, "取消");
        if (dialog.open) code.focus();
      }
    };
  })();
}

export { fleet, machine, hostSection, displayHost, activeHosts, deniedHosts, hostColors, hostIcons };
