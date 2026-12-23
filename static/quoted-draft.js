// A local excerpt can sit in a draft for several turns. Keep the original
// destination and provenance beside the draft, outside the message body.
const quotedDraft = (() => {
  const { node, action, title } = agentUI;
  Object.assign(messages, {
    "核对引用和接收方": "Review quote and recipient",
    "添加引用时": "When quoted",
    "当前对话": "Current conversation",
    "核对后发送": "Review before sending",
    "添加引用后，对话又有了新消息。": "There are new messages since you added the quote.",
    "对话或关联任务已变化。": "The conversation or linked task has changed.",
    "主机已重新连接。": "The host reconnected.",
    "发送方式已变化。": "The delivery mode changed.",
    "发送正文": "Message to send",
    "返回编辑": "Back to editing",
    "确认并发送": "Confirm and send",
    "草稿或目标已变化，请返回重新核对。":
      "The draft or recipient changed. Go back and review it again.",
    "轮次": "Turn",
  });

  function label(row) {
    return [row.title, row.hostName, row.name, "#" + row.id.slice(0, 8),
      row.profile, row.cwd, tr("轮次") + " " + row.turn].filter(Boolean).join(" · ");
  }

  function snapshot(host, target, peer) {
    function describe(id) {
      const row = host.rows.get(id);
      return {
        id, host: host.id, hostName: displayHost(host.id),
        turn: row?.turn, cwd: row?.cwd, profile: row?.profile, name: row?.name,
      };
    }
    const task = taskStore.find(target);
    return { ...describe(target.block_id), task: task?.id, title: task?.title,
      peer: peer ? describe(peer) : undefined };
  }

  function remember(draft, { host, target }, source, task, peer, report) {
    // Keep the earliest destination if another excerpt is appended later.
    const quote = draft.quote ??= {
      connection: host.connection,
      original: snapshot(host, target),
      origins: new Map(),
    };
    const name = [displayHost(source.host), peer].join(" · ");
    const range = report.review;
    const description = [name, task?.title, report.cwd,
      range?.base && range.head && range.base + " → " + range.head,
    ].filter(Boolean).join(" · ");
    quote.origins.set(description, name);
  }

  // A finding goes back to the conversation that received the report.
  // Never use the currently focused pane as an implicit destination.
  function location(draft, host, panel, report) {
    const target = panel.target;
    const original = snapshot(host, target);
    const connection = host.connection;
    const text = draft.text;
    function citation({ file, start, end, base, head, side }) {
      const line = start === end ? start : start + "-" + end;
      const revision = side === "before" ? tr("基准版本") + " " + base : tr("评审版本") + " " + head;
      return file + ":" + line + " (" + revision + ")\n";
    }
    function problem(source) {
      if (target !== panel.target || !host.online || connection !== host.connection ||
          text !== draft.text || JSON.stringify(original) !== JSON.stringify(snapshot(host, target)))
        return tr("草稿或目标已变化，请返回重新核对。");
      if (!acceptsDraft(panel) || draft.error || draft.deliveries?.length || draft.mode !== "prompt")
        return tr("请先核对目标草稿和发送状态，并选择“发消息”。");
      if (new TextEncoder().encode((text ? text + "\n" : "") + citation(source)).length > 32768)
        return tr("请缩短消息，最多 32 KiB");
      return "";
    }
    function append(source) {
      const error = problem(source);
      if (error) return undoNotice(error, null, 4000);
      const peer = agentUI.displayName(host, report.peer, report.peer_name);
      remember(draft, { host, target }, target, taskStore.find(target), peer, report);
      addToDraft(panel, citation(source));
    }
    const hint = tr("仅追加文件名、行号和所选提交，不含代码。");
    return { title: label(original) + "\n" + hint, problem, append };
  }

  function reason(draft, host, target) {
    if (draft.mode === "fixed_review") return ""; // Already has its own preview.
    if (draft.quote.connection !== host.connection) return "主机已重新连接。";
    const original = draft.quote.original;
    const now = snapshot(host, target);
    if (JSON.stringify(original) !== JSON.stringify({ ...now, turn: original.turn }))
      return "对话或关联任务已变化。";
    if (now.turn !== original.turn) return "添加引用后，对话又有了新消息。";
    return draft.mode === "prompt" ? "" : "发送方式已变化。";
  }

  function render(button, draft, host, target) {
    button.hidden = !draft.quote;
    if (!draft.quote) return;
    const changed = reason(draft, host, target);
    const { origins } = draft.quote;
    const name = origins.values().next().value;
    button.dataset.changed = !!changed;
    const prefix = changed ? tr("核对后发送") : tr("报告来源");
    button.textContent = prefix + " · " + name + (origins.size > 1 ? " +" + (origins.size - 1) : "");
    title(button, "核对引用和接收方");
  }

  function open(draft, host, target, mode, effect, canSend, deliver) {
    const { text, quote, peer } = draft;
    const connection = host.connection;
    const selected = draft.mode;
    const now = snapshot(host, target, peer);
    const dialog = node($("main"), "dialog", "agentDialog quoteReview");
    title(dialog, "核对引用和接收方");
    const header = node(dialog, "header");
    node(header, "h2", "", tr("核对引用和接收方"));
    const close = () => dialog.close();
    title(action(header, "", "", "x", close), "关闭");
    const why = reason(draft, host, target);
    if (why) node(dialog, "strong", "", tr(why));
    const origins = node(dialog, "div", "handoffOrigin");
    node(origins, "small", "", tr("报告来源"));
    for (const source of quote.origins.keys()) node(origins, "bdi", "", source);
    const original = quote.original;
    if (why && label(original) !== label(now)) {
      const before = node(dialog, "div");
      node(before, "small", "", tr("添加引用时"));
      node(before, "bdi", "", label(original));
    }
    const recipient = node(dialog, "div", "quoteRecipient");
    node(recipient, "small", "", tr("当前对话") + " · " + mode);
    node(recipient, "bdi", "", label(now));
    if (now.peer) node(recipient, "bdi", "", tr("协作对象") + " · " + label(now.peer));
    if (effect) node(recipient, "span", "", effect);
    const message = node(dialog, "div");
    node(message, "small", "", tr("发送正文"));
    const body = node(message, "pre", "", text);
    body.tabIndex = 0;
    const warning = node(dialog, "output");
    const footer = node(dialog, "footer");
    const back = action(footer, "", "返回编辑", "", close);
    const confirm = action(footer, "primary", "确认并发送", "", () => {
      update();
      if (!dialog.open || confirm.disabled || confirm.hidden) return;
      close();
      deliver();
    });
    confirm.hidden = selected === "fixed_review" || !canSend();
    function update() {
      if (confirm.hidden || confirm.disabled) return;
      if (!canSend() || draft.text !== text || draft.mode !== selected ||
          draft.quote !== quote || host.connection !== connection ||
          JSON.stringify(snapshot(host, target, draft.peer)) !== JSON.stringify(now)) {
        confirm.disabled = true;
        warning.textContent = tr("草稿或目标已变化，请返回重新核对。");
      }
    }
    dialog.onclose = () => dialog.remove();
    dialog.showModal();
    back.focus({ preventScroll: true });
    return { dialog, update, close };
  }
  return { remember, location, render, reason, open };
})();
