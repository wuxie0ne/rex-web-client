// Explicit runs stay tied to the selected host, directory and block even if
// focus, the active workspace or the terminal's current directory changes.
const taskChecks = (() => {
  Object.assign(messages, {
    "评审验证": "Review check",
    "启动前已核对 HEAD 和工作树。退出码仅代表本次命令。":
      "HEAD and the worktree were checked before launch. The exit code applies only to this command.",
    "打开请求人对话": "Open requester",
    "打开验证目录": "Open check folder",
    "查看送审变更": "View original diff",
    "核对工作树": "Check worktree",
    "查看原提交范围，不含之后的改动。": "Show the recorded commits without later edits.",
    "只核对当前目录和提交，不运行验证。": "Read the current checkout and commits without running a check.",
    "当前验证目录有未提交的改动。": "The check folder now has uncommitted changes.",
    "当前验证目录已切换到其他提交。": "The check folder now points to a different commit.",
    "当前无法在验证目录确认原提交范围。": "The recorded range is unavailable in the check folder.",
    "当前无法在作者目录确认原提交范围。": "The recorded range is unavailable in the author’s folder.",
    "此路径已不存在。": "This path no longer exists.",
    "无法确认工作树属于原仓库。": "Could not confirm this worktree belongs to the original repository.",
    "此处无法读取这两次提交。": "Both commits must be available here.",
    "已从验证目录打开原提交范围。": "Opened the recorded comparison from the check folder.",
    "此主机不支持核对历史验证。": "This host cannot inspect past checks.",
    "创建时为分离工作树。关闭验证终端后仍保留此目录。":
      "Created as a detached worktree. Closing the check terminal keeps this directory.",
    "此对话暂时不可用": "This conversation is unavailable.",
    "如需重新验证，请在请求人的汇总窗口中选择报告。":
      "To run another review check, select reports in the requester’s summary dialog.",
    "查找终端": "Find terminal",
    "只查找本次验证，不会重新运行。": "Look up this check without running it again.",
    "未找到匹配的验证记录，请先检查终端列表":
      "No matching check found. Inspect the terminal list before retrying.",
  });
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
      const scope = [run.source.host, run.cwd, run.name];
      const r = run.review;
      if (r) scope.push(run.source.block_id, r.source, r.base, r.head);
      const key = JSON.stringify(scope);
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

  const reviewLabel = (r) => tr("评审验证") + " · " + resourceRevision(r.base, r.head);
  const requester = (run) => "#" + run.source.block_id.slice(0, 8) + " · " + run.source.label;

  function reviewNote(run) {
    if (run.target) return tr("启动前已核对 HEAD 和工作树。退出码仅代表本次命令。");
    if (run.reason) return reviewChecks.reason(run.reason);
  }

  async function copy(text) {
    try {
      await navigator.clipboard.writeText(text);
      undoNotice(tr("已复制"), null, 1400);
    } catch {
      undoNotice(tr("无法写入剪贴板，请检查浏览器权限"), null, 3000);
    }
  }

  function digest(task, runs) {
    // A check may run on a different host. Draft only its metadata, with
    // no command, captured output or implicit input to the destination.
    const lines = runs.map((run) => {
      const status = tr(labels[run.state]) +
        (Number.isInteger(run.exit_code) ? " (" + run.exit_code + ")" : "");
      const line = [run.name, displayHost(run.source.host), run.cwd, status];
      if (run.review) {
        line.push(reviewLabel(run.review), requester(run), run.review.source, reviewNote(run));
      }
      return "- " + line.filter(Boolean).join(" · ");
    });
    return [tr("验证结果") + " · " + task.title, ...lines].join("\n");
  }

  // Read the current state on demand. A recorded pathname may refer to an
  // unrelated repository now, and an old agent may no longer exist.
  function reviewLocations(section, button, run) {
    const { source, base, head } = run.review;
    const host = run.source.host;
    if (!machine(host)?.files) return;
    const status = element("small", "", section);
    status.role = "status";
    status.className = "checkObservation";
    const controls = [];
    function add(label, cls, hint, action) {
      const btn = button(tr(label), cls, hint);
      controls.push(btn);
      btn.onclick = () => inspect(action);
    }
    add("查看送审变更", "checkDiff", tr("查看原提交范围，不含之后的改动。"), "diff");
    add("核对工作树", "checkInspect", tr("只核对当前目录和提交，不运行验证。"));
    add("打开验证目录", "checkFiles", displayHost(host) + " · " + run.cwd, "files");

    async function inspect(action) {
      if (section.ariaBusy === "true") return;
      if (!machine(host)?.available || deniedHosts.has(host)) return openMachines(host);
      const panel = active, generation = panel?.generation, origin = page;
      const popup = section.closest("[popover]");
      section.ariaBusy = "true";
      controls.forEach((btn) => (btn.ariaDisabled = "true"));
      const loading = tr("核对工作树和提交中…");
      status.textContent = loading;
      status.title = "";
      try {
        const record = await taskStore.check(run.task_id, { action: "inspect_record", id: run.id });
        if (!record || !section.isConnected || !form.hidden || page !== origin ||
            panel !== active || panel?.generation !== generation || !machine(host)?.available ||
            deniedHosts.has(host) || (popup && !popup.matches(":popover-open"))) return;
        if (record.run !== run.id) {
          status.textContent = record.reason === "review_unsupported"
            ? tr("此主机不支持核对历史验证。") : reviewChecks.reason(record.reason);
          return;
        }
        const ok = ["ready", "review_dirty", "review_moved"].includes(record.checkout);
        const author = record.source === "ready";
        const conditions = {
          ready: "当前工作树干净，HEAD 与评审提交一致。",
          review_dirty: "当前验证目录有未提交的改动。",
          review_moved: "当前验证目录已切换到其他提交。",
          review_missing: "此路径已不存在。",
          review_worktree: "无法确认工作树属于原仓库。",
          review_range: "此处无法读取这两次提交。",
        };
        const location = conditions[record.checkout]
          ? tr(conditions[record.checkout]) : reviewChecks.reason(record.checkout);
        status.textContent = [!ok && tr("当前无法在验证目录确认原提交范围。"),
          location, ok && "HEAD " + record.head.slice(0, 10),
          !author && source !== run.cwd && tr("当前无法在作者目录确认原提交范围。")].filter(Boolean).join(" ");
        status.title = record.head || "";
        if (action === "diff" && (author || ok)) {
          const path = author ? source : run.cwd;
          popup?.hidePopover();
          openResource(panel, "changes", path, host, base, head);
          if (!author) undoNotice(tr("已从验证目录打开原提交范围。"), null, 3500);
        } else if (action === "files" && ok) {
          popup?.hidePopover();
          openResource(panel, "files", run.cwd, host);
          if (record.checkout !== "ready") undoNotice(location, null, 3500);
        }
      } catch (e) {
        status.textContent = e.message;
      } finally {
        if (status.textContent === loading) status.textContent = "";
        section.ariaBusy = "false";
        controls.forEach((btn) => btn.removeAttribute("aria-disabled"));
      }
    }
  }

  // Both entry points show the recorded range, even if the checkout has
  // since moved or disappeared. Only the requester link needs a live match.
  function reviewInfo(parent, task, run, recovered) {
    const r = run.review;
    if (!r) return;
    const section = element("section", "", parent);
    section.className = "checkReview";
    const bar = element("div", "", section);
    const button = (text, cls, hint) => {
      const el = element("button", text, bar);
      el.type = "button";
      el.className = cls;
      el.title = hint;
      return el;
    };
    const full = r.base + " → " + r.head;
    const range = button(resourceRevision(r.base, r.head), "checkReviewRange", full);
    range.setAttribute("aria-label", reviewLabel(r));
    const details = element("div", "", section);
    details.hidden = true;
    element("code", full, details);
    element("small", requester(run) + " · " + r.source, details);
    if (r.create && run.target)
      element("small", tr("创建时为分离工作树。关闭验证终端后仍保留此目录。"), details);
    const copyPath = element("button", tr("复制路径"), details);
    copyPath.type = "button";
    copyPath.title = run.cwd;
    copyPath.onclick = () => copy(run.cwd);
    range.setAttribute("aria-expanded", "false");
    range.onclick = () => {
      details.hidden = !details.hidden;
      range.setAttribute("aria-expanded", String(!details.hidden));
    };
    const note = reviewNote(run);
    if (note) element("small", note, run.target ? details : section);
    reviewLocations(section, button, run);
    reviewNotes.show(section, run, range);
    const linked = () => taskStore.find(run.source)?.id === task.id &&
      window.agents?.info(run.source)?.cwd === r.source;
    if (linked()) {
      const hint = requester(run) + "\n" + tr("如需重新验证，请在请求人的汇总窗口中选择报告。");
      const lead = button(tr("打开请求人对话"), "checkRequester", hint);
      lead.onclick = () => {
        if (!linked() || !agentStore.hosts.get(run.source.host)?.online)
          return undoNotice(tr("此对话暂时不可用"), null, 3000);
        lead.closest("[popover]")?.hidePopover();
        visitPane(run.source);
      };
    }
    if (run.state === "unknown" && !run.target) {
      const find = button(tr("查找终端"), "checkRecover", tr("只查找本次验证，不会重新运行。"));
      const error = element("small", "", section);
      error.role = "status";
      find.onclick = async () => {
        find.disabled = true;
        error.textContent = "";
        try {
          const record = await taskStore.check(task.id, { action: "recover", id: run.id });
          if (record) recovered?.(record);
        } catch (e) {
          error.textContent = e.message;
        } finally {
          find.disabled = false;
        }
      };
    }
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
    if (dialog.open || !form.hidden || task.archived || !task.targets.length || prior?.review)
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
      reviewInfo(box, task, run, () => {
        // A recovered terminal can still have an unknown exit status and
        // may not yet appear in the live pane list used for repainting.
        if (box.isConnected && page === "taskBoard") window.ade.refresh(true);
      });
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
      if (run.command && !waiting(run)) {
        if (run.review)
          btn("复制命令", "copy", () => copy(run.command), "checkCopy");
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
      }
      if (
        !task.archived &&
        !run.review &&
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

  return { open, summary, render, digest, output, reviewInfo, status: (run) => tr(labels[run.state]) };
})();
