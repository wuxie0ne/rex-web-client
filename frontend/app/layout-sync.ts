import { revisionFeed } from "../transport/revisions.ts";
import { LayoutJournal, personalize, sharedLayout } from "../workspace/sync.ts";
import { samePane } from "../workspace/target.ts";
import { form, login } from "./auth.ts";
import { storedJSON } from "./dom.ts";
import { tr } from "./i18n.ts";
import { creating, undoNotice } from "./sessions.ts";
import {
  draggingTab,
  layoutReady,
  restoreLayout,
  revealTab,
  saveLayout,
  setLayoutReady,
  tabStrip,
  terminalTabs,
  unassigned,
  workspaces,
} from "./tabs.ts";
import { active, currentTarget } from "./workspace.ts";
import { movingSession } from "./workspaces.ts";

let layoutSync;

export function initLayoutSync() {
  const url = "/api/workspaces";
  const journal = new LayoutJournal();
  let lifetime = new AbortController();
  let busy = false;
  let pending, warning;
  const tabCache = () => sessionStorage.porticoLayout;
  function local() {
    const tab = storedJSON(tabCache());
    if (tab?.workspaces?.[0]?.id === "unassigned") return tab;
    const device = storedJSON(localStorage.porticoLayout);
    if (device?.workspaces?.[0]?.id === "unassigned") return device;
  }

  function remember(snapshot) {
    const value = JSON.stringify(snapshot);
    for (const store of [sessionStorage, localStorage])
      if (store.porticoLayout !== value) store.porticoLayout = value;
  }

  async function request(options?) {
    const { signal } = lifetime;
    const res = await fetch(url, {
      signal: AbortSignal.any([signal, AbortSignal.timeout(10000)]),
      ...options,
    });
    signal.throwIfAborted();
    if (res.status === 401) login();
    if (!res.ok && res.status !== 409) throw Error();
    const snapshot = await res.json();
    signal.throwIfAborted();
    return snapshot;
  }

  function warn() {
    warning ??= undoNotice(
      tr("工作区尚未同步，将自动重试"),
      null,
      30000,
      () => (warning = null),
    );
  }

  function load(snapshot) {
    const saved = local();
    try {
      const base = journal.load(snapshot);
      if (snapshot.workspaces) {
        if (saved?.workspaces && sessionStorage.porticoPendingRevision != null) {
          if (Number(sessionStorage.porticoPendingRevision) === snapshot.revision)
            return saved;
          if (sharedLayout(saved) !== base) conflict();
          delete sessionStorage.porticoPendingRevision;
        }
        return personalize(snapshot.workspaces, saved);
      }
    } catch {
      if (form.hidden) warn();
    }
    return saved;
  }

  function conflict() {
    sessionStorage.porticoLayoutConflict = tabCache();
    undoNotice(
      tr("工作区有冲突，已加载服务端布局，本地副本保留在此标签页"),
      null,
      10000,
    );
  }

  function accept(snapshot, minimum) {
    const update = journal.receive(snapshot, minimum);
    if (!update) return;
    if (update.conflict) conflict();
    const focusedTab = terminalTabs.find(
      (tab) => tab.button === document.activeElement,
    )?.id;
    const field = document.activeElement;
    const typing = field?.matches(".terminalInput, .agentInput") && currentTarget();
    const selection = field instanceof HTMLTextAreaElement && field.matches(".agentInput") && {
      value: field.value,
      start: field.selectionStart,
      end: field.selectionEnd,
      direction: field.selectionDirection,
    };
    const groups = personalize(update.workspaces, local(), workspaces);
    setLayoutReady(false);
    try {
      tabStrip.replaceChildren();
      workspaces.splice(1);
      unassigned.members = [];
      restoreLayout(groups, true);
    } finally {
      setLayoutReady(true);
    }
    saveLayout({ fromPeer: true });
    revealTab();
    if (focusedTab)
      terminalTabs.find((tab) => tab.id === focusedTab)?.button.focus();
    if (samePane(typing, currentTarget()) && document.activeElement === document.body) {
      if (selection) {
        const input = active.root.querySelector(".agentInput");
        if (input?.value === selection.value) {
          input.focus({ preventScroll: true });
          input.setSelectionRange(selection.start, selection.end, selection.direction);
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
    const revision = journal.pendingRevision;
    if (revision === null) delete sessionStorage.porticoPendingRevision;
    else if (revision !== undefined) sessionStorage.porticoPendingRevision = revision;
  }

  // Serialize saves and fetches. A notification can arrive before the POST
  // response, and a second local edit can happen while either is in flight.
  async function sync() {
    if (busy || !layoutReady || !form.hidden) return;
    clearTimeout(pending);
    pending = null;
    const { signal } = lifetime;
    busy = true;
    try {
      const action = journal.next();
      if (action?.kind === "read") {
        if (editing()) {
          pending = setTimeout(sync, 300);
          return;
        }
        const snapshot = await request();
        if (!layoutReady || editing()) return;
        accept(snapshot, action.minimum);
      } else if (action?.kind === "write") {
        const { revision, sent } = action;
        const response = await request({
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ revision, workspaces: JSON.parse(sent) }),
        });
        journal.acknowledge(action, response);
      }
      markPending();
      warning?.();
      warning = null;
    } catch {
      if (signal.aborted || !layoutReady) return;
      warn();
      pending = setTimeout(sync, 3000);
      return;
    } finally {
      busy = false;
      if (layoutReady && !pending && journal.next())
        pending = setTimeout(sync, 0);
    }
  }

  function save(snapshot) {
    remember(snapshot);
    if (!journal.stage(snapshot)) return;
    markPending();
    // Session actions can change membership and several panes in one turn.
    queueMicrotask(sync);
  }

  const feed = revisionFeed("workspaces", (revision) => {
    journal.notify(revision);
    sync();
  });
  function stop() {
    lifetime.abort();
    lifetime = new AbortController();
    feed.stop();
    clearTimeout(pending);
    pending = null;
  }
  layoutSync = { load, save, remember, watch: feed.start, stop };
}

export { layoutSync };
