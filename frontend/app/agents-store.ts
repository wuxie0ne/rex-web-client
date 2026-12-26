import { agentReceiptLookup, agentSnapshot, agentSummariesChanged } from "../agents/conversations.ts";
import { login } from "./auth.ts";
import { activeHosts, deniedHosts, setHostDenied } from "./machines.ts";

type Transcript = NonNullable<Parameters<typeof agentSnapshot>[2]>;
type AgentMessage = Transcript["messages"][number] & {
  id?: string;
  status?: string;
  review?: { source: string };
};

export interface AgentView {
  id: string;
  render(): void;
  showReport?(report?: string): void;
  detail?: Omit<Transcript, "messages"> & {
    messages: AgentMessage[];
    permissions?: { id: string }[];
  } | null;
}

type AgentResponse = Parameters<typeof agentSnapshot>[0] & {
  revision: number;
  profiles: string[];
  capabilities?: Record<string, boolean>;
};

let agentStore;

export function initAgentsStore() {
  // One watcher per ADE host, independent of terminal connections. A visible
  // conversation gets a transcript. Background agents only need summary rows.
  const hosts = new Map();
  const endpoint = (host) => "/api/ade/" + encodeURIComponent(host.id) + "/agents";

  async function read(host, view, signal, since?) {
    const id = view?.id;
    const previous = view?.detail;
    const detailSince = previous?.revision;
    const query = new URLSearchParams();
    if (id) query.set("id", id);
    if (since != null) query.set("since", since);
    if (detailSince != null) query.set("detail_since", detailSince);
    const last = previous?.messages.at(-1);
    if (detailSince != null && last?.kind === "agent") query.set("tail", "1");
    const res = await fetch(endpoint(host) + "?" + query, { signal });
    if (res.status === 401 && !signal.aborted) login();
    if (!signal.aborted && res.headers.get("X-ADE-Error") === "credentials")
      setHostDenied(host.id, true);
    if (!res.ok) throw Error();
    const response: AgentResponse = await res.json();
    return { ...response, ...agentSnapshot(response, id, previous) };
  }

  function refresh(host, delay = 0) {
    if (host.lifetime.signal.aborted || deniedHosts.has(host.id)) return;
    clearTimeout(host.timer);
    host.poll?.abort();
    host.timer = setTimeout(() => poll(host), delay);
  }

  window.addEventListener("ade-host-access", ({ detail: id }) => {
    const host = hosts.get(id);
    if (!host) return;
    if (!deniedHosts.has(id)) return refresh(host);
    clearTimeout(host.timer);
    host.poll?.abort();
    host.online = false;
    host.update();
    window.dispatchEvent(new Event("ade-agents-changed"));
  });

  async function poll(host) {
    const started = performance.now();
    const controller = (host.poll = new AbortController());
    const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(12000)]);
    const views = [...host.views];
    // Many remote machines can exhaust the browser's per-origin HTTP pool
    // with long polls. Leave room for desktop input and mobile replies.
    const wait = hosts.size <= 2;
    let redraw;
    const dirty = [];
    try {
      // Fold one visible conversation into the list poll. Older hosts can
      // return it on first open but would resend it on every idle timeout.
      const primary = views.find((view) => view.detail === undefined) ??
        (host.capabilities.conditional_detail
          ? views.find((view) => host.rows.get(view.id)?.state === "running") ?? views[0]
          : null);
      const snapshot = await read(
        host,
        primary,
        signal,
        wait && host.online ? host.revision : null,
      );
      const rows = new Map(snapshot.agents.map((a) => [a.id, a]));
      // An open conversation and its permission dialog can observe the
      // same agent. Use one detail read per revision in this poll.
      const reads = new Map();
      if (snapshot.detail) reads.set(primary.id, snapshot);
      const details = await Promise.all(
        views.map(async (view) => {
          const row = rows.get(view.id);
          if (!row) return null;
          if (view.detail && view.detail.revision === row.revision)
            return view.detail;
          if (!reads.has(view.id)) reads.set(view.id, read(host, view, signal));
          const { detail } = await reads.get(view.id);
          return detail;
        }),
      );
      if (controller.signal.aborted) return;
      const summariesChanged = agentSummariesChanged(host.rows, snapshot.agents);
      const capabilities = snapshot.capabilities || {};
      redraw = !host.online || summariesChanged ||
        JSON.stringify(host.profiles) !== JSON.stringify(snapshot.profiles) ||
        JSON.stringify(host.capabilities) !== JSON.stringify(capabilities);
      if (!host.online) host.connection = Symbol();
      host.online = true;
      host.revision = snapshot.revision;
      host.profiles = snapshot.profiles;
      host.capabilities = capabilities;
      host.rows = rows;
      for (const [i, view] of views.entries()) {
        if (view.detail !== details[i]) dirty.push(view);
        view.detail = details[i];
      }
    } catch {
      if (controller.signal.aborted) return;
      redraw = host.online !== false;
      host.online = false;
    }
    const streaming = views.some((view) => host.rows.get(view.id)?.state === "running");
    // Count network time towards the streaming interval. A slow connection
    // already spaces requests out, and each host still has just one poll.
    const delay = streaming ? Math.max(0, 160 - (performance.now() - started))
      : wait ? 160 : views.length ? 1000 : 3500;
    refresh(host, host.online ? delay : 3000);
    if (redraw) {
      host.update();
      // A host with no live agents can still offer launch profiles.
      window.dispatchEvent(new Event("ade-agents-changed"));
    } else for (const view of dirty) view.render();
  }

  // Key each user gesture once. A lost acknowledgement does not tell us
  // whether an agent accepted the turn, so only the reads are retried.
  async function post(host, action, signal) {
    if (deniedHosts.has(host.id)) throw Error("unavailable");
    const closed = host.lifetime.signal;
    const discovery = action.action === "discover";
    const preview = action.action === "preview_review" || action.action === "review_changes";
    // A manual lookup can only read the receipt of the original submission.
    const key = action.action.startsWith("lookup_") ? action.key : crypto.randomUUID();
    if (!key) throw Error("unconfirmed");
    const unavailable = discovery ? "history_unavailable" : preview ? "review_unavailable" : "unconfirmed";
    async function request(kind) {
      const signals = [closed, AbortSignal.timeout(kind.startsWith("lookup_") ? 5000 : 30000)];
      if ((discovery || preview) && signal) signals.push(signal);
      let res, data;
      try {
        res = await fetch(endpoint(host), {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ ...action, action: kind, key }),
          signal: AbortSignal.any(signals),
        });
        if (res.status === 401 && !closed.aborted) login();
        if (!closed.aborted && res.headers.get("X-ADE-Error") === "credentials")
          setHostDenied(host.id, true);
        data = await res.json();
      } catch {
        throw Error(unavailable);
      }
      const matches = discovery
        ? Array.isArray(data?.sessions) && data.cwd?.startsWith("/")
        : data?.id && (!action.id || data.id === action.id);
      if (!res.ok || !matches) throw Error(data?.error || unavailable);
      return data;
    }
    try {
      return await request(action.action);
    } catch (err) {
      if (err.message !== "unconfirmed") throw err;
      const kind = agentReceiptLookup(action.action, host.capabilities);
      if (!kind) throw err;
      // Only the exact same payload and key can identify this recipient.
      // Missing receipts never authorize a second turn.
      err.receipt = { ...action, action: kind, key };
      if (closed.aborted) throw err;
      try {
        return await request(kind);
      } catch {
        throw err;
      }
    } finally {
      if (!discovery && !preview) refresh(host);
    }
  }

  function close(host) {
    host.lifetime.abort();
    clearTimeout(host.timer);
    host.poll?.abort();
    hosts.delete(host.id);
  }

  function watch(update) {
    const enabled = new Set(activeHosts().map((h) => h.id));
    for (const host of hosts.values()) if (!enabled.has(host.id)) close(host);
    for (const id of enabled) {
      if (hosts.has(id)) continue;
      const host = {
        id,
        lifetime: new AbortController(),
        rows: new Map(),
        views: new Set<AgentView>(),
        capabilities: {},
        profiles: [],
        update() {
          update();
          for (const view of host.views) view.render();
        },
      };
      hosts.set(id, host);
      refresh(host);
    }
    update();
  }

  function subscribe(host, view) {
    host.views.add(view);
    host.revision = null;
    refresh(host);
    return () => {
      host.views.delete(view);
      refresh(host);
    };
  }

  agentStore = {
    hosts, watch, post, subscribe,
    stop() {
      for (const host of hosts.values()) close(host);
    },
  };
}

export { agentStore };
