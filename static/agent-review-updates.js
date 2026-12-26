// The execution host resolves the report, original base and current HEAD.
// Never use a reviewer's current checkout to infer the author's progress.
const agentReviewUpdates = (() => {
  Object.assign(messages, {
    "查看后续变更…": "Compare updates…",
    "对比后续变更": "Compare updates",
    "自上次评审": "Since review",
    "全部提交": "Full change",
    "再次评审…": "Request another review…",
    "再次评审": "Request another review",
    "作者仍在上次送审的提交上。": "The author is still at the reviewed commit.",
    "仅显示已提交的内容。请先处理作者工作树中未提交的文件，再发起评审。":
      "Showing commits only. Resolve uncommitted files in the author’s worktree before requesting review.",
    "无法确认当前提交延续了上次评审。请核对完整变更。":
      "The previous revision could not be verified as an ancestor. Check the full change.",
    "当前提交不在已知评审历史中，或起始提交不可用。":
      "The current commit has a different history or the earlier commits are unavailable.",
    "无法确认起始提交，仅可查看上次评审之后的变更。":
      "The starting commit could not be verified. Only changes since review are available.",
    "作者的提交在读取时发生变化，请刷新。": "The author’s commit changed while loading. Refresh to check again.",
    "作者工作树已变化或不可用，请核对目录。":
      "The author’s worktree changed or is unavailable. Check the directory.",
    "上次评审者": "Previous reviewer",
    "上次报告": "Previous report",
    "上次评审问题": "Previous question",
    "沿用上次问题": "Reuse question",
    "复审问题": "Follow-up question",
    "请说明需要复核的改动。旧报告不会自动发送。":
      "Describe what to check. The previous report is excluded unless you quote it.",
    "提交已变化。请重新查看后续变更，并核对评审者的提交。":
      "Commit mismatch. Reopen Compare updates and check the reviewer’s commit.",
  });
  const { node, action, title, displayName } = agentUI;
  const stale = "对话或报告已变化，请关闭后重新选择。";
  const questions = new WeakMap();

  function clear(host, { followup, base, head, text }) {
    const notes = questions.get(host);
    const key = [followup, base, head].join("/");
    if (notes?.get(key) === text) notes.delete(key);
  }

  function earlier(parent, host, report) {
    const details = node(parent, "details", "updatesOriginal");
    const summary = node(details, "summary");
    const reviewer = displayName(host, report.peer, report.peer_name);
    node(summary, "bdi", "", tr("上次报告") + " · " + reviewer);
    const { base, head } = report.review;
    node(summary, "bdi", "fixedRange", resourceRevision(base, head)).title = base + " → " + head;
    // The original line numbers refer only to this old range.
    node(details, "div", "", report.text);
  }

  // A question can outlive the picker while the user creates a worktree.
  // Keep it separate from both the author's draft and other commit ranges.
  function question(dialog, host, scope, update) {
    const { report, base, head } = scope;
    const key = [report.id, base, head].join("/");
    if (!questions.has(host)) questions.set(host, new Map());
    const notes = questions.get(host);
    const box = node(dialog, "div", "fixedQuestionBox");
    earlier(box, host, report);
    const label = node(box, "label", "", tr("复审问题"));
    const input = node(box, "textarea", "fixedQuestion");
    label.htmlFor = input.id = "reviewQuestion";
    input.rows = 3;
    input.placeholder = tr("请说明需要复核的改动。旧报告不会自动发送。");
    input.value = notes.get(key) || "";
    const reuse = action(box, "fixedReuse", "沿用上次问题", "", () => {
      if (input.value || input.disabled) return;
      input.value = agentReports.question(report);
      input.oninput();
      input.focus();
    });
    reuse.title = tr("上次评审问题") + "\n" + agentReports.question(report);
    input.oninput = () => {
      notes.delete(key);
      if (input.value) notes.set(key, input.value);
      if (notes.size > 32) notes.delete(notes.keys().next().value);
      update();
    };
    return {
      input,
      update(prepared, checking) {
        box.hidden = prepared;
        input.disabled = checking;
        reuse.disabled = checking || !!input.value;
      },
      clear() {
        clear(host, { followup: report.id, base, head, text: input.value });
      },
    };
  }

  function verified(result, lead, report) {
    const r = report.review, range = result?.followup;
    return result?.id === lead.id && result.report === report.id &&
      range?.source === lead.cwd && range.source === r.source &&
      range.start === (r.followup?.start || r.base) && range.previous === r.head &&
      adeModel.validResource("changes", range.source, range.start, range.head) &&
      adeModel.validResource("changes", range.source, range.previous, range.head) &&
      [range.dirty, range.incremental, range.full].every((v) => typeof v === "boolean") &&
      (!range.incremental || range.head !== range.previous) &&
      (!range.full || range.head !== range.start);
  }

  function open(host, panel, lead, report, current, request) {
    const target = panel.target;
    const dialog = node($("main"), "dialog", "agentDialog agentUpdatesDialog");
    const name = tr("对比后续变更");
    dialog.setAttribute("aria-label", name);
    const header = node(dialog, "header");
    node(header, "h2", "", name);
    const refresh = action(header, "updatesRefresh", "", "refresh", inspect);
    title(refresh, "刷新");
    title(action(header, "", "", "x", () => dialog.close()), "关闭");
    const identity = node(dialog, "bdi", "agentSummaryTarget",
      [displayHost(host.id), displayName(host, lead.id), lead.cwd].join(" · "));
    identity.title = identity.textContent;
    const choices = node(dialog, "div", "updatesRanges");
    const since = action(choices, "updatesSince", "", "", () => show(true));
    const all = action(choices, "updatesAll", "", "", () => show(false));
    choices.onkeydown = (event) => {
      if (event.ctrlKey || event.altKey || event.metaKey || event.shiftKey || event.isComposing) return;
      const next = event.key === "ArrowLeft" ? since : event.key === "ArrowRight" ? all : null;
      if (!next || next.disabled) return;
      event.preventDefault();
      next.focus();
      next.click();
    };
    earlier(dialog, host, report);
    const note = node(dialog, "output", "updatesNote");
    note.role = "status";
    note.tabIndex = -1;
    const body = node(dialog, "div", "resourceBody");
    const area = node(body, "div", "resourceArea");
    area.tabIndex = 0;
    const footer = node(dialog, "footer");
    const pin = action(footer, "updatesOpen", "在窗格中打开", "split", () => {
      if (pin.disabled || !current()) return;
      // Restore focus before activating a different pane. The close event
      // disposes the reader after this handler has copied its position.
      dialog.close();
      reader.open(panel, { target, id: report.id });
    });
    const again = action(footer, "updatesRequest primary", "再次评审…", "", () => {
      if (again.disabled || !current()) return;
      dialog.close();
      request({ ...range, base, report });
    });

    let reading, listing, range, base, reader, error;
    function update() {
      if (!dialog.open) return;
      const valid = current();
      const live = host.rows.get(lead.id);
      const blocked = !valid || !!listing;
      const pending = agentReports.limit(live);
      refresh.disabled = blocked;
      choices.hidden = body.hidden = footer.hidden = !reader;
      since.disabled = blocked || !range?.incremental;
      all.disabled = blocked || !range?.full;
      pin.disabled = blocked || !reader;
      again.disabled = pin.disabled || range?.dirty || !!pending || !live ||
        !["idle", "running"].includes(live.state) || !!live.grant_to || !!live.from ||
        (live.delegated_to && !live.manual_pending);
      const lines = [];
      if (!valid) lines.push(stale);
      else if (listing) lines.push("核对工作树和提交中…");
      else if (error) lines.push(error);
      else if (range) {
        if (range.head === range.previous) lines.push("作者仍在上次送审的提交上。");
        else if (!reader) lines.push("当前提交不在已知评审历史中，或起始提交不可用。");
        else if (!range.incremental) lines.push("无法确认当前提交延续了上次评审。请核对完整变更。");
        else if (!range.full) lines.push("无法确认起始提交，仅可查看上次评审之后的变更。");
        if (range.dirty) lines.push("仅显示已提交的内容。请先处理作者工作树中未提交的文件，再发起评审。");
        if (pending && reader) lines.push(pending);
      }
      note.textContent = lines.map(tr).join("\n");
    }

    function show(incremental) {
      if (!current() || !range || !(incremental ? range.incremental : range.full)) return;
      const next = incremental ? range.previous : range.start;
      if (next === base) return;
      base = next;
      reading?.abort();
      reading = new AbortController();
      area.replaceChildren();
      since.ariaPressed = String(incremental);
      all.ariaPressed = String(!incremental);
      reader = resources.compare(area, host.id, { source: range.source, base, head: range.head },
        reading.signal);
      update();
    }

    function label(button, key, first) {
      button.replaceChildren(tr(key));
      node(button, "bdi", "fixedRange", resourceRevision(first, range.head));
      button.title = first + " → " + range.head;
    }

    async function inspect() {
      if (listing || !current()) return;
      reading?.abort();
      reader = range = base = error = null;
      area.replaceChildren();
      listing = new AbortController();
      update();
      note.focus({ preventScroll: true });
      try {
        const data = await agentStore.post(host, {
          action: "review_changes", id: lead.id, turn: lead.turn, report: report.id,
        }, listing.signal);
        if (!current() || !dialog.open) return;
        if (!verified(data, lead, report)) throw Error("review_unavailable");
        range = data.followup;
        label(since, "自上次评审", range.previous);
        label(all, "全部提交", range.start);
        if (range.head !== range.previous) show(range.incremental);
      } catch (err) {
        error = ["review_worktree", "review_missing"].includes(err.message)
          ? "作者工作树已变化或不可用，请核对目录。"
          : err.message === "review_range" ? "作者的提交在读取时发生变化，请刷新。"
          : agentFixedReview.problem(err.message);
      } finally {
        listing = null;
        update();
        if (dialog.open && (document.activeElement === note || document.activeElement === document.body))
          (choices.querySelector('[aria-pressed="true"]:enabled') || refresh).focus({ preventScroll: true });
      }
    }

    dialog.onclose = () => {
      reading?.abort();
      listing?.abort();
      dialog.remove();
    };
    dialog.showModal();
    inspect();
    return { dialog, update, close: () => dialog.close() };
  }

  return { open, question, clear };
})();
