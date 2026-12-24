// Same-host report requests. Summarizing selected reports requires a
// separate decision even if several collaborators reviewed the same commits.
const agentReports = (() => {
  Object.assign(messages, {
    "评审未完成": "Incomplete review",
    "查看未完成的评审": "Inspect incomplete review",
    "回复超出报告长度限制，请在评审者对话中查看。":
      "The reply exceeds the report limit. Open the reviewer’s conversation to inspect it.",
    "回复包含非文本内容，请在评审者对话中查看。":
      "The reply includes non-text content. Inspect the reviewer’s conversation.",
    "本轮没有返回文本报告。": "This turn returned no text report.",
    "评审期间工作目录已变更或不可用。请在评审者对话里核对。":
      "The working directory changed or became unavailable during review. Check the reviewer’s conversation.",
    "评审已取消，未收到完整报告。": "The review was canceled before a complete report arrived.",
    "评审中断，未收到完整报告。": "The review stopped before a complete report arrived.",
    "选择报告汇总…": "Choose reports to summarize…",
    "选择报告汇总": "Choose reports to summarize",
    "请选择 1 至 3 份报告。": "Choose 1 to 3 reports.",
    "原始任务与报告合计不能超过 64 KiB，请减少选择。":
      "The tasks and reports exceed 64 KiB. Select fewer reports.",
    "已有 6 份报告待审或在途，请先审阅。":
      "Six reports are pending or in progress. Review a report first.",
    "最多同时等待 3 份报告。": "Up to 3 reviews can run at once.",
    "共用工作目录，文件修改不会隔离。":
      "These conversations share a directory. File changes are not isolated.",
    "只启动协作对象，可能产生费用。汇总由你另行发起。":
      "Only the collaborator will run. This may incur charges. Start a summary separately.",
    "选择协作对象可查看进度或停止其本轮。":
      "Open a collaborator to check progress or stop its turn.",
    "协作对象会继续工作，但不再回报。已收到的报告会保留。":
      "Collaborators will keep working without reporting back. Received reports stay available.",
    "所选原始任务和报告会发给此 Agent，启动一轮汇总，可能产生费用。草稿不会发送。":
      "The selected tasks and reports will start one summary turn on this agent. Charges may apply. Your draft stays unsent.",
    "原始任务与报告": "Original task and report",
    "评审问题": "Question",
    "汇总所选": "Summarize selected",
    "对话或报告已变化，请关闭后重新选择。":
      "The conversation or reports changed. Close and select again.",
    "请先等待当前协作结束，或打开协作对象停止其本轮。":
      "Wait for the current reviews or open a collaborator to stop its turn.",
  });
  const { node, action, title, displayName } = agentUI;

  function issue(reason) {
    const reasons = {
      too_long: "回复超出报告长度限制，请在评审者对话中查看。",
      non_text: "回复包含非文本内容，请在评审者对话中查看。",
      empty: "本轮没有返回文本报告。",
      cwd_changed: "评审期间工作目录已变更或不可用。请在评审者对话里核对。",
      cancelled: "评审已取消，未收到完整报告。",
    };
    return tr(Object.hasOwn(reasons, reason) ? reasons[reason] : "评审中断，未收到完整报告。");
  }

  function remaining(lead) {
    const pending = lead?.manual_pending || 0;
    return Math.min(3, 6 - (lead?.reports || 0) - (lead?.review_issues || 0)) - pending;
  }

  function reviewers(host, lead) {
    if (!lead?.manual_pending) return [];
    return [...host.rows.values()].filter((agent) => agent.from === lead.id);
  }

  function limit(lead) {
    const pending = lead?.manual_pending || 0;
    if (pending >= 3) return "最多同时等待 3 份报告。";
    if (remaining(lead) <= 0)
      return "已有 6 份报告待审或在途，请先审阅。";
  }

  function describe(effect, host, lead, worker) {
    effect.textContent = tr("只启动协作对象，可能产生费用。汇总由你另行发起。");
    if (!worker) return;
    node(effect, "bdi", "agentRecipient",
      [displayHost(host.id), displayName(host, worker.id), worker.cwd].join(" · "));
    if (worker.cwd === lead?.cwd || reviewers(host, lead).some((a) => a.cwd === worker.cwd))
      node(effect, "span", "agentShared", tr("共用工作目录，文件修改不会隔离。"));
  }

  // Preserve keyboard focus on one reviewer while a different one finishes.
  function activity(container, host, lead, peer, stateLabel) {
    const active = reviewers(host, lead);
    if (!active.length) return false;
    let heading = container.querySelector(".agentReviewers");
    if (!heading) {
      container.replaceChildren();
      heading = node(container, "span", "agentReviewers");
    }
    const hint = tr("选择协作对象可查看进度或停止其本轮。");
    heading.textContent = tr("待回报") + " · " + active.length;
    heading.title = hint;
    const remaining = new Map(
      [...container.querySelectorAll("[data-reviewer]")].map((el) => [el.dataset.reviewer, el]),
    );
    for (const worker of active) {
      const chip = remaining.get(worker.id) || peer(container, host, worker.id);
      remaining.delete(worker.id);
      chip.dataset.reviewer = worker.id;
      const status = chip.querySelector("small") || node(chip, "small");
      status.textContent = stateLabel(worker);
      const name = displayName(host, worker.id);
      chip.querySelector("bdi").textContent = name;
      title(chip, [name, status.textContent, displayHost(host.id), worker.cwd, hint].join(" · "));
    }
    for (const el of remaining.values()) el.remove();
    return true;
  }

  const eligible = (message) =>
    message.kind === "report" && message.id && ["received", "reviewed"].includes(message.status);

  function needsPicker(host, rows) {
    return host.capabilities.parallel_reports &&
      (rows.length > 1 || (host.capabilities.review_checks && rows.some((row) => row.review)));
  }

  function chooserLabel(host, rows) {
    if (!needsPicker(host, rows)) return "新一轮汇总";
    return host.capabilities.review_checks && rows.some((row) => row.review)
      ? "验证与汇总…" : "选择报告汇总…";
  }

  function question(report) {
    // Keep the complete prompt in details. Elide the generated preamble
    // only when it agrees with the host's structured review range.
    const text = report.detail || "";
    const end = text.indexOf("\n\n");
    const { base, head } = report.review;
    const commits = `\nBase: ${base}\nHead: ${head}\n`;
    return end > 0 && text.slice(0, end).includes(commits) ? text.slice(end + 2) : text;
  }

  function preview(label, host, lead, report, reviewer) {
    const body = node(label, "div", "agentReportPreview");
    const heading = node(body, "div", "agentReportHeading");
    node(heading, "bdi", "", reviewer);
    const r = report.review;
    const fixed = r?.base && r.head && r.source === lead.cwd && r.worker === report.cwd &&
      r.source !== r.worker && validResource("changes", r.source, r.base, r.head);
    if (fixed) {
      const range = node(heading, "bdi", "fixedRange", resourceRevision(r.base, r.head));
      range.title = r.base + " → " + r.head;
    }
    node(body, "small", "", displayHost(host.id) + " · " + report.cwd);
    const excerpt = node(body, "div", "agentReportExcerpt");
    node(excerpt, "small", "", tr(fixed ? "评审问题" : "原始任务"));
    node(excerpt, "div", "agentReportQuestion", fixed ? question(report) : report.detail);
    node(excerpt, "small", "", tr("协作回报"));
    node(excerpt, "div", "agentReportReply", report.text);
  }

  // The dialog freezes the IDs and text being reviewed. A refresh can
  // invalidate the choice, but must never replace it with a newer report.
  function choose(host, lead, reports, first, current, send) {
    const dialog = node($("main"), "dialog", "agentDialog agentSummaryDialog");
    const heading = tr("选择报告汇总");
    dialog.setAttribute("aria-label", heading);
    const header = node(dialog, "header");
    node(header, "h2", "", heading);
    title(action(header, "", "", "x", () => dialog.close()), "取消");
    node(dialog, "bdi", "agentSummaryTarget",
      [displayHost(host.id), displayName(host, lead.id), lead.cwd].join(" · "));
    node(dialog, "small", "", tr("所选原始任务和报告会发给此 Agent，启动一轮汇总，可能产生费用。草稿不会发送。"));
    const list = node(dialog, "div", "agentReportChoices");
    const encoder = new TextEncoder();
    const rows = reports.map((report) => {
      const row = node(list, "section");
      const label = node(row, "label");
      const box = node(label, "input");
      box.type = "checkbox";
      box.value = report.id;
      box.checked = report.id === first;
      const reviewer = displayName(host, report.peer, report.peer_name);
      preview(label, host, lead, report, reviewer);
      const details = node(row, "details");
      node(details, "summary", "", tr("原始任务与报告"));
      node(details, "strong", "", tr("原始任务"));
      node(details, "div", "", report.detail);
      node(details, "strong", "", tr("协作回报"));
      node(details, "div", "", report.text);
      const bytes = encoder.encode(report.detail).length + encoder.encode(report.text).length;
      return { report, reviewer, box, bytes };
    });
    const checks = host.capabilities.review_checks && reports.some((row) => row.review)
      ? reviewChecks.attach(dialog, host, lead, current, update) : null;
    const footer = node(dialog, "footer");
    const names = node(footer, "small", "agentSummaryNames");
    const warning = node(footer, "output", "error");
    const confirm = action(footer, "agentSummaryStart primary", "", "", () => {
      const ids = update();
      if (confirm.disabled || !dialog.open) return;
      const result = checks?.selection();
      dialog.close();
      send(ids, result);
    });
    function update() {
      const selected = rows.filter(({ box }) => box.checked);
      const ids = selected.map(({ report }) => report.id);
      const bytes = selected.reduce((total, row) => total + row.bytes, 0);
      const error = !current(ids) ? "对话或报告已变化，请关闭后重新选择。"
        : !ids.length || ids.length > 3 ? "请选择 1 至 3 份报告。"
        : ids.length > 1 && bytes > 65536 ? "原始任务与报告合计不能超过 64 KiB，请减少选择。"
        : "";
      names.textContent = names.title = selected.map(({ reviewer }) => reviewer).join(" · ");
      names.hidden = !!error;
      warning.textContent = tr(error);
      const waiting = checks?.update(selected.map((row) => row.report), !error);
      confirm.disabled = !!error || !!waiting;
      confirm.textContent = tr(checks?.selection() ? "附验证结果汇总" : "汇总所选") + " · " + ids.length;
      return ids;
    }
    list.onchange = update;
    dialog.onclose = () => {
      checks?.close();
      dialog.remove();
    };
    update();
    dialog.showModal();
    const selected = list.querySelector(":checked");
    selected?.focus({ preventScroll: true });
    selected?.closest("section").scrollIntoView({ block: "nearest" });
    return { update, close: () => dialog.close(), dialog };
  }

  return { limit, remaining, issue, describe, activity, eligible, choose, needsPicker, chooserLabel, question };
})();
