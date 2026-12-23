// Official Rex runs the gateway's explicitly allowed configuration actions.
// The page never evaluates Lua or follows client actions returned by a script.
const rexActions = (() => {
  Object.assign(messages, {
    "Rex 动作…": "Rex actions…",
    "Rex 动作": "Rex actions",
    "目标标识": "Target IDs",
    "选择一个动作": "Select an action",
    "主机配置中的 Lua 动作可能启动程序、修改文件或影响其他会话。仅运行你信任的动作。":
      "A Lua action in the host configuration can start programs, change files or affect other sessions. Run only actions you trust.",
    "此主机没有获准的无参动作。": "This host has no allowed actions without arguments.",
    "请先在目标终端开启输入，再打开动作。": "Enable input in this terminal before opening actions.",
    "动作列表已过期或目标已变化，请关闭后重新检查。":
      "The action list expired or the target changed. Close and check again.",
    "无法读取动作，请检查 Rex 主机和配置。": "Could not load actions. Check the Rex host and configuration.",
    "运行动作": "Run action",
    "正在等待 Rex，关闭窗口不会取消动作。": "Waiting for Rex. Closing this dialog will not cancel the action.",
    "动作已返回。": "The action returned.",
    "动作已返回，附带的客户端操作未执行。": "The action returned. Client-side requests were skipped.",
    "动作可能已部分执行，请先检查主机，避免重复运行。":
      "The action may have run in part. Check the host before running it again.",
  });
  const stale = "动作列表已过期或目标已变化，请关闭后重新检查。";
  const waiting = "正在等待 Rex，关闭窗口不会取消动作。";
  const unknown = "动作可能已部分执行，请先检查主机，避免重复运行。";
  const pending = new Set();
  let loginEpoch = 0;

  function command(pane) {
    const target = pane?.target;
    if (!isTerminal(target) || !machine(target.host)?.rexActions) return;
    const { generation } = pane;
    const current = () => active === pane && page === "panes" && form.hidden &&
      generation === pane.generation && samePane(target, pane.target) &&
      machine(target.host)?.rexActions && pane.reusable();
    return () => {
      if (!current()) return undoNotice(tr(stale), null, 4500);
      if (pane.term.options.disableStdin)
        return pane.notice(tr("请先在目标终端开启输入，再打开动作。"), "lock", 4000);
      open(pane, target, () => current() && !pane.term.options.disableStdin);
    };
  }

  async function open(pane, target, valid) {
    const { host, session_id, block_id } = target;
    const epoch = loginEpoch;
    const key = JSON.stringify([host, session_id, block_id]);
    if (pending.has(key)) return undoNotice(tr(waiting), null, 4000);
    const dialog = element("dialog", "", document.body);
    dialog.className = "rexActionDialog";
    dialog.setAttribute("aria-label", tr("Rex 动作"));
    const heading = element("h2", tr("Rex 动作"), dialog);
    icon(heading, "bolt");
    const scope = routeName(target);
    element("bdi", scope, dialog);
    const ids = element("details", "", dialog);
    element("summary", tr("目标标识") + " · " + (machine(host).url || host), ids);
    element("code", session_id, ids);
    element("code", block_id, ids);
    const select = element("select", "", dialog);
    select.setAttribute("aria-label", tr("选择一个动作"));
    select.add(new Option(tr("选择一个动作"), ""));
    select.disabled = true;
    const source = element("code", "", dialog);
    element("p", tr("主机配置中的 Lua 动作可能启动程序、修改文件或影响其他会话。仅运行你信任的动作。"), dialog);
    const status = element("output", tr("加载中…"), dialog);
    const footer = element("footer", "", dialog);
    const close = element("button", tr("关闭"), footer);
    const run = element("button", tr("运行动作"), footer);
    run.className = "primary";
    run.disabled = true;
    const read = new AbortController();
    close.onclick = () => dialog.close();
    dialog.onclose = () => {
      read.abort();
      dialog.remove();
      if (valid() && !document.querySelector("dialog[open]")) pane.focus();
    };
    dialog.showModal();

    async function request(body, signal) {
      const res = await fetch("/api/" + host + "/rex-actions", {
        method: "POST", signal, headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ session_id, block_id, ...body }),
      });
      if (res.status === 401) login();
      if (!res.ok) throw res;
      return res.json();
    }

    let data;
    try {
      data = await request({ op: "list" }, AbortSignal.any([read.signal, AbortSignal.timeout(15000)]));
    } catch {
      status.textContent = tr("无法读取动作，请检查 Rex 主机和配置。");
      return;
    }
    if (!dialog.open) return;
    if (!valid() || !data.actions.length) {
      status.textContent = tr(!valid() ? stale : "此主机没有获准的无参动作。");
      return;
    }
    for (const item of data.actions) select.add(new Option(item.title + " · " + item.name, item.name));
    status.textContent = "";
    select.disabled = false;
    select.focus();
    select.onchange = () => {
      const item = data.actions.find((entry) => entry.name === select.value);
      source.textContent = item?.source || "";
      run.disabled = !item || !valid();
      if (!valid()) status.textContent = tr(stale);
    };
    run.onclick = async () => {
      if (run.disabled || !select.value) return;
      select.disabled = run.disabled = true;
      if (!valid() || pending.has(key)) {
        status.textContent = tr(stale);
        return;
      }
      const name = select.value;
      pending.add(key);
      status.textContent = tr(waiting);
      close.focus();
      let message = unknown;
      try {
        const result = await request({ op: "run", name, ticket: data.ticket }, AbortSignal.timeout(35000));
        if (result.outcome === "completed") message = "动作已返回。";
        if (result.outcome === "client_actions") message = "动作已返回，附带的客户端操作未执行。";
      } catch (error) {
        if ([400, 403, 404, 409].includes(error.status)) message = stale;
      } finally {
        pending.delete(key);
      }
      if (dialog.open) status.textContent = tr(message);
      else if (epoch === loginEpoch && form.hidden && machine(host)?.rexActions)
        undoNotice([scope, name, tr(message)].join(" · "), null, 7000);
    };
  }
  return { command, stop() { loginEpoch++; } };
})();
