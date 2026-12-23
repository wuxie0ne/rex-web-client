// Starting a program is an explicit host action, independent of mounting
// an existing conversation. Reuse the dialog for a named collaborator.
const agentUI = (() => {
  const { hosts } = agentStore;
  Object.assign(messages, {
    "新建 Agent": "New agent",
    "启动 Agent": "Start agent",
    "名称（可选）": "Name (optional)",
    "留空使用主目录": "Leave blank for home",
    "配置": "Profile",
    "尚未配置 ACP 程序": "No ACP profiles",
    "请在这台主机的配置文件中添加 agent_profiles，启动时生效。":
      "Add agent_profiles to the ADE host configuration. Profiles load at startup.",
    "程序可使用主机账户的权限修改文件，也可能调用付费服务。":
      "The program can edit files as this host account and may use paid services.",
    "启动失败，请检查这项配置": "Could not start this profile. Check its configuration.",
    "请先在目标主机上登录该程序": "Sign in to this program on the host first.",
    "此程序不支持所需的 ACP 版本": "This program does not support the required ACP version.",
    "Agent 连接已中断": "The agent disconnected.",
    "无法读取 ACP 消息": "Could not read an ACP message.",
    "Agent 启动超时": "Agent startup timed out.",
    "停止超时，Agent 已结束": "The agent did not stop in time and has ended.",
    "Agent 已不可用": "This agent is unavailable.",
    "主机连接中断，正在重试": "Host disconnected. Retrying…",
    "此 Agent 正忙，请稍后重试": "This agent is busy. Try again later.",
    "对话已更新，请核对后再操作": "Conversation updated. Review it before continuing.",
    "请检查主机上的目录": "Check the directory on this host.",
    "未找到所选配置": "The selected profile was not found.",
    "请检查输入内容和长度": "Check the input and its length.",
    "已达上限，请清理已结束的对话": "Limit reached. Remove old conversations to free space.",
    "结果未确认，请先核对对话，避免重复操作": "Unconfirmed. Check the conversation before retrying.",
    "从程序找回": "From history",
    "找回对话": "Restore conversation",
    "新建对话": "New conversation",
    "查找对话": "Find conversations",
    "正在查找…": "Searching…",
    "取消查找": "Cancel search",
    "输入绝对路径或 ~": "Enter an absolute path or ~",
    "查找会启动所选程序。它可访问文件和付费服务，可能列出其他客户端在此目录保存的对话。":
      "Searching starts the selected program. It can access files and paid services and may list conversations from other clients in this directory.",
    "请确认此对话未在其他客户端使用。找回可能中断那里的工作。":
      "Check that no other client is using this conversation. Restoring it could interrupt work there.",
    "程序保存的对话": "Saved conversations",
    "未命名对话": "Untitled conversation",
    "已在此主机打开": "Already open on this host",
    "未找到此目录的对话": "No conversations found in this directory",
    "上一页": "Previous page",
    "下一页": "Next page",
    "此程序不支持查找和恢复对话。": "This program does not support finding and restoring conversations.",
    "此主机不支持找回对话。": "This host does not support conversation recovery.",
    "无法读取程序保存的对话。": "Could not read the program’s saved conversations.",
    "该对话已在此主机打开，请从会话列表进入。":
      "This conversation is already open on this host. Open it from the agent list.",
    "选择已失效，请重新查找。": "Selection expired. Find conversations again.",
    "工作目录已移走、被替换或不可用。请恢复原目录，或核对路径后另开对话。":
      "Working directory moved, was replaced or is unavailable. Restore it or check the path and start a new conversation.",
  });
  const errors = {
    launch_failed: "启动失败，请检查这项配置", auth_required: "请先在目标主机上登录该程序",
    unsupported: "此程序不支持所需的 ACP 版本", disconnected: "Agent 连接已中断",
    protocol_error: "无法读取 ACP 消息", startup_timeout: "Agent 启动超时",
    cancel_timeout: "停止超时，Agent 已结束", unknown_agent: "Agent 已不可用",
    unavailable: "Agent 已不可用", busy: "此 Agent 正忙，请稍后重试",
    stale: "对话已更新，请核对后再操作", invalid_cwd: "请检查主机上的目录",
    cwd_changed: "工作目录已移走、被替换或不可用。请恢复原目录，或核对路径后另开对话。",
    unknown_profile: "未找到所选配置", bad_request: "请检查输入内容和长度",
    limit: "已达上限，请清理已结束的对话",
    history_unsupported: "此程序不支持查找和恢复对话。",
    history_unavailable: "无法读取程序保存的对话。",
    already_active: "该对话已在此主机打开，请从会话列表进入。",
  };
  const failure = (error) =>
    tr(errors[error] || "结果未确认，请先核对对话，避免重复操作");
  const destination = (host, agent) =>
    agentTarget(host.id, agent.id, agent.name);

  // Names are user-editable at creation. Keep the canonical target untouched
  // and put the distinguishing prefix first, even in a clipped sidebar.
  function displayName(host, id, label) {
    const row = host?.rows.get(id);
    if (!row) return label && id ? "#" + id.slice(0, 8) + " · " + label : label;
    label ??= row.name;
    for (const other of host.rows.values())
      if (other.id !== id && other.name === row.name)
        return "#" + id.slice(0, 8) + " · " + label;
    return label;
  }

  function node(parent, tag, cls, text = "") {
    const child = element(tag, text, parent);
    if (cls) child.className = cls;
    return child;
  }
  function action(parent, cls, label, glyph, click) {
    const button = node(parent, "button", cls, label ? tr(label) : "");
    button.type = "button";
    if (glyph) icon(button, glyph);
    button.onclick = click;
    return button;
  }
  function title(button, label) {
    button.title = tr(label);
    button.setAttribute("aria-label", button.title);
  }

  function create(hostId, directory, selectPeer) {
    if (!hosts.size || (hostId && !hosts.has(hostId)) ||
        document.querySelector(".agentDialog[open]"))
      return;
    const group = currentWorkspace;
    const origin = active;
    const generation = origin?.generation;
    const dialog = node($("main"), "dialog", "agentDialog");
    const heading = selectPeer ? "新建协作对象" : "新建 Agent";
    title(dialog, heading);
    const form = node(dialog, "form");
    const header = node(form, "header");
    const label = node(header, "h2", "", tr(heading));
    title(action(header, "", "", "x", () => dialog.close()), "取消");
    const fields = node(form, "fieldset");
    const field = (name, tag = "input") =>
      node(node(fields, "label", "", tr(name)), tag);
    const server = field("主机", "select");
    for (const id of hosts.keys()) server.add(new Option(displayHost(id), id));
    const preferred = hostId || current?.host;
    if (hostId || hosts.get(preferred)?.online) server.value = preferred;
    else server.value = [...hosts.values()].find((h) => h.online)?.id || server.value;
    server.disabled = !!selectPeer;
    const profile = field("配置", "select");
    const name = field("名称（可选）");
    name.maxLength = 80;
    name.autocomplete = "off";
    const cwd = field("工作目录");
    cwd.spellcheck = false;
    cwd.autocomplete = "off";
    const effect = node(fields, "small");
    const results = node(fields, "section", "agentResults");
    const toolbar = node(results, "div", "agentResultBar");
    const summary = node(toolbar, "span", "", tr("程序保存的对话"));
    const refresh = action(toolbar, "", "", "refresh", () => discover());
    const previous = action(toolbar, "", "", "back", () => discover(page.trail.slice(0, -1)));
    const next = action(toolbar, "", "", "right", () => discover([...page.trail, page.cursor]));
    title(refresh, "刷新");
    title(previous, "上一页");
    title(next, "下一页");
    const list = node(results, "div", "agentResultsList");
    list.role = "radiogroup";
    list.setAttribute("aria-label", tr("程序保存的对话"));
    const warning = node(results, "small", "",
      tr("请确认此对话未在其他客户端使用。找回可能中断那里的工作。"));
    const message = node(form, "output", "error");
    const footer = node(form, "footer");
    const changeMode = action(footer, "agentSwitch", "", "", () => {
      if (!query) recovering = !recovering;
      reset();
      if (!small.matches) (recovering ? cwd : name).focus();
    });
    const submit = node(footer, "button", "primary", tr("启动 Agent"));
    let recovering = false, query, page, token;

    function controls() {
      const host = hosts.get(server.value);
      const enabled = host?.online && !!profile.value;
      const caption = recovering ? "找回对话" : heading;
      label.textContent = tr(caption);
      title(dialog, caption);
      dialog.classList.toggle("recovering", recovering);
      cwd.placeholder = tr(recovering ? "输入绝对路径或 ~" : "留空使用主目录");
      changeMode.hidden = !recovering && (selectPeer || !enabled || !host.capabilities.recovery);
      changeMode.disabled = fields.disabled;
      changeMode.textContent = tr(query ? "取消查找" : recovering ? "新建对话" : "从程序找回");
      submit.textContent = tr(!recovering ? "启动 Agent" : query ? "正在查找…" :
        page ? "找回对话" : "查找对话");
      submit.disabled = fields.disabled || !enabled || !!query ||
        (recovering && (page ? !token : !cwd.value.trim() || !host.capabilities.recovery));
      effect.textContent = tr(
        !host?.online ? "暂时不可用"
          : !profile.value ? "请在这台主机的配置文件中添加 agent_profiles，启动时生效。"
            : recovering && !host.capabilities.recovery ? "此主机不支持找回对话。"
            : recovering ? "查找会启动所选程序。它可访问文件和付费服务，可能列出其他客户端在此目录保存的对话。"
            : "程序可使用主机账户的权限修改文件，也可能调用付费服务。",
      );
      results.hidden = !page;
    }

    function reset(error) {
      query?.abort();
      query = page = token = null;
      list.replaceChildren();
      message.textContent = error === "stale" ? tr("选择已失效，请重新查找。")
        : error ? failure(error) : "";
      controls();
    }

    function showPage(source) {
      previous.disabled = !page.trail.length;
      next.disabled = !page.cursor;
      previous.hidden = next.hidden = previous.disabled && next.disabled;
      summary.textContent = tr(page.sessions.length ? "程序保存的对话" : "未找到此目录的对话");
      list.hidden = !page.sessions.length;
      warning.hidden = !page.sessions.some((item) => !item.active && item.token);
      const dates = new Intl.DateTimeFormat(document.documentElement.lang,
        { dateStyle: "medium", timeStyle: "short" });
      for (const item of page.sessions) {
        const row = node(list, "label");
        const radio = node(row, "input");
        radio.type = "radio";
        radio.name = "savedConversation";
        radio.disabled = item.active || !item.token;
        radio.onchange = () => {
          token = item.token;
          controls();
        };
        const detail = node(row, "div");
        node(detail, "bdi", "", item.title || tr("未命名对话"));
        const date = Date.parse(item.updated_at);
        const when = Number.isFinite(date) && dates.format(date);
        const note = [when, item.active && tr("已在此主机打开")].filter(Boolean);
        if (note.length) node(detail, "small", "", note.join(" · "));
      }
      controls();
      // A slow lookup can finish while the user is editing the name.
      if (document.activeElement === source || !dialog.contains(document.activeElement))
        (list.querySelector("input:enabled") || refresh).focus();
    }

    async function discover(trail = []) {
      const source = document.activeElement;
      const host = hosts.get(server.value);
      if (!host?.online || !host.capabilities.recovery) return reset("unavailable");
      reset();
      const controller = query = new AbortController();
      const settings = { profile: profile.value, cwd: cwd.value };
      controls();
      try {
        const data = await agentStore.post(host, {
          action: "discover", ...settings, cursor: trail.at(-1),
        }, controller.signal);
        if (!dialog.open || controller !== query) return;
        if (host !== hosts.get(server.value) || settings.profile !== profile.value ||
            settings.cwd !== cwd.value) return reset("stale");
        // The host canonicalizes aliases. Keep the resolved path in view and
        // the handle in memory only, never in a target or workspace label.
        cwd.value = data.cwd;
        query = null;
        page = { ...data, host, profile: profile.value, trail };
        showPage(source);
      } catch (error) {
        if (controller === query && dialog.open) reset(error.message);
      }
    }

    const changed = () => {
      const host = hosts.get(server.value);
      profile.replaceChildren();
      for (const entry of host?.profiles || []) profile.add(new Option(entry, entry));
      if (!profile.options.length)
        profile.add(new Option(tr(host?.online ? "尚未配置 ACP 程序" : "暂时不可用"), ""));
      profile.disabled = !profile.value;
      cwd.value = server.value === current?.host
        ? host?.rows.get(current.block_id)?.cwd || window.workInfo?.(current)?.cwd || ""
        : "";
      reset();
    };
    server.onchange = changed;
    profile.onchange = cwd.oninput = () => reset();
    changed();
    if (directory && hostId === server.value) cwd.value = directory;
    dialog.onclose = () => {
      query?.abort();
      dialog.remove();
    };
    form.onsubmit = async (e) => {
      e.preventDefault();
      if (submit.disabled) return;
      const host = hosts.get(server.value);
      if (!host?.online) return (message.textContent = tr("暂时不可用"));
      if (recovering && !page) return discover();
      if (recovering && (!token || page.host !== host || page.profile !== profile.value ||
          page.cwd !== cwd.value)) return reset("stale");
      fields.disabled = true;
      controls();
      message.textContent = "";
      const nickname = name.value.trim();
      let started;
      try {
        started = await agentStore.post(host, {
          action: recovering ? "restore" : "create", profile: profile.value, cwd: cwd.value,
          ...(recovering && { token }), ...(nickname && { name: nickname }),
        });
      } catch (error) {
        fields.disabled = false;
        reset(error.message);
        return;
      }
      if (host.lifetime.signal.aborted) return;
      const target = destination(host, started);
      if (workspaces.includes(group)) {
        assignSession(group, target);
        saveLayout();
      }
      if (!dialog.open) return;
      dialog.close();
      if (currentWorkspace !== group || active !== origin ||
          origin?.generation !== generation) {
        undoNotice(tr("已新建会话 · ") + displayHost(host.id) + " / " +
          displayName(host, started.id, started.name), null, 5000);
        return;
      }
      if (selectPeer) selectPeer(started);
      else visitPane(target);
    };
    dialog.showModal();
    if (!small.matches) name.focus();
  }

  return { node, action, title, destination, displayName, failure, create };
})();
