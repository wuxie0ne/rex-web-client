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
    "文件内容": "File contents",
    "终端输出片段": "Terminal excerpt",
    "差异基线": "Diff base",
    "只核对末尾最多 60 行输出": "Only the last 60 lines of available output are compared",
    "只核对预览部分": "Only the previewed portion is compared",
    "与关联时一致": "Matches the original reference",
    "与关联时的片段一致": "The excerpt matches the original reference",
    "与关联时不同": "Changed since the reference was added",
    "显示原位置的当前内容，不保存副本。":
      "Showing the current source. No copy is stored.",
    "所有登录用户都能查看来源和内容指纹。不会保存内容副本或发送给 Agent。":
      "All signed-in users can see the source and fingerprint. No copy is stored or sent to an agent.",
    "没有可显示的内容": "Nothing to display",
    "请检查资料来源和格式": "Check the source and format.",
    "这份资料已关联到任务": "This reference is already on the task.",
    "每个任务最多关联 24 份资料": "A task can have up to 24 references.",
    "资料更新未确认，请先检查任务": "Update unconfirmed. Check the task before trying again.",
    "当前窗格已变化，请重新选择资料": "The pane changed. Select the source again.",
  });
  const addLabel = "添加到任务资料…";
  const labels = { file: "文件内容", diff: "文件差异", terminal: "终端输出片段" };
  const icons = { file: "document", diff: "branch", terminal: "terminal" };

  function node(parent, tag, cls, text = "") {
    const child = element(tag, text, parent);
    child.className = cls;
    return child;
  }

  function button(parent, cls, label, click, glyph) {
    const b = node(parent, "button", cls, glyph ? "" : tr(label));
    b.type = "button";
    if (glyph) {
      b.title = tr(label);
      icon(b, glyph);
    }
    b.onclick = click;
    return b;
  }

  let dismissNotice;
  function location(source, concise = false) {
    if (source.kind === "terminal") {
      const info = workInfo(source);
      if (concise && info) return [info.session, info.blockTag, info.cwd].filter(Boolean).join(" · ");
      return [info?.session, source.session_id, source.block_id]
        .filter((value, i) => value && (i !== 2 || !isHostTerminal(source))).join(" · ");
    }
    return source.kind === "diff" ? source.path.replace(/\/$/, "") + "/" + source.file : source.path;
  }

  const hostLabel = (source) => machine(source.host) ?
    displayHost(source.host) : source.host + " · " + tr("已移除");

  function describe(source) {
    return [hostLabel(source), location(source), source.base?.slice(0, 10)]
      .filter(Boolean).join(" · ");
  }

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
      return selected && ["kind", "host", "path", "file", "base"].every(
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
        ref.source.base?.slice(0, 10), new Date(ref.created).toLocaleString(),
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
    const address = node(dialog, "div", "referenceOrigin");
    icon(address, icons[source.kind]);
    node(address, "strong", "", hostLabel(source));
    const path = node(address, "bdi", "", location(source));
    path.dir = "ltr";
    const meta = node(dialog, "small", "referenceMeta");
    const body = node(dialog, "div", "referenceBody");
    const status = node(dialog, "output", "referenceStatus");
    status.role = "status";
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
    let pending, objectURL, sample, saving = false;

    function update() {
      confirm.disabled = saving || (!ref && (!choose.value || !sample));
      if (choose) choose.disabled = saving;
      refresh.disabled = saving;
    }

    function clear() {
      pending?.abort();
      if (objectURL) URL.revokeObjectURL(objectURL);
      objectURL = sample = null;
      body.replaceChildren();
    }

    function message(state, text) {
      status.dataset.state = state;
      status.textContent = text;
    }

    async function load() {
      if (saving) return;
      clear();
      update();
      meta.textContent = ref ? new Date(ref.created).toLocaleString() : tr(labels[source.kind]);
      message("loading", tr("读取中…"));
      pending = new AbortController();
      const { signal } = pending;
      try {
        const result = await referenceReader.read(source, signal);
        if (signal.aborted || !dialog.open) return;
        sample = result;
        const { base } = sample.source;
        meta.textContent = [
          tr(labels[source.kind]), base && tr("差异基线") + " " + base,
          ref && new Date(ref.created).toLocaleString(),
        ].filter(Boolean).join(" · ");
        if (sample.blob) {
          const image = node(body, "img", "");
          image.alt = location(source);
          image.src = objectURL = URL.createObjectURL(sample.blob);
        } else if (sample.format === "diff") {
          resources.patch(body, { diff: sample.text });
        } else {
          const pre = node(body, "pre", "", sample.text || tr("没有可显示的内容"));
          pre.tabIndex = 0;
        }
        const same = ref && ref.digest === sample.digest &&
          ref.partial === sample.partial && ref.format === sample.format;
        const partial = sample.partial || ref?.partial;
        const summary = !ref ? "" : !same ? "与关联时不同" :
          partial ? "与关联时的片段一致" : "与关联时一致";
        const scope = source.kind === "terminal" ? "只核对末尾最多 60 行输出" :
          partial ? "只核对预览部分" : "";
        message(!ref ? "ready" : same ? "same" : "changed",
          [summary, scope].filter(Boolean).map(tr).join(" · "));
      } catch (err) {
        if (!signal.aborted) message("unavailable", err.message);
      }
      if (!signal.aborted) update();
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
      const change = ref ? { action: "remove", id: ref.id } : {
        action: "add", id: crypto.randomUUID(), source: sample.source,
        digest: sample.digest, format: sample.format, partial: sample.partial,
      };
      saving = true;
      pending?.abort();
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

    dialog.onclose = () => {
      clear();
      dialog.remove();
    };
    dialog.showModal();
    (choose || close).focus();
    load();
  }

  return { command, render };
})();
