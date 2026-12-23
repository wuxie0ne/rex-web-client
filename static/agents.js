// Managed ACP conversations live on the execution host. Mounting a pane
// subscribes to an existing conversation and never starts or stops a program.
window.agents = (() => {
  Object.assign(messages, {
    智能体: "Agents",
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
    "已结束的对话": "Past conversations",
    "待授权": "Approval",
    "待回报": "Awaiting report",
    "启动中": "Starting",
    "停止中": "Stopping",
    "已结束": "Ended",
    "结束 Agent": "End agent",
    "结束这个进程，保留对话记录。": "Stop this process and keep the conversation.",
    "删除对话": "Delete conversation",
    "从所有设备永久删除此对话。": "Permanently remove this conversation from every device.",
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
    "对话记录": "Conversation",
    "我的消息": "Your message",
    "Agent 回复": "Agent reply",
    "早期内容已省略": "Earlier messages omitted",
    "最新消息": "Latest",
    "本轮已中断": "Turn interrupted",
    "Agent 未接受请求": "The agent did not accept this request.",
    "未开始": "Pending",
    "排队中": "Queued",
    "已委派": "Delegated",
    "协作回报": "Report",
    "允许一次": "Allow once",
    "拒绝": "Deny",
    "请核对本次操作": "Review this action",
    "查看原始参数": "View raw input",
    "命令行": "Command",
    "参数列表": "Arguments",
    "文本内容": "Text",
    "替换前": "Before",
    "替换后": "After",
    "操作详情不完整，或程序未提供单次授权。":
      "Details are incomplete or the agent did not offer a one-time approval.",
    "发送方式": "Send mode",
    "发消息": "Message",
    "委派": "Delegate",
    "允许委派一次": "Allow one delegation",
    "协作对象": "Collaborator",
    "新建协作对象": "Create collaborator",
    "选择空闲的 Agent": "Select an idle agent",
    "将任务直接交给对方。结果会自动发回并继续此对话。":
      "Send this task to the selected agent. Its report will automatically continue this conversation.",
    "本轮允许当前 Agent 向对方委派一次。结果会自动发回并继续此对话。":
      "This agent can delegate once this turn. The report will automatically continue this conversation.",
    "本轮可委派给": "Can delegate once to",
    "已交给": "Assigned to",
    "任务来自": "Assigned by",
    "输入消息": "Write a message",
    "描述要委派的工作": "Describe the task to delegate",
    "停止本轮": "Stop turn",
    "发送消息": "Send message",
    "请缩短消息，最多 32 KiB": "Shorten this message to 32 KiB or less.",
    "协作对象已变化，请重新选择": "The collaborator changed. Select again.",
    "协作对象将继续工作，结果不再自动发送。":
      "The collaborator will keep working. Its report will no longer start a turn.",
    "发送消息，或把任务交给同一主机上的其他 Agent。":
      "Send a message or delegate a task to another agent on this host.",
    "上次对话已被移除": "This conversation was removed.",
    "按 Enter 发送，Shift+Enter 换行": "Enter to send · Shift+Enter for a new line",
  });

  const states = {
    starting: "启动中", running: "运行中", idle: "空闲", waiting: "待授权",
    cancelling: "停止中", ended: "已结束", failed: "出现错误",
  };
  const messageStates = {
    pending: "未开始", queued: "排队中", running: "运行中", in_progress: "运行中",
    completed: "已完成", failed: "出现错误", cancelled: "已取消",
    allow_once: "允许一次", reject_once: "拒绝",
    interrupted: "本轮已中断", rejected: "Agent 未接受请求",
  };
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
  const { hosts } = agentStore;
  const sidebar = $("#agents");
  const drafts = new Map();
  const finished = (a) => a.state === "ended" || a.state === "failed";
  const stateLabel = (agent) =>
    tr(agent.state === "idle" && agent.delegated_to ? "待回报"
      : states[agent.state] || "暂时不可用");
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

  // Keep buttons stable while streaming. A new token must not steal focus
  // from keyboard users or reset the sidebar's scroll position.
  const heading = node(sidebar, "div", "agentHeading");
  const toggle = action(heading, "agentToggle", "", "chip", () => {
    if (list.popover) {
      if (!buttons.size) return create();
      if (list.matches(":popover-open")) return list.hidePopover();
      return showPopup(list, toggle);
    }
    list.hidden = !list.hidden;
    toggle.setAttribute("aria-expanded", String(!list.hidden));
  });
  const caption = node(toggle, "b");
  const badge = node(toggle, "small");
  const add = action(heading, "agentAdd", "", "plus", () => create());
  const list = node(sidebar, "div", "agentRows");
  const past = node(list, "details", "agentHistory");
  const historyLabel = node(past, "summary");
  const buttons = new Map();

  // The horizontal sidebar must leave room for terminal sessions. Present
  // the same list on demand rather than squeezing it into a one-line strip.
  function placeList() {
    const horizontal = !small.matches && ["top", "bottom"].includes(prefs.placement);
    list.classList.toggle("floating", horizontal);
    list.hidden = false;
    list.popover = horizontal ? "auto" : null;
    toggle.setAttribute("aria-expanded", String(!horizontal));
  }
  $("#placement").addEventListener("change", placeList);
  small.addEventListener("change", placeList);
  list.ontoggle = () => {
    if (list.popover)
      toggle.setAttribute("aria-expanded", String(list.matches(":popover-open")));
  };
  placeList();

  function highlight() {
    for (const button of buttons.values())
      button.classList.toggle("selected", samePane(active?.target, button.target));
  }

  function renderList() {
    sidebar.hidden = !hosts.size;
    const q = $("#search").value.trim().toLowerCase();
    const keys = new Set();
    let waiting = 0, open = 0, history = 0;
    for (const host of hosts.values()) {
      for (const agent of host.rows.values()) {
        const target = destination(host, agent);
        const key = paneKey(target);
        const hostLabel = displayHost(host.id);
        keys.add(key);
        waiting += agent.permissions;
        if (!finished(agent)) open++;
        let row = buttons.get(key);
        if (!row) {
          row = action(list, "agentRow", "", "", () => {
            if (list.popover) list.hidePopover();
            visitPane(row.target);
          });
          node(row, "i");
          node(row, "bdi");
          node(row, "small");
          buttons.set(key, row);
        }
        row.target = target;
        const group = finished(agent) ? past : list;
        if (row.parentNode !== group || row.previousElementSibling === past)
          group.insertBefore(row, group === list ? past : null);
        const status = host.online ? stateLabel(agent) : tr("暂时不可用");
        row.title = [agent.name, agent.profile, hostLabel, agent.cwd, status].join(" · ");
        row.hidden = !!q && ![row.title, workspaceOf(target)?.name, window.ade?.find(target)?.title]
          .some((value) => value?.toLowerCase().includes(q));
        row.dataset.state = !host.online ? "offline" :
          agent.state === "idle" && agent.delegated_to ? "running" : agent.state;
        row.querySelector("bdi").textContent = agent.name;
        const detail = row.dataset.state === "idle"
          ? (hosts.size > 1 ? hostLabel : agent.cwd.split("/").pop() || "/")
          : status;
        row.querySelector("small").textContent = detail;
        if (finished(agent) && !row.hidden) history++;
      }
    }
    for (const [key, row] of buttons)
      if (!keys.has(key)) {
        row.remove();
        buttons.delete(key);
      }
    caption.textContent = tr("智能体");
    badge.textContent = waiting ? waiting + " · " + tr("待授权") : open || "";
    badge.classList.toggle("waiting", !!waiting);
    title(add, "新建 Agent");
    add.disabled = ![...hosts.values()].some((host) => host.online);
    if (hosts.size && !open && add.disabled) {
      const pending = [...hosts.values()].some((host) => host.online === undefined);
      badge.textContent = tr(pending ? "加载中…" : "暂时不可用");
    }
    past.hidden = !history;
    historyLabel.textContent = tr("已结束的对话") + " · " + history;
    highlight();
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

  function peer(parent, host, id) {
    const other = host.rows.get(id);
    if (!other) return node(parent, "span", "", tr("Agent 已不可用"));
    const button = action(parent, "agentPeer", "", "chip", () =>
      visitPane(destination(host, other)),
    );
    node(button, "bdi", "", other.name);
    button.title = [displayHost(host.id), other.profile, other.cwd].join(" · ");
    return button;
  }

  // Keep selected text and open tool details when the last answer grows.
  // Tool data and model output are plain text, including links and markup.
  function transcript(container, host) {
    const scroller = node(container, "div", "agentScroll");
    const feed = node(scroller, "div", "agentTranscript");
    feed.role = "region";
    scroller.tabIndex = 0;
    const latest = action(container, "agentLatest", "", "down", () => {
      scroller.scrollTop = scroller.scrollHeight;
    });
    const following = () =>
      scroller.scrollHeight - scroller.clientHeight - scroller.scrollTop < 28;
    scroller.onscroll = () => (latest.hidden = following());
    latest.hidden = true;
    // A permission card, soft keyboard or growing composer changes how much
    // history fits. Follow the end only if the reader was already there.
    const scroll = () => {
      if (latest.hidden) scroller.scrollTop = scroller.scrollHeight;
      latest.hidden = following();
    };
    const resize = new ResizeObserver(scroll);
    resize.observe(scroller);
    function render(detail) {
      const language = document.documentElement.lang;
      feed.setAttribute("aria-label", tr("对话记录"));
      title(latest, "最新消息");
      const messages = detail?.messages || [];
      feed.dataset.earlier = detail?.truncated ? tr("早期内容已省略") : "";
      for (const [i, m] of messages.entries()) {
        let row = feed.children[i];
        const old = row?.message;
        const stamp = [language, m.kind, m.peer, m.status].join("/");
        if (old?.stamp === stamp && old.detail === m.detail) {
          if (old.text === m.text) continue;
          if (["user", "agent"].includes(m.kind)) {
            if (row.firstChild && m.text.startsWith(old.text))
              row.firstChild.appendData(m.text.slice(old.text.length));
            else row.textContent = m.text;
            old.text = m.text;
            continue;
          }
        }
        if (!row) row = node(feed, "div");
        const expanded = row.querySelector("details")?.open;
        row.replaceChildren();
        row.message = { stamp, text: m.text, detail: m.detail };
        row.dataset.kind = m.kind;
        row.role = "group";
        if (m.kind === "user" || m.kind === "agent")
          row.setAttribute("aria-label", tr(m.kind === "user" ? "我的消息" : "Agent 回复"));
        else row.removeAttribute("aria-label");
        if (m.kind === "status") {
          row.textContent = tr(messageStates[m.text] || m.text);
        } else if (m.kind === "tool" || m.kind === "permission") {
          const info = m.detail && node(row, "details");
          if (info) info.open = !!expanded;
          const summary = info ? node(info, "summary") : node(row, "div", "agentTool");
          if (m.kind === "permission") icon(summary, "lock");
          else if (!info) icon(summary, "bolt");
          node(summary, "bdi", "", m.text);
          node(summary, "small", "", tr(messageStates[m.status] || ""));
          if (info) node(info, "pre", "", m.detail);
        } else if (m.kind === "delegate" || m.kind === "report") {
          const head = node(row, "div", "agentTransfer");
          node(head, "span", "", tr(m.kind === "report" ? "协作回报"
            : m.status ? "已委派" : "任务来自"));
          peer(head, host, m.peer);
          node(head, "small", "", tr(messageStates[m.status] || ""));
          node(row, "div", "", m.text);
        } else row.textContent = m.text;
      }
      while (feed.childElementCount > messages.length) feed.lastChild.remove();
      scroll();
    }
    return { render, dispose: () => resize.disconnect() };
  }

  const inputNames = {
    path: "文件路径", filePath: "文件路径", file_path: "文件路径",
    cwd: "工作目录", command: "命令行", args: "参数列表",
    text: "文本内容", content: "文本内容",
    oldText: "替换前", newText: "替换后",
    old_string: "替换前", new_string: "替换后",
  };

  function proposal(card, detail) {
    // Only translate complete, familiar inputs. Keep every unknown field
    // visible, including when an adapter supplies several kinds of context.
    let input;
    try {
      const data = JSON.parse(detail);
      if (Object.keys(data).length === 1) {
        if (data.rawInput) input = data.rawInput;
        else if (Array.isArray(data.content) && data.content.length === 1 &&
            data.content[0]?.type === "diff") {
          const { type, ...diff } = data.content[0];
          input = diff;
        }
      }
    } catch {
      // Partial proposals are displayed verbatim and cannot be approved.
    }
    const entries = Object.entries(input || {});
    if (!entries.length || entries.some(([key]) => !Object.hasOwn(inputNames, key)))
      return node(card, "pre", "", detail);
    const fields = node(card, "dl");
    for (const [key, value] of entries) {
      node(fields, "dt", "", tr(inputNames[key])).title = key;
      node(fields, "dd", "", typeof value === "string" && value.trim()
        ? value : JSON.stringify(value));
    }
    const raw = node(card, "details");
    node(raw, "summary", "", tr("查看原始参数"));
    node(raw, "pre", "", detail);
  }

  function permissionCards(box, permission, scope, reply) {
    const card = node(box, "div", "agentRequest");
    const heading = node(card, "strong", "", tr("请核对本次操作"));
    icon(heading, "lock");
    // The pane path can be ellipsized on phones. Keep the full base path
    // beside the action when a tool proposes a relative file operation.
    node(card, "bdi", "agentScope", scope);
    node(card, "bdi", "", permission.title);
    if (permission.detail) proposal(card, permission.detail);
    const options = permission.options.filter((o) =>
      ["allow_once", "reject_once"].includes(o.kind),
    );
    if (!options.some((o) => o.kind === "allow_once"))
      node(card, "p", "", tr("操作详情不完整，或程序未提供单次授权。"));
    const buttons = node(card, "div");
    if (!options.some((o) => o.kind === "reject_once"))
      action(buttons, "", "取消", "", () => reply(permission.id, null));
    for (const option of options) {
      const allow = option.kind === "allow_once";
      const button = action(
        buttons, allow ? "primary" : "",
        allow ? "允许一次" : "拒绝", "",
        () => reply(permission.id, option.id),
      );
      if (option.name && options.filter((o) => o.kind === option.kind).length > 1)
        node(button, "bdi", "", option.name);
    }
  }

  function forget(target) {
    const matches = (other) => samePane(target, other);
    drafts.delete(paneKey(target));
    recent = recent.filter((t) => !matches(t));
    drawRecent();
    assignSession(unassigned, target);
    // Reset before closing so the global Undo command cannot reopen deleted
    // history. A delayed response may now refer to a background tab.
    for (const pane of panels) {
      if (!matches(pane.target)) continue;
      pane.reset();
      closePane(pane);
      break;
    }
    updateBackgroundTabs(matches);
  }

  function mount(panel, target) {
    const host = hosts.get(target.host);
    if (!host) return;
    const id = target.block_id;
    const key = paneKey(target);
    const draft = drafts.get(key) || { text: "", mode: "prompt" };
    drafts.set(key, draft);
    panel.root.classList.add("agentPane");
    const root = node(panel.root, "div", "agentChat");
    const top = node(root, "div", "agentMeta");
    const state = node(top, "strong");
    state.role = "status";
    const location = node(top, "bdi");
    const end = action(top, "agentEnd", "", "", endSession);
    const history = node(root, "div", "agentHistoryView");
    const conversation = transcript(history, host);
    const welcome = node(history, "div", "agentWelcome");
    icon(welcome, "chip");
    const greeting = node(welcome, "strong");
    const hint = node(welcome, "span");
    const activity = node(root, "div", "agentActivity");
    const error = node(root, "output", "agentError");
    error.role = "alert";
    const permissions = node(root, "div", "agentPermissions");
    const composer = node(root, "form", "agentComposer");
    const effect = node(composer, "small", "agentEffect");
    const input = node(composer, "textarea", "agentInput");
    input.rows = 2;
    input.spellcheck = false;
    input.autocomplete = "off";
    input.value = draft.text;
    const controls = node(composer, "div", "agentControls");
    const mode = node(controls, "select", "agentMode");
    const choose = node(controls, "select", "agentChoose");
    const addPeer = action(controls, "agentAddPeer", "", "plus", () => {
      create(host.id, host.rows.get(id)?.cwd, (started) => {
        if (!valid()) return;
        draft.peer = started.id;
        draft.peerTurn = 0;
        draft.starting = true;
        choose.stamp = "";
        renderControls();
        if (!small.matches) input.focus();
      });
    });
    const stop = action(controls, "agentStop", "", "", stopTurn);
    const send = node(controls, "button", "agentSend primary");
    icon(send, "up");
    const view = { id, render };
    const valid = () => !host.lifetime.signal.aborted && host.views.has(view);
    const unsubscribe = agentStore.subscribe(host, view);

    function loadChoices() {
      mode.replaceChildren(
        new Option(tr("发消息"), "prompt"),
        new Option(tr("委派"), "delegate"),
        new Option(tr("允许委派一次"), "grant"),
      );
      mode.value = draft.mode;
      title(mode, "发送方式");
      title(choose, "协作对象");
      title(addPeer, "新建协作对象");
      title(stop, "停止本轮");
      title(input, "输入消息");
    }

    function collaborators() {
      const peers = [...host.rows.values()].filter((a) =>
        a.id !== id && a.state === "idle" && !a.from && !a.delegated_to && !a.grant_to,
      );
      const stamp = JSON.stringify([document.documentElement.lang, peers.map((a) => a.id)]);
      if (choose.stamp === stamp) return;
      choose.stamp = stamp;
      choose.replaceChildren(new Option(tr("选择空闲的 Agent"), ""));
      for (const a of peers) {
        const option = new Option(a.name + " · " + a.cwd, a.id);
        option.title = a.profile;
        choose.add(option);
      }
      if (draft.peer) choose.value = draft.peer;
    }

    function render() {
      const agent = host.rows.get(id);
      const online = host.online;
      const done = agent && finished(agent);
      const live = online && !!agent && !done;
      if (mode.dataset.lang !== document.documentElement.lang) {
        mode.dataset.lang = document.documentElement.lang;
        loadChoices();
      }
      const label = !online || (!agent && view.detail === undefined)
        ? tr(host.online === false ? "主机连接中断，正在重试" : "加载中…")
        : agent?.state === "waiting" ? tr("等待授权")
          : agent ? stateLabel(agent) : tr("上次对话已被移除");
      if (state.textContent !== label) state.textContent = label;
      top.dataset.state = online ? agent?.state || "" : "offline";
      const path = agent ? [agent.profile, agent.cwd].join(" · ") : "";
      location.title = location.textContent = path;
      end.hidden = !agent;
      end.disabled = !online || !!draft.pending;
      end.textContent = tr(done ? "删除对话" : "结束 Agent");
      welcome.hidden = !live || !view.detail || !!view.detail.messages.length;
      if (!welcome.hidden) {
        greeting.textContent = agent.name;
        hint.textContent = tr("发送消息，或把任务交给同一主机上的其他 Agent。");
      }
      activity.replaceChildren();
      if (agent?.from || agent?.delegated_to || agent?.grant_to) {
        node(activity, "span", "", tr(
          agent.from ? "任务来自" : agent.delegated_to ? "已交给" : "本轮可委派给",
        ));
        peer(activity, host, agent.from || agent.delegated_to || agent.grant_to);
      }
      const requests = view.detail?.permissions || [];
      const scope = agent && displayHost(host.id) + " · " + agent.cwd;
      const stamp = JSON.stringify([document.documentElement.lang, scope, requests]);
      if (permissions.stamp !== stamp) {
        permissions.stamp = stamp;
        permissions.replaceChildren();
        for (const req of requests) permissionCards(permissions, req, scope, reply);
      }
      for (const button of permissions.querySelectorAll("button"))
        button.disabled = !live || !!draft.pending;
      // A different device can end the agent while a draft is still being
      // written. Leave that text available to copy.
      const editable = !composer.hidden && !input.readOnly;
      composer.hidden = !draft.text && (!!done || (!agent && online));
      renderControls();
      if (active === panel && editable !== (!composer.hidden && !input.readOnly))
        window.updateReviewPermission?.();
      conversation.render(view.detail);
    }

    function renderControls() {
      const agent = host.rows.get(id);
      const live = host.online && !!agent && !finished(agent);
      const working = agent?.state === "running" || agent?.state === "waiting";
      const available = agent?.state === "idle";
      const modeFree = !agent?.grant_to && !agent?.delegated_to && !agent?.from;
      const direct = draft.mode === "delegate";
      const sharing = draft.mode !== "prompt";
      const problem = draft.error || (agent?.error ? failure(agent.error) : "");
      if (error.textContent !== problem) error.textContent = problem;
      if (input.value !== draft.text) input.value = draft.text;
      if (mode.value !== draft.mode) mode.value = draft.mode;
      input.readOnly = !!draft.pending || (host.online && !live);
      input.placeholder = tr(direct ? "描述要委派的工作" : "输入消息");
      if (!small.matches) input.title = tr("按 Enter 发送，Shift+Enter 换行");
      choose.hidden = addPeer.hidden = effect.hidden = !sharing;
      if (sharing) {
        collaborators();
        effect.textContent = tr(direct
          ? "将任务直接交给对方。结果会自动发回并继续此对话。"
          : "本轮允许当前 Agent 向对方委派一次。结果会自动发回并继续此对话。");
      }
      const other = host.rows.get(draft.peer);
      if (other && other.state !== "starting") draft.starting = false;
      if (draft.peer && (!choose.value || other?.turn !== draft.peerTurn)) {
        choose.value = "";
        effect.textContent = other?.error ? failure(other.error) :
          tr(draft.starting ? "启动中" : "协作对象已变化，请重新选择");
      }
      mode.disabled = choose.disabled = addPeer.disabled = !live || !!draft.pending;
      mode.options[1].disabled = mode.options[2].disabled = !modeFree;
      stop.hidden = !working;
      stop.disabled = !live || !!draft.pending;
      stop.textContent = tr("停止本轮");
      title(send, direct ? "委派" : "发送消息");
      send.disabled = !live || !!draft.pending || !draft.text.trim()
        || (sharing && (!modeFree || !choose.value))
        || (!available && !(direct && agent?.state === "running"));
    }

    // Pending operations belong to this host and agent, including when
    // another tab has replaced the original visual pane.
    async function submit(action, extra) {
      if (!valid() || draft.pending || !host.online) return;
      draft.pending = true;
      draft.error = "";
      render();
      try {
        await agentStore.post(host, { action, id, ...extra });
        if (action === "prompt" || action === "delegate") {
          draft.text = "";
          draft.mode = "prompt";
          draft.peer = null;
        }
        if (action === "remove" && !host.lifetime.signal.aborted) forget(target);
      } catch (reason) {
        draft.error = failure(reason.message);
      } finally {
        draft.pending = false;
        if (!host.lifetime.signal.aborted)
          for (const pane of host.views)
            if (pane.id === id) pane.render();
      }
    }

    const reply = (permission, option) => submit("reply", { permission, option });
    async function stopTurn() {
      const agent = host.rows.get(id);
      if (!agent) return;
      if (agent.delegated_to && !(await askConfirm(stop, {
        title: tr("停止本轮") + " · " + agent.name, accept: tr("停止本轮"),
        detail: tr("协作对象将继续工作，结果不再自动发送。"),
      }))) return;
      await submit("cancel", { turn: agent.turn });
    }
    async function endSession() {
      const agent = host.rows.get(id);
      if (!agent) return;
      const remove = finished(agent);
      const accept = tr(remove ? "删除对话" : "结束 Agent");
      const detail = [
        displayHost(host.id), agent.cwd,
        tr(remove ? "从所有设备永久删除此对话。" : "结束这个进程，保留对话记录。"),
        agent.delegated_to && tr("协作对象将继续工作，结果不再自动发送。"),
      ].filter(Boolean).join(" · ");
      if (await askConfirm(end, { title: accept + " · " + agent.name, detail, accept, danger: true }))
        await submit(remove ? "remove" : "end", { turn: agent.turn });
    }
    mode.onchange = () => {
      draft.mode = mode.value;
      draft.peer = null;
      choose.value = "";
      renderControls();
    };
    choose.onchange = () => {
      draft.peer = choose.value;
      draft.starting = false;
      draft.peerTurn = host.rows.get(draft.peer)?.turn;
      renderControls();
    };
    input.oninput = () => {
      draft.text = input.value;
      draft.error = "";
      renderControls();
    };
    input.onkeydown = (e) => {
      if (e.key !== "Enter" || e.isComposing || e.keyCode === 229 || e.shiftKey || e.altKey)
        return;
      if (small.matches && !e.ctrlKey && !e.metaKey) return;
      e.preventDefault();
      if (!e.repeat && !send.disabled) composer.requestSubmit();
    };
    composer.onsubmit = async (e) => {
      e.preventDefault();
      if (send.disabled || !valid() || active !== panel || panel.target !== target) return;
      const text = input.value;
      if (new TextEncoder().encode(text).length > 32768) {
        draft.error = tr("请缩短消息，最多 32 KiB");
        return render();
      }
      const turn = host.rows.get(id).turn;
      const peerId = draft.mode !== "prompt" && draft.peer;
      await submit(draft.mode === "delegate" ? "delegate" : "prompt", {
        text, turn, ...(peerId && { target: peerId, target_turn: draft.peerTurn }),
      });
    };
    render();
    return () => {
      unsubscribe();
      conversation.dispose();
      if (!draft.text && !draft.error && !draft.pending) drafts.delete(key);
      root.remove();
      panel.root.classList.remove("agentPane");
    };
  }

  // The grouped workspace list reads visibility from the source rows.
  $("#search").addEventListener("input", renderList, true);
  window.addEventListener("rex-language", () => {
    for (const host of hosts.values()) host.update();
  });
  return {
    info(target) {
      if (!isAgent(target)) return null;
      return hosts.get(target.host)?.rows.get(target.block_id) || null;
    },
    targets() {
      return [...hosts.values()].flatMap((host) =>
        [...host.rows.values()].map((agent) => destination(host, agent)));
    },
    watch: () => agentStore.watch(renderList),
    stop() {
      agentStore.stop();
      drafts.clear();
      renderList();
    },
    mount, create, highlight,
  };
})();
