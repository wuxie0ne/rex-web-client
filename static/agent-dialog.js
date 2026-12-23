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
  });
  const errors = {
    launch_failed: "启动失败，请检查这项配置", auth_required: "请先在目标主机上登录该程序",
    unsupported: "此程序不支持所需的 ACP 版本", disconnected: "Agent 连接已中断",
    protocol_error: "无法读取 ACP 消息", startup_timeout: "Agent 启动超时",
    cancel_timeout: "停止超时，Agent 已结束", unknown_agent: "Agent 已不可用",
    unavailable: "Agent 已不可用", busy: "此 Agent 正忙，请稍后重试",
    stale: "对话已更新，请核对后再操作", invalid_cwd: "请检查主机上的目录",
    unknown_profile: "未找到所选配置", bad_request: "请检查输入内容和长度",
    limit: "已达上限，请清理已结束的对话",
  };
  const failure = (error) =>
    tr(errors[error] || "结果未确认，请先核对对话，避免重复操作");
  const destination = (host, agent) =>
    agentTarget(host.id, agent.id, agent.name);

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
    node(header, "h2", "", tr(heading));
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
    cwd.placeholder = tr("留空使用主目录");
    const effect = node(fields, "small");
    const footer = node(form, "footer");
    const message = node(footer, "output", "error");
    const submit = node(footer, "button", "primary", tr("启动 Agent"));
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
      effect.textContent = tr(
        !host?.online ? "暂时不可用"
          : profile.value ? "程序可使用主机账户的权限修改文件，也可能调用付费服务。"
            : "请在这台主机的配置文件中添加 agent_profiles，启动时生效。",
      );
      submit.disabled = !host?.online || !profile.value;
      message.textContent = "";
    };
    server.onchange = changed;
    changed();
    if (directory && hostId === server.value) cwd.value = directory;
    dialog.onclose = () => dialog.remove();
    form.onsubmit = async (e) => {
      e.preventDefault();
      if (submit.disabled) return;
      const host = hosts.get(server.value);
      if (!host?.online) return (message.textContent = tr("暂时不可用"));
      fields.disabled = submit.disabled = true;
      message.textContent = "";
      const label = name.value.trim();
      let started;
      try {
        started = await agentStore.post(host, {
          action: "create", profile: profile.value, cwd: cwd.value,
          ...(label && { name: label }),
        });
      } catch (error) {
        fields.disabled = submit.disabled = false;
        message.textContent = failure(error.message);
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
        undoNotice(tr("已新建会话 · ") + displayHost(host.id) + " / " + started.name, null, 5000);
        return;
      }
      if (selectPeer) selectPeer(started);
      else visitPane(target);
    };
    dialog.showModal();
    if (!small.matches) name.focus();
  }

  return { node, action, title, destination, failure, create };
})();
