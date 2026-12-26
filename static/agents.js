// Managed ACP conversations live on the execution host. Mounting a pane
// subscribes to an existing conversation and never starts or stops a program.
window.agents = (() => {
  Object.assign(messages, {
    智能体: "Agents",
    "已结束的对话": "Past conversations",
    "待授权": "Approval",
    "待回报": "Awaiting report",
    "启动中": "Starting",
    "停止中": "Stopping",
    "已结束": "Ended",
    "结束 Agent": "End agent",
    "结束这个进程，保留对话记录。": "Stop this process and keep the conversation.",
    "删除对话": "Delete conversation",
    "从所有设备永久删除此对话。": "Permanently remove this conversation from every device.",
    "对话记录": "Conversation",
    "我的消息": "Your message",
    "Agent 回复": "Agent reply",
    "子 Agent": "Subagent",
    "子任务指令": "Subtask instructions",
    "已从程序恢复对话": "Conversation restored from the program",
    "早期内容已省略": "Earlier messages omitted",
    "最新消息": "Latest",
    "本轮已中断": "Turn interrupted",
    "Agent 未接受请求": "The agent did not accept this request.",
    "未开始": "Pending",
    "排队中": "Queued",
    "已委派": "Delegated",
    "协作回报": "Report",
    "报告待审": "Report ready",
    "已审阅": "Reviewed",
    "标记已审阅": "Mark reviewed",
    "新一轮汇总": "Summarize in new turn",
    "查看工作树": "View changes",
    "显示此工作树当前的所有变更，可能包含其他人的工作。":
      "Shows all current changes in this worktree, including other people's edits.",
    "原始任务": "Original task",
    "允许一次": "Allow once",
    "拒绝": "Deny",
    "请核对本次操作": "Review this action",
    "查看原始参数": "View raw input",
    "命令行": "Command",
    "参数列表": "Arguments",
    "文本内容": "Text",
    "替换前": "Before",
    "替换后": "After",
    "操作详情不完整，或程序未提供单次授权。":
      "Details are incomplete or the agent did not offer a one-time approval.",
    "发送方式": "Send mode",
    "发消息": "Message",
    "委派": "Delegate",
    "委派并汇总": "Delegate and summarize",
    "仅收报告": "Collect report only",
    "允许委派一次": "Allow one delegation",
    "协作对象": "Collaborator",
    "新建协作对象": "Create collaborator",
    "选择空闲的 Agent": "Select an idle agent",
    "将任务直接交给对方。结果会自动发回并继续此对话。":
      "Send this task to the selected agent. Its report will automatically continue this conversation.",
    "本轮允许当前 Agent 向对方委派一次。结果会自动发回并继续此对话。":
      "This agent can delegate once this turn. The report will automatically continue this conversation.",
    "本轮可委派给": "Can delegate once to",
    "已交给": "Assigned to",
    "任务来自": "Assigned by",
    "输入消息": "Write a message",
    "描述要委派的工作": "Describe the task to delegate",
    "停止本轮": "Stop turn",
    "发送消息": "Send message",
    "请缩短消息，最多 32 KiB": "Shorten this message to 32 KiB or less.",
    "协作对象已变化，请重新选择": "The collaborator changed. Select again.",
    "协作对象将继续工作，结果不再自动发送。":
      "The collaborator will keep working. Its report will no longer start a turn.",
    "发送消息，或把任务交给同一主机上的其他 Agent。":
      "Send a message or delegate a task to another agent on this host.",
    "上次对话已被移除": "This conversation was removed.",
    "按 Enter 发送，Shift+Enter 换行": "Enter to send · Shift+Enter for a new line",
  });

  const states = {
    starting: "启动中", running: "运行中", idle: "空闲", waiting: "待授权",
    cancelling: "停止中", ended: "已结束", failed: "出现错误",
  };
  const messageStates = {
    restored: "已从程序恢复对话",
    received: "报告待审", reviewed: "已审阅",
    pending: "未开始", queued: "排队中", running: "运行中", in_progress: "运行中",
    completed: "已完成", failed: "出现错误", cancelled: "已取消",
    allow_once: "允许一次", reject_once: "拒绝",
    interrupted: "本轮已中断", rejected: "Agent 未接受请求",
  };
  const { hosts } = agentStore;
  const { node, action, title, destination, displayName, failure, create } = agentUI;
  const sidebar = $("#agents");
  const drafts = new Map();
  const finished = (a) => a.state === "ended" || a.state === "failed";
  const stateLabel = (agent) =>
    tr(agent.state === "idle" && agent.delegated_to ? "待回报"
      : agent.state === "idle" && agent.review_issues ? "评审未完成"
      : agent.state === "idle" && agent.reports ? "报告待审"
      : states[agent.state] || "暂时不可用");
  // Keep buttons stable while streaming. A new token must not steal focus
  // from keyboard users or reset the sidebar's scroll position.
  const heading = node(sidebar, "div", "agentHeading");
  const toggle = action(heading, "agentToggle", "", "chip", () => {
    if (list.popover) {
      if (!buttons.size) return create();
      if (list.matches(":popover-open")) return list.hidePopover();
      return showPopup(list, toggle);
    }
    list.hidden = !list.hidden;
    toggle.setAttribute("aria-expanded", String(!list.hidden));
  });
  const caption = node(toggle, "b");
  const badge = node(toggle, "small");
  const add = action(heading, "agentAdd", "", "plus", () => create());
  const list = node(sidebar, "div", "agentRows");
  const past = node(list, "details", "agentHistory");
  const historyLabel = node(past, "summary");
  const buttons = new Map();

  // The horizontal sidebar must leave room for terminal sessions. Present
  // the same list on demand rather than squeezing it into a one-line strip.
  function placeList() {
    const horizontal = !small.matches && ["top", "bottom"].includes(prefs.placement);
    list.classList.toggle("floating", horizontal);
    list.hidden = false;
    list.popover = horizontal ? "auto" : null;
    toggle.setAttribute("aria-expanded", String(!horizontal));
  }
  $("#placement").addEventListener("change", placeList);
  small.addEventListener("change", placeList);
  list.ontoggle = () => {
    if (list.popover)
      toggle.setAttribute("aria-expanded", String(list.matches(":popover-open")));
  };
  placeList();

  function highlight() {
    for (const button of buttons.values())
      button.classList.toggle("selected", adeModel.samePane(active?.target, button.target));
  }

  function renderList() {
    sidebar.hidden = !hosts.size;
    const q = $("#search").value.trim().toLowerCase();
    const keys = new Set();
    let waiting = 0, open = 0, history = 0;
    for (const host of hosts.values()) {
      for (const agent of host.rows.values()) {
        const target = destination(host, agent);
        const key = adeModel.paneKey(target);
        const hostLabel = displayHost(host.id);
        keys.add(key);
        waiting += agent.permissions;
        if (!finished(agent)) open++;
        let row = buttons.get(key);
        if (!row) {
          row = action(list, "agentRow", "", "", () => {
            if (list.popover) list.hidePopover();
            openPane(row.target);
          });
          node(row, "i");
          node(row, "bdi");
          node(row, "small");
          buttons.set(key, row);
        }
        row.target = target;
        const group = finished(agent) ? past : list;
        if (row.parentNode !== group || row.previousElementSibling === past)
          group.insertBefore(row, group === list ? past : null);
        const status = host.online ? stateLabel(agent) : tr("暂时不可用");
        const name = displayName(host, agent.id);
        row.title = [name, agent.profile, hostLabel, agent.cwd, status].join(" · ");
        row.hidden = !!q && ![row.title, workspaceOf(target)?.name, window.ade?.find(target)?.title]
          .some((value) => value?.toLowerCase().includes(q));
        row.dataset.state = !host.online ? "offline" :
          agent.state === "idle" && agent.delegated_to ? "running" : agent.state;
        row.querySelector("bdi").textContent = name;
        const detail = row.dataset.state === "running" && agent.plan_total
          ? status + " · " + agent.plan_done + "/" + agent.plan_total
          : row.dataset.state === "idle" && !agent.reports && !agent.review_issues
          ? (hosts.size > 1 ? hostLabel : agent.cwd.split("/").pop() || "/")
          : status;
        row.querySelector("small").textContent = detail;
        if (finished(agent) && !row.hidden) history++;
      }
    }
    for (const [key, row] of buttons)
      if (!keys.has(key)) {
        row.remove();
        buttons.delete(key);
      }
    caption.textContent = tr("智能体");
    badge.textContent = waiting ? waiting + " · " + tr("待授权") : open || "";
    badge.classList.toggle("waiting", !!waiting);
    title(add, "新建 Agent");
    add.disabled = ![...hosts.values()].some((host) => host.online);
    if (hosts.size && !open && add.disabled) {
      const pending = [...hosts.values()].some((host) => host.online === undefined);
      badge.textContent = tr(pending ? "加载中…" : "暂时不可用");
    }
    past.hidden = !history;
    historyLabel.textContent = tr("已结束的对话") + " · " + history;
    highlight();
  }

  function peer(parent, host, id, name) {
    const other = host.rows.get(id);
    if (!other) return node(parent, "bdi", "", displayName(host, id, name) || tr("Agent 已不可用"));
    const button = action(parent, "agentPeer", "", "chip", () =>
      visitPane(destination(host, other)),
    );
    node(button, "bdi", "", displayName(host, id));
    button.title = [displayHost(host.id), other.profile, other.cwd].join(" · ");
    return button;
  }

  function childLabel(parent, child, instructions = false) {
    const label = node(parent, "span", "agentChild", tr("子 Agent"));
    if (child.title) node(label, "bdi", "", child.title);
    if (instructions) node(label, "span", "", tr("子任务指令"));
    return [tr("子 Agent"), child.title, instructions && tr("子任务指令")].filter(Boolean).join(" · ");
  }

  // Keep selected text and open tool details when the last answer grows.
  // Model text is never HTML. Only fixed review locations can become local
  // actions, checked against Git on the author's original host.
  function transcript(container, host, panel, respond, draft) {
    const scroller = node(container, "div", "agentScroll");
    const feed = node(scroller, "div", "agentTranscript");
    feed.role = "region";
    scroller.tabIndex = 0;
    const latest = action(container, "agentLatest", "", "down", () => {
      scroller.scrollTop = scroller.scrollHeight;
    });
    const following = () =>
      scroller.scrollHeight - scroller.clientHeight - scroller.scrollTop < 28;
    scroller.onscroll = () => (latest.hidden = following());
    latest.hidden = true;
    // A permission card, soft keyboard or growing composer changes how much
    // history fits. Follow the end only if the reader was already there.
    const scroll = () => {
      if (latest.hidden) scroller.scrollTop = scroller.scrollHeight;
      latest.hidden = following();
    };
    const resize = new ResizeObserver(scroll);
    resize.observe(scroller);
    function reportActions(row, m, body) {
      row.tabIndex = -1;
      if (m.id && m.detail) {
        const task = node(row, "details", "agentOriginal");
        node(task, "summary", "", tr("原始任务"));
        node(task, "div", "", m.detail);
      }
      const scope = adeModel.validResource("changes", m.cwd) && node(row, "bdi", "agentScope");
      const buttons = node(row, "div", "agentReportActions");
      const review = agentFixedReview.report(row, buttons, m, host, panel);
      if (body && review && m.id && machine(host.id)?.files) {
        row.message.dispose = reportLocations.bind(body, review, host, panel, m, draft);
        if (host.capabilities.review_followup)
          action(buttons, "agentUpdates", "查看后续变更…", "", () => send("review_changes"));
      }
      if (scope) scope.textContent = [review && tr("评审工作树"), displayHost(host.id), m.cwd]
        .filter(Boolean).join(" · ");
      if (scope && machine(host.id)?.files) {
        const label = review ? "查看评审工作树" : "查看工作树";
        const open = action(buttons, "agentChanges", label, "branch", () => {
          if (!row.isConnected) return;
          const worker = adeModel.agentTarget(host.id, m.peer, m.peer_name);
          const launch = taskStore.checkout(worker, m.cwd);
          openResource(panel, "changes", m.cwd, host.id, review?.head || launch?.base);
        });
        open.title = tr("显示此工作树当前的所有变更，可能包含其他人的工作。");
      }
      const send = (action) => {
        if (!row.isConnected) return;
        row.focus({ preventScroll: true });
        respond(action, m.id);
      };
      if (m.kind === "report_issue" && m.status === "unread") {
        row.dataset.pending = "true";
        if (host.capabilities.review_issues)
          action(buttons, "agentAcknowledge", "标记已读", "check", () =>
            send("acknowledge_review"));
      }
      if (!agentReports.eligible(m)) return;
      if (m.status === "received") {
        row.dataset.pending = "true";
        action(buttons, "agentReview", "标记已审阅", "check", () =>
          send("review_report"));
      }
      action(buttons, "agentSummarize", "新一轮汇总", "", () =>
        send("summarize"));
      action(buttons, "agentQuote", "引用到其他对话…", "", () => {
        if (body.isConnected) respond("quote", m.id, body);
      });
    }
    function showReport(id) {
      const row = id ? [...feed.children].find((el) => el.message?.report === id) :
        feed.querySelector("[data-kind=report_issue][data-pending=true]") ||
        feed.querySelector("[data-pending=true]");
      if (id && !row) return undoNotice(tr("原报告已不可用"), null, 4000);
      if (!row) return;
      row.focus({ preventScroll: true });
      row.scrollIntoView({ block: "start" });
      latest.hidden = following();
    }
    function render(detail, canReview, canSummarize) {
      const language = document.documentElement.lang;
      feed.setAttribute("aria-label", tr("对话记录"));
      title(latest, "最新消息");
      const messages = detail?.messages || [];
      feed.dataset.earlier = detail?.truncated ? tr("早期内容已省略") : "";
      for (const [i, m] of messages.entries()) {
        let row = feed.children[i];
        const old = row?.message;
        if (old?.source === m && old.language === language && !m.peer && !m.review)
          continue;
        const stamp = JSON.stringify([
          language, m.kind, m.id, m.peer, m.peer_name, m.cwd, m.status, m.reason, m.review,
          m.peer && displayName(host, m.peer), m.child?.title, m.review && !!host.capabilities.review_followup,
        ]);
        if (old?.stamp === stamp && old.detail === m.detail) {
          if (old.text === m.text) continue;
          if (["user", "agent"].includes(m.kind)) {
            if (m.text.startsWith(old.text))
              row.lastChild.appendData(m.text.slice(old.text.length));
            else row.lastChild.data = m.text;
            old.source = m;
            old.text = m.text;
            continue;
          }
        }
        if (!row) row = node(feed, "div");
        const expanded = row.querySelector("details")?.open;
        old?.dispose?.();
        row.replaceChildren();
        delete row.dataset.pending;
        if (m.kind !== "report") row.removeAttribute("tabindex");
        row.message = { source: m, language, stamp, text: m.text, detail: m.detail };
        if (m.kind === "report") row.message.report = m.id;
        row.dataset.kind = m.kind;
        row.role = "group";
        row.toggleAttribute("data-child", !!m.child);
        if (m.child) {
          row.setAttribute("aria-label", childLabel(row, m.child, m.kind === "user"));
        } else if (m.kind === "user" || m.kind === "agent")
          row.setAttribute("aria-label", tr(m.kind === "user" ? "我的消息" : "Agent 回复"));
        else row.removeAttribute("aria-label");
        if (m.kind === "status") {
          row.textContent = tr(messageStates[m.text] || m.text);
        } else if (m.kind === "tool" || m.kind === "permission") {
          const info = m.detail && node(row, "details");
          if (info) info.open = !!expanded;
          const summary = info ? node(info, "summary") : node(row, "div", "agentTool");
          if (m.kind === "permission") icon(summary, "lock");
          else if (!info) icon(summary, "bolt");
          node(summary, "bdi", "", m.text);
          node(summary, "small", "", tr(messageStates[m.status] || ""));
          if (info) node(info, "pre", "", m.detail);
        } else if (m.kind === "report_issue") {
          const head = node(row, "div", "agentTransfer");
          node(head, "span", "", tr("评审未完成"));
          peer(head, host, m.peer, m.peer_name);
          if (m.status === "read") node(head, "small", "", tr("已读"));
          node(row, "div", "", agentReports.issue(m.reason));
          reportActions(row, m);
        } else if (m.kind === "delegate" || m.kind === "report") {
          const head = node(row, "div", "agentTransfer");
          node(head, "span", "", tr(m.kind === "report" ? "协作回报"
            : m.status ? "已委派" : "任务来自"));
          peer(head, host, m.peer, m.peer_name);
          node(head, "small", "", tr(messageStates[m.status] || ""));
          const body = node(row, "div", m.kind === "report" ? "agentReportBody" : "", m.text);
          if (m.kind === "report") reportActions(row, m, body);
        } else row.append(document.createTextNode(m.text));
      }
      while (feed.childElementCount > messages.length) {
        feed.lastChild.message.dispose?.();
        feed.lastChild.remove();
      }
      for (const button of feed.querySelectorAll(".agentReview, .agentQuote, .agentAcknowledge, .agentUpdates"))
        button.disabled = !canReview;
      const eligible = messages.filter(agentReports.eligible);
      const label = tr(agentReports.chooserLabel(host, eligible));
      for (const button of feed.querySelectorAll(".agentSummarize")) {
        button.disabled = !canSummarize;
        if (button.textContent !== label) {
          // Enter on a report picker must never become a paid turn after a refresh.
          if (button === document.activeElement)
            button.closest("[data-kind=report]").focus({ preventScroll: true });
          button.textContent = label;
        }
        button.title = !canSummarize && host.rows.get(panel.target?.block_id)?.manual_pending
          ? tr("请先等待当前协作结束，或打开协作对象停止其本轮。") : "";
      }
      scroll();
    }
    return { render, showReport, scroller, dispose() {
      for (const row of feed.children) row.message.dispose?.();
      resize.disconnect();
    } };
  }

  // Use the review order here, independent of JSON key order on the wire.
  const inputNames = {
    path: "文件路径", filePath: "文件路径", file_path: "文件路径",
    cwd: "工作目录", command: "命令行", args: "参数列表",
    text: "文本内容", content: "文本内容",
    oldText: "替换前", newText: "替换后",
    old_string: "替换前", new_string: "替换后",
  };

  function proposal(card, detail) {
    // Only translate complete, familiar inputs. Keep every unknown field
    // visible, including when an adapter supplies several kinds of context.
    let input;
    try {
      const data = JSON.parse(detail);
      if (Object.keys(data).length === 1) {
        if (data.rawInput) input = data.rawInput;
        else if (Array.isArray(data.content) && data.content.length === 1 &&
            data.content[0]?.type === "diff") {
          const { type, ...diff } = data.content[0];
          input = diff;
        }
      }
    } catch {
      // Partial proposals are displayed verbatim and cannot be approved.
    }
    const keys = Object.keys(input || {});
    if (!keys.length || keys.some((key) => !Object.hasOwn(inputNames, key)))
      return node(card, "pre", "", detail);
    const fields = node(card, "dl");
    for (const key of Object.keys(inputNames)) {
      if (!Object.hasOwn(input, key)) continue;
      const value = input[key];
      node(fields, "dt", "", tr(inputNames[key])).title = key;
      node(fields, "dd", "", typeof value === "string" && value.trim()
        ? value : JSON.stringify(value));
    }
    const raw = node(card, "details");
    node(raw, "summary", "", tr("查看原始参数"));
    node(raw, "pre", "", detail);
  }

  function permissionCards(box, permission, scope, reply) {
    const card = node(box, "div", "agentRequest");
    card.permission = permission.id;
    const heading = node(card, "strong", "", tr("请核对本次操作"));
    icon(heading, "lock");
    if (permission.child) childLabel(card, permission.child);
    // The pane path can be ellipsized on phones. Keep the full base path
    // beside the action when a tool proposes a relative file operation.
    node(card, "bdi", "agentScope", scope);
    node(card, "bdi", "", permission.title);
    if (permission.detail) proposal(card, permission.detail);
    const options = permission.options.filter((o) =>
      ["allow_once", "reject_once"].includes(o.kind),
    );
    if (!options.some((o) => o.kind === "allow_once"))
      node(card, "p", "", tr("操作详情不完整，或程序未提供单次授权。"));
    const buttons = node(card, "div");
    if (!options.some((o) => o.kind === "reject_once"))
      action(buttons, "", "取消", "", () => reply(permission, null, false, "取消"));
    for (const option of options) {
      const allow = option.kind === "allow_once";
      const button = action(
        buttons, allow ? "primary" : "",
        allow ? "允许一次" : "拒绝", "",
        () => reply(permission, option.id, allow && !!permission.child, allow ? "允许一次" : "拒绝"),
      );
      if (option.name && options.filter((o) => o.kind === option.kind).length > 1)
        node(button, "bdi", "", option.name);
    }
  }

  function forget(target) {
    const matches = (other) => adeModel.samePane(target, other);
    drafts.delete(adeModel.paneKey(target));
    recent = recent.filter((t) => !matches(t));
    drawRecent();
    assignSession(unassigned, target);
    // Reset before closing so the global Undo command cannot reopen deleted
    // history. A delayed response may now refer to a background tab.
    for (const pane of panels) {
      if (!matches(pane.target)) continue;
      pane.reset();
      closePane(pane);
      break;
    }
    updateBackgroundTabs(matches);
  }

  // A permission dialog and the full conversation share a single submission
  // lock and receipt history, including when one of the views goes away.
  function subscribe(host, target, view) {
    const id = view.id;
    const key = adeModel.paneKey(target);
    const draft = drafts.get(key) || { text: "", mode: "prompt" };
    drafts.set(key, draft);
    const valid = () => !host.lifetime.signal.aborted && host.views.has(view);
    const detach = agentStore.subscribe(host, view);
    function unsubscribe() {
      detach();
      if (!draft.text && !draft.error && !draft.pending && !draft.deliveries?.length &&
          ![...host.views].some((other) => other.id === id) && drafts.get(key) === draft)
        drafts.delete(key);
    }
    function refresh() {
      if (!host.lifetime.signal.aborted)
        for (const other of host.views)
          if (other.id === id) other.render();
    }

    async function submit(action, extra, decision) {
      if (!valid() || draft.pending || !host.online) return;
      const attempt = agentDelivery.record(host, id, action, extra, decision);
      if (attempt && agentDelivery.blocked(draft, extra.permission)) return;
      const mode = draft.mode, recipient = draft.peer;
      const delivery = action === "summarize_checked" ? reviewNotes.sending(target, extra) : null;
      draft.pending = action;
      draft.error = "";
      refresh();
      try {
        await agentStore.post(host, { action, id, ...extra });
        delivery?.();
        if (["prompt", "delegate", "request_report"].includes(action) &&
            draft.text === extra.text && draft.mode === mode && draft.peer === recipient)
          agentDelivery.clearDraft(draft);
        if (action === "remove" && !host.lifetime.signal.aborted) forget(target);
        return true;
      } catch (reason) {
        delivery?.(reason);
        if (attempt && reason.message === "unconfirmed") {
          agentDelivery.hold(draft, attempt, reason.receipt);
          return;
        }
        draft.error = reason.message === "review_limit"
          ? tr("已有 6 份报告待审或在途，请先审阅。")
          : reason.message === "reports_too_large"
            ? tr("原始任务与报告合计不能超过 64 KiB，请减少选择。")
            : failure(reason.message);
      } finally {
        draft.pending = null;
        refresh();
      }
    }

    const reply = ({ id: permission, title }, option, child, label) =>
      submit("reply", { permission, option, ...(child && { child }) }, { title, label });
    return { draft, valid, submit, reply, unsubscribe };
  }

  function permissionButton(parent, target, compact = false) {
    const host = hosts.get(target.host);
    if (host?.rows.get(target.block_id)?.permissions !== 1) return;
    const button = action(parent, compact ? "attentionPeek permissionPeek" : "desktop permissionPeek",
      compact ? "" : "核对授权", "lock", () => {
        if (!small.matches && button.isConnected && !host.lifetime.signal.aborted)
          agentPermission(host, target, subscribe, permissionCards);
      });
    button.setAttribute("aria-haspopup", "dialog");
    // Let the browser restore the field and selection that preceded the
    // pointer click. Keyboard users return to the button if it still exists.
    button.onmousedown = (event) => event.preventDefault();
  }

  function mount(panel, target) {
    const host = hosts.get(target.host);
    if (!host) return;
    const id = target.block_id;
    const view = {
      id, render,
      showReport(report) {
        if (view.detail) return conversation.showReport(report);
        // A stopped lead has no composer. Anchor focus in this pane while
        // loading and relinquish it if the reader moves on before the reply.
        revealReport = { report };
        conversation.scroller.focus({ preventScroll: true });
      },
    };
    const { draft, valid, submit, reply, unsubscribe } = subscribe(host, target, view);
    panel.root.classList.add("agentPane");
    const root = node(panel.root, "div", "agentChat");
    const top = node(root, "div", "agentMeta");
    const state = node(top, "strong");
    state.role = "status";
    const location = node(top, "bdi");
    const end = action(top, "agentEnd", "", "", endSession);
    const plan = agentPlan(root, childLabel);
    const history = node(root, "div", "agentHistoryView");
    const conversation = transcript(history, host, panel, reportAction, draft);
    const welcome = node(history, "div", "agentWelcome");
    icon(welcome, "chip");
    const greeting = node(welcome, "strong");
    const hint = node(welcome, "span");
    const activity = node(root, "div", "agentActivity");
    const jump = action(root, "agentReportJump", "", "up", () => conversation.showReport());
    const error = node(root, "output", "agentError");
    error.role = "alert";
    const renderDelivery = agentDelivery.mount(root, draft, host, id, (confirmed, focus) => {
      if (!valid() || page !== "panes" || active !== panel || !form.hidden) return;
      if (focus && !composer.hidden) input.focus({ preventScroll: true });
      if (confirmed) undoNotice(tr("主机已受理原请求"), null, 3500);
    });
    const permissions = node(root, "div", "agentPermissions");
    const composer = node(root, "form", "agentComposer");
    const origin = action(composer, "quoteSource", "", "", reviewQuote);
    const effect = node(composer, "small", "agentEffect");
    const input = node(composer, "textarea", "agentInput");
    input.rows = 2;
    input.spellcheck = false;
    input.autocomplete = "off";
    input.value = draft.text;
    // A conversation can be unmounted while handling another pane. A
    // quotation added in the meantime should leave the caret at the end.
    if (draft.caret && draft.caret.text === draft.text) {
      const { start, end, direction } = draft.caret;
      input.setSelectionRange(start, end, direction);
    }
    delete draft.caret;
    const controls = node(composer, "div", "agentControls");
    const mode = node(controls, "select", "agentMode");
    const choose = node(controls, "select", "agentChoose");
    const addPeer = action(controls, "agentAddPeer", "", "plus", () => {
      create(host.id, host.rows.get(id)?.cwd, (started) => {
        if (!valid()) return;
        agentDelivery.edit(draft);
        draft.peer = started.id;
        draft.peerTurn = 0;
        draft.starting = true;
        choose.stamp = "";
        renderControls();
        if (!small.matches) input.focus();
      });
    });
    const stop = action(controls, "agentStop", "", "", stopTurn);
    const send = node(controls, "button", "agentSend primary");
    icon(send, "up");
    const sending = node(send, "span");
    let revealReport = false, picker;
    function taskChanged() {
      if (!draft.quote) return;
      renderControls();
      if (picker?.dialog.open) picker.update();
    }
    window.addEventListener("ade-tasks-changed", taskChanged);

    function canSummarize(lead) {
      return host.online && host.capabilities.report_review && !draft.pending &&
        lead?.state === "idle" && !lead.from && !lead.delegated_to && !lead.grant_to;
    }

    function reportAction(action, report, body) {
      const lead = host.rows.get(id);
      if (!lead || !valid() || active !== panel || panel.target !== target || picker?.dialog.open) return;
      const turn = lead.turn;
      if (action === "acknowledge_review") {
        if (host.capabilities.review_issues && view.detail?.messages.some((m) =>
            m.kind === "report_issue" && m.id === report && m.status === "unread"))
          return submit(action, { report, turn });
        return;
      }
      const generation = panel.generation;
      const here = () => valid() && page === "panes" && active === panel &&
        form.hidden && panel.target === target && panel.generation === generation && host.online &&
        host.rows.get(id)?.turn === turn && !draft.pending;
      if (action === "review_changes") {
        // A summarized report still identifies its original commits.
        const source = () => view.detail?.messages.find((m) =>
          m.kind === "report" && m.id === report && m.review?.source === lead.cwd);
        const selected = source();
        const current = () => here() && host.capabilities.review_followup && !!source();
        if (!selected || !current()) return;
        picker = agentReviewUpdates.open(host, panel, lead, selected, current, (scope) => {
          if (!current()) return;
          if (agentDelivery.blocked(draft))
            return undoNotice(tr("请先核对上一次发送"), null, 3500);
          picker = agentFixedReview.open(host, target, lead, scope.base, "", current,
            (requests) => dispatchReview(requests), scope);
        });
        return;
      }
      const reports = view.detail?.messages.filter(agentReports.eligible) || [];
      const selected = reports.find((m) => m.id === report);
      if (!selected) return;
      if (action === "review_report") return submit(action, { report, turn });
      if (action === "quote") {
        picker = agentHandoff.open(target, selected, drafts, body, () =>
          here() && view.detail?.messages.some((m) =>
            m.id === report && m.text === selected.text && agentReports.eligible(m)));
      } else {
        if (!canSummarize(lead)) return;
        if (!agentReports.needsPicker(host, reports))
          return submit("summarize", { report, turn });
        const current = (ids) => here() && host.capabilities.parallel_reports &&
          canSummarize(host.rows.get(id)) &&
          ids.every((key) => view.detail?.messages.some((m) =>
            m.id === key && agentReports.eligible(m)));
        picker = agentReports.choose(host, lead, reports, report, current, (ids, result) =>
          result ? submit("summarize_checked", { reports: ids, turn, ...result })
          : ids.length === 1
            ? submit("summarize", { report: ids[0], turn })
            : submit("summarize_reports", { reports: ids, turn }));
      }
      picker.dialog.addEventListener("close", (event) => {
        if (event.currentTarget === picker?.dialog) picker = null;
      });
    }

    function loadChoices() {
      const supportsReports = host.capabilities.report_review;
      mode.replaceChildren(
        new Option(tr("发消息"), "prompt"),
        new Option(tr(supportsReports ? "委派并汇总" : "委派"), "delegate"),
        new Option(tr("允许委派一次"), "grant"),
      );
      // Never convert a saved report-only draft into a paid follow-up
      // when reconnecting to an older host.
      if (supportsReports || draft.mode === "request_report")
        mode.add(new Option(tr("仅收报告"), "request_report"));
      if (host.capabilities.fixed_review || draft.mode === "fixed_review")
        mode.add(new Option(tr("评审已提交变更…"), "fixed_review"));
      mode.value = draft.mode;
      title(mode, "发送方式");
      title(choose, "协作对象");
      title(addPeer, "新建协作对象");
      title(stop, "停止本轮");
      title(input, "输入消息");
    }

    function collaborators() {
      const peers = [...host.rows.values()].filter((a) =>
        a.id !== id && a.state === "idle" && !a.from && !a.delegated_to && !a.grant_to,
      );
      const options = peers.map((a) => [a.id, displayName(host, a.id) + " · " + a.cwd, a.profile]);
      const stamp = JSON.stringify([document.documentElement.lang, options]);
      if (choose.stamp === stamp) return;
      choose.stamp = stamp;
      choose.replaceChildren(new Option(tr("选择空闲的 Agent"), ""));
      for (const [key, label, profile] of options) {
        const option = new Option(label, key);
        option.title = profile;
        choose.add(option);
      }
      if (draft.peer) choose.value = draft.peer;
    }

    function render() {
      const agent = host.rows.get(id);
      const online = host.online;
      const done = agent && finished(agent);
      const live = online && !!agent && !done;
      const options = [document.documentElement.lang, !!host.capabilities.report_review,
        !!host.capabilities.fixed_review].join("/");
      if (mode.stamp !== options) {
        mode.stamp = options;
        loadChoices();
      }
      const label = deniedHosts.has(host.id) ? tr("ADE 主机拒绝了连接凭证")
        : !online || (!agent && view.detail === undefined)
        ? tr(host.online === false ? "主机连接中断，正在重试" : "加载中…")
        : agent?.state === "waiting" ? tr("等待授权")
          : agent ? stateLabel(agent) : tr("上次对话已被移除");
      if (state.textContent !== label) state.textContent = label;
      top.dataset.state = online ? agent?.state || "" : "offline";
      const path = agent ? displayName(host, id, agent.profile) + " · " + agent.cwd : "";
      location.title = location.textContent = path;
      end.hidden = !agent;
      end.disabled = !online || !!draft.pending;
      end.textContent = tr(done ? "删除对话" : "结束 Agent");
      plan(view.detail, agent);
      welcome.hidden = !live || !view.detail || !!view.detail.messages.length;
      if (!welcome.hidden) {
        greeting.textContent = displayName(host, id);
        hint.textContent = tr("发送消息，或把任务交给同一主机上的其他 Agent。");
      }
      if (agentReports.activity(activity, host, agent, peer, stateLabel)) {
        activity.stamp = null;
      } else {
        const id = agent?.from || agent?.delegated_to || agent?.grant_to;
        const role = id && tr(agent.from ? "任务来自" : agent.delegated_to ? "已交给" : "本轮可委派给");
        const other = host.rows.get(id);
        const stamp = JSON.stringify([
          role, id, displayHost(host.id), displayName(host, id), other?.profile, other?.cwd,
        ]);
        if (activity.stamp !== stamp) {
          activity.stamp = stamp;
          activity.replaceChildren();
          if (id) {
            node(activity, "span", "", role);
            peer(activity, host, id);
          }
        }
      }
      jump.hidden = !agent?.reports && !agent?.review_issues;
      if (!jump.hidden) {
        const label = agent.review_issues ? tr("评审未完成") + " · " + agent.review_issues
          : tr("报告待审") + " · " + agent.reports;
        if (jump.textContent !== label) {
          jump.textContent = label;
          icon(jump, "up");
        }
      }
      const requests = view.detail?.permissions || [];
      const scope = agent && displayName(host, id, displayHost(host.id) + " · " + agent.cwd);
      const stamp = JSON.stringify([document.documentElement.lang, scope, requests]);
      if (permissions.stamp !== stamp) {
        permissions.stamp = stamp;
        permissions.replaceChildren();
        for (const req of requests) permissionCards(permissions, req, scope, reply);
      }
      renderDelivery();
      for (const card of permissions.children)
        for (const button of card.querySelectorAll("button"))
          button.disabled = !live || !!draft.pending || !!agentDelivery.blocked(draft, card.permission);
      // A different device can end the agent while a draft is still being
      // written. Leave that text available to copy.
      const editable = !composer.hidden && !input.readOnly;
      // A newly opened pane can precede its first host snapshot. Keep the
      // read-only input focusable now, without stealing focus when it arrives.
      composer.hidden = !draft.text && (!!done || (!agent && online && view.detail !== undefined));
      renderControls();
      if (active === panel && editable !== (!composer.hidden && !input.readOnly))
        window.updateReviewPermission?.();
      const canReview = online && !!agent && !!host.capabilities.report_review && !draft.pending;
      conversation.render(view.detail, canReview, canSummarize(agent));
      if (picker?.dialog.open) picker.update();
      if (revealReport && view.detail) {
        const { report } = revealReport;
        revealReport = false;
        if (active === panel && page === "panes" && conversation.scroller === document.activeElement)
          conversation.showReport(report);
      }
    }

    function renderControls() {
      const agent = host.rows.get(id);
      const live = host.online && !!agent && !finished(agent);
      const working = agent?.state === "running" || agent?.state === "waiting";
      const available = agent?.state === "idle";
      const modeFree = !agent?.grant_to && !agent?.delegated_to && !agent?.from;
      const parallel = host.capabilities.parallel_reports;
      const limited = parallel && agentReports.limit(agent);
      const canRequest = host.capabilities.report_review && !limited &&
        (modeFree || (parallel && agent?.manual_pending > 0));
      const fixed = draft.mode === "fixed_review";
      const base = fixed && taskStore.checkout(target, agent?.cwd)?.base;
      const manual = draft.mode === "request_report" || fixed;
      const direct = draft.mode === "delegate" || manual;
      const sharing = draft.mode !== "prompt";
      const problem = draft.error || (agent?.error ? failure(agent.error) : "");
      if (error.textContent !== problem) error.textContent = problem;
      if (input.value !== draft.text) input.value = draft.text;
      if (mode.value !== draft.mode) mode.value = draft.mode;
      quotedDraft.render(origin, draft, host, target);
      input.readOnly = !!draft.pending || (host.online && !live) || (!agent && view.detail === null);
      input.placeholder = tr(direct ? "描述要委派的工作" : "输入消息");
      if (!small.matches) input.title = tr(fixed ? "选择评审者" : "按 Enter 发送，Shift+Enter 换行");
      effect.hidden = !sharing;
      choose.hidden = addPeer.hidden = !sharing || fixed;
      if (fixed) {
        effect.textContent = tr(limited || (base
          ? "选择至多 3 位评审者，确认范围和消息后再发送。"
          : "请从任务的独立工作树启动 Agent，再评审已提交的变更。"));
      } else if (sharing) {
        collaborators();
        if (!draft.peer) choose.value = "";
        if (manual && limited) effect.textContent = tr(limited);
        else if (manual)
          agentReports.describe(effect, host, agent, host.rows.get(choose.value));
        else effect.textContent = tr(direct
          ? "将任务直接交给对方。结果会自动发回并继续此对话。"
          : "本轮允许当前 Agent 向对方委派一次。结果会自动发回并继续此对话。");
      }
      const other = host.rows.get(draft.peer);
      if (other && other.state !== "starting") draft.starting = false;
      if (draft.peer && (!choose.value || other?.turn !== draft.peerTurn)) {
        choose.value = "";
        effect.textContent = other?.error ? failure(other.error) :
          tr(draft.starting ? "启动中" : "协作对象已变化，请重新选择");
      }
      mode.disabled = choose.disabled = addPeer.disabled = !live || !!draft.pending;
      for (const option of mode.options) {
        const report = option.value === "request_report" || option.value === "fixed_review";
        option.disabled = report ? !canRequest || (option.value === "fixed_review" && !host.capabilities.fixed_review)
          : option.value !== "prompt" && !modeFree;
        option.title = report && limited ? tr(limited) : "";
      }
      stop.hidden = !working;
      stop.disabled = !live || !!draft.pending;
      stop.textContent = tr("停止本轮");
      const blocked = agentDelivery.blocked(draft);
      // A transcript update can beat the receipt or come from another
      // browser. Keep this local progress indication with the locked draft.
      const posting = ["prompt", "delegate", "request_report", "request_review"].includes(draft.pending);
      send.setAttribute("aria-busy", String(posting));
      sending.hidden = !posting;
      if (posting) sending.textContent = tr("发送中");
      title(send, posting ? "发送中" : blocked ? "请先核对上一次发送" :
        fixed ? "选择评审者" : manual ? "仅收报告" : direct ? "委派" : "发送消息");
      send.disabled = !live || !!draft.pending || !!blocked || !draft.text.trim()
        || (sharing && (!(manual ? canRequest : modeFree) ||
            (fixed ? !base || !host.capabilities.fixed_review : !choose.value)))
        || (!available && !(direct && agent?.state === "running"));
    }

    function reviewCommits(text) {
      const lead = host.rows.get(id);
      const base = taskStore.checkout(target, lead?.cwd)?.base;
      if (!base || picker?.dialog.open) return;
      const current = () => valid() && active === panel && panel.target === target &&
        page === "panes" && form.hidden && host.online && !draft.pending &&
        draft.text === text && draft.mode === "fixed_review" &&
        taskStore.checkout(target, lead.cwd)?.base === base;
      picker = agentFixedReview.open(host, target, lead, base, text, current,
        (requests) => dispatchReview(requests, text));
    }

    async function dispatchReview(requests, composerText) {
      draft.pending = "request_review";
      draft.error = "";
      render();
      try {
        const result = await agentFixedReview.dispatch(host, requests, draft);
        if (!result.complete) draft.error = result.notice;
        else if (composerText !== undefined && draft.text === composerText && draft.mode === "fixed_review")
          agentDelivery.clearDraft(draft);
        return result;
      } finally {
        draft.pending = null;
        if (!host.lifetime.signal.aborted)
          for (const pane of host.views)
            if (pane.id === id) pane.render();
      }
    }

    async function stopTurn() {
      const agent = host.rows.get(id);
      if (!agent) return;
      if (agent.delegated_to && !(await askConfirm(stop, {
        title: tr("停止本轮") + " · " + displayName(host, id), accept: tr("停止本轮"),
        detail: tr(agent.manual_pending
          ? "协作对象会继续工作，但不再回报。已收到的报告会保留。"
          : "协作对象将继续工作，结果不再自动发送。"),
      }))) return;
      await submit("cancel", { turn: agent.turn });
    }
    async function endSession() {
      const agent = host.rows.get(id);
      if (!agent) return;
      const remove = finished(agent);
      const accept = tr(remove ? "删除对话" : "结束 Agent");
      const detail = [
        displayHost(host.id), agent.cwd,
        tr(remove ? "从所有设备永久删除此对话。" : "结束这个进程，保留对话记录。"),
        agent.delegated_to && tr(agent.manual_pending
          ? "协作对象会继续工作，但不再回报。已收到的报告会保留。"
          : "协作对象将继续工作，结果不再自动发送。"),
      ].filter(Boolean).join(" · ");
      if (await askConfirm(end, { title: accept + " · " + displayName(host, id), detail, accept, danger: true }))
        await submit(remove ? "remove" : "end", { turn: agent.turn });
    }
    mode.onchange = () => {
      agentDelivery.edit(draft);
      draft.mode = mode.value;
      draft.peer = null;
      choose.value = "";
      renderControls();
    };
    choose.onchange = () => {
      agentDelivery.edit(draft);
      draft.peer = choose.value;
      draft.starting = false;
      draft.peerTurn = host.rows.get(draft.peer)?.turn;
      renderControls();
    };
    input.oninput = () => {
      agentDelivery.edit(draft);
      draft.text = input.value;
      if (!draft.text) delete draft.quote;
      draft.error = "";
      renderControls();
    };
    input.onkeydown = (e) => {
      if (e.key !== "Enter" || e.isComposing || e.keyCode === 229 || e.shiftKey || e.altKey)
        return;
      if (small.matches && !e.ctrlKey && !e.metaKey) return;
      e.preventDefault();
      if (!e.repeat && !send.disabled) composer.requestSubmit();
    };
    function canSend() {
      return !send.disabled && valid() && page === "panes" && form.hidden &&
        active === panel && panel.target === target && host.online &&
        input.value === draft.text && new TextEncoder().encode(draft.text).length <= 32768;
    }
    function reviewQuote() {
      if (!draft.quote || picker?.dialog.open) return;
      picker = quotedDraft.open(draft, host, target, mode.selectedOptions[0]?.text,
        effect.hidden ? "" : effect.textContent, canSend, deliver);
    }
    composer.onsubmit = (e) => {
      e.preventDefault();
      if (send.disabled || picker?.dialog.open) return;
      if (new TextEncoder().encode(input.value).length > 32768) {
        draft.error = tr("请缩短消息，最多 32 KiB");
        return render();
      }
      if (!canSend()) return;
      if (draft.mode === "fixed_review") return reviewCommits(draft.text);
      if (draft.quote && quotedDraft.reason(draft, host, target)) return reviewQuote();
      deliver();
    };
    function deliver() {
      const turn = host.rows.get(id).turn;
      const peerId = draft.mode !== "prompt" && draft.peer;
      return submit(draft.mode === "grant" ? "prompt" : draft.mode, {
        text: draft.text, turn, ...(peerId && { target: peerId, target_turn: draft.peerTurn }),
      });
    }
    render();
    return () => {
      window.removeEventListener("ade-tasks-changed", taskChanged);
      if (input.value && input.value === draft.text) {
        draft.caret = {
          text: draft.text, start: input.selectionStart, end: input.selectionEnd,
          direction: input.selectionDirection,
        };
      }
      picker?.close();
      unsubscribe();
      conversation.dispose();
      root.remove();
      panel.root.classList.remove("agentPane");
    };
  }

  // The grouped workspace list reads visibility from the source rows.
  $("#search").addEventListener("input", renderList, true);
  window.addEventListener("portico-language", () => {
    for (const host of hosts.values()) host.update();
  });
  return {
    hasDraft(target) {
      const draft = adeModel.isAgent(target) && drafts.get(adeModel.paneKey(target));
      return !!(draft?.text || draft?.deliveries?.length);
    },
    info(target) {
      if (!adeModel.isAgent(target)) return null;
      const host = hosts.get(target.host);
      const row = host?.rows.get(target.block_id);
      if (!row) return null;
      const name = displayName(host, row.id);
      const unconfirmed = drafts.get(adeModel.paneKey(target))?.deliveries?.length || 0;
      return name === row.name && !unconfirmed ? row : { ...row, name, unconfirmed };
    },
    targets() {
      return [...hosts.values()].flatMap((host) =>
        [...host.rows.values()].map((agent) => destination(host, agent)));
    },
    watch: () => agentStore.watch(renderList),
    openTask(target, saved) {
      // Only the initiating form may prefill a newly launched conversation.
      // Never copy a goal into another client's draft on a task notification.
      const host = hosts.get(target.host);
      const owner = taskStore.find(target);
      if (!adeModel.isAgent(target) || !host?.online || owner?.id !== saved.id ||
          owner.version !== saved.version || !layoutReady || !form.hidden)
        return false;
      const key = adeModel.paneKey(target);
      const fresh = !drafts.has(key) && !host.rows.get(target.block_id)?.turn;
      if (fresh && saved.goal) drafts.set(key, { text: saved.goal, mode: "prompt" });
      visitPane(target);
      if (adeModel.samePane(active?.target, target)) return true;
      if (fresh) drafts.delete(key);
      return false;
    },
    showDelivery(target) {
      visitPane(target);
      if (page === "panes" && adeModel.samePane(active?.target, target))
        active.root.querySelector(".deliveryNotice summary")?.focus();
    },
    showReport(target, report) {
      if (report && !hosts.get(target.host)?.rows.has(target.block_id))
        return undoNotice(tr("原报告已不可用"), null, 4000);
      visitPane(target);
      if (!adeModel.samePane(active?.target, target)) return;
      for (const view of hosts.get(target.host)?.views || [])
        if (view.id === target.block_id) view.showReport?.(report);
    },
    stop() {
      agentStore.stop();
      reviewNotes.clear();
      drafts.clear();
      renderList();
    },
    mount, create, highlight, permissionButton,
  };
})();
