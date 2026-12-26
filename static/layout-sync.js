// Only structural changes are shared. Never serialize pane objects, credentials,
// drafts, input grants, focus or sidebar state into the service document.
function sharedTree(node) {
  if (node.children)
    return {
      direction: node.direction,
      ratio: Number(node.ratio),
      children: node.children.map(sharedTree),
    };
  if (!node.target) return {};
  const { host, session_id, block_id, label } = node.target;
  const target = { host, session_id, block_id, label: label ?? undefined };
  if (isResource(node.target)) {
    // The generated caption belongs to the viewer's language.
    delete target.label;
    const { kind, path, base, head } = node.target.view;
    target.view = { kind, path, base, head };
  }
  return { target };
}
// Normalize server and local snapshots identically. JSON object order may
// change across gateways and must never trigger a conflicting write.
function sharedLayout(snapshot) {
  return JSON.stringify(
    snapshot.workspaces.map(({ id, name, members, tabs }) => ({
      id,
      name,
      members: members.map(({ host, session_id }) => ({ host, session_id })),
      tabs: tabs.map((tab) => ({
        id: tab.id,
        name: tab.name,
        layout: sharedTree(tab.layout),
      })),
    })),
  );
}

// Match by identity so another browser can reorder or rename tabs without
// changing this browser's selection.
function personalize(groups, local) {
  const old = Array.isArray(local?.workspaces)
    ? local.workspaces.filter((g) => Array.isArray(g?.tabs))
    : [];
  const previous = new Map(old.map((g) => [g.id, g]));
  const tabs = new Map(old.flatMap((g) => g.tabs.map((t) => [t.id, t])));
  const current = groups.findIndex((g) => g.id === old[local?.current]?.id);
  for (const group of groups) {
    const before = previous.get(group.id);
    group.collapsed = before?.collapsed;
    const selected = before?.tabs[before.selected]?.id;
    group.selected = Math.max(
      0,
      group.tabs.findIndex((t) => t.id === selected),
    );
    for (const tab of group.tabs) {
      const prev = tabs.get(tab.id);
      if (!validLayout(prev?.layout)) continue;
      const focus = layoutFocus(prev.layout);
      const leaves = tabLeaves(tab.layout);
      const match = focus.target
        ? leaves.find((leaf) => samePane(leaf.target, focus.target))
        : leaves[tabLeaves(prev.layout).indexOf(focus)];
      if (match) match.active = true;
    }
  }
  return { workspaces: groups, current: Math.max(0, current) };
}

const layoutSync = (() => {
  const url = "/api/workspaces";
  let revision,
    base,
    desired,
    busy = false,
    latest = 0;
  let socket, retry, pending, warning;
  const tabCache = () => sessionStorage.rexCommitLayout ?? sessionStorage.layout;
  const deviceCache = () => storedJSON(localStorage.rexCommitLayout ?? localStorage.rexLayout);
  const local = () => storedJSON(tabCache()) ?? deviceCache();

  function remember(snapshot) {
    // An older tab falls back to its browser cache when the server refuses
    // an unsupported layout. Never leave a two-commit pane under its key.
    const pinned = snapshot.workspaces.some((group) =>
      group.tabs.some((tab) => tabLeaves(tab.layout).some((leaf) => leaf.target?.view?.head)),
    );
    const value = JSON.stringify(snapshot);
    for (const [store, plain] of [[sessionStorage, "layout"], [localStorage, "rexLayout"]]) {
      const key = pinned ? "rexCommitLayout" : plain;
      if (store[key] !== value) store[key] = value;
      store.removeItem(pinned ? plain : "rexCommitLayout");
    }
  }

  async function request(options) {
    const res = await fetch(url, {
      signal: AbortSignal.timeout(10000),
      ...options,
      headers: { "X-ADE-Layout": "commit-ranges", ...options?.headers },
    });
    if (res.status === 401) login();
    if (!res.ok && res.status !== 409) throw Error();
    return res.json();
  }

  function warn() {
    warning ??= undoNotice(
      tr("工作区尚未同步，将自动重试"),
      null,
      30000,
      () => (warning = null),
    );
  }

  async function load(initial) {
    const saved = local();
    if (
      saved &&
      !localStorage.rexLayoutBeforeSync &&
      !saved.workspaces?.[0]?.id
    )
      localStorage.rexLayoutBeforeSync = JSON.stringify(saved);
    try {
      const snapshot = initial ?? await request();
      revision = snapshot.revision;
      if (snapshot.workspaces) {
        base = sharedLayout(snapshot);
        if (saved?.workspaces && sessionStorage.rexPendingRevision != null) {
          if (Number(sessionStorage.rexPendingRevision) === revision)
            return saved;
          if (sharedLayout(saved) !== base) conflict();
          delete sessionStorage.rexPendingRevision;
        }
        return personalize(
          snapshot.workspaces,
          saved?.workspaces ? saved : deviceCache(),
        );
      }
    } catch {
      if (form.hidden) warn();
    }
    return saved;
  }

  function conflict() {
    sessionStorage.rexLayoutConflict = tabCache();
    undoNotice(
      tr("工作区有冲突，已加载服务端布局，本地副本保留在此标签页"),
      null,
      10000,
    );
  }

  function accept(snapshot) {
    revision = snapshot.revision;
    const incoming = sharedLayout(snapshot);
    if (incoming === desired) {
      base = desired;
      return;
    }
    if (desired !== base && incoming !== base) conflict();
    if (incoming === base) return;
    const focusedTab = terminalTabs.find(
      (tab) => tab.button === document.activeElement,
    )?.id;
    const field = document.activeElement;
    const typing = field?.matches(".terminalInput, .agentInput") && current;
    const selection = field?.matches(".agentInput") && [
      field.selectionStart, field.selectionEnd, field.selectionDirection,
    ];
    // A rename or reorder must not discard this client's input intent for
    // parked tabs. Reuse only trees whose terminal identities still match.
    const groups = personalize(snapshot.workspaces, local());
    const layouts = new Map(
      workspaces.flatMap((group) =>
        group.tabs.map((tab) => [tab.id, tab.layout]),
      ),
    );
    for (const group of groups.workspaces) {
      for (const tab of group.tabs) {
        const old = layouts.get(tab.id);
        if (
          old &&
          JSON.stringify(sharedTree(old)) ===
            JSON.stringify(sharedTree(tab.layout))
        )
          tab.layout = old;
      }
    }
    base = desired = incoming;
    layoutReady = false;
    try {
      tabStrip.replaceChildren();
      workspaces.splice(1);
      unassigned.members = [];
      restoreLayout(groups, true);
    } finally {
      layoutReady = true;
    }
    saveLayout({ fromPeer: true });
    revealTab();
    if (focusedTab)
      terminalTabs.find((tab) => tab.id === focusedTab)?.button.focus();
    if (samePane(typing, current) && document.activeElement === document.body) {
      if (selection) {
        const input = active.root.querySelector(".agentInput");
        if (input?.value === field.value) {
          input.focus({ preventScroll: true });
          input.setSelectionRange(...selection);
        }
      } else active.focus();
    }
  }

  function editing() {
    return (
      creating ||
      movingSession ||
      draggingTab ||
      document.querySelector(
        "dialog[open], #terminalTabs input, .confirmation, #panes.arranging, #contextActions:not([hidden]), .divider:active",
      )
    );
  }

  function markPending() {
    if (desired === base) delete sessionStorage.rexPendingRevision;
    else if (revision != null) sessionStorage.rexPendingRevision = revision;
  }

  // Serialize saves and fetches. A notification can arrive before the POST
  // response, and a second local edit can happen while either is in flight.
  async function sync() {
    if (busy || !layoutReady || !form.hidden) return;
    clearTimeout(pending);
    pending = null;
    busy = true;
    try {
      if (revision == null || latest > revision) {
        if (editing()) {
          pending = setTimeout(sync, 300);
          return;
        }
        const snapshot = await request();
        if (!layoutReady || editing()) return;
        if (snapshot.revision !== revision && snapshot.workspaces)
          accept(snapshot);
        else revision = snapshot.revision;
      } else if (desired !== base) {
        const sent = desired;
        const response = await request({
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ revision, workspaces: JSON.parse(sent) }),
        });
        if (response.workspaces) latest = response.revision;
        else {
          revision = response.revision;
          base = sent;
        }
      }
      markPending();
      warning?.();
      warning = null;
    } catch {
      if (!layoutReady) return;
      warn();
      pending = setTimeout(sync, 3000);
      return;
    } finally {
      busy = false;
      if (
        layoutReady &&
        !pending &&
        (revision == null || latest > revision || desired !== base)
      )
        pending = setTimeout(sync, 0);
    }
  }

  function save(snapshot) {
    remember(snapshot);
    const next = sharedLayout(snapshot);
    if (next === desired) return;
    const [first] = snapshot.workspaces;
    // An empty new device must not claim the initial import.
    if (
      !base &&
      !desired &&
      snapshot.workspaces.length === 1 &&
      first.tabs.length === 1 &&
      !first.tabs[0].layout.target &&
      !first.tabs[0].layout.children &&
      !first.tabs[0].name
    )
      base = next;
    desired = next;
    markPending();
    // Session actions can change membership and several panes in one turn.
    queueMicrotask(sync);
  }

  function watch(attempt = 0) {
    const endpoint = new URL("/api/sync/workspaces/events", location.href);
    endpoint.protocol = location.protocol === "https:" ? "wss:" : "ws:";
    const ws = (socket = new WebSocket(endpoint));
    ws.onmessage = ({ data }) => {
      if (ws !== socket) return;
      attempt = 0;
      latest = Math.max(latest, Number(data));
      sync();
    };
    ws.onclose = () => {
      if (ws === socket)
        retry = scheduleReconnect(attempt, () => watch(attempt + 1));
    };
  }
  function stop() {
    retry?.();
    socket?.close();
    socket = null;
    clearTimeout(pending);
    pending = null;
  }
  return { load, save, remember, watch, stop };
})();
