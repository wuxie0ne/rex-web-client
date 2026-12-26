// Checks belong to a task. Opening this picker never runs a command or a model.
const reviewChecks = (() => {
  const { node, action, title } = agentUI;
  Object.assign(messages, {
    "验证与汇总…": "Verify and summarize…",
    "验证此提交…": "Check this commit…",
    "验证评审提交": "Check reviewed commit",
    "附验证结果汇总": "Summarize with check",
    "不附验证结果": "No check attached",
    "附上验证结果": "Attach check result",
    "结果未确认，请先查找终端。": "Result unconfirmed. Find the terminal before retrying.",
    "汇总回执未确认，请先在任务的验证记录中核对。":
      "Summary unconfirmed. Look up the receipt in the task’s check history first.",
    "无法核对工作树，请检查主机连接。": "Could not verify this checkout. Check the host connection.",
    "工作树不在评审提交上，请选择其他目录或新建工作树。":
      "This checkout is on a different commit. Choose another or create a worktree.",
    "目录中有未提交的改动，请选择其他目录或新建工作树。":
      "This checkout has uncommitted changes. Choose another or create a worktree.",
    "目录已移走、被替换或不可用，请核对作者和验证工作树。":
      "A directory moved, was replaced or is unavailable. Check the author and verification worktrees.",
    "目录不是同一仓库中已登记的工作树。": "This directory is not a registered worktree of the same repository.",
    "目录已存在，未覆盖任何文件。": "That directory already exists. No files were overwritten.",
    "创建工作树失败，请检查保留的目录。": "Creation failed. Check the worktree directory for partial results.",
    "无法确认工作树是否创建，请先检查目录。": "Worktree creation unconfirmed. Check the directory before retrying.",
    "此主机不支持按评审提交验证。": "This host does not support checks at a reviewed commit.",
    "选择验证目录": "Check location",
    "上次验证": "Previous check",
    "将复用之前的目录，可能仍有 Git 忽略的文件。":
      "This check reuses a directory that may contain ignored files.",
    "此目录中还有正在运行或结果未确认的验证，请先核对。":
      "Another check here is running or unconfirmed. Inspect it before reusing this directory.",
    "输出仅供查看。要摘录文字，请先选择验证结果。":
      "Viewing only. To include an excerpt, select a check result first.",
    "所选报告的提交范围不同，汇总时不会附上验证结果。":
      "These reports cover different revisions. The summary will omit check results.",
    "新建分离工作树": "New detached worktree",
    "新建并运行": "Create and run",
    "仅新建上述目录，不切换现有分支。验证结束后保留该工作树。":
      "Creates the directory above and keeps it after the check. Existing branches stay in place.",
    "当前工作树干净，HEAD 与评审提交一致。": "Clean checkout at the reviewed commit.",
    "独立终端将使用主机账户运行命令。请勿填写密钥。":
      "A separate terminal will run this command as the host user. Keep secrets out.",
    "再次核对": "Check again",
    "将附上记录编号、名称、版本、路径、时间、退出码和备注。":
      "The summary will include the run ID, name, revision, paths, time, exit code and note.",
    "验证备注（可选）": "Check note (optional)",
    "可填写观察结果，或从输出中摘录文字。": "Add your observations or select an excerpt from the output.",
    "摘录所选文字": "Use selection",
    "输出末尾（最多 60 行）": "End of output (up to 60 lines)",
    "输出已关闭或暂时不可用。": "Output closed or unavailable.",
    "备注最多 2,000 个字符，请减少选择。": "Select less text. Notes can contain up to 2,000 characters.",
  });
  const issues = {
    review_stale: "对话或报告已变化，请关闭后重新选择。",
    review_git: "请在执行主机上为 ADE 配置 Git 2.41 或更高版本。",
    review_range: "工作树不在评审提交上，请选择其他目录或新建工作树。",
    review_dirty: "目录中有未提交的改动，请选择其他目录或新建工作树。",
    review_missing: "目录已移走、被替换或不可用，请核对作者和验证工作树。",
    review_worktree: "目录不是同一仓库中已登记的工作树。",
    review_exists: "目录已存在，未覆盖任何文件。",
    review_create: "创建工作树失败，请检查保留的目录。",
    review_uncertain: "无法确认工作树是否创建，请先检查目录。",
    review_unsupported: "此主机不支持按评审提交验证。",
  };
  const reason = (code) => tr(Object.hasOwn(issues, code) ? issues[code] : "无法核对工作树，请检查主机连接。");
  const same = (a, b) => a && b && a.source === b.source && a.base === b.base && a.head === b.head;
  const time = (run) => new Date(run.started).toLocaleString(document.documentElement.lang);
  const resultName = (run) => ["#" + run.id.slice(0, 8), tr("退出码 ") + run.exit_code, run.name, time(run)].join(" · ");
  const request = (selection, cwd, create = false) => ({
    id: selection.runId, source: selection.target, version: selection.task.version, cwd,
    review: { ...selection.range, turn: selection.turn, reports: selection.ids, create },
  });

  async function inspect(selection, cwd) {
    const query = request(selection, cwd);
    const reply = await taskStore.check(selection.task.id, { ...query, action: "inspect_review" });
    return reply?.run === query.id && reply.cwd === cwd && reply.head === query.review.head
      ? "" : reason(reply?.reason);
  }

  function modal(label, style) {
    const dialog = node($("main"), "dialog", "agentDialog " + style);
    title(dialog, label);
    const header = node(dialog, "header");
    node(header, "h2", "", tr(label));
    title(action(header, "", "", "x", () => dialog.close()), "关闭");
    dialog.onclose = () => dialog.remove();
    return dialog;
  }

  function runDialog(selection, current, onRun) {
    const { task, target, range, rows, runs } = selection;
    const dialog = modal("验证评审提交", "reviewRun");
    const identity = node(dialog, "div", "reviewIdentity");
    node(identity, "bdi", "", displayHost(target.host) + " · " + task.title);
    const commit = node(identity, "bdi", "fixedRange", resourceRevision(range.base, range.head));
    commit.title = range.base + " → " + range.head;
    const fields = node(dialog, "fieldset");
    const field = (label, type, cls) => node(node(fields, "label", "", tr(label)), type, cls);
    const location = field("选择验证目录", "select", "reviewLocation");
    const locations = new Set();
    function add(label, path) {
      if (locations.has(path)) return;
      locations.add(path);
      location.add(new Option(label + " · " + path.split("/").pop(), path));
    }
    add(tr("作者工作树"), range.source);
    for (const row of rows) add(row.peer_name, row.review.worker);
    for (const run of runs) if (run.target && Number.isInteger(run.exit_code))
      add(tr("上次验证") + " #" + run.id.slice(0, 8), run.cwd);
    location.add(new Option(tr("新建分离工作树"), "new"));
    const path = node(fields, "bdi", "reviewPath");
    const status = node(fields, "output", "reviewInspection");
    const use = node(fields, "small", "reviewReuse");
    const retry = action(fields, "reviewRecheck", "再次核对", "refresh", probe);
    const name = field("验证名称", "input", "reviewName");
    name.maxLength = 128;
    name.value = tr("评审验证") + " " + range.head.slice(0, 9);
    const command = field("验证命令", "textarea", "reviewCommand");
    command.rows = 3;
    command.maxLength = 8000;
    command.spellcheck = false;
    command.autocapitalize = "off";
    command.placeholder = tr("例如，mise run test");
    const remember = node(node(fields, "label", "reviewRemember", tr("保存命令以便在其他设备上复用")), "input");
    remember.type = "checkbox";
    node(dialog, "small", "", tr("独立终端将使用主机账户运行命令。请勿填写密钥。"));
    const footer = node(dialog, "footer");
    const issue = node(footer, "output", "error");
    const start = action(footer, "primary reviewStart", "运行验证", "", submit);
    let ready = false, busy = false, generation = 0;
    const valid = () => dialog.open && current() && taskStore.find(target)?.version === task.version &&
      taskStore.find(target)?.id === task.id;
    const fresh = () => location.value === "new";
    const cwd = () => fresh() ? range.source + "-check-" + selection.runId.replaceAll("-", "").slice(0, 12) : location.value;
    function update() {
      if (!valid() && !busy) issue.textContent = reason("review_stale");
      start.disabled = busy || !ready || !valid() || !command.value.trim() || !name.value.trim();
    }
    async function probe() {
      const id = ++generation;
      ready = false;
      update();
      path.textContent = cwd();
      const prior = taskStore.all().flatMap((t) => taskStore.checks(t.id))
        .filter((run) => run.source.host === target.host && run.cwd === cwd());
      const uncertain = prior.some((run) => ["running", "starting", "unknown"].includes(run.state));
      use.hidden = fresh() || !prior.length;
      use.textContent = tr(uncertain ? "此目录中还有正在运行或结果未确认的验证，请先核对。"
        : "将复用之前的目录，可能仍有 Git 忽略的文件。");
      use.classList.toggle("reviewBusy", uncertain);
      issue.textContent = "";
      retry.hidden = true;
      status.classList.remove("error");
      start.textContent = tr(fresh() ? "新建并运行" : "运行验证");
      if (fresh()) {
        status.textContent = tr("仅新建上述目录，不切换现有分支。验证结束后保留该工作树。");
        ready = true;
      } else {
        status.textContent = tr("核对工作树和提交中…");
        const warning = await inspect(selection, cwd()).catch((e) => e.message);
        if (id !== generation || !dialog.open) return;
        ready = !warning;
        status.textContent = warning || tr("当前工作树干净，HEAD 与评审提交一致。");
        status.classList.toggle("error", !ready);
        retry.hidden = ready;
      }
      update();
    }
    async function submit() {
      update();
      if (start.disabled) return;
      const body = { ...request(selection, cwd(), fresh()), action: "run_review",
        name: name.value.trim(), command: command.value, remember: remember.checked };
      start.disabled = fields.disabled = busy = true;
      issue.textContent = tr("正在启动验证");
      try {
        const run = await taskStore.check(task.id, body);
        if (!run || !dialog.open) return;
        if (run.state !== "skipped") {
          onRun(run);
          dialog.close();
          return;
        }
        issue.textContent = run.reason ? reason(run.reason) : tr("验证未启动");
        selection.runId = crypto.randomUUID();
        ready = false;
        retry.hidden = false;
      } catch (e) {
        issue.textContent = e.message;
        // An uncertain request may have run. Leave this form read-only.
        if (!(e instanceof RangeError)) return;
      }
      fields.disabled = busy = false;
      update();
    }
    fields.oninput = update;
    location.onchange = probe;
    dialog.showModal();
    command.focus();
    probe();
    return dialog;
  }

  // Output stays on screen. Copy only an explicit selection to the note.
  function outputDialog(run, note) {
    const dialog = modal("查看输出", "reviewOutput");
    node(dialog, "bdi", "reviewPath", resultName(run) + " · " + displayHost(run.source.host) + " · " + run.cwd);
    const label = node(dialog, "label", "", tr("输出末尾（最多 60 行）"));
    const text = node(label, "textarea");
    text.readOnly = true;
    text.rows = 14;
    const status = node(dialog, "output", "", tr("读取中…"));
    const footer = node(dialog, "footer");
    const send = action(footer, "primary reviewExcerpt", "摘录所选文字", "", () => {
      const snippet = text.value.slice(text.selectionStart, text.selectionEnd);
      if (!snippet || !note) return;
      const next = [note.value, snippet].filter(Boolean).join("\n");
      if (next.length > note.maxLength) return status.textContent = tr("备注最多 2,000 个字符，请减少选择。");
      note.value = next;
      note.dispatchEvent(new Event("input"));
      dialog.close();
      note.focus();
    });
    send.hidden = !note;
    send.disabled = true;
    footer.hidden = !note;
    text.onselect = () => send.disabled = text.selectionStart === text.selectionEnd;
    const controller = new AbortController();
    dialog.addEventListener("close", () => controller.abort());
    dialog.showModal();
    taskChecks.output(run.target, controller.signal).then(({ text: body, caption }) => {
      if (!dialog.open) return;
      text.value = body;
      status.textContent = [caption, !note && tr("输出仅供查看。要摘录文字，请先选择验证结果。")]
        .filter(Boolean).join(" · ");
      text.focus();
    }, () => status.textContent = tr("输出已关闭或暂时不可用。"));
    return dialog;
  }

  function attach(dialog, host, lead, current, refresh) {
    const target = adeModel.agentTarget(host.id, lead.id, lead.name);
    const taskId = taskStore.find(target)?.id;
    if (!taskId) return;
    const area = node(dialog, "section", "reviewChecks");
    const bar = node(area, "div", "reviewToolbar");
    const verify = action(bar, "reviewVerify", "验证此提交…", "terminal", () => {
      refresh();
      if (verify.disabled || !selection || child?.open) return;
      const frozen = { ...selection, runId: crypto.randomUUID() };
      child = runDialog(frozen, () => dialog.open && current(frozen.ids), (run) => {
        started = run.id;
        refresh();
      });
    });
    const choices = node(bar, "select", "reviewResults");
    title(choices, "附上验证结果");
    const peek = action(bar, "reviewPeek", "查看输出", "eye", () => {
      if (latest?.target && !latest.closed && !child?.open) child = outputDialog(latest);
    });
    const find = action(bar, "reviewFind", "查找终端", "refresh", async () => {
      const run = latest;
      if (!selection || run?.state !== "unknown" || run.target || !current(selection.ids)) return;
      find.disabled = true;
      try {
        await taskStore.check(run.task_id, { action: "recover", id: run.id });
      } catch (e) {
        if (dialog.open && latest?.id === run.id) state.textContent = e.message;
      } finally {
        find.disabled = false;
      }
    });
    find.title = tr("只查找本次验证，不会重新运行。");
    const state = node(area, "output", "reviewProgress");
    const detail = node(area, "div", "reviewEvidence");
    const path = node(detail, "bdi", "reviewPath");
    const now = node(detail, "small", "reviewNow");
    const comment = node(detail, "div", "reviewComment");
    const note = node(node(comment, "label", "", tr("验证备注（可选）")), "textarea", "reviewNote");
    note.rows = 2;
    note.maxLength = 2000;
    note.placeholder = tr("可填写观察结果，或从输出中摘录文字。");
    const view = action(comment, "reviewView", "查看输出", "eye", () => {
      if (chosen?.target && !chosen.closed && !child?.open) child = outputDialog(chosen, note);
    });
    node(detail, "small", "", tr("将附上记录编号、名称、版本、路径、时间、退出码和备注。"));
    const retention = node(detail, "small", "");
    let selection, chosen, latest, started, child, options, checking;
    note.oninput = () => {
      if (!chosen || note.readOnly) return;
      reviewNotes.edit(chosen, note.value);
      options = null;
    };
    choices.onchange = refresh;
    window.addEventListener("ade-tasks-changed", refresh);

    function update(rows, enabled) {
      const range = rows[0]?.review;
      const task = taskStore.find(target);
      const source = task?.targets.find((t) => adeModel.samePane(t, target));
      const visible = task?.id === taskId && source && range?.source === lead.cwd &&
        range.base && range.head &&
        adeModel.validResource("changes", range.source, range.base, range.head) &&
        rows.every((r) => same(r.review, range) && r.review.worker === r.cwd);
      const mixed = rows.length > 1 && rows.some((r) => r.review) &&
        !rows.every((r) => same(r.review, range));
      area.hidden = !visible && !mixed;
      bar.hidden = !visible;
      dialog.classList.toggle("hasReviewChecks", !!visible);
      if (!visible) {
        selection = chosen = checking = null;
        choices.value = "";
        detail.hidden = true;
        state.textContent = mixed ? tr("所选报告的提交范围不同，汇总时不会附上验证结果。") : "";
        return false;
      }
      const { base, head } = range;
      const runs = taskStore.checks(task.id).filter((r) =>
        adeModel.samePane(r.source, target) && same(r.review, range));
      selection = { task, target: source, turn: lead.turn, range: { base, head, source: range.source },
        rows, ids: rows.map((r) => r.id), runs };
      const completed = runs.filter((r) => ["passed", "failed"].includes(r.state) &&
        Number.isInteger(r.exit_code) && r.target?.host === host.id);
      const keys = completed.map((run) => run.id).join(",");
      if (keys !== options) {
        options = keys;
        const prior = choices.value;
        choices.replaceChildren(new Option(tr("不附验证结果"), ""));
        for (const run of completed) {
          const entry = reviewNotes.get(run);
          const suffix = entry ? " · " + reviewNotes.label(entry) : "";
          choices.add(new Option(resultName(run) + suffix, run.id));
        }
        choices.value = completed.some((r) => r.id === prior) ? prior : "";
      }
      choices.hidden = !completed.length;
      const last = runs.find((r) => r.id === started) || runs[0];
      latest = last;
      verify.disabled = !enabled;
      choices.disabled = !enabled;
      peek.hidden = !last?.target || last.closed || !!choices.value;
      find.hidden = last?.state !== "unknown" || !!last.target || !!choices.value;
      peek.disabled = !host.online;
      peek.title = last?.target ? [displayHost(host.id), last.cwd, last.name].join(" · ") : "";
      state.textContent = !last || choices.value ? "" : last.state === "unknown"
        ? tr("结果未确认，请先查找终端。")
        : last.reason ? reason(last.reason) : [last.name, taskChecks.status(last),
            Number.isInteger(last.exit_code) ? tr("退出码 ") + last.exit_code : ""].filter(Boolean).join(" · ");
      const result = completed.find((r) => r.id === choices.value);
      detail.hidden = !result;
      if (result?.id !== chosen?.id) {
        chosen = result;
        const entry = result && reviewNotes.get(result);
        note.value = entry?.text || "";
        note.readOnly = !!entry?.receipt;
        retention.textContent = tr(note.readOnly
          ? "汇总回执未确认，请先在任务的验证记录中核对。" : "仅保存在本页，汇总确认后清除。");
        retention.classList.toggle("error", note.readOnly);
        checking = null;
        if (chosen) {
          path.textContent = displayHost(host.id) + " · " + chosen.cwd;
          path.title = chosen.id;
          choices.title = resultName(chosen);
          now.textContent = tr("核对工作树和提交中…");
          const observation = { ...selection, runId: chosen.id };
          checking = observation;
          inspect(observation, chosen.cwd).catch((e) => e.message).then((warning) => {
            if (!dialog.open || checking !== observation) return;
            checking = null;
            now.textContent = warning || tr("当前工作树干净，HEAD 与评审提交一致。");
            now.classList.toggle("error", !!warning);
            refresh();
          });
        }
      } else chosen = result;
      if (!chosen) choices.title = tr("附上验证结果");
      view.disabled = !chosen || chosen.closed || !host.online || note.readOnly;
      return !!checking || note.readOnly;
    }
    return {
      update,
      selection: () => chosen && { check: chosen.id, note: note.value },
      close() {
        window.removeEventListener("ade-tasks-changed", refresh);
        child?.close();
      },
    };
  }
  return { attach, reason };
})();
