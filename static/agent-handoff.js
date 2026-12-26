// A quote belongs to this browser's composer. Never put it in the target
// descriptor (shared with other devices), a delivery queue, or an ACP call.
const agentHandoff = (() => {
  const { node, action, title, displayName } = agentUI;
  const { hosts } = agentStore;
  Object.assign(messages, {
    "引用到其他对话…": "Quote in another conversation…",
    "引用到其他对话": "Quote in another conversation",
    "报告来源": "Report from",
    "接收对话": "Destination conversation",
    "请选择同一任务中的对话": "Choose a conversation in this task",
    "请先将其他 ACP 对话关联到同一任务。":
      "Link another ACP conversation to the same task first.",
    "仅更新当前浏览器的草稿。手动发送后，目标主机和程序才能收到这些文字。":
      "Only this browser’s draft changes. The destination host and program receive the text when you send it.",
    "跨主机引用不会复制文件。请核对目录、版本和敏感信息。":
      "Quoting across hosts copies no files. Check the directories, revisions and sensitive text.",
    "报告摘录": "Report excerpt",
    "只保留选中部分": "Keep selection",
    "还原全文": "Restore full report",
    "引用报告（内容未经核实）": "Quoted report (unverified)",
    "草稿预览": "Draft preview",
    "保留原有草稿": "Keeps the existing draft",
    "追加到草稿": "Append to draft",
    "已追加到草稿，尚未发送": "Added to draft, not sent",
    "打开草稿": "Open draft",
    "来源或任务已变化，请重新打开。":
      "The source or task changed. Reopen the quote.",
    "目标已断开或改变，请重新选择。":
      "The destination disconnected or changed. Select it again.",
    "目标已断开或改变，请从会话列表核对草稿。":
      "The destination disconnected or changed. Check your draft in the conversation list.",
    "目标草稿已修改，请重新选择对话并核对预览。":
      "The draft changed. Select the conversation again and check the preview.",
    "目标正忙，请选择空闲的对话。": "Choose an idle conversation.",
    "请先核对目标草稿和发送状态，并选择“发消息”。":
      "Check the destination draft and delivery status, then choose Message.",
    "合并后超过 32 KiB，请缩短摘录或原有草稿。":
      "The combined draft exceeds 32 KiB. Shorten the excerpt or the existing draft.",
  });

  function excerpt(body, text) {
    const selection = window.getSelection?.();
    if (selection?.rangeCount !== 1 || selection.isCollapsed) return text;
    const range = selection.getRangeAt(0);
    // A report can span several text nodes. Never borrow a matching phrase
    // from another report, its heading or a different pane.
    if (!body.contains(range.commonAncestorContainer) || body.textContent !== text) return text;
    const part = range.toString();
    return part.trim() ? part : text;
  }

  function open(source, report, drafts, body, current) {
    const task = taskStore.find(source);
    const originHost = hosts.get(source.host);
    const targets = (task?.targets || []).filter((t) => adeModel.isAgent(t) && !adeModel.samePane(t, source));
    const dialog = node($("main"), "dialog", "agentDialog agentHandoff");
    title(dialog, "引用到其他对话");
    const header = node(dialog, "header");
    const heading = node(header, "h2", "", tr("引用到其他对话"));
    const close = action(header, "", "", "x", () => dialog.close());
    title(close, "关闭");
    const origin = node(dialog, "div", "handoffOrigin");
    node(origin, "small", "", tr("报告来源"));
    const peer = displayName(originHost, report.peer, report.peer_name);
    node(origin, "bdi", "", [displayHost(source.host), peer, report.cwd].join(" · "));
    node(origin, "small", "", [task?.title, displayName(originHost, source.block_id)].filter(Boolean).join(" · "));
    const field = node(dialog, "label", "", tr("接收对话"));
    const choose = node(field, "select");
    choose.add(new Option(tr("请选择同一任务中的对话"), ""));
    function labelFor(target) {
      const row = hosts.get(target.host)?.rows.get(target.block_id);
      return [displayHost(target.host), row?.name || target.label, row?.profile].filter(Boolean).join(" · ");
    }
    // A host's first listing may arrive while the user edits the excerpt.
    // Update option text in place, keeping each value bound to its original ID.
    let labels;
    function refreshChoices() {
      if (saved) return update();
      labels = targets.map(labelFor);
      for (const [i, label] of labels.entries()) {
        const unique = labels.indexOf(label) === labels.lastIndexOf(label);
        const target = targets[i];
        const host = hosts.get(target.host);
        const row = host?.rows.get(target.block_id);
        const name = unique ? displayName(host, target.block_id, label)
          : "#" + target.block_id.slice(0, 8) + " · " + label;
        const text = name !== label && row ? name + " · " + row.cwd : name;
        const option = choose.options[i + 1];
        if (!option) choose.add(new Option(text, String(i)));
        else if (option.textContent !== text) option.textContent = text;
      }
      update();
    }
    const recipient = node(dialog, "bdi", "handoffTarget");
    const columns = node(dialog, "div", "handoffColumns");
    const edit = node(columns, "div");
    const tools = node(edit, "div", "handoffBar");
    node(tools, "strong", "", tr("报告摘录"));
    const keep = action(tools, "", "只保留选中部分", "", () => {
      const part = editor.value.slice(editor.selectionStart, editor.selectionEnd);
      if (part) setText(part);
    });
    const restore = action(tools, "", "还原全文", "", () => setText(report.text));
    const editor = node(edit, "textarea");
    title(editor, "报告摘录");
    editor.spellcheck = false;
    editor.autocomplete = "off";
    editor.value = excerpt(body, report.text);
    const result = node(columns, "div");
    const bar = node(result, "div", "handoffBar");
    node(bar, "strong", "", tr("草稿预览"));
    const original = node(bar, "small", "", tr("保留原有草稿"));
    const preview = node(result, "pre");
    preview.tabIndex = 0;
    title(preview, "草稿预览");
    const disclosure = node(dialog, "small", "handoffNotice");
    const error = node(dialog, "output", "error");
    const footer = node(dialog, "footer");
    const count = node(footer, "small");
    const append = action(footer, "primary", "追加到草稿", "", confirm);
    const visit = action(footer, "primary", "打开草稿", "", () => {
      if (!saved) return;
      update();
      if (visit.disabled) return;
      dialog.close();
      visitPane(selected.target);
    });
    let selected, saved = false, warning = "";
    const prefix = tr("引用报告（内容未经核实）") + "\n";

    function setText(value) {
      editor.value = value;
      editor.focus();
      update();
    }
    function selection() {
      keep.disabled = editor.selectionStart === editor.selectionEnd;
      restore.disabled = editor.value === report.text;
    }
    function available() {
      const { target, host, row } = selected;
      const latest = host?.rows.get(target.block_id);
      return host?.online && hosts.get(target.host) === host &&
        taskStore.find(target)?.id === task.id && targets[choose.value] === target &&
        selected.label === labelFor(target) &&
        latest && row &&
        latest.turn === row.turn && latest.cwd === row.cwd &&
        latest.profile === row.profile && latest.name === row.name &&
        latest.state !== "ended" && latest.state !== "failed";
    }
    function problem() {
      if (!current() || taskStore.find(source) !== task)
        return "来源或任务已变化，请重新打开。";
      if (!targets.length) return "请先将其他 ACP 对话关联到同一任务。";
      if (!selected) return warning;
      if (!available()) return "目标已断开或改变，请重新选择。";
      const row = selected.host.rows.get(selected.target.block_id);
      if (row.state !== "idle" || row.from || row.delegated_to || row.grant_to)
        return "目标正忙，请选择空闲的对话。";
      const draft = drafts.get(selected.key);
      if (draft && (draft.pending || draft.error || draft.deliveries?.length || draft.mode !== "prompt"))
        return "请先核对目标草稿和发送状态，并选择“发消息”。";
      if ((draft?.text || "") !== selected.text)
        return "目标草稿已修改，请重新选择对话并核对预览。";
      return "";
    }
    function update() {
      if (saved) {
        visit.disabled = !available();
        error.textContent = visit.disabled ? tr("目标已断开或改变，请从会话列表核对草稿。") : "";
        return;
      }
      warning = problem();
      if (warning && selected) {
        // Do not silently reinstate a selection when a host reconnects.
        selected = null;
        choose.value = "";
      }
      choose.disabled = !targets.length;
      // Keep a long path readable even when the native select clips it.
      recipient.hidden = !selected;
      recipient.textContent = selected?.row.cwd || "";
      const cross = selected && selected.target.host !== source.host;
      disclosure.textContent = tr("仅更新当前浏览器的草稿。手动发送后，目标主机和程序才能收到这些文字。") +
        (cross ? " " + tr("跨主机引用不会复制文件。请核对目录、版本和敏感信息。") : "");
      selection();
      original.hidden = !selected?.text;
      const text = (selected?.text ? selected.text + "\n" : "") + prefix + editor.value;
      if (preview.textContent !== text) preview.textContent = text;
      const bytes = new TextEncoder().encode(text).length;
      count.textContent = bytes.toLocaleString() + " / 32,768 B";
      const tooLong = bytes > 32768;
      error.textContent = warning ? tr(warning) :
        tooLong ? tr("合并后超过 32 KiB，请缩短摘录或原有草稿。") : "";
      append.disabled = !selected || tooLong || !editor.value.trim();
      visit.hidden = true;
      return text;
    }
    function confirm() {
      if (saved || !dialog.open) return;
      const text = update();
      if (append.disabled) return;
      const { host, target, key } = selected;
      const draft = drafts.get(key) || { mode: "prompt" };
      draft.text = text;
      quotedDraft.remember(draft, selected, source, task, peer, report);
      drafts.set(key, draft);
      saved = true;
      for (const view of host.views)
        if (view.id === target.block_id) view.render();
      heading.textContent = tr("已追加到草稿，尚未发送");
      choose.hidden = true;
      const label = choose.selectedOptions[0].text;
      recipient.textContent = label === selected.label ? label + " · " + selected.row.cwd : label;
      edit.hidden = append.hidden = true;
      visit.hidden = false;
      close.focus({ preventScroll: true });
    }
    choose.onchange = () => {
      warning = "";
      const target = targets[choose.value];
      selected = null;
      if (target) {
        const host = hosts.get(target.host);
        const key = adeModel.paneKey(target);
        selected = { target, host, key, label: labels[choose.value],
          row: host?.rows.get(target.block_id), text: drafts.get(key)?.text || "" };
      }
      update();
    };
    editor.onselect = editor.onselectionchange = selection;
    editor.oninput = update;
    window.addEventListener("ade-agents-changed", refreshChoices);
    dialog.onclose = () => {
      window.removeEventListener("ade-agents-changed", refreshChoices);
      dialog.remove();
    };
    refreshChoices();
    dialog.showModal();
    if (targets.length) choose.focus();
    return { update, dialog, close: () => dialog.close() };
  }
  return { open };
})();
