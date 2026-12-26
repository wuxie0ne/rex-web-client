import { isAgent, isTerminal, paneKey, samePane } from "../workspace/target.ts";
import { agentUI } from "./agent-dialog.ts";
import { agentStore } from "./agents-store.ts";
import { agents } from "./agents.ts";
import { form } from "./auth.ts";
import { reviewTaskChanges } from "./changes.ts";
import { checkPeek } from "./check-peek.ts";
import { $, element, icon, localKey } from "./dom.ts";
import { addToDraft, requireDraft } from "./draft-target.ts";
import { countLabel, tr } from "./i18n.ts";
import { displayHost, hostBadge, machine } from "./machines.ts";
import {
  acknowledgeAgentFailure,
  activityDetail,
  activityLabel,
  allActivity,
  workInfo,
} from "./overview.ts";
import { terminalInput } from "./page-input.ts";
import { routeName } from "./session-list.ts";
import { missingAgentDraft, undoNotice } from "./sessions.ts";
import { workspaceOf } from "./tabs.ts";
import { taskChecks } from "./task-checks.ts";
import { taskForm } from "./task-form.ts";
import { taskPanes } from "./task-panes.ts";
import { taskReferences } from "./task-references.ts";
import { taskStore } from "./task-store.ts";
import { downloadCapture } from "./terminal-tools.ts";
import { triage } from "./triage.ts";
import {
  active,
  currentTarget,
  focusPane,
  goBack,
  navigate,
  page,
  panels,
  small,
  visitPane,
} from "./workspace.ts";

let ade;

export function initTasks() {
  // Tasks keep intent separate from the live activity of each linked pane.
  // Untracked interruptions still belong in the inbox.

  const board = $("#taskBoard"),
    list = $("#taskList"),
    detail = $("#taskDetail"),
    filters = [...document.querySelectorAll<HTMLButtonElement>("#taskFilters button")],
    search = $("#taskSearch"),
    strip = $("#taskContext");
  const { find, save } = taskStore;
  const stages = { active: "未完成", review: "待审阅", done: "已完成" };
  const labels = {
    blocked: "需要关注",
    error: "出现错误",
    failed: "验证失败",
    unconfirmed: "验证需核对",
    checking: "验证中",
    review: "待审阅",
    working: "运行中",
    active: "已关联",
    idle: "空闲",
    plan: "未关联",
    offline: "暂时不可用",
    done: "已完成",
    archive: "已归档",
  };
  const operations = {
    starting: "正在启动，关闭窗口后可在任务列表查看进度",
    conflict: "已启动，但此窗格已关联其他任务。请先核对任务和会话列表。",
    stopped: "启动已中止，请核对工作目录",
    worktree: "工作树创建未确认，请检查分支和目录。未启动终端。",
    unknown: "启动结果未确认，请检查会话列表与目录，避免重复启动。",
    directory: "新终端的工作目录未确认，请在输入前核对",
  };
  const order = Object.keys(labels);
  let filter = "all",
    selected,
    preview,
    signature,
    timer,
    origin,
    wake;
  const snoozed = new Map();
  const recovering = new Set();

  function canAddGoal(task) {
    return task?.goal && (isAgent(currentTarget()) || samePane(task.targets[0], currentTarget()));
  }

  // Removing the strip on focus changes resizes every live PTY in a split.
  // Offer navigation only, never a sibling's draft or task actions.
  const peerButtons = new Map();
  function updatePeers(task) {
    const linked =
      task || small.matches ? [] : [...panels].filter((p) => find(p.target));
    for (const [pane, button] of peerButtons) {
      if (linked.includes(pane)) continue;
      button.remove();
      peerButtons.delete(pane);
    }
    for (const pane of linked) {
      const target = pane.target;
      const owner = find(target);
      const title = owner.title + " · " + routeName(target);
      let button = peerButtons.get(pane);
      if (!button) {
        button = element("button", "", strip);
        button.className = "taskPeer";
        peerButtons.set(pane, button);
      }
      if (button.title !== title) {
        button.title = title;
        button.replaceChildren();
        icon(button, isAgent(target) ? "chip" : "terminal");
        element("bdi", title, button);
      }
      button.onclick = () => {
        if (
          !button.isConnected ||
          !panels.has(pane) ||
          pane.target !== target ||
          find(target)?.id !== owner.id ||
          find(currentTarget())
        ) return;
        focusPane(pane);
        pane.focus();
      };
    }
    return linked.length > 0;
  }

  function context() {
    const task = find(currentTarget());
    const peers = updatePeers(task);
    strip.hidden = !task && !peers;
    strip.classList.toggle("showPeers", peers);
    if (!task) {
      if (peers) $("#taskContext span").textContent = tr("返回任务窗格");
      return;
    }
    taskPanes.update(task);
    $("#contextTask bdi").textContent = task.title;
    $("#contextTask").title = task.title;
    $("#taskContext span").textContent = tr(stages[task.stage]);
    $("#contextGoal").hidden = !canAddGoal(task);
    const checks = taskChecks.summary(task);
    const check = $("#contextCheck");
    check.dataset.state = checks.alert
      ? "failed"
      : checks.running
        ? "running"
        : "";
    check.title = checks.alert && !small.matches
      ? tr("查看验证结果") + " · " + checks.alert.name
      : tr("运行验证");
    check.onmousedown = checks.alert && !small.matches ? checkPeek.keepFocus : null;
    check.setAttribute("aria-label", check.title);
    $("#contextReview").hidden = !machine(currentTarget().host)?.files;
  }

  function forPane(target) {
    const task = find(target);
    if (task) show(task);
    else taskForm.open(null, target);
  }

  function review(target) {
    if (!machine(target.host)?.files) return;
    visitPane(target);
    if (!samePane(currentTarget(), target)) return;
    reviewTaskChanges(target);
  }

  $("#contextTask").onclick = () => forPane(currentTarget());
  $("#contextGoal").onclick = () => {
    const task = find(currentTarget());
    if (!canAddGoal(task)) return;
    if (requireDraft(active)) addToDraft(active, task.goal);
  };
  $("#contextCheck").onclick = (event) => {
    const task = find(currentTarget());
    if (!task) return;
    const { alert } = taskChecks.summary(task);
    if (alert && !small.matches)
      checkPeek.show(task, alert, active, event.currentTarget);
    else taskChecks.open(task, currentTarget());
  };
  $("#contextReview").onclick = () => review(currentTarget());

  function classify(task, targets) {
    const items = targets.map(workInfo);
    const urgent = items
      .filter((i) => !task?.archived && i?.waitSince)
      .sort(
        (a, b) =>
          order.indexOf(a.state) - order.indexOf(b.state) ||
          a.waitSince - b.waitSince,
      );
    const first =
      urgent[0] || items.find((item) => item?.state === "working") || items[0];
    const runs = taskChecks.summary(task);
    const alert = task?.archived || (urgent.length && first.state !== "review")
      ? undefined
      : runs.alert;
    let state;
    if (task?.archived) state = "archive";
    else if (alert)
      state = alert.state === "failed" ? "failed" : "unconfirmed";
    else if (urgent.length) state = first.state;
    else if (runs.running) state = "checking";
    else if (task.stage === "done") state = "done";
    // Only a terminal can signal completion. An ACP process can end manually.
    else if (
      task.stage === "review" ||
      (isTerminal(targets[0]) && items[0]?.state === "done")
    )
      state = "review";
    else if (items.some((i) => i?.state === "working")) state = "working";
    else if (!targets.length) state = "plan";
    else
      state = first ? (first.state === "idle" ? "idle" : "active") : "offline";
    const id = task?.id || paneKey(targets[0]);
    const title =
      task?.title ||
      first.conversation || first.session || first.work;
    let context;
    if (alert) context = [displayHost(alert.source.host), alert.cwd];
    else if (urgent.length) {
      const name = first.session;
      context = [
        displayHost(first.host),
        (task || name !== title) && name,
        first.cwd,
      ];
    } else
      context = [
        ...new Set(targets.map((t) => displayHost(t.host))),
        targets.length && workspaceOf(targets[0]).name,
        task?.launches?.find((l) => samePane(l.target, targets[0]))?.branch ||
          first?.program,
      ];
    const caption = context.filter(Boolean).join(" · ");
    const attention = [
      "blocked",
      "error",
      "failed",
      "unconfirmed",
      "review",
    ].includes(state);
    // Snooze the interruptions, independent of edits to the goal or title.
    // A secondary request or check can change without displacing the lead.
    const incident = JSON.stringify([
      id,
      !urgent.length && !runs.alerts.length ? state : null,
      runs.alerts.map((r) => [r.id, r.state]),
      items.filter((i) => i?.waitSince).map((i) => [
        paneKey(i), i.waitRevision ?? [i.state, i.waitSince],
      ]),
    ]);
    const reasons = urgent.length + runs.alerts.length;
    const muted = attention && snoozed.get(incident) > Date.now();
    return {
      id,
      title,
      task,
      targets,
      caption,
      first,
      label: state === "review" && urgent.length
        ? first.progressLabel
        : tr(labels[state]),
      urgent,
      multiple: reasons > 1 ? countLabel(reasons, " 项") : "",
      alert,
      runs,
      state,
      incident,
      muted,
      attention,
    };
  }

  function rows() {
    const records = taskStore.all().map((task) => classify(task, task.targets));
    for (const item of allActivity()) {
      if (!item.waitSince || find(item)) continue;
      const { host, session_id, block_id, session: label } = item;
      records.push(classify(null, [{ host, session_id, block_id, label }]));
    }
    return records.sort(
      (a, b) =>
        order.indexOf(a.state) - order.indexOf(b.state) ||
        a.first?.waitSince - b.first?.waitSince ||
        (b.task?.updated || 0) - (a.task?.updated || 0),
    );
  }

  function includes(row, value) {
    if (value === "inbox") return row.attention && !row.muted;
    if (value === "all") return !["done", "archive"].includes(row.state);
    return value === row.state;
  }

  function action(parent, key, glyph, run, name?) {
    const btn = element("button", tr(key), parent);
    if (glyph) icon(btn, glyph);
    btn.onclick = (event) => {
      if (btn.isConnected && page === "taskBoard") run(event);
    };
    if (name) btn.className = name;
    btn.setAttribute("aria-label", tr(key));
    return btn;
  }

  function cancelPreview() {
    preview?.controller.abort();
    preview = null;
  }

  async function capture(target, parent, refresh = false) {
    if (!refresh && preview?.node.parentElement === parent) {
      preview.node.remove();
      cancelPreview();
      return;
    }
    preview?.node.remove();
    cancelPreview();
    const node = element("div", "", parent);
    node.className = "taskOutput";
    const tools = element("div", "", node);
    tools.className = "checkActions";
    const output = element("pre", tr("加载中…"), node);
    output.className = "taskPreview";
    output.tabIndex = 0;
    const controller = new AbortController(),
      { signal } = controller;
    preview = { key: paneKey(target), node, controller };
    action(tools, "刷新", "refresh", () =>
      capture(target, node.parentElement, true),
    );
    action(tools, "关闭", "x", () => capture(target, node.parentElement));
    try {
      const { blob, text, caption } = await taskChecks.output(target, signal);
      if (signal.aborted) return;
      output.textContent = text;
      output.scrollTop = output.scrollHeight;
      if (caption) element("small", caption, tools);
      action(
        tools,
        "下载输出",
        "download",
        () => downloadCapture(blob, target),
        "taskExport",
      );
    } catch {
      if (!signal.aborted) output.textContent = tr("读取失败，请重试");
    }
  }

  function terminal(target, index, parent, archived) {
    const info = workInfo(target);
    const draft = !info && !archived && missingAgentDraft(target);
    const box = element("div", "", parent);
    box.className = "taskTerminal";
    box.dataset.block = target.block_id;
    box.dataset.pane = paneKey(target);
    if (info?.waitSince && !archived) {
      box.classList.add("taskPending");
      box.dataset.state = info.state;
      box.dataset.wait = info.waitSince;
    }
    const head = element("div", "", box);
    head.className = "taskTerminalHead";
    if (machine(target.host))
      hostBadge(element("i", "", head), machine(target.host));
    const name = info?.session || target.label;
    const label = draft ? "#" + target.block_id.slice(0, 8) + " · " + name : name;
    element("bdi", displayHost(target.host) + " / " + label, head);
    if (!index) element("small", tr(isAgent(target) ? "主 Agent" : "主终端"), head);
    const description = info
      ? [info.program, info.cwd].filter(Boolean).join(" · ")
      : tr("暂时不可用");
    element("p", draft ? tr("原对话已移除。仍可查看和复制本页保留的草稿。") : description, box);
    if ((!info && !draft) || archived) return;
    for (const record of info?.records || []) {
      const status = element("div", "", box);
      status.className = "taskSignal";
      status.dataset.state = record.state;
      element("strong", activityLabel(record), status);
      element(
        "span",
        isAgent(target) ? [record.title, record.msg].filter(Boolean).join(" · ")
          : activityDetail(record),
        status,
      );
      if (Number.isInteger(record.progress)) {
        const meter = element("progress", "", status);
        meter.max = 100;
        meter.value = record.progress;
        meter.setAttribute("aria-label", activityLabel(record));
      }
    }
    const buttons = element("div", "", box);
    buttons.className = "taskActions";
    if (draft) {
      action(buttons, "查看本页草稿", "eye", () => {
        if (!missingAgentDraft(target)) return refresh(true);
        visitPane({ ...target });
      }, "taskAgentDraft");
      return;
    }
    const live = { ...target, label: info.session };
    if (isAgent(target)) {
      if (info.state !== "review")
        action(buttons, "打开对话", "chip", () => visitPane(live), "primary");
      if (info.state === "blocked") agents.permissionButton(buttons, live);
      const deliveryFirst = info.records[0]?.kind === "delivery";
      if (info.records.some((record) => record.kind === "delivery"))
        action(buttons, "查看待核对的发送", "eye", () => agents.showDelivery(live),
          deliveryFirst ? "primary taskDelivery" : "taskDelivery");
      const incomplete = info.records.some((record) => record.kind === "report_issue");
      if (incomplete || info.records.some((record) => record.kind === "report"))
        action(
          buttons,
          incomplete ? "查看未完成的评审" : "查看协作报告",
          "document",
          () => agents.showReport(live),
          info.state === "review" && !deliveryFirst ? "primary taskReport" : "taskReport",
        );
      if (info.records.some((record) => record.state === "error")) {
        if (info.state === "error" && info.waitSince)
          action(
            buttons,
            "在此标签页标记已读",
            "check",
            () => acknowledgeAgentFailure(live),
            "taskReadFailure",
          );
        else element("small", tr("已读"), buttons);
      }
      if (machine(target.host)?.files)
        action(buttons, "审阅变更", "code", () => review(live), "taskReview");
      return;
    }
    action(buttons, "打开终端", "terminal", () => visitPane(live), "primary");
    const reply = action(
      buttons,
      terminalInput.enabled ? "回复" : "开启输入并回复",
      terminalInput.enabled ? "pencil" : "unlock",
      () => {
        visitPane(live);
        if (!samePane(currentTarget(), live)) return;
        terminalInput.set(true);
        active.reply();
      },
      "taskReply",
    );
    reply.title = tr(terminalInput.enabled ? "打开输入框" : "开启本页终端输入并打开草稿");
    if (machine(target.host)?.files)
      action(buttons, "审阅变更", "code", () => review(live), "taskReview");
    action(buttons, "预览", "eye", () => capture(live, box), "taskPeek");
    if (preview?.key === paneKey(target)) box.append(preview.node);
  }

  async function change(task, fields) {
    try {
      const saved = await save({ ...task, ...fields });
      if (!saved || page !== "taskBoard") return;
      if (fields.archived !== undefined) {
        undoNotice(
          tr(saved.archived ? "任务已归档，终端和文件保持不变" : "任务已恢复"),
          () => change(saved, { archived: !saved.archived }),
          5000,
        );
      }
    } catch (e) {
      undoNotice(e.message, null, 6000);
      refresh(true);
    }
  }

  async function recover(task, key, button) {
    if (recovering.has(key)) return;
    recovering.add(key);
    button.disabled = true;
    try {
      await taskStore.recover(task, key);
    } catch (error) {
      if (taskStore.get(task.id) === task)
        undoNotice(task.title + " · " + error.message, null, 6000);
    } finally {
      recovering.delete(key);
      if (button.isConnected) button.disabled = false;
      else if (taskStore.get(task.id) === task) refresh(true);
    }
  }

  function renderDetail(row, expanded) {
    const { task, title, targets, state, urgent, alert } = row;
    const top = element("div", "", detail);
    top.className = "taskTools";
    action(top, "任务列表", "left", back, "taskBack");
    const busy = task?.launches?.at(-1)?.state === "starting";
    if (task) {
      if (!task.archived) {
        const stage = element("select", "", top);
        stage.setAttribute("aria-label", tr("任务阶段"));
        for (const [key, label] of Object.entries(stages))
          stage.add(new Option(tr(label), key));
        stage.value = task.stage;
        stage.disabled = busy;
        stage.onchange = () => change(task, { stage: stage.value });
        action(
          top,
          "编辑",
          "pencil",
          () => taskForm.open(task),
          "taskEdit",
        ).disabled = busy;
      }
      const btn = action(
        top,
        task.archived ? "恢复任务" : "归档",
        task.archived ? "restore" : "inbox",
        () => change(task, { archived: !task.archived }),
        "taskArchive",
      );
      btn.disabled = busy;
      if (!task.archived) btn.title = tr("仅归档任务，保留终端和工作树");
    } else {
      action(
        top,
        "关联到新任务",
        "plus",
        () => forPane(targets[0]),
        "taskLink",
      );
    }
    element("h2", title, detail);
    if (row.attention) {
      const banner = element("div", "", detail);
      banner.className = "taskAttention";
      banner.dataset.state = state;
      const label = [
        row.label,
        row.multiple,
        alert && alert.name,
      ].filter(Boolean).join(" · ");
      element("strong", label, banner);
      if (alert) {
        const locate = () => {
          const box = detail.querySelector('[data-run="' + alert.id + '"]');
          if (!box) return;
          box.tabIndex = -1;
          box.focus({ preventScroll: true });
          box.scrollIntoView({ block: "center" });
        };
        action(banner, "查看验证结果", "down", locate, "taskLocateCheck")
          .dataset.check = alert.id;
      }
      action(
        banner,
        row.muted ? "移回收件箱" : "稍后提醒（15 分钟）",
        "bell",
        () => {
          if (row.muted) snoozed.delete(row.incident);
          else snoozed.set(row.incident, Date.now() + 900000);
          scheduleWake();
          refresh();
        },
        "taskSnooze",
      );
    }
    // Lift the existing cards so actions, preview state and the original
    // primary designation stay attached to one target. Never mutate task order.
    const shown = new Set();
    for (const item of urgent) {
      const index = targets.findIndex((t) => samePane(t, item));
      shown.add(index);
      terminal(targets[index], index, detail, false);
    }
    const checksFirst = task && !task.archived && row.runs.alert;
    const controls = { action, capture, preview, expanded };
    if (checksFirst) {
      const { alerts, latest } = row.runs;
      const rest = latest.filter((run) => !alerts.includes(run));
      taskChecks.render(
        task,
        { ...row.runs, latest: alerts.concat(rest) },
        detail,
        controls,
      );
    }
    if (task?.goal) element("p", task.goal, detail).className = "taskGoal";
    if (task?.references?.length) taskReferences.render(task, detail);
    for (const launch of task?.launches || []) {
      if (!launch.base && launch.state === "ready") continue;
      const agent = launch.program === "acp";
      const where = element("div", "", detail);
      where.className = "taskOrigin";
      icon(where, launch.branch ? "branch" : agent ? "chip" : "terminal");
      element(
        "bdi",
        [
          displayHost(launch.host),
          agent ? "ACP · " + launch.profile :
            launch.program === "custom" ? tr("自定义程序") : launch.program,
          launch.cwd,
          launch.branch,
          launch.base?.slice(0, 10),
        ]
          .filter(Boolean)
          .join(" · "),
        where,
      );
      if (operations[launch.state]) {
        let message = tr(operations[launch.state]);
        if (launch.state === "conflict")
          message += " · " + (launch.target?.label || launch.label);
        else if (agent && launch.state === "worktree")
          message = tr("工作树创建未确认，请检查分支和目录。未启动 Agent。");
        else if (agent && launch.error) message = agentUI.failure(launch.error);
        else if (!agent) message += " · " + launch.label;
        const notice = element("p", message, detail);
        notice.className = "taskOperation";
        if (
          agent && launch.key && !busy && !task.archived &&
          ["unknown", "conflict"].includes(launch.state)
        ) {
          const button = action(
            notice, "查找并关联对话", "search",
            (e) => recover(task, launch.key, e.currentTarget),
            "taskRecover",
          );
          button.title = tr("仅核对原启动记录，不启动程序或发送消息。");
          button.disabled = recovering.has(launch.key);
        }
      }
    }
    if (task && !task.archived && !busy && targets.length < 32) {
      const buttons = element("div", "", detail);
      buttons.className = "taskLaunchActions";
      action(
        buttons,
        !targets.length ? "启动新终端或 Agent" :
          agentStore.hosts.size || targets.some(isAgent) ? "添加窗格" : "添加终端",
        "plus",
        () => taskForm.open(task, task.targets[0] || currentTarget(), true),
        "taskStart",
      );
      if (taskPanes.groupOf(task))
        action(
          buttons,
          "并排打开",
          "split",
          (e) => taskPanes.together(task, e.currentTarget),
          "taskTogether",
        );
      if (!targets.length)
        action(
          buttons,
          "关联已有窗格",
          "plus",
          () => taskForm.open(task),
          "taskLink",
        );
    }
    if (task && !checksFirst) taskChecks.render(task, row.runs, detail, controls);
    targets.forEach((target, index) => {
      if (!shown.has(index)) terminal(target, index, detail, task?.archived);
    });
    if (task) {
      const time = new Date(task.updated).toLocaleString(
        document.documentElement.lang,
      );
      element("small", tr("任务更新于") + " " + time, detail).className =
        "taskUpdated";
    }
  }

  function scheduleWake() {
    clearTimeout(wake);
    for (const [id, time] of snoozed)
      if (time <= Date.now()) snoozed.delete(id);
    if (snoozed.size)
      wake = setTimeout(
        () => {
          scheduleWake();
          refresh();
        },
        Math.min(...snoozed.values()) - Date.now(),
      );
  }

  function showRow(row, btn) {
    btn.dataset.state = row.state;
    btn.setAttribute("aria-current", String(selected === row.id));
    let age;
    if (!row.alert && row.first?.waitSince) {
      const mins = Math.floor((Date.now() - row.first.waitSince) / 60000);
      age = mins < 1 ? tr("刚刚") : mins + tr(" 分钟");
    }
    const record = row.first?.records[0];
    const text =
      row.state === "blocked" || row.state === "working"
        ? row.first.progressLabel
        : row.label;
    let hint;
    if (row.muted) hint = tr("已暂缓");
    else if (row.multiple && row.attention) hint = row.multiple;
    else if (row.alert) hint = row.alert.name;
    else if (row.state !== "archive")
      hint = record?.msg || record?.title || (!row.urgent.length && row.task?.goal);
    // Keep the hit target under the pointer even when this task changes.
    for (const [node, value] of [
      [btn.titleNode, row.title], [btn.age, age], [btn.caption, row.caption],
      [btn.status, text], [btn.hint, hint],
    ]) {
      if (node.textContent !== (value || "")) node.textContent = value || "";
      node.hidden = !value;
    }
    btn.caption.title = row.caption || "";
  }

  function taskButton(id) {
    const btn = element("button", "", list);
    btn.className = "taskRow";
    btn.dataset.id = id;
    const line = element("div", "", btn);
    btn.titleNode = element("bdi", "", line);
    btn.age = element("time", "", line);
    btn.caption = element("small", "", btn);
    const status = element("div", "", btn);
    btn.status = element("span", "", status);
    btn.hint = element("small", "", status);
    btn.onclick = (event) => {
      if (!btn.isConnected) return;
      selected = id;
      board.classList.add("readingTask");
      refresh();
      const next = detail.querySelector(".taskPending .primary, .taskLocateCheck");
      if (next) detail.scrollTop = 0;
      if (!event.detail && next) next.focus();
      else if (!list.offsetWidth) detail.focus({ preventScroll: true });
    };
    return btn;
  }

  function empty() {
    const box = element("div", "", list);
    box.className = "taskEmpty";
    icon(box, filter === "inbox" ? "inbox" : "tasks");
    const fresh = filter === "all" && !search.value.trim();
    element(
      "h2",
      tr(
        fresh
          ? "开始一项任务"
          : filter === "inbox" && !search.value.trim()
            ? "收件箱为空"
            : "没有匹配的任务",
      ),
      box,
    );
    if (fresh) {
      element("p", tr("关联现有终端，或在独立工作树中启动 Agent。"), box);
      action(box, "新建任务", "plus", () => taskForm.open(), "primary");
    }
  }

  function refresh(force = false) {
    if (!form.hidden) return;
    context();
    const records = rows();
    const inbox = records.filter((row) => includes(row, "inbox"));
    if (snoozed.size) {
      const muted = new Set(records.filter((r) => r.muted).map((r) => r.incident));
      for (const key of snoozed.keys()) if (!muted.has(key)) snoozed.delete(key);
    }
    triage.render(inbox);
    if (page !== "taskBoard") return;
    $("#inboxOpen").classList.toggle("selected", filter === "inbox");
    $("#tasksOpen").classList.toggle("selected", filter !== "inbox");
    for (const btn of filters) {
      const key = btn.dataset.filter;
      btn.setAttribute("aria-pressed", String(filter === key));
      btn.querySelector("b").textContent = records.filter((r) =>
        includes(r, key),
      ).length;
    }
    const words = search.value.trim().toLowerCase().split(/\s+/);
    const visible = records.filter((row) => {
      if (!includes(row, filter)) return false;
      const haystack = [
        row.title,
        row.caption,
        row.task?.goal,
        ...(row.task?.launches || []).map((l) => l.cwd),
        ...row.runs.latest.flatMap((r) => [
          r.name,
          r.cwd,
          displayHost(r.source.host),
        ]),
        ...row.targets.flatMap((t) => [
          t.label,
          workInfo(t)?.cwd,
          workInfo(t)?.session,
        ]),
      ]
        .join(" ")
        .toLowerCase();
      return words.every((word) => haystack.includes(word));
    });
    const old = detail.dataset.id;
    const row = visible.find((r) => r.id === selected) || visible[0];
    selected = row?.id;
    if (
      !row ||
      (old &&
        old !== selected &&
        !force &&
        !visible.some((item) => item.id === old))
    ) {
      board.classList.remove("readingTask");
      cancelPreview();
    }
    const focus = document.activeElement;
    const focused = focus instanceof HTMLElement && list.contains(focus) ? focus.dataset.id : null;
    const identity = (el) =>
      JSON.stringify([
        el.closest("[data-run]")?.dataset.run || el.dataset.check,
        el.closest("[data-pane]")?.dataset.pane,
        el.closest("[data-wait]")?.dataset.wait,
        el.dataset.reference,
        el.tagName,
        el.className,
        el.getAttribute("aria-label"),
      ]);
    const restore = detail.contains(focus) && identity(focus);
    const previous = list.scrollTop;
    const key =
      row &&
      JSON.stringify([
        row.id,
        row.task?.version,
        terminalInput.enabled,
        row.task && !!taskPanes.groupOf(row.task),
        row.incident,
        row.muted,
        row.runs.all.map((r) => [
          r.id,
          r.state,
          r.closed,
          r.acknowledged,
          !!r.command,
          !!(r.target && workInfo(r.target)),
        ]),
        row.targets.map((t) => [displayHost(t.host), workInfo(t), missingAgentDraft(t)]),
      ]);
    if (signature !== key || force) {
      if (detail.dataset.id !== row?.id) {
        detail.dataset.id = row?.id || "";
        cancelPreview();
        detail.scrollTop = 0;
      }
      signature = key;
      const position = detail.scrollTop;
      const expanded =
        old === selected && !!detail.querySelector(".taskChecks details[open]");
      const referencesOpen = old === selected && !!detail.querySelector(".taskReferences[open]");
      detail.replaceChildren();
      if (row) renderDetail(row, expanded);
      if (referencesOpen) detail.querySelector(".taskReferences")?.setAttribute("open", "");
      detail.scrollTop = position;
      if (restore && old === selected) {
        const next = [
          ...detail.querySelectorAll("button,select,summary,pre"),
        ].find((el) => identity(el) === restore);
        (next || detail).focus({ preventScroll: true });
      }
    }
    detail.hidden = !row;
    // Host activity can arrive between press and release. Keep each task's
    // button attached through updates to other tasks or to its own status.
    const remaining = new Map([...list.children].map((el) => [el.dataset.id, el]));
    const buttons = visible.map((item) => {
      const button = remaining.get(item.id) || taskButton(item.id);
      remaining.delete(item.id);
      showRow(item, button);
      return button;
    });
    for (const stale of remaining.values()) stale.remove();
    buttons.forEach((button, index) => {
      const next = list.children[index];
      if (next !== button) list.insertBefore(button, next);
    });
    if (!row) empty();
    list.scrollTop = previous;
    if (focused) {
      const next = [...list.children].find((el) => el.dataset.id === focused);
      (next || list.querySelector('[aria-current="true"]'))?.focus({
        preventScroll: true,
      });
    }
  }

  function open(key = "all", id?) {
    if (page !== "taskBoard") origin = page;
    filter = key;
    selected = id;
    search.value = "";
    cancelPreview();
    board.classList.toggle("readingTask", !!id);
    navigate("taskBoard");
    clearInterval(timer);
    timer = setInterval(() => refresh(), 30000);
    refresh(true);
    if (id || key === "inbox") detail.scrollTop = 0;
    list
      .querySelector('[aria-current="true"]')
      ?.scrollIntoView({ block: "nearest" });
    if (list.offsetWidth)
      (list.querySelector('[aria-current="true"]') || $("#taskNew")).focus();
    else detail.focus();
  }

  function show(task) {
    const row = classify(task, task.targets);
    open(["done", "archive"].includes(row.state) ? row.state : "all", task.id);
  }

  function openResult(target) {
    const run = taskStore.checkFor(target);
    const task = run && taskStore.get(run.task_id);
    if (!task) return false;
    if (run.state === "running") {
      visitPane(target);
      return true;
    }
    show(task);
    const box = detail.querySelector('[data-run="' + run.id + '"]');
    if (box) {
      const history = box.closest("details");
      if (history) history.open = true;
      box.scrollIntoView({ block: "nearest" });
      const peek = box.querySelector(".checkPeek");
      if (peek) {
        peek.focus();
        capture(target, box);
      }
    }
    return true;
  }

  function leave() {
    cancelPreview();
    clearInterval(timer);
    signature = null;
    delete detail.dataset.id;
    detail.replaceChildren();
    list.replaceChildren();
    for (const b of [$("#tasksOpen"), $("#inboxOpen")])
      b.classList.remove("selected");
  }

  function watch() {
    taskStore.watch();
    if (page === "taskBoard") {
      timer = setInterval(() => refresh(), 30000);
      refresh(true);
    }
  }

  function stop() {
    leave();
    taskStore.stop();
    clearTimeout(wake);
    snoozed.clear();
    selected = null;
    search.value = "";
    strip.hidden = true;
  }

  function back() {
    if (!list.offsetWidth && board.classList.contains("readingTask")) {
      board.classList.remove("readingTask");
      list.querySelector('[aria-current="true"]')?.focus();
    } else if (origin === "panes" && active?.target) navigate("panes");
    else goBack();
  }

  for (const btn of filters)
    btn.onclick = () => {
      filter = btn.dataset.filter;
      board.classList.remove("readingTask");
      refresh();
      list.scrollTop = 0;
    };
  search.oninput = () => {
    board.classList.remove("readingTask");
    refresh();
  };
  list.onkeydown = (e) => {
    if (!localKey(e) || !["ArrowUp", "ArrowDown", "Home", "End"].includes(e.key)) return;
    const buttons = [...list.querySelectorAll(".taskRow")];
    if (!buttons.length) return;
    const i = buttons.indexOf(e.target);
    const index = {
      ArrowDown: i + 1,
      ArrowUp: i - 1,
      Home: 0,
      End: buttons.length - 1,
    };
    e.preventDefault();
    const next =
      buttons[Math.max(0, Math.min(index[e.key], buttons.length - 1))];
    next.focus();
    selected = next.dataset.id;
    refresh();
  };
  board.onkeydown = (e) => {
    if (e.key !== "Escape" || !localKey(e) || e.target.matches("select"))
      return;
    if (e.target === search && search.value) return;
    e.preventDefault();
    back();
  };
  $("#tasksOpen").onclick = () => open();
  $("#inboxOpen").onclick = () => open("inbox");
  $("#taskNew").onclick = $("#taskAdd").onclick = () => taskForm.open();
  $("#taskClose").onclick = back;
  small.addEventListener("change", () => refresh(true));
  window.addEventListener("portico-language", () => refresh(true));
  ade = {
    watch,
    stop,
    refresh,
    context,
    leave,
    show,
    open,
    forPane,
    find,
    openResult,
    checkFor: taskStore.checkFor,
    checkStatus: taskChecks.status,
  };
}

export { ade };
