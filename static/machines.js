// IDs come from the server. The browser never constructs an SSH address or socket path.
let fleet = { hosts: [], targets: [] };
const machine = (id) => fleet.hosts.find((h) => h.id === id);
const displayHost = (id) => machine(id)?.label || tr("已移除");
const activeHosts = () => fleet.hosts.filter((h) => h.available);
const notice = $("#machineNotice");
let checkNumber = 0;
let editRevision;

async function machineRequest(body) {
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
  if (!res.ok) throw Error(tr(await res.text()) || tr("请求失败"));
  return res.json();
}
let requestNumber = 0;
function setFleet(data) {
  requestNumber++;
  fleet = data;
  const root = $("#hosts");
  const previous = new Map([...root.children].map((el) => [el.id, el]));
  for (const [index, h] of data.hosts.entries()) {
    const box = previous.get(h.id) || element("section", "", root);
    previous.delete(h.id);
    if (root.children[index] !== box)
      root.insertBefore(box, root.children[index] || null);
    box.id = h.id;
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
  forgetTerminalDrafts((target) => !machine(target.host)?.available);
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
  try {
    report(tr("保存中…"));
    const data = await machineRequest({ ...body, revision: rev });
    setFleet(data);
    renderManager();
    report(
      body.action === "remove"
        ? tr("已移除连接，远端进程仍由 Rex 管理")
        : tr("配置已保存"),
    );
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
  out.textContent = tr("正在验证 Rex API…");
  out.classList.remove("off");
  try {
    const result = await machineRequest({ action: "check", ...params });
    if (out.dataset.seq === seq)
      out.textContent =
        "Rex " +
        result.version +
        "  ·  API " +
        result.revision +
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
function sshOptions(root, host) {
  root.className = "sshOptions";
  root.replaceChildren();
  const label = element("label", "", root);
  const toggle = element("input", "", label);
  toggle.type = "checkbox";
  toggle.checked = !!host?.fileSSH;
  label.append(tr("启用 SSH 编辑文件和粘贴图片"));
  const row = element("div", "", root);
  const select = element("select", "", row);
  select.setAttribute("aria-label", tr("SSH 别名"));
  for (const t of fleet.targets) select.add(new Option(t, t));
  if (host?.fileSSH) select.value = host.fileSSH;
  const test = element("button", tr("测试 SSH"), row);
  const save = host && element("button", tr("保存 SSH 设置"), row);
  const status = element("small", "", root);
  status.setAttribute("role", "status");
  const alias = () => (toggle.checked ? select.value : null);
  let seq = 0;
  function update() {
    seq++;
    const missing = toggle.checked && !select.value;
    row.hidden = !toggle.checked && !host?.fileSSH;
    select.hidden = test.hidden = !toggle.checked || missing;
    test.disabled =
      missing || (!host && !allowedOrigin(selectedDestination().url));
    if (save) save.disabled = missing || alias() === (host.fileSSH || null);
    status.textContent = missing
      ? tr("请先在 Web 服务端配置受信任的 SSH 别名")
      : "";
    status.classList.toggle("off", !!missing);
  }
  test.onclick = async () => {
    const n = ++seq;
    test.disabled = true;
    status.classList.remove("off");
    status.textContent = tr("正在核对主机和账号…");
    try {
      await machineRequest({
        action: "checkFileSSH",
        fileSSH: alias(),
        ...(host ? { id: host.id } : { url: selectedDestination().url }),
      });
      if (n === seq) status.textContent = tr("SSH 已验证，主机和账号一致");
    } catch (e) {
      if (n === seq) {
        status.classList.add("off");
        status.textContent = e.message;
      }
    } finally {
      if (n === seq) test.disabled = false;
    }
  };
  if (save)
    save.onclick = async () => {
      save.disabled = toggle.disabled = select.disabled = true;
      if (
        !(await change({ action: "fileSSH", id: host.id, fileSSH: alias() }))
      ) {
        toggle.disabled = select.disabled = false;
        update();
      }
    };
  toggle.onchange = select.onchange = host ? update : updateSelection;
  root.refreshSSH = update;
  root.getAlias = alias;
  update();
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
function renderManager() {
  editRevision = fleet.revision;
  const target = $("#sshTarget");
  const old = target.value;
  target.replaceChildren();
  for (const t of fleet.targets)
    if (!fleet.hosts.some((h) => h.alias === t)) target.add(new Option(t, t));
  if ([...target.options].some((o) => o.value === old)) target.value = old;
  if (!target.value) target.add(new Option(tr("暂无可添加的别名"), ""));
  target.disabled = !target.value;
  const trusted = fleet.httpsTargets.filter(
    (url) => !url.includes("*") && !fleet.hosts.some((h) => h.url === url),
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
  if (
    !allowedOrigin(input.value) ||
    fleet.hosts.some((h) => h.url === input.value)
  )
    input.value = !patterns.length && trusted.length === 1 ? trusted[0] : "";
  input.placeholder =
    patterns[0]?.replace("*", "devbox") || "https://rex.example.com";
  const appearance = $("#newAppearance");
  appearance.replaceChildren();
  appearance.hidden = !fleet.nextColor;
  newStyle = fleet.nextColor
    ? appearancePicker(appearance, appearance, null)
    : null;
  sshOptions($("#extraSSH"));
  updateSelection();
  const grid = $("#machineGrid");
  grid.replaceChildren();
  for (const h of fleet.hosts) {
    const card = element("div", "", grid);
    card.className = "machineCard";
    card.dataset.host = h.id;
    const head = element("div", "", card);
    element("strong", h.label, head);
    element(
      "small",
      h.fixed
        ? tr("本机 Rex")
        : h.available
          ? tr("已启用")
          : h.enabled
            ? tr("未授权")
            : tr("已停用"),
      head,
    );
    if (h.alias) element("code", "SSH · " + h.alias, card);
    if (h.url) element("code", h.url + " · " + tr("终端与文件传输"), card);
    const controls = element("div", "", card);
    const output = element("output", "", card);
    const test = element("button", tr("检测"), controls);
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
    if (h.url && h.available) sshOptions(element("section", "", card), h);
    if (h.fixed) continue;
    const enable = element(
      "button",
      h.enabled ? tr("停用") : tr("启用"),
      controls,
    );
    enable.disabled =
      !h.enabled &&
      !(h.url ? allowedOrigin(h.url) : fleet.targets.includes(h.alias));
    enable.onclick = () =>
      change({ action: h.enabled ? "disable" : "enable", id: h.id });
    const remove = element("button", tr("移除"), controls);
    remove.className = "danger";
    remove.onclick = () =>
      confirmAction(remove, {
        title: tr("移除连接 · ") + h.label,
        detail: tr("所有设备都会断开此连接，远端进程保留。"),
        accept: tr("确认移除"),
        danger: true,
        run: () => change({ action: "remove", id: h.id }),
      });
  }
}
function selectedDestination() {
  if ($("#transport").value === "https")
    return { url: $("#httpsTarget").value.trim().replace(/\/$/, "") };
  return { alias: $("#sshTarget").value };
}
function updateSelection() {
  const { url, alias } = selectedDestination(),
    https = url !== undefined;
  $("#extraSSH").hidden =
    $("#urlField").hidden =
    $("#httpsHint").hidden =
      !https;
  $("#httpsPatterns").hidden = !https || !$("#httpsPatterns").textContent;
  $("#extraSSH").refreshSSH?.();
  $("#aliasField").hidden = $("#sshHint").hidden = https;
  const valid = https
    ? allowedOrigin(url) && !fleet.hosts.some((h) => h.url === url)
    : !!alias;
  $("#machineLabel").placeholder =
    alias || (valid ? new URL(url).hostname : tr("机器名称"));
  $("#machineCheck").disabled = $("#machineAdd").disabled = !valid;
  if (https && $("#extraSSH").getAlias?.() === "")
    $("#machineAdd").disabled = true;
  setMessage($("#machineAdd"), https ? "验证并添加" : "添加");
  const result = $("#checkResult");
  result.dataset.seq = "0";
  result.classList.toggle("off", https && !valid);
  result.textContent =
    !https || valid
      ? ""
      : !fleet.httpsTargets.length
        ? tr("请在服务端 config.json 中设置 https_targets")
        : url
          ? tr(allowedOrigin(url) ? "此目标已添加" : "地址不在服务端允许名单中")
          : "";
}
$("#transport").onchange =
  $("#sshTarget").onchange =
  $("#httpsTarget").oninput =
    updateSelection;
$("#machineCheck").onclick = (e) =>
  check(e.currentTarget, $("#checkResult"), selectedDestination());
$("#machineAdd").onclick = async () => {
  const dest = selectedDestination();
  if (dest.url && $("#extraSSH").getAlias())
    dest.fileSSH = $("#extraSSH").getAlias();
  $("#machineAdd").disabled = true;
  if (
    await change({
      action: "add",
      ...dest,
      ...newStyle,
      label:
        $("#machineLabel").value.trim() ||
        dest.alias ||
        new URL(dest.url).hostname.slice(0, 40),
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
$("#machineOpen").onclick = () => {
  $("#addMachine").open = !small.matches;
  navigate("machines");
  reloadManager();
};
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
