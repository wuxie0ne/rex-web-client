// Page-local notes have the lifetime of a login and belong to one completed
// check. They never enter the shared task, the workspace or the ACP composer.
const reviewNotes = (() => {
  Object.assign(messages, {
    "本页备注": "Local note",
    "汇总回执未确认": "Summary unconfirmed",
    "仅保存在本页，汇总确认后清除。": "Kept on this page until the summary is confirmed.",
    "查找汇总回执": "Find summary receipt",
    "只查找原请求，不会重新发送。": "Checks the original request without starting another turn.",
    "暂未确认，请先核对原对话。": "Still unconfirmed. Check the original conversation.",
    "汇总请求已受理": "Summary request accepted",
    "清除本页备注": "Clear local note",
    "清除本页记录？": "Clear this page’s record?",
    "请先核对原对话。清除记录后将无法再查找本次回执。":
      "Check the original conversation first. Clearing this record removes the receipt lookup.",
  });
  const notes = new Map();
  const key = (run) => JSON.stringify([run.task_id, adeModel.paneKey(run.source), run.id,
    run.review.source, run.review.base, run.review.head]);
  const get = (run) => notes.get(key(run));
  const label = (entry) => tr(entry.receipt ? "汇总回执未确认" : "本页备注");
  function edit(run, text) {
    const id = key(run);
    if (notes.get(id)?.receipt) return;
    if (text) notes.set(id, { text, host: run.source.host });
    else notes.delete(id);
  }

  function sending(target, { check, note }) {
    const task = taskStore.find(target);
    const run = task && taskStore.checks(task.id).find((r) => r.id === check && adeModel.samePane(r.source, target));
    if (!run?.review) return;
    const id = key(run);
    const entry = { text: note, host: run.source.host, pending: true };
    notes.set(id, entry);
    return (error) => {
      if (notes.get(id) !== entry) return;
      entry.pending = false;
      if (!error || (!note && !error.receipt)) notes.delete(id);
      else entry.receipt = error.receipt;
    };
  }

  function show(section, run, range) {
    const entry = get(run);
    if (!entry || entry.pending) return;
    const box = element("details", "", section);
    box.className = "checkLocalNote";
    element("summary", label(entry), box);
    if (entry.text) {
      const text = element("textarea", "", box);
      text.value = entry.text;
      text.readOnly = true;
      text.setAttribute("aria-label", tr("本页备注"));
    }
    const status = element("small", tr(entry.receipt
      ? "只查找原请求，不会重新发送。" : "仅保存在本页，汇总确认后清除。"), box);
    status.role = "status";
    const actions = element("div", "", box);
    const current = () => get(run) === entry;
    const remove = () => {
      if (current()) notes.delete(key(run));
      if (box.contains(document.activeElement)) range.focus({ preventScroll: true });
      box.remove();
    };
    if (entry.receipt) {
      const find = element("button", tr("查找汇总回执"), actions);
      find.type = "button";
      find.className = "checkFindSummary";
      find.onclick = async () => {
        if (!current() || find.disabled) return;
        find.disabled = true;
        try {
          const host = agentStore.hosts.get(run.source.host);
          if (!host || entry.receipt.id !== run.source.block_id) throw Error();
          await agentStore.post(host, entry.receipt);
          if (!current()) return;
          remove();
          if (form.hidden) undoNotice(tr("汇总请求已受理"), null, 3500);
        } catch {
          status.textContent = tr("暂未确认，请先核对原对话。");
          find.disabled = false;
        }
      };
    }
    const clear = element("button", tr("清除本页备注"), actions);
    clear.type = "button";
    clear.onclick = () => confirmAction(clear, {
      title: tr("清除本页记录？"), accept: tr("清除本页备注"), danger: true,
      detail: entry.receipt ? tr("请先核对原对话。清除记录后将无法再查找本次回执。") : "",
      run: remove,
    });
  }
  function forgetHost(host) {
    for (const [id, entry] of notes) if (entry.host === host) notes.delete(id);
  }
  return { get, label, edit, sending, show, forgetHost, clear: () => notes.clear() };
})();
