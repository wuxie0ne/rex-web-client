// Explicit runs stay tied to the selected host, directory and block even if
// focus, the active workspace or the terminal's current directory changes.
const taskChecks = (() => {
  const dialog = $("#checkDialog"),
    editor = $("#checkForm"),
    fields = editor.querySelector("fieldset"),
    name = $("#checkName"),
    command = $("#checkCommand"),
    targets = $("#checkTargets"),
    remember = $("#checkRemember"),
    error = $("#checkError"),
    submit = $("#checkRun");
  const labels = {
    starting: "正在启动验证",
    running: "验证中",
    unknown: "结果未确认",
    skipped: "验证未启动",
    stopped: "已停止",
    passed: "验证通过",
    failed: "验证失败",
  };
  let draft,
    pending = false;
  const waiting = (run) => ["starting", "running"].includes(run.state);
  const needsAttention = (run) =>
    !run.acknowledged && ["failed", "skipped", "unknown"].includes(run.state);

  function summary(task) {
    const all = taskStore.checks(task?.id),
      latest = [],
      older = [];
    const seen = new Set();
    for (const run of all) {
      const key = JSON.stringify([run.source.host, run.cwd, run.name]);
      (seen.has(key) ? older : latest).push(run);
      seen.add(key);
    }
    const alerts = latest.filter(needsAttention);
    return {
      all,
      latest,
      older,
      alerts,
      alert: alerts[0],
      running: latest.some(waiting),
    };
  }

  function digest(task, runs) {
    // A check may run on a different host. Draft only its metadata, with
    // no command, captured output or implicit input to the destination.
    const lines = runs.map((run) => {
      const status = tr(labels[run.state]) +
        (Number.isInteger(run.exit_code) ? " (" + run.exit_code + ")" : "");
      return "- " + [run.name, displayHost(run.source.host), run.cwd, status].join(" · ");
    });
    return [tr("验证结果") + " · " + task.title, ...lines].join("\n");
  }

  async function output(target, signal) {
    const response = await fetch(
      terminalURL(target, "terminal/capture", { format: "text" }),
      { signal },
    );
    if (response.status === 401 && !signal.aborted) login();
    if (!response.ok) throw Error();
    const blob = await response.blob();
    const lines = (await blob.text()).trimEnd().split("\n");
    return {
      blob,
      text: lines.slice(-60).join("\n") || tr("无输出"),
      more: lines.length > 60,
    };
  }

  function update() {
    if (!draft) return;
    const selected = draft.rows.filter((r) => r.box.checked);
    for (const row of draft.rows) {
      row.path.disabled = !row.box.checked;
      row.path.required = row.box.checked;
    }
    submit.disabled = pending || !selected.length;
    submit.textContent =
      tr("运行验证") + (selected.length > 1 ? " × " + selected.length : "");
  }

  function destination(target, selected, cwd) {
    const info = workInfo(target),
      row = element("div", "", targets);
    const label = element("label", "", row),
      box = element("input", "", label);
    const caption =
      displayHost(target.host) + " / " + (info?.session || target.label);
    box.type = "checkbox";
    box.disabled = !info;
    box.checked = selected && !!info;
    element("bdi", caption, label);
    const path = element("input", "", row);
    path.spellcheck = false;
    path.autocapitalize = "off";
    path.placeholder = tr(info ? "绝对路径" : "暂时不可用");
    path.setAttribute("aria-label", tr("工作目录") + " · " + caption);
    path.pattern = "/.*";
    let requested = false;
    if (cwd) path.value = cwd;
    function read() {
      update();
      if (!box.checked || path.value || requested) return;
      requested = true;
      const { signal } = draft.controller;
      path.placeholder = tr("加载中…");
      terminalDirectory(target, signal)
        .then((value) => {
          if (!signal.aborted && !path.value && !pending) path.value = value;
        })
        .catch(() => {})
        .finally(() => {
          path.placeholder = tr("绝对路径");
        });
    }
    draft.rows.push({ box, path, target, caption });
    box.onchange = read;
    read();
  }

  function open(task, selected = task.targets[0], prior) {
    if (dialog.open || !form.hidden || task.archived || !task.targets.length)
      return;
    if (pending) return undoNotice(tr("正在启动验证"), null, 3000);
    editor.reset();
    targets.replaceChildren();
    error.textContent = "";
    draft = { task, controller: new AbortController(), rows: [] };
    $("#checkTask").textContent = task.title;
    name.value = prior?.name || "";
    command.value = prior?.command || "";
    remember.checked = !!prior?.command;
    for (const target of task.targets) {
      const on = samePane(target, selected);
      destination(target, on, on ? prior?.cwd : null);
    }
    dialog.showModal();
    if (!small.matches) (name.value ? command : name).focus();
  }

  $("#checkCancel").onclick = () => dialog.close();
  dialog.onclose = () => {
    if (dialog.open) return;
    draft?.controller.abort();
    draft = null;
    editor.reset();
    targets.replaceChildren();
    $("#checkTask").textContent = error.textContent = "";
  };

  editor.onsubmit = async (event) => {
    event.preventDefault();
    if (!draft || submit.disabled || pending) return;
    if (!name.value.trim()) return name.focus();
    if (!command.value.trim()) return command.focus();
    const { task, rows } = draft,
      original = draft;
    const chosen = rows.filter((row) => row.box.checked && !row.box.disabled);
    const keys = new Set(
      chosen.map((r) => JSON.stringify([r.target.host, r.path.value])),
    );
    if (keys.size !== chosen.length) {
      error.textContent = tr("同一主机和目录只能选择一次");
      return;
    }
    const requests = chosen.map((row) => ({
      action: "run",
      id: crypto.randomUUID(),
      version: task.version,
      source: row.target,
      name: name.value.trim(),
      cwd: row.path.value,
      command: command.value,
      remember: remember.checked,
    }));
    pending = fields.disabled = submit.disabled = true;
    error.textContent = tr("正在启动，关闭窗口后可在任务列表查看进度");
    const results = await Promise.allSettled(
      requests.map((body) => taskStore.check(task.id, body)),
    );
    pending = fields.disabled = false;
    const issues = [];
    for (const [index, result] of results.entries()) {
      const row = chosen[index];
      if (result.status === "rejected") {
        issues.push(row.caption + " · " + result.reason.message);
        // A network failure may follow successful execution. Do not leave
        // that destination selected for a retry of the other hosts.
        if (result.reason instanceof RangeError) continue;
      }
      row.box.checked = false;
    }
    if (!form.hidden) return;
    if (draft !== original || !dialog.open) {
      if (issues.length) undoNotice(issues.join(" · "), null, 7000);
    } else if (issues.length) {
      error.textContent = issues.join("\n");
      update();
    } else {
      dialog.close();
      const saved = taskStore.get(task.id);
      if (saved) window.ade.show(saved);
    }
  };

  function render(task, runs, parent, { action, capture, preview, expanded }) {
    if (!runs.all.length && (!task.targets.length || task.archived)) return;
    const section = element("section", "", parent);
    section.className = "taskChecks";
    const bar = element("div", "", section);
    bar.className = "checkBar";
    element("h3", tr("验证"), bar);
    if (!task.archived && task.targets.length)
      action(bar, "运行验证", "plus", () => open(task), "newCheck");
    function item(run, latest) {
      const box = element("div", "", latest ? section : history);
      box.className = "checkResult";
      box.dataset.state = run.state;
      box.dataset.run = run.id;
      const heading = element("div", "", box);
      heading.className = "checkBar";
      element("bdi", run.name, heading);
      const code = Number.isInteger(run.exit_code) ? " · " + run.exit_code : "";
      element("strong", tr(labels[run.state]) + code, heading);
      const host = displayHost(run.source.host);
      const time = new Date(run.started).toLocaleString(
        document.documentElement.lang,
        { dateStyle: "short", timeStyle: "short" },
      );
      element("small", [host, run.cwd, time].join(" · "), box);
      if (run.state === "unknown")
        element(
          "p",
          tr("请先核对会话列表，避免重复运行") + " · " + run.label,
          box,
        );
      const controls = element("div", "", box);
      controls.className = "checkActions";
      const btn = (label, glyph, fn, cls) =>
        action(
          controls,
          label,
          glyph,
          async (event) => {
            const el = event.currentTarget;
            try {
              await fn(el);
            } catch (e) {
              if (form.hidden) undoNotice(e.message, null, 6000);
            }
          },
          cls,
        );
      const mutate = (operation) =>
        taskStore.check(task.id, { action: operation, id: run.id });
      if (run.target && !run.closed) {
        const live = workInfo(run.target);
        if (live && supportsTerminal(run.source.host, "format")) {
          btn("查看输出", "eye", () => capture(run.target, box), "checkPeek");
        }
        if (live && run.state === "running")
          btn("打开终端", "terminal", () => visitPane(run.target), "checkOpen");
        if (!live)
          element("small", tr("终端暂不可用") + " · " + run.label, controls);
        if (live && run.state !== "unknown") {
          const stop = run.state === "running";
          const label = stop ? "停止验证" : "关闭输出";
          btn(
            label,
            stop ? "x" : "trash",
            async (el) => {
              if (
                await askConfirm(el, {
                  title: tr(label) + " · " + host + " / " + run.label,
                  detail: tr(
                    stop
                      ? "终止此验证并移除输出。其他终端保持不变。"
                      : "移除此终端和输出，保留验证结果。",
                  ),
                  accept: tr(label),
                  danger: true,
                })
              )
                await mutate("close");
            },
            "checkClose",
          );
        }
        if (preview?.key === paneKey(run.target)) box.append(preview.node);
      }
      if (run.command && !waiting(run))
        btn(
          "忘记命令",
          null,
          async (el) => {
            if (
              await askConfirm(el, {
                title: tr("忘记命令"),
                detail: tr("从所有设备移除此记录的命令，保留结果。"),
                accept: tr("忘记命令"),
              })
            )
              await mutate("forget");
          },
          "checkForget",
        );
      if (
        !task.archived &&
        !waiting(run) &&
        task.targets.some((t) => samePane(t, run.source))
      )
        btn(
          run.command ? "重新运行…" : "再次验证…",
          "refresh",
          () => open(task, run.source, run),
          "checkRepeat",
        );
      if (latest && needsAttention(run) && !task.archived)
        btn("标记已读", "check", () => mutate("acknowledge"), "checkAck");
    }
    for (const run of runs.latest) item(run, true);
    const history = element("details", "", section);
    history.hidden = !runs.older.length;
    history.open = expanded;
    element("summary", tr("历史记录") + " · " + runs.older.length, history);
    for (const run of runs.older) item(run, false);
  }

  return { open, summary, render, digest, output, status: (run) => tr(labels[run.state]) };
})();
