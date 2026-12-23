$("#search").oninput = () => {
  filterSessions();
  renderWorkspaces();
};
function filterSessions(opened) {
  const q = $("#search").value.toLowerCase().trim();
  if (q) opened ??= openPaneLabels();
  for (const section of document.querySelectorAll("#hosts section")) {
    const showAll = section
      .querySelector("h3")
      .textContent.toLowerCase()
      .includes(q);
    for (const row of section.querySelectorAll(".paneRow,.ended")) {
      const target = {
        host: section.id,
        session_id: row.dataset.sessionId,
        block_id: row.dataset.block,
      };
      const group = q && workspaceOf(target);
      row.hidden =
        !showAll &&
        !group?.name?.toLowerCase().includes(q) &&
        !window.ade?.find(target)?.title.toLowerCase().includes(q) &&
        !opened?.get(paneKey(target))?.toLowerCase().includes(q) &&
        !row.textContent.toLowerCase().includes(q) &&
        !row.querySelector("button")?.dataset.cwd?.toLowerCase().includes(q);
    }
  }
}
async function sessionRequest(host, data) {
  const res = await fetch("/api/" + host + "/sessions", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
  });
  if (res.status === 401) {
    login();
    throw Error(tr("请重新登录"));
  }
  if (!res.ok) throw Error(tr(await res.text()));
  return res.json();
}
let lastHost,
  creating = false;
function updateNewSession() {
  if (machine(current?.host)?.available) lastHost = current.host;
  if (!machine(lastHost)?.available) lastHost = activeHosts()[0]?.id;
  const h = machine(lastHost);
  const plus = $("#newSession");
  plus.title = tr("新建终端 · ") + (h?.label || lastHost);
  $("#addTab").title = plus.title;
  $("#addTab").setAttribute("aria-label", plus.title);
  plus.setAttribute("aria-label", plus.title);
  for (const btn of document.querySelectorAll('[data-part="start"]')) {
    const text = tr("新建终端 · ") + displayHost(lastHost);
    if (btn.lastChild?.nodeType === Node.TEXT_NODE)
      btn.lastChild.textContent = text;
    btn.title = plus.title;
  }
}
$("#newSession").onclick = () => createSession();
function terminalURL(target, action, args = {}) {
  const { host, session_id, block_id } = target;
  return (
    "/api/" +
    host +
    "/" +
    action +
    "?" +
    new URLSearchParams({ session_id, block_id, ...args })
  );
}
async function terminalDirectory(target, signal) {
  const res = await fetch(terminalURL(target, "cwd", { strict: 1 }), {
    signal,
    cache: "no-store",
  });
  if (res.status === 401) login();
  const cwd = res.ok && (await res.json()).cwd;
  if (!cwd) throw Error(tr("无法获取当前目录"));
  return cwd;
}
function createHere(target, split) {
  return createSession(target.host, { target, split });
}
function nextTerminalLabel() {
  // Tabs from different hosts share a strip. Skip names already in use.
  const labels = new Set(
    Array.from(
      document.querySelectorAll("#hosts button[data-label]"),
      (b) => b.dataset.label,
    ),
  );
  const prefix = tr("终端") + " ";
  let n = 1;
  while (labels.has(prefix + n)) n++;
  return prefix + n;
}
async function createSession(
  host = lastHost,
  {
    target,
    cwd,
    split,
    newTab,
    key = crypto.randomUUID(),
    label = nextTerminalLabel(),
  } = {},
) {
  if (creating || !machine(host)?.available) return;
  creating = true;
  const pane = active,
    previous = pane.target,
    generation = pane.generation,
    group = currentWorkspace,
    oldPage = page;
  const unchanged = () =>
    active === pane &&
    pane.target === previous &&
    pane.generation === generation &&
    page === oldPage &&
    form.hidden &&
    machine(host)?.available &&
    !document.querySelector("dialog[open]") &&
    (!split || (!small.matches && panels.size < 4));
  const controls = document.querySelectorAll(
    '#newSession,#addTab,#hosts h3 button,[data-part="start"]',
  );
  for (const b of controls) b.disabled = true;

  try {
    if (target && !cwd) cwd = await terminalDirectory(target);
    if (!unchanged()) return;
    const { cwd_verified, ...item } = await sessionRequest(host, {
      action: "create",
      label,
      key,
      cwd,
    });
    if (!form.hidden || !machine(host)?.available) return;
    if (workspaces.includes(group)) {
      assignSession(group, { host, ...item });
      saveLayout();
    }
    if (unchanged()) {
      $("#search").value = "";
      if (split) splitPane(pane, split, false);
      // The tab bar + always starts a separate layout, even from an empty split.
      const open = newTab && panels.size > 1 ? openNewTab : openPane;
      open({ host, ...item }, cwd_verified !== false);
      if (cwd_verified === false)
        undoNotice(
          tr("新终端的工作目录未确认，请核对后再开启输入"),
          null,
          8000,
        );
    } else {
      undoNotice(
        tr("已新建会话 · ") + displayHost(host) + " / " + item.label,
        null,
        5000,
      );
    }
    list(host);
    updateActivity();
  } catch (e) {
    if (!unchanged()) return;
    const anchor =
      [...controls].find((b) => b.getClientRects().length) ||
      document.querySelector("main");
    confirmAction(anchor, {
      title: tr("新建失败 · ") + displayHost(host),
      detail: e.message,
      accept: tr("重试"),
      run: () => createSession(host, { target, cwd, split, newTab, key, label }),
    });
  } finally {
    creating = false;
    for (const b of controls) b.disabled = false;
  }
}
async function changeSession(host, session, label, destroy = false) {
  const { session_id } = session;
  await sessionRequest(host, {
    action: destroy ? "destroy" : "rename",
    session_id,
    expected: session.label,
    ...(destroy ? { confirm: session.label } : { label }),
  });
  const matches = (t) => t?.host === host && t.session_id === session_id;
  if (destroy) assignSession(unassigned, { host, session_id });
  if (destroy) recent = recent.filter((t) => !matches(t));
  else for (const t of recent) if (matches(t)) t.label = label;
  for (const p of parked.keys()) if (matches(p.target)) dropParked(p);
  for (const p of panels)
    if (matches(p.target)) {
      if (destroy) p.reset("会话已删除");
      else {
        p.target.label = label;
        p.title();
        if (p === active) sessionStorage.pane = JSON.stringify(p.target);
      }
    }
  updateBackgroundTabs(matches, destroy ? null : label);
  drawRecent();
  if (destroy) {
    forgetTerminalDrafts(matches);
    list(host);
  } else {
    for (const row of document
      .getElementById(host)
      ?.querySelectorAll(".paneRow,.ended") || []) {
      if (row.dataset.sessionId === session_id) row.applyLabel(label);
    }
    paintActivity(host);
  }
  updateActivity();
}
// Rex orders sessions, even when several visible rows belong to one session.
function sessionOrder(section) {
  return [
    ...new Set(
      Array.from(
        section.querySelectorAll("[data-session-id]"),
        (row) => row.dataset.sessionId,
      ),
    ),
  ];
}
async function moveSession(section, id, before) {
  if (section.hasAttribute("aria-busy") || !section.isConnected) return;
  section.setAttribute("aria-busy", "true");
  try {
    await sessionRequest(section.id, {
      action: "move",
      session_id: id,
      before_session_id: before ?? null,
    });
    // The shared event feed publishes the new order to all clients.
    window.refreshSessionOrder(section.id);
  } catch (error) {
    undoNotice(error.message, null, 4500);
  } finally {
    section.removeAttribute("aria-busy");
  }
}
function orderActions(row) {
  const section = row.parentElement;
  const ids = sessionOrder(section);
  const id = row.dataset.sessionId;
  const i = ids.indexOf(id);
  if (ids.length < 2) return [];
  return [
    [tr("移到顶部"), "up", i > 0 && (() => moveSession(section, id, ids[0]))],
    [tr("上移"), "up", i > 0 && (() => moveSession(section, id, ids[i - 1]))],
    [
      tr("下移"),
      "down",
      i < ids.length - 1 && (() => moveSession(section, id, ids[i + 2])),
    ],
    null,
  ];
}

let sessionDrag;
function clearDrop() {
  if (!sessionDrag?.marker) return;
  delete sessionDrag.marker.dataset.drop;
  sessionDrag.marker = null;
}
function bindSessionDrag(row, target) {
  const section = row.parentElement;
  const button = row.querySelector("button");
  button.draggable = !small.matches;
  button.ondragstart = (e) => {
    if (section.hasAttribute("aria-busy")) return e.preventDefault();
    const id = row.dataset.sessionId;
    e.dataTransfer.effectAllowed = "move";
    e.dataTransfer.setData("application/x-rex-session", "1");
    sessionDrag = { section, id, ids: sessionOrder(section), target };
    row.classList.add("dragging");
  };
  button.ondragend = () => {
    clearDrop();
    row.classList.remove("dragging");
    sessionDrag = null;
  };
  row.ondragover = (e) => {
    const drag = sessionDrag;
    const id = row.dataset.sessionId;
    if (!drag || drag.section !== section || drag.id === id) return;
    e.preventDefault();
    e.dataTransfer.dropEffect = "move";
    const horizontal =
      getComputedStyle(section).display === "flex" &&
      getComputedStyle(section).flexDirection === "row";
    const rect = row.getBoundingClientRect();
    const offset = horizontal
      ? e.clientX - rect.left - rect.width / 2
      : e.clientY - rect.top - rect.height / 2;
    // A drop near the center should swap adjacent sessions in either direction.
    const after =
      Math.abs(offset) < 3
        ? drag.ids.indexOf(id) > drag.ids.indexOf(drag.id)
        : offset > 0;
    const group = [...section.querySelectorAll("[data-session-id]")].filter(
      (el) => el.dataset.sessionId === id && !el.hidden,
    );
    clearDrop();
    drag.marker = after ? group.at(-1) : group[0];
    drag.marker.dataset.drop = horizontal
      ? after
        ? "right"
        : "left"
      : after
        ? "bottom"
        : "top";
    drag.before = after ? drag.ids[drag.ids.indexOf(id) + 1] : id;
  };
  row.ondragleave = (e) => {
    if (!row.contains(e.relatedTarget)) clearDrop();
  };
  row.ondrop = (e) => {
    const drag = sessionDrag;
    if (
      !drag ||
      drag.section !== section ||
      !drag.marker ||
      drag.id === row.dataset.sessionId
    )
      return;
    e.preventDefault();
    clearDrop();
    if (
      drag.before !== drag.id &&
      drag.before !== drag.ids[drag.ids.indexOf(drag.id) + 1]
    )
      moveSession(section, drag.id, drag.before);
  };
}

function sessionMenu(row, trigger, host, session, target) {
  row.dataset.sessionId = session.session_id;
  bindSessionDrag(row, target);
  row.applyLabel = (label) => {
    session.label = label;
    if (target) {
      target.label = label;
      row.querySelector("button[data-session]").dataset.label = label;
    } else {
      trigger.dataset.label = label;
      trigger.textContent = label + tr(" · 已结束");
    }
  };
  contextActions(
    row,
    () =>
      sessionActions(row, trigger, {
        host,
        session,
        target,
        order: small.matches ? [] : orderActions(row),
      }),
    trigger,
  );
}

// Session lifecycle actions are the same in both sidebar views. Only the
// host list can change the order stored by Rex.
function sessionActions(
  row,
  trigger,
  { target, host = target.host, session = target, order = [] },
) {
  return [
    target && [tr("打开终端"), "terminal", () => openPane(target, true)],
    target && [tr("只读打开"), "eye", () => openPane(target, false)],
    target && [
      tr("在当前目录新建终端"),
      "folderTerm",
      () => createHere(target),
    ],
    null,
    sessionPlacementAction(target),
    !small.matches &&
      target && [
        tr("移至工作区"),
        "folder",
        () => workspaceDialog(null, target),
      ],
    ...order,
    [tr("重命名"), "pencil", () => renameSession(row, trigger, host, session)],
    [tr("新建会话"), "plus", () => createSession(host)],
    null,
    target && [
      tr("关闭会话…"),
      "x",
      () => {
        const request = {
          session_id: session.session_id,
          expected: session.label,
        };
        confirmAction(trigger, {
          title: tr("关闭会话 · ") + displayHost(host),
          detail:
            request.expected +
            " · " +
            tr("关闭后程序会继续运行约一分钟，期间可撤销。"),
          accept: tr("关闭会话"),
          run: () => closeSession(host, request),
        });
      },
    ],
    [
      tr("删除会话…"),
      "x",
      () => {
        const selected = {
          session_id: session.session_id,
          label: session.label,
        };
        confirmAction(trigger, {
          title: tr("删除会话 · ") + machine(host).label,
          detail:
            tr("将终止「") +
            selected.label +
            tr("」的所有窗口和程序。此操作无法撤销。"),
          accept: tr("确认删除"),
          danger: true,
          run: () => changeSession(host, selected, null, true),
        });
      },
      true,
    ],
  ];
}
function renameSession(row, trigger, host, session) {
  const original = { session_id: session.session_id, label: session.label };
  inlineRename(row, trigger, original.label, tr("会话名称"), 128, (label) =>
    changeSession(host, original, label),
  );
}

// View history is tab-local. A restored pane must negotiate input again.
const closedViews = [];
const leases = new Set();
function lastClosedView() {
  return closedViews.find(
    (record) =>
      machine(record.target.host)?.available && workInfo(record.target),
  );
}
function clearUndo() {
  for (const ws of leases) ws.close();
  leases.clear();
  closedViews.length = 0;
  $("#undoNotices").replaceChildren();
}
function undoNotice(message, undo, ms, onDismiss) {
  const root = $("#undoNotices");
  const row = element("div", "", root);
  const label = element("span", message, row);
  label.title = message;
  const button = element("button", tr("撤销"), row);
  button.hidden = !undo;
  const dismiss = element("button", "", row);
  dismiss.title = tr("关闭");
  icon(dismiss, "x");
  function remove() {
    row.remove();
    clearTimeout(timer);
  }
  function finish() {
    remove();
    onDismiss?.();
  }
  button.onclick = () => {
    button.disabled = true;
    undo();
  };
  dismiss.onclick = finish;
  const timer = setTimeout(finish, ms);
  return remove;
}
function rememberClosedView(pane) {
  const originalTab = selectedTab;
  const target = { ...pane.target },
    group = pane.root.parentElement;
  const split = group.classList.contains("split");
  const before = group.firstElementChild === pane.root;
  const direction = group.classList.contains("horizontal")
    ? "horizontal"
    : "vertical";
  const ratio = Number(group.firstElementChild.style.flexGrow) || 1;
  const neighbor = before ? group.lastElementChild : group.firstElementChild;
  const sibling = [...panels].find(
    (p) => p !== pane && neighbor.contains(p.root),
  )?.target;
  const restore = () => {
    remove();
    const index = closedViews.findIndex((item) => item.restore === restore);
    if (index >= 0) closedViews.splice(index, 1);
    if (!machine(target.host)?.available || !workInfo(target)) {
      undoNotice(tr("无法恢复，请刷新会话列表"), null, 3500);
      return;
    }
    if (
      split &&
      !small.matches &&
      workspaceOf(target) === currentWorkspace &&
      terminalTabs.includes(originalTab) &&
      !tabForTarget(target)
    )
      selectTab(originalTab);
    if (
      split &&
      workspaceOf(target) === currentWorkspace &&
      selectedTab === originalTab &&
      !small.matches &&
      panels.size < 4 &&
      active.target &&
      !tabForTarget(target)
    ) {
      const pane =
        [...panels].find((p) => samePane(p.target, sibling)) || active;
      const restored = splitPane(pane, direction, false, before);
      const parent = restored.root.parentElement;
      parent.firstElementChild.style.flexGrow = ratio;
      parent.lastElementChild.style.flexGrow = 2 - ratio;
    }
    visitPane({ ...target, label: workInfo(target).session });
  };
  const remove = undoNotice(tr("已关闭视图 · ") + target.label, restore, 5200);
  closedViews.unshift({ target, restore });
  if (closedViews.length > 8) closedViews.pop();
}
function closeSession(host, request) {
  const url = new URL("/api/" + host + "/sessions/write", location.href);
  url.protocol = location.protocol === "https:" ? "wss:" : "ws:";
  const ws = new WebSocket(url);
  leases.add(ws);
  let remove,
    phase = "opening";
  const matches = (t) =>
    t?.host === host && t.session_id === request.session_id;
  ws.onopen = () => ws.send(JSON.stringify(request));
  ws.onmessage = ({ data }) => {
    if (!leases.has(ws)) return;
    const msg = JSON.parse(data);
    remove?.();
    if (msg.type === "closed") {
      phase = "closed";
      for (const p of parked.keys()) if (matches(p.target)) dropParked(p);
      for (const p of panels) if (matches(p.target)) p.reset();
      updateBackgroundTabs(matches);
      recent = recent.filter((t) => !matches(t));
      drawRecent();
      remove = undoNotice(
        tr("已关闭会话 · ") + request.expected,
        () => {
          if (ws.readyState !== 1) return;
          phase = "undo";
          ws.send("undo");
        },
        49000,
        () => ws.close(),
      );
    } else {
      phase = "done";
      undoNotice(tr(msg.error || "已恢复会话"), null, 3500);
    }
    refreshSessionOrder(host);
  };
  ws.onclose = () => {
    if (!leases.delete(ws)) return;
    remove?.();
    if (phase === "opening" || phase === "undo")
      undoNotice(tr("结果未确认，请先刷新会话列表"), null, 5000);
  };
}
