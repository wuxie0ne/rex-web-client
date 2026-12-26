// Confirm one immutable commit range before starting any paid turns. A
// successful send identifies the requested range, not the reviewer's actions.
const agentFixedReview = (() => {
  Object.assign(messages, {
    "评审已提交变更…": "Review commits…",
    "选择评审者": "Choose reviewers",
    "请从任务的独立工作树启动 Agent，再评审已提交的变更。":
      "Start an agent in a separate task worktree to review committed changes.",
    "选择至多 3 位评审者，确认范围和消息后再发送。":
      "Choose up to 3 reviewers and check the range and message before sending.",
    "评审已提交变更": "Review committed changes",
    "起始提交": "Starting commit",
    "评审范围": "Requested range",
    "作者工作树": "Author worktree",
    "评审工作树": "Reviewer worktree",
    "新建评审工作树…": "New reviewer worktree…",
    "新评审者": "New reviewer",
    "选择此主机上空闲的 Agent，每位评审者需要独立、干净的工作树，且与作者位于同一提交。":
      "Choose idle agents on this host. Each reviewer needs a separate, clean worktree at the author’s commit.",
    "与作者共用工作树": "Shares the author’s worktree",
    "没有空闲的评审者。": "No reviewers are idle.",
    "预览请求": "Preview request",
    "返回选择": "Change selection",
    "发送评审请求": "Send for review",
    "核对工作树和提交中…": "Checking worktrees and commits…",
    "每位评审者都会收到下列原文并启动一轮，可能产生费用。请求要求仅评审，程序权限不变。":
      "Each reviewer will receive the text below and start one turn. Charges may apply. The request asks for review only. Agent permissions stay unchanged.",
    "同一工作树只能选一位评审者。": "Choose only one reviewer per worktree.",
    "工作树或会话已变化，请关闭后重新选择。":
      "A worktree or conversation changed. Close and select again.",
    "请选择同一仓库的其他独立工作树根目录。":
      "Choose the root of a different worktree of the same repository.",
    "存在未提交的文件。请检查作者和评审者的工作树。":
      "There are uncommitted files. Check the author and reviewer worktrees.",
    "请先在作者工作树提交变更，并让所有评审工作树位于同一提交。":
      "Commit changes in the author’s worktree and check out that commit in each reviewer worktree.",
    "无法核对提交，请检查连接和主机上的 Git 版本（需要 2.41 或更高）。":
      "Could not check commits. Check the connection and Git on this host (2.41 or later).",
    "请缩短评审问题，含提交范围的请求不能超过 32 KiB。":
      "Shorten the review question. The request with the commit range must fit in 32 KiB.",
    "发送评审请求中…": "Sending review requests…",
    "已派发": "Sent",
    "结果未确认，请先查看该对话，避免重复派发。":
      "Delivery unconfirmed. Check this conversation before sending again.",
    "查看评审工作树": "View reviewer worktree",
  });
  const { node, action, title, displayName, failure } = agentUI;
  const stale = "工作树或会话已变化，请关闭后重新选择。";
  const errors = {
    review_worktree: "请选择同一仓库的其他独立工作树根目录。",
    review_git: "请在执行主机上为 ADE 配置 Git 2.41 或更高版本。",
    review_dirty: "存在未提交的文件。请检查作者和评审者的工作树。",
    review_range: "请先在作者工作树提交变更，并让所有评审工作树位于同一提交。",
    review_unavailable: "无法核对提交，请检查连接和主机上的 Git 版本（需要 2.41 或更高）。",
    review_too_large: "请缩短评审问题，含提交范围的请求不能超过 32 KiB。",
    review_limit: "已有 6 份报告待审或在途，请先审阅。",
    unconfirmed: "结果未确认，请先查看该对话，避免重复派发。",
    stale,
  };
  const problem = (code) => Object.hasOwn(errors, code) ? tr(errors[code]) : failure(code);
  const idle = (a) => a?.state === "idle" && !a.from && !a.delegated_to && !a.grant_to;
  const { remaining } = agentReports;
  const sameOrigin = (a, b) => a?.report === b?.report && a?.start === b?.start &&
    a?.previous === b?.previous;
  const sameRange = (a, b) => a && b && a.base === b.base && a.head === b.head &&
    a.source === b.source && a.worker === b.worker && sameOrigin(a.followup, b.followup);
  const rangeLabel = (r) => resourceRevision(r.base, r.head);

  function report(row, buttons, m, host, panel) {
    const r = m.review;
    const author = panel.target;
    if (!r || !r.base || !r.head || r.worker !== m.cwd ||
        !adeModel.validResource("changes", r.worker) || r.source === r.worker ||
        !adeModel.validResource("changes", r.source, r.base, r.head) ||
        author?.host !== host.id || host.rows.get(author.block_id)?.cwd !== r.source) return;
    // Reviewers can be retired as soon as their reports arrive. Both commits
    // were verified on the author’s host and remain readable from that checkout.
    const source = node(row, "bdi", "agentScope fixedSource",
      [tr("作者工作树"), displayHost(host.id), r.source].join(" · "));
    row.insertBefore(source, buttons);
    const scope = r.followup ? r.base === r.followup.previous ? "自上次评审" : "全部提交" : "评审范围";
    const where = node(row, "bdi", "agentScope fixedRange", tr(scope) + " · " + rangeLabel(r));
    where.title = r.base + " → " + r.head;
    if (m.kind === "report" && r.followup?.report)
      action(where, "previousReport", "上次报告", "previous", () => {
        if (row.isConnected && active === panel && panel.target === author)
          window.agents.showReport(author, r.followup.report);
      });
    row.insertBefore(where, buttons);
    if (machine(host.id)?.files) {
      const b = action(buttons, "agentCommittedChanges", "查看送审变更", "branch", () => {
        if (b.isConnected && active === panel && panel.target === author)
          openResource(panel, "changes", r.source, host.id, r.base, r.head);
      });
      b.title = source.textContent + " · " + where.title;
    }
    return r;
  }

  function open(host, target, lead, base, text, current, send, followup) {
    const dialog = node($("main"), "dialog", "agentDialog agentSummaryDialog agentFixedReview");
    const caption = tr(followup ? "再次评审" : "评审已提交变更");
    dialog.setAttribute("aria-label", caption);
    const header = node(dialog, "header");
    node(header, "h2", "", caption);
    title(action(header, "", "", "x", () => dialog.close()), "关闭");
    node(dialog, "bdi", "agentSummaryTarget",
      [displayHost(host.id), displayName(host, lead.id), lead.cwd].join(" · "));
    const range = node(dialog, "small", "fixedRange");
    const question = followup && agentReviewUpdates.question(dialog, host, followup, update);
    const origin = followup && {
      report: followup.report.id, start: followup.start, previous: followup.previous,
    };
    const help = node(dialog, "small", "fixedHelp");
    const list = node(dialog, "div", "agentReportChoices");
    function choice(peer) {
      const row = node(list, "section");
      const label = node(row, "label", "fixedPeer");
      const box = node(label, "input");
      box.type = "checkbox";
      box.value = peer.id;
      box.onchange = () => {
        status.textContent = "";
        update();
      };
      const name = node(label, "div");
      const caption = node(name, "bdi");
      node(name, "small", "", peer.cwd);
      if (followup?.report.peer === peer.id) node(name, "small", "", tr("上次评审者"));
      if (lead.cwd === peer.cwd) node(name, "small", "agentShared", tr("与作者共用工作树"));
      const fresh = peer.launchHead && node(name, "small", "fixedNew");
      return { peer, row, box, caption, fresh };
    }
    const rows = [...host.rows.values()].filter((a) => a.id !== lead.id && idle(a)).map(choice);
    const empty = rows.length ? null : node(list, "section", "", tr("没有空闲的评审者。"));
    const prompt = node(dialog, "pre", "fixedPrompt");
    prompt.tabIndex = 0;
    const status = node(dialog, "output", "fixedStatus");
    status.role = "status";
    const footer = node(dialog, "footer");
    const create = action(footer, "fixedCreate", "新建评审工作树…", "plus", () => {
      const task = taskStore.find(target);
      const live = () => !checking && !ready && !sending && !finished && valid([]) &&
        taskStore.find(target)?.id === task?.id;
      if (!task || !live()) return;
      window.taskForm.open(task, target, true, {
        cwd: lead.cwd, base, head: followup?.head, current: live,
        created(launch) {
          if (!live()) return;
          // Include only this launch. Other conversations may have started
          // on this host while the nested dialog was open.
          const { block_id: id, label: name } = launch.target;
          const item = choice({ id, name, cwd: launch.cwd, profile: launch.profile,
            turn: 0, launchHead: launch.base });
          empty?.remove();
          list.prepend(item.row);
          rows.unshift(item);
          item.row.tabIndex = -1;
          status.textContent = "";
          update();
          (item.box.disabled ? item.row : item.box).focus();
        },
      });
    });
    const back = action(footer, "fixedBack", "返回选择", "left", reset);
    const preview = action(footer, "fixedPreview primary", "预览请求", "", prepare);
    const confirm = action(footer, "fixedConfirm primary", "发送评审请求", "", commit);
    let checking, sending = false, ready, finished = false;
    const selected = () => rows.filter(({ box }) => box.checked).map(({ peer }) => peer);
    const match = (a, b) => b && a.turn === b.turn && a.profile === b.profile && a.cwd === b.cwd;
    function valid(peers) {
      const author = host.rows.get(lead.id);
      return dialog.open && current() && match(lead, author) &&
        ["idle", "running"].includes(author.state) && !author.from && !author.grant_to &&
        (!author.delegated_to || author.manual_pending > 0) &&
        host.capabilities.fixed_review && remaining(author) >= peers.length &&
        peers.every((a) => {
          const live = host.rows.get(a.id);
          return match(a, live) && idle(live) && a.cwd !== lead.cwd;
        });
    }

    function update() {
      if (!dialog.open || sending || finished) return;
      const peers = selected();
      const staleView = !valid(peers);
      const duplicates = new Set(peers.map((a) => a.cwd)).size < peers.length;
      for (const { box, row, peer, caption, fresh } of rows) {
        const live = host.rows.get(peer.id);
        const display = displayName(host, peer.id, peer.name);
        caption.textContent = peer.name === peer.profile ? display : display + " · " + peer.profile;
        const available = match(peer, live) && idle(live);
        box.disabled = !!ready || !!checking || peer.cwd === lead.cwd ||
          (!box.checked && (peers.length >= remaining(host.rows.get(lead.id)) || !available));
        row.hidden = !!ready && !box.checked;
        if (fresh) {
          const state = !live || live.state === "starting" ? tr("启动中")
            : live.error ? failure(live.error) : available ? "" : tr("协作对象已变化，请重新选择");
          fresh.textContent = [tr("新评审者"), peer.launchHead.slice(0, 10), state].filter(Boolean).join(" · ");
          if (document.activeElement === row && !box.disabled) box.focus({ preventScroll: true });
        }
      }
      if (staleView || duplicates)
        status.textContent = tr(staleView ? stale : "同一工作树只能选一位评审者。");
      const scope = ready?.[0].review || followup;
      question?.update(!!ready, !!checking);
      range.textContent = scope
        ? tr("评审范围") + " · " + rangeLabel(scope)
        : tr("起始提交") + " · " + base.slice(0, 10);
      range.title = scope ? base + " → " + scope.head : base;
      help.textContent = tr(ready
        ? "每位评审者都会收到下列原文并启动一轮，可能产生费用。请求要求仅评审，程序权限不变。"
        : "选择此主机上空闲的 Agent，每位评审者需要独立、干净的工作树，且与作者位于同一提交。");
      preview.hidden = !!ready;
      create.hidden = !!ready || !taskStore.find(target);
      back.hidden = prompt.hidden = confirm.hidden = !ready;
      preview.disabled = !peers.length || !!checking || staleView || duplicates ||
        !!(question && !question.input.value.trim());
      create.disabled = !!checking || !valid([]);
      confirm.disabled = !ready || staleView;
      confirm.textContent = tr("发送评审请求") + " · " + peers.length;
    }

    function reset() {
      ready = null;
      status.textContent = prompt.textContent = "";
      update();
      preview.focus();
    }

    async function prepare() {
      if (preview.disabled || checking || ready || finished) return;
      const peers = selected();
      if (!valid(peers)) return update();
      if (question) text = question.input.value;
      if (new TextEncoder().encode(text).length > 32768) {
        status.textContent = problem("review_too_large");
        return;
      }
      const controller = checking = new AbortController();
      status.textContent = tr("核对工作树和提交中…");
      update();
      const prepared = [];
      const pinned = followup?.head || peers.find((a) => a.launchHead)?.launchHead;
      try {
        for (const peer of peers) {
          if (!valid(peers)) throw Error("stale");
          const first = prepared[0];
          const head = pinned || first?.review.head;
          if (peer.launchHead && peer.launchHead !== head) throw Error("review_range");
          const args = { id: lead.id, turn: lead.turn, target: peer.id, target_turn: peer.turn,
            text, base, ...(followup && { followup: origin.report }), ...(head && { head }) };
          const { review, prompt, preview } = await agentStore.post(host,
            { action: "preview_review", ...args }, controller.signal);
          if (!review?.head || !adeModel.validResource("changes", peer.cwd, base, review.head) ||
              review.base !== base || review.source !== lead.cwd || review.worker !== peer.cwd ||
              !sameOrigin(review.followup, origin) || (head && review.head !== head) ||
              !prompt || typeof prompt !== "string" || !/^[0-9a-f]{64}$/.test(preview) ||
              (first && (first.review.head !== review.head || first.prompt !== prompt)))
            throw Error("review_unavailable");
          prepared.push({ peer, review, prompt, args: { ...args, head: review.head, preview } });
        }
        if (!valid(peers)) throw Error("stale");
        ready = prepared;
        prompt.textContent = ready[0].prompt;
        status.textContent = "";
      } catch (err) {
        if (!controller.signal.aborted) status.textContent = followup && err.message === "review_range"
          ? tr("提交已变化。请重新查看后续变更，并核对评审者的提交。") : problem(err.message);
      } finally {
        checking = null;
        update();
        if (ready) prompt.focus();
      }
    }

    async function commit() {
      if (!ready || confirm.disabled || sending || finished || !valid(selected())) return update();
      sending = true;
      confirm.disabled = back.disabled = true;
      status.textContent = tr("发送评审请求中…");
      const result = await send(ready);
      if (result.complete) question?.clear();
      if (!dialog.open) return;
      if (result.complete) return dialog.close();
      sending = false;
      if (result.retry) {
        back.disabled = false;
        reset();
      } else {
        finished = true;
        confirm.hidden = back.hidden = true;
      }
      status.textContent = result.message;
    }

    dialog.onclose = () => {
      checking?.abort();
      dialog.remove();
    };
    dialog.showModal();
    update();
    (question?.input || rows.find((r) => !r.box.disabled)?.box || create).focus();
    return { dialog, update, close: () => dialog.close() };
  }

  // Once confirmed, each recipient has a separate receipt. A partial or
  // unknown outcome never retries the entire batch or clears the draft.
  async function dispatch(host, prepared, draft) {
    const results = await Promise.all(prepared.map(async ({ peer, review, args, prompt }) => {
      const name = displayName(host, peer.id, peer.name);
      const item = agentDelivery.record(host, args.id, "request_review", args);
      let error, receipt;
      try {
        const ack = await agentStore.post(host, { action: "request_review", ...args });
        if (!sameRange(review, ack.review)) error = "unconfirmed";
      } catch (err) {
        error = err.message;
        receipt = err.receipt;
      }
      return { peer, name, error, receipt, item: { ...item, review, reviewer: name, text: prompt } };
    }));
    const unknown = results.filter((r) => r.error === "unconfirmed");
    const failed = results.filter((r) => r.error && r.error !== "unconfirmed");
    const batch = { pending: unknown.length, failed: !!failed.length };
    for (const { item, receipt } of unknown)
      agentDelivery.hold(draft, { ...item, batch }, receipt);
    function describe({ peer, name, error }) {
      const shared = results.some((r) => r.peer !== peer && r.peer.name === peer.name);
      return [name, shared && peer.cwd, error ? problem(error) : tr("已派发")]
        .filter(Boolean).join(" · ");
    }
    const message = results.map(describe).join("\n");
    return {
      complete: !unknown.length && !failed.length,
      retry: failed.length === results.length,
      message, notice: unknown.length ? failed.map(describe).join("\n") : message,
    };
  }

  // Each recipient has a receipt, but clearing a shared draft requires
  // confirmation for all of them. Dismissing a notice preserves the text.
  function settle(host, draft, item, confirmed) {
    if (!confirmed) item.batch.failed = true;
    if (--item.batch.pending || item.batch.failed) return;
    if (item.review.followup) agentReviewUpdates.clear(host, item.receipt);
    else if (!item.edited && draft.mode === "fixed_review" && draft.text === item.receipt.text)
      agentDelivery.clearDraft(draft);
  }

  return { open, dispatch, report, problem, sameRange, settle };
})();
