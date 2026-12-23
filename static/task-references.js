// Task references store a location and a fingerprint, never a copy. The
// browser reads one source only when the user opens its preview.
const taskReferences = (() => {
  Object.assign(messages, {
    "添加到任务资料…": "Add reference to task…",
    "添加到任务资料": "Add reference to task",
    "任务资料": "References",
    "关联资料": "Add reference",
    "移除资料关联": "Remove reference",
    "移除关联不会删除原文件或关闭终端。": "Removing the reference keeps the source intact.",
    "任务资料已更新": "References updated",
    "请选择目标任务": "Choose a task",
    "显示原位置的当前内容，不保存副本。":
      "Showing the current source. No copy is stored.",
    "所有登录用户都能查看来源和内容指纹。不会保存内容副本或发送给 Agent。":
      "All signed-in users can see the source and fingerprint. No copy is stored or sent to an agent.",
    "请检查资料来源和格式": "Check the source and format.",
    "这份资料已关联到任务": "This reference is already on the task.",
    "每个任务最多关联 24 份资料": "A task can have up to 24 references.",
    "资料更新未确认，请先检查任务": "Update unconfirmed. Check the task before trying again.",
    "当前窗格已变化，请重新选择资料": "The pane changed. Select the source again.",
  });
  const addLabel = "添加到任务资料…";
  const { node, button, hostLabel, describe, location, labels, icons } = sourcePreview;
  let dismissNotice;

  function availableTasks() {
    return taskStore.all().filter((t) => !t.archived)
      .sort((a, b) => b.updated - a.updated);
  }

  function command(panel) {
    const target = panel?.target;
    if (!target || !machine(target.host)?.available || isAgent(target)) return;
    const source = isResource(target) ? resources.reference(panel) :
      supportsTerminal(target.host, "format") && {
        kind: "terminal", host: target.host,
        session_id: target.session_id, block_id: target.block_id,
      };
    if (!source || !availableTasks().length) return;
    const generation = panel.generation;
    const currentSource = () => {
      if (!form.hidden || page !== "panes" || active !== panel ||
          panel.target !== target || panel.generation !== generation) return false;
      if (!isResource(target)) return true;
      const selected = resources.reference(panel);
      return selected && ["kind", "host", "path", "file", "base", "head"].every(
        (key) => selected[key] === source[key],
      );
    };
    return {
      label: addLabel,
      detail: describe(source),
      run() {
        if (currentSource()) open(source, { preferred: taskStore.find(target), currentSource });
      },
    };
  }

  function render(task, detail) {
    const list = node(detail, "details", "taskReferences");
    const summary = node(list, "summary", "", tr("任务资料") + " · " + task.references.length);
    icon(summary, "paperclip");
    for (const ref of [...task.references].reverse()) {
      const row = button(list, "taskReference", "", () => {
        if (row.isConnected && taskStore.get(task.id) === task)
          open(ref.source, { task, ref });
      });
      row.dataset.reference = row.dataset.id = ref.id;
      row.title = describe(ref.source);
      icon(row, icons[ref.source.kind]);
      const name = node(row, "div", "");
      node(name, "bdi", "", location(ref.source, true));
      node(name, "small", "", [
        hostLabel(ref.source), tr(labels[ref.source.kind]),
        resourceRevision(ref.source.base, ref.source.head), new Date(ref.created).toLocaleString(),
      ].filter(Boolean).join(" · "));
      icon(node(row, "span", ""), "right");
    }
  }

  function open(source, { task, ref, preferred, currentSource }) {
    const dialog = node($("main"), "dialog", "referenceDialog");
    const heading = ref ? tr("任务资料") + " · " + task.title : tr("添加到任务资料");
    dialog.setAttribute("aria-label", heading);
    const head = node(dialog, "header", "");
    node(head, "h2", "", heading);
    const refresh = button(head, "referenceRefresh", "刷新", load, "refresh");
    const close = button(head, "referenceClose", "关闭", () => dialog.close(), "x");
    const view = sourcePreview.create(dialog, update);
    const { message } = view;
    node(dialog, "small", "referenceNotice", tr(ref ?
      "显示原位置的当前内容，不保存副本。" :
      "所有登录用户都能查看来源和内容指纹。不会保存内容副本或发送给 Agent。"));
    const footer = node(dialog, "footer", "");
    const tasks = ref ? [] : availableTasks();
    let choose;
    if (!ref) {
      choose = node(footer, "select", "referenceTask");
      choose.setAttribute("aria-label", tr("请选择目标任务"));
      choose.add(new Option(tr("请选择目标任务"), ""));
      for (const entry of tasks) {
        const duplicate = tasks.some((t) => t !== entry && t.title === entry.title);
        const option = new Option(entry.title + (duplicate ? " · " + entry.id.slice(0, 8) : ""), entry.id);
        option.disabled = entry.launches?.at(-1)?.state === "starting";
        choose.add(option);
        if (entry === preferred && !option.disabled) choose.value = entry.id;
      }
      choose.onchange = update;
    }
    const confirm = ref
      ? button(footer, "referenceRemove", "移除资料关联", commit)
      : button(footer, "referenceSave primary", "关联资料", commit);
    if (ref) confirm.title = tr("移除关联不会删除原文件或关闭终端。");
    let saving = false;

    function update() {
      confirm.disabled = saving || (!ref && (!choose.value || !view.sample));
      if (choose) choose.disabled = saving;
      refresh.disabled = saving;
    }

    function load() {
      if (!saving) view.load(source, ref);
    }

    async function commit() {
      if (!dialog.open || confirm.disabled) return;
      const selected = task || tasks.find((entry) => entry.id === choose.value);
      if (!selected || taskStore.get(selected.id) !== selected)
        return message("unavailable", tr("任务已更新，请核对最新内容"));
      if (!ref && !currentSource())
        return message("unavailable", tr("当前窗格已变化，请重新选择资料"));
      // Pass a whitelist. No image, text, terminal output or raw diff goes
      // into a task mutation, even if the preview grows additional fields.
      const sample = view.sample;
      const change = ref ? { action: "remove", id: ref.id } : {
        action: "add", id: crypto.randomUUID(), source: sample.source,
        digest: sample.digest, format: sample.format, partial: sample.partial,
      };
      saving = true;
      update();
      try {
        const saved = await taskStore.reference(selected, change);
        if (!saved || !dialog.open) return;
        dialog.close();
        dismissNotice?.();
        dismissNotice = undoNotice(saved.title + " · " + tr("任务资料已更新"), null, 2500);
      } catch (error) {
        if (!dialog.open) return;
        message("unavailable", error.message);
        saving = false;
        update();
      }
    }

    dialog.showModal();
    (choose || close).focus();
    load();
  }

  return { command, render };
})();
