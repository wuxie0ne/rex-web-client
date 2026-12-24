// Unknown delivery belongs to an individual action. A reply to a permission
// may succeed while the prompt that caused it still has no receipt.
const agentDelivery = (() => {
  const { node, action, displayName } = agentUI;
  Object.assign(messages, {
    "发送结果未确认": "Delivery unconfirmed",
    "查看待核对的发送": "View unconfirmed delivery",
    "核对发送结果": "Check delivery",
    "查找中…": "Checking…",
    "只查找原请求，不会重发。": "Looks up the original request without resending it.",
    "主机已受理原请求": "Host accepted the original request",
    "未找到回执，请核对原对话。": "No receipt found. Check the conversation.",
    "无法查回执，请核对原对话。": "Receipt unavailable. Check the conversation.",
    "我已核对": "I’ve checked",
    "清除此提示并保留当前草稿，不会发送。":
      "Clear this notice and keep the current draft without sending.",
    "请先核对上一次发送": "Check the last delivery first",
  });

  const blocked = (draft, permission) =>
    draft.deliveries?.some((item) => item.permission === permission);

  function record(host, id, kind, extra, decision) {
    if (!["prompt", "delegate", "request_report", "request_review", "reply"].includes(kind)) return;
    const scope = (key, turn) => {
      const row = host.rows.get(key);
      return [displayName(host, key), "#" + key.slice(0, 8), row?.cwd,
        turn != null && tr("轮次") + " " + turn].filter(Boolean).join(" · ");
    };
    const mode = {
      prompt: extra.target ? "允许委派一次" : "发消息",
      delegate: "委派",
      request_report: "仅收报告",
      request_review: "评审已提交变更",
      reply: decision?.label,
    }[kind];
    return {
      mode, permission: extra.permission, signal: host.lifetime.signal,
      recipient: [displayHost(host.id), scope(id, extra.turn), extra.target && scope(extra.target, extra.target_turn)]
        .filter(Boolean).join(" → "),
      text: extra.text ?? decision?.title,
    };
  }

  function hold(draft, item, receipt) {
    item.receipt = receipt;
    (draft.deliveries ??= []).push(item);
    // Even after clearing the notice a new grant needs an explicit peer.
    if (!item.permission && !item.review) draft.peer = null;
    // The host may have completed this action without another status change.
    // Only this page knows that its acknowledgement didn't arrive.
    if (!item.signal.aborted) window.dispatchEvent(new Event("ade-agents-changed"));
  }

  function edit(draft) {
    for (const item of draft.deliveries || []) item.edited = true;
  }

  function clearDraft(draft) {
    draft.text = "";
    delete draft.quote;
    delete draft.caret;
    draft.mode = "prompt";
    draft.peer = null;
  }

  function mount(parent, draft, host, id, finished, permission) {
    const box = node(parent, "div", "agentDelivery");
    const cards = new Map();

    function refresh() {
      if (host.lifetime.signal.aborted) return;
      for (const pane of host.views)
        if (pane.id === id) pane.render();
    }
    function create(item) {
      const card = node(box, "div", "deliveryNotice");
      const detail = node(card, "details");
      const heading = node(detail, "summary");
      node(detail, "bdi", "", item.recipient);
      node(detail, "pre", "", item.text);
      const status = node(card, "small");
      status.role = "status";
      const check = action(card, "", "核对发送结果", "", lookup);
      const dismiss = action(card, "", "我已核对", "", () => remove(false));

      function remove(confirmed) {
        if (!draft.deliveries.includes(item)) return;
        const focus = card.contains(document.activeElement);
        draft.deliveries = draft.deliveries.filter((d) => d !== item);
        if (item.review) agentFixedReview.settle(host, draft, item, confirmed);
        else if (confirmed && !item.permission && !item.edited && draft.text === item.text)
          clearDraft(draft);
        refresh();
        window.dispatchEvent(new Event("ade-agents-changed"));
        finished(confirmed, focus);
      }
      async function lookup() {
        if (item.checking || check.disabled || check.hidden || item.signal.aborted) return;
        item.checking = true;
        refresh();
        try {
          const result = await agentStore.post(host, item.receipt);
          if (item.review && !agentFixedReview.sameRange(item.review, result.review))
            throw Error("unconfirmed");
          remove(true);
        } catch (error) {
          item.problem = ["unknown_action", "unknown_review"].includes(error.message)
            ? "未找到回执，请核对原对话。" : "无法查回执，请核对原对话。";
        } finally {
          item.checking = false;
          refresh();
        }
      }
      function render() {
        heading.textContent = [tr("发送结果未确认"), tr(item.mode), item.reviewer].filter(Boolean).join(" · ");
        check.hidden = !item.receipt || item.signal !== host.lifetime.signal;
        check.disabled = item.checking || !host.online;
        check.textContent = tr(item.checking ? "查找中…" : "核对发送结果");
        check.title = tr("只查找原请求，不会重发。");
        dismiss.disabled = !!item.checking;
        dismiss.textContent = tr("我已核对");
        dismiss.title = tr("清除此提示并保留当前草稿，不会发送。");
        status.textContent = check.hidden ? tr("无法查回执，请核对原对话。")
          : item.problem ? tr(item.problem) : "";
      }
      return { card, render };
    }
    return () => {
      const items = (draft.deliveries || []).filter((item) =>
        permission === undefined || item.permission === permission);
      box.hidden = !items.length;
      for (const [item, { card }] of cards) {
        if (items.includes(item)) continue;
        card.remove();
        cards.delete(item);
      }
      for (const item of items) {
        if (!cards.has(item)) cards.set(item, create(item));
        cards.get(item).render();
      }
    };
  }
  return { blocked, record, hold, edit, clearDraft, mount };
})();
