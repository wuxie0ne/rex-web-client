// IDs come from the server. The server validates every HTTPS origin before connecting.
let fleet = { hosts: [], httpsTargets: [] };
const machine = (id) => fleet.hosts.find((h) => h.id === id);
// Operator-defined host names can also be control IDs such as "agents".
const hostSection = (id) => document.querySelector(
  '#hosts > section[data-host="' + CSS.escape(id) + '"]',
);
const displayHost = (id) => machine(id)?.label || tr("已移除");
const activeHosts = () => fleet.hosts.filter((h) => h.available);
// Evicted tabs still remember their input setting, but no longer have a
// terminal socket that can observe an interruption on this host.
function forgetHostInput(id) {
  for (const target of parkedFrames.keys())
    if (target.host === id) takeParkedFrame(target);
  for (const group of workspaces)
    for (const tab of group.tabs)
      for (const { target } of tabLeaves(tab.layout))
        if (target?.host === id) resumeInput.delete(target);
}

// A rejected credential pauses this page's automatic connections. Disabling
// a host in the registry would remove its layout in every browser.
const deniedHosts = new Set();
function setHostDenied(id, denied) {
  const h = machine(id);
  if (!form.hidden || !h?.available || h.runtime !== "ade" || deniedHosts.has(id) === denied) return;
  if (denied) {
    deniedHosts.add(id);
    forgetHostInput(id);
    for (const p of parked.keys()) if (p.target.host === id) dropParked(p);
  } else deniedHosts.delete(id);
  for (const p of panels) if (p.target?.host === id) p.hostAccessChanged?.();
  list(id, null);
  const card = machineCard(id);
  if (card) paintCredentials(card, h);
  window.dispatchEvent(new CustomEvent("ade-host-access", { detail: id }));
}

function hostVersion(host, data) {
  return machine(host)?.runtime === "ade"
    ? "ADE · herdr-core " + data.version
    : "Rex " + data.version + " · API " + data.revision;
}
const notice = $("#machineNotice");
let checkNumber = 0;
let editRevision;

async function machineRequest(body) {
  const tested = body?.action === "check" && machine(body.id);
  const rechecking = tested && deniedHosts.has(tested.id);
  const res = await fetch(
    "/api/machines",
    body
      ? {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        }
      : {},
  );
  if (res.status === 401) {
    login();
    throw Error(tr("登录已失效"));
  }
  if (tested && machine(tested.id) === tested) {
    if (res.ok && rechecking) setHostDenied(tested.id, false);
    else if (res.headers.get("X-ADE-Error") === "credentials")
      setHostDenied(tested.id, true);
  }
  if (!res.ok) throw Error(tr(await res.text()) || tr("请求失败"));
  return res.json();
}
let requestNumber = 0;
function setFleet(data) {
  requestNumber++;
  const priorHosts = fleet.hosts;
  fleet = data;
  for (const id of deniedHosts) if (!machine(id)?.available) deniedHosts.delete(id);
  const independent = !data.httpsTargets.length &&
    data.hosts.length > 0 && data.hosts.every((h) => h.runtime === "ade");
  document.body.classList.toggle("independent", independent);
  $("#addMachine").hidden = independent;
  setMessage($("#addMachine summary"), data.adePairing ? "添加 Rex 主机" : "添加机器");
  $("#pairOpen").hidden = !data.adePairing;
  $("#adeHostHint").hidden = !data.hosts.some((h) => h.runtime === "ade");
  window.agents?.watch?.();
  const root = $("#hosts");
  const previous = new Map([...root.children].map((el) => [el.dataset.host, el]));
  for (const [index, h] of data.hosts.entries()) {
    const box = previous.get(h.id) || element("section", "", root);
    previous.delete(h.id);
    if (root.children[index] !== box)
      root.insertBefore(box, root.children[index] || null);
    box.dataset.host = h.id;
    // Retain existing Rex selectors for integrations that address the sidebar.
    if (h.runtime !== "ade") box.id = h.id;
    if (h.available) list(h.id, null);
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
  for (const p of parked.keys())
    if (!machine(p.target.host)?.available) dropParked(p);
  for (const p of panels) {
    if (p.target && !machine(p.target.host)?.available)
      p.reset("机器已停用或移除");
    else p.title();
  }
  updateBackgroundTabs((target) => target && !machine(target.host)?.available);
  for (const prior of priorHosts) {
    const next = machine(prior.id);
    if (prior.runtime === "ade" && (next?.runtime !== prior.runtime || next.address !== prior.address)) {
      reviewNotes.forgetHost(prior.id);
      forgetHostInput(prior.id);
    }
  }
  // Resetting the pane above detaches its draft. A temporary disable keeps
  // the pairing, but removal or a different address ends that association.
  forgetTerminalDrafts((target) => {
    const host = machine(target.host);
    if (!isHostTerminal(target)) return !host?.available;
    const prior = priorHosts.find((h) => h.id === target.host);
    if (prior?.address !== host?.address || prior?.runtime !== host?.runtime)
      return true;
    const paused = host?.runtime === "ade" && host.address && host.enabled === false;
    return !host?.available && !paused;
  });
  window.updateFileHosts?.();
  window.updateNewSession?.();
  drawRecent();
  window.updateActivity?.();
}
async function syncFleet(force = false) {
  const n = ++requestNumber;
  const data = await machineRequest();
  if (n === requestNumber && (force || data.revision !== fleet.revision))
    setFleet(data);
}
let disconnectedFleet;
function refreshDisconnectedFleet() {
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
  const paired = machine(body.id)?.address;
  try {
    report(tr("保存中…"));
    const data = await machineRequest({ ...body, revision: rev });
    setFleet(data);
    renderManager();
    if (body.action !== "remove") report(tr("配置已保存"));
    else if (!paired) report(tr("已移除连接，远端进程仍由 Rex 管理"));
    else if (data.revoked) report(tr("已移除主机并撤销此网关的访问权限，远端进程继续运行"));
    else report(tr("已移除本地连接，无法确认远端撤销结果。可在远端运行以下命令撤销所有配对。") + " mise run ade-remote -- --revoke", true);
    return true;
  } catch (e) {
    report(e.message, true);
    return false;
  }
}
async function check(button, out, params) {
  const seq = String(++checkNumber);
  out.dataset.seq = seq;
  button.disabled = true;
  const adeHost = machine(params.id)?.runtime === "ade";
  out.textContent = tr(adeHost ? "正在验证 ADE 主机…" : "正在验证 Rex API…");
  out.classList.remove("off");
  try {
    const result = await machineRequest({ action: "check", ...params });
    if (out.dataset.seq === seq)
      out.textContent =
        hostVersion(params.id, result) +
        "  ·  " +
        countLabel(result.count, " 个会话") +
        "  ·  RPC " +
        result.rpcMs +
        " ms";
  } catch (e) {
    if (out.dataset.seq === seq) {
      out.textContent = e.message;
      out.classList.add("off");
    }
  } finally {
    if (out.dataset.seq === seq) button.disabled = false;
  }
}
// Mirror the server's one-label rule for immediate form feedback.
// The registry independently checks the concrete origin before connecting.
function allowedOrigin(url) {
  if (!url) return false;
  const match = /^https:\/\/([a-z0-9.-]{1,253})(?::[1-9][0-9]{0,4})?$/.exec(
    url,
  );
  if (
    !match ||
    !match[1]
      .split(".")
      .every((label) => /^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/.test(label))
  )
    return false;
  return fleet.httpsTargets.some((rule) => {
    if (!rule.includes("*")) return rule === url;
    const [prefix, suffix] = rule.split("*");
    const part = url.slice(prefix.length, -suffix.length);
    return (
      url.startsWith(prefix) &&
      url.endsWith(suffix) &&
      !!part &&
      !part.includes(".")
    );
  });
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
function hostBadge(el, h) {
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
let newStyle;
function machineStatus(h) {
  if (!h.enabled) return tr("已停用");
  if (h.runtime === "ade") return tr("ADE 主机");
  if (h.fixed) return tr("本机 Rex");
  return tr(h.available ? "已启用" : "未授权");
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
    ? "凭证被拒，已暂停重连。请检测连接。若已撤销配对，请先保存草稿，再移除主机并重新配对。"
    : "凭证被拒，已暂停重连。请检查网关与主机的凭证配置，再检测连接。");
}

function registeredOrigin(url) {
  const origin = url.replace(/:443$/, "");
  return fleet.hosts.some((h) => (h.url || h.address)?.replace(/:443$/, "") === origin);
}

function renderManager() {
  editRevision = fleet.revision;
  const trusted = fleet.httpsTargets.filter(
    (url) => !url.includes("*") && !registeredOrigin(url),
  );
  $("#trustedOrigins").replaceChildren(
    ...trusted.map((url) => new Option(url, url)),
  );
  const patterns = fleet.httpsTargets.filter((rule) => rule.includes("*"));
  const hint = $("#httpsPatterns");
  hint.textContent = patterns.length
    ? tr("允许的地址格式") + " · " + patterns.join(", ")
    : "";

  const input = $("#httpsTarget");
  if (!allowedOrigin(input.value) || registeredOrigin(input.value))
    input.value = !patterns.length && trusted.length === 1 ? trusted[0] : "";
  input.placeholder =
    patterns[0]?.replace("*", "devbox") || "https://rex.example.com";
  const appearance = $("#newAppearance");
  appearance.replaceChildren();
  appearance.hidden = !fleet.nextColor;
  newStyle = fleet.nextColor
    ? appearancePicker(appearance, appearance, null)
    : null;
  updateSelection();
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
    if (h.url) element("code", h.url + " · " + tr("终端与文件传输"), card);
    if (h.runtime === "ade") element("p", "", card).className = "credentialHint off";
    const controls = element("div", "", card);
    controls.className = "machineControls";
    const output = element("output", "", card);
    if (h.address && h.available) {
      const start = element("button", tr("新建终端"), controls);
      start.className = "hostStart";
      start.onclick = () => createSession(h.id, { newTab: true });
    }
    if (h.runtime === "ade") paintCredentials(card, h);
    const test = element("button", tr("检测"), controls);
    test.className = "hostCheck";
    test.disabled = !h.available;
    test.onclick = () => check(test, output, { id: h.id });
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
    enable.disabled = !h.enabled && !h.address && !allowedOrigin(h.url);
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
function selectedOrigin() {
  return $("#httpsTarget").value.trim().replace(/\/$/, "");
}
function updateSelection() {
  const url = selectedOrigin();
  $("#httpsPatterns").hidden = !$("#httpsPatterns").textContent;
  const valid = allowedOrigin(url) && !registeredOrigin(url);
  $("#machineLabel").placeholder = valid
    ? new URL(url).hostname
    : tr("机器名称");
  $("#machineCheck").disabled = $("#machineAdd").disabled = !valid;
  const result = $("#checkResult");
  result.dataset.seq = "0";
  result.classList.toggle("off", !valid);
  result.textContent = valid
    ? ""
    : !fleet.httpsTargets.length
      ? tr("请在服务端 config.json 中设置 https_targets")
      : url
        ? tr(allowedOrigin(url) ? "此目标已添加" : "地址不在服务端允许名单中")
        : "";
}
$("#httpsTarget").oninput = updateSelection;
$("#machineCheck").onclick = (e) =>
  check(e.currentTarget, $("#checkResult"), { url: selectedOrigin() });
$("#machineAdd").onclick = async () => {
  const url = selectedOrigin();
  $("#machineAdd").disabled = true;
  if (
    await change({
      action: "add",
      url,
      ...newStyle,
      label:
        $("#machineLabel").value.trim() || new URL(url).hostname.slice(0, 40),
    })
  )
    $("#machineLabel").value = "";
  updateSelection();
};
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
async function openMachines(id) {
  $("#addMachine").open = !small.matches;
  navigate("machines");
  await reloadManager();
  if (id && page === "machines") machineCard(id)?.querySelector(".hostCheck")?.focus();
}
$("#machineOpen").onclick = () => openMachines();
$("#machineReload").onclick = reloadManager;
$("#machineClose").onclick = () => goBack();

window.addEventListener("rex-language", () => {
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
    label.placeholder = /^https:\/\/[a-z0-9.-]+(:\d+)?$/.test(address)
      ? address.slice(8).split(".")[0].slice(0, 40)
      : tr("机器名称");
    submit.disabled = !address || !code.value.trim() || start.disabled;
    status("");
  }
  function fill(line) {
    const match = /^(https:\/\/[^\s]+)\s+([A-Z2-9]{4}(?:-?[A-Z2-9]{4}){3})$/i.exec(line.trim());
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
  start.onclick = () => {
    if (!fleet.adePairing || start.disabled) return;
    form.reset();
    update();
    // The command palette can open this dialog without a click in Settings.
    // Give Escape a visible control to return to when the dialog closes.
    start.focus();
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
      action: "pair", revision: fleet.revision,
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
      const host = data.hosts.find((h) => h.address === body.url.replace(/:443$/, ""));
      setFleet(data);
      renderManager();
      report(tr("已添加主机 · ") + body.label);
      if (dialog.open) {
        dialog.close();
        if (host && page === "machines") {
          const card = machineCard(host.id);
          card?.scrollIntoView({ block: "nearest" });
          card?.querySelector(".machineControls button")?.focus();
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
