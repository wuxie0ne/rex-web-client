$("#search").oninput = filterSessions;
function filterSessions() {
  const q = $("#search").value.toLowerCase().trim();
  for (const section of document.querySelectorAll("#hosts section")) {
    const showAll = section
      .querySelector("h3")
      .textContent.toLowerCase()
      .includes(q);
    for (const row of section.querySelectorAll(".paneRow,.ended"))
      row.hidden =
        !showAll &&
        !row.textContent.toLowerCase().includes(q) &&
        !row.querySelector("button")?.dataset.cwd?.toLowerCase().includes(q);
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
  plus.setAttribute("aria-label", plus.title);
  for (const btn of document.querySelectorAll('[data-part="start"]')) {
    const text = tr("新建终端 · ") + displayHost(lastHost);
    if (btn.lastChild?.nodeType === Node.TEXT_NODE)
      btn.lastChild.textContent = text;
    btn.title = plus.title;
  }
}
$("#newSession").onclick = () => createSession();
async function createSession(host = lastHost, key = crypto.randomUUID()) {
  if (creating) return;
  creating = true;
  const pane = active,
    previous = pane.target,
    oldPage = page;
  const controls = document.querySelectorAll(
    '#newSession,#hosts h3 button,[data-part="start"]',
  );
  for (const b of controls) b.disabled = true;

  try {
    const item = await sessionRequest(host, { action: "create", key });
    $("#search").value = "";
    if (active === pane && pane.target === previous && page === oldPage)
      openPane({ host, ...item }, true);
    list(host);
    updateActivity();
  } catch (e) {
    const anchor =
      [...controls].find((b) => b.getClientRects().length) ||
      document.querySelector("main");
    confirmAction(anchor, {
      title: tr("新建失败 · ") + displayHost(host),
      detail: e.message,
      accept: tr("重试"),
      run: () => createSession(host, key),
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
  saveLayout();
  drawRecent();
  if (destroy) list(host);
  else {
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
    alert(error.message);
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
function bindSessionDrag(row) {
  const section = row.parentElement;
  const button = row.querySelector("button");
  button.draggable = true;
  button.ondragstart = (e) => {
    if (section.hasAttribute("aria-busy")) return e.preventDefault();
    const id = row.dataset.sessionId;
    e.dataTransfer.effectAllowed = "move";
    e.dataTransfer.setData("application/x-rex-session", id);
    sessionDrag = { section, id, ids: sessionOrder(section) };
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

function sessionMenu(row, trigger, host, session, actions = () => [], target) {
  row.dataset.sessionId = session.session_id;
  bindSessionDrag(row);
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
    () => [
      ...actions(),
      ...orderActions(row),
      [
        tr("重命名"),
        "pencil",
        () => renameSession(row, trigger, host, session),
      ],
      [tr("新建会话"), "plus", () => createSession(host)],
      null,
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
    ],
    trigger,
  );
}
function renameSession(row, trigger, host, session) {
  const original = { session_id: session.session_id, label: session.label };
  inlineRename(row, trigger, original.label, tr("会话名称"), 128, (label) =>
    changeSession(host, original, label),
  );
}
