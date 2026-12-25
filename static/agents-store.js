// One watcher per ADE host, independent of terminal connections. A visible
// conversation gets a transcript. Background agents only need summary rows.
const agentStore = (() => {
  const hosts = new Map();
  const endpoint = (host) => "/api/ade/" + encodeURIComponent(host.id) + "/agents";

  async function read(host, view, signal, since) {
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
    const snapshot = await res.json();
    if (snapshot.detail?.append != null) {
      const { base, append, ...detail } = snapshot.detail;
      if (base !== detailSince || last?.kind !== "agent" ||
          detail.id !== previous.id || typeof append !== "string") throw Error();
      // Keep the exact base immutable for concurrent readers and cancelled polls.
      detail.messages = previous.messages.slice();
      detail.messages[detail.messages.length - 1] = { ...last, text: last.text + append };
      snapshot.detail = detail;
    }
    if (snapshot.detail) {
      // A second pane's GET can already include tokens newer than the list
      // poll. Pair the text with its own response's offset key, or the next
      // append could repeat those tokens.
      snapshot.detail.revision = snapshot.agents.find((a) => a.id === id)?.revision;
    }
    return snapshot;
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
      if (snapshot.detail) {
        if (!primary || snapshot.detail.id !== primary.id) throw Error();
        reads.set(primary.id, snapshot);
      }
      const details = await Promise.all(
        views.map(async (view) => {
          const row = rows.get(view.id);
          if (!row) return null;
          if (view.detail && view.detail.revision === row.revision)
            return view.detail;
          if (!reads.has(view.id)) reads.set(view.id, read(host, view, signal));
          const { detail } = await reads.get(view.id);
          if (detail && detail.id !== view.id) throw Error();
          return detail;
        }),
      );
      if (controller.signal.aborted) return;
      // A stream token changes revision, but task pickers only depend on
      // the list, metadata, permissions and state of each agent.
      const summariesChanged =
        rows.size !== host.rows.size ||
        snapshot.agents.some((row) => {
          const old = host.rows.get(row.id);
          return !old || Object.keys(old).length !== Object.keys(row).length || Object.keys(row).some(
            (key) => key !== "revision" && row[key] !== old[key],
          );
        });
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

  function lookupFor(action, capabilities) {
    if (capabilities.action_receipts &&
        ["prompt", "delegate", "request_report", "reply"].includes(action))
      return "lookup_" + action;
    if (capabilities.review_receipts) {
      if (action === "request_review") return "lookup_review";
      if (action === "summarize_checked") return "lookup_summary";
    }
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
      const kind = lookupFor(action.action, host.capabilities);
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
    const enabled = new Set(activeHosts().filter((h) => h.runtime === "ade").map((h) => h.id));
    for (const host of hosts.values()) if (!enabled.has(host.id)) close(host);
    for (const id of enabled) {
      if (hosts.has(id)) continue;
      const host = {
        id,
        lifetime: new AbortController(),
        rows: new Map(),
        views: new Set(),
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

  return {
    hosts, watch, post, subscribe,
    stop() {
      for (const host of hosts.values()) close(host);
    },
  };
})();
