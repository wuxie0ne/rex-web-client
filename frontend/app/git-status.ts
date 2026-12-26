import { login } from "./auth.ts";
import { tr } from "./i18n.ts";

let gitStatus;

export function initGitStatus() {
  // Inspector reads always ask the selected host. Only passive consumers
  // (badges, terminal details, draft suggestions) read the bounded cache.
  const cache = new Map();
  type Request = { order: number; background?: AbortController };
  const pending = new Map<string, Request>();
  const key = (host, cwd) => host + ":" + cwd;
  const ttl = 60000;
  let scheduled, sequence = 0;

  // A workspace fetch may finish many directories within a single frame.
  function changed() {
    scheduled ??= requestAnimationFrame(() => {
      scheduled = undefined;
      window.dispatchEvent(new Event("ade-git-status"));
    });
  }

  function invalidate(host) {
    const affected = (id) => !host || id.startsWith(host + ":");
    for (const id of cache.keys()) {
      if (!affected(id)) continue;
      cache.delete(id);
      changed();
    }
    for (const [id, request] of pending) {
      if (!affected(id)) continue;
      request.background?.abort();
      pending.delete(id);
    }
  }
  window.addEventListener("ade-host-access", ({ detail }) => invalidate(detail));

  async function read(host, cwd, signal, base) {
    const id = key(host, cwd);
    const query = new URLSearchParams({ path: cwd });
    const request: Request = { order: ++sequence };
    if (base) query.set("base", base);
    else {
      // A background request must never displace an explicit inspector read.
      const previous = pending.get(id);
      if (!signal) {
        if (previous || Date.now() - cache.get(id)?.at < ttl / 2) return null;
        request.background = new AbortController();
        signal = AbortSignal.any([request.background.signal, AbortSignal.timeout(10000)]);
      }
      previous?.background?.abort();
      pending.set(id, request);
    }
    try {
      const res = await fetch("/api/" + host + "/files/git-status?" + query, { signal });
      if (signal?.aborted) return null;
      if (res.status === 401) {
        login();
        return null;
      }
      if (!res.ok) throw Error();
      const data = await res.json();
      if (signal?.aborted) return null;
      if (pending.get(id) === request) {
        let entry = { ...data, at: Date.now(), order: request.order };
        // A terminal in a subdirectory and a pane at the checkout root
        // represent one worktree. A late sibling read cannot rewind it.
        if (data.repo) {
          for (const [alias, old] of cache) {
            if (!alias.startsWith(host + ":") || !old.repo || old.root !== data.root) continue;
            if (old.order > entry.order) entry = old;
            cache.set(alias, entry);
          }
        }
        cache.delete(id);
        cache.set(id, entry);
        if (cache.size > 128) cache.delete(cache.keys().next().value);
        changed();
      }
      return data;
    } finally {
      if (pending.get(id) === request) pending.delete(id);
    }
  }

  function cached(host, cwd) {
    if (!host || !cwd) return;
    const cutoff = Date.now() - ttl;
    const exact = cache.get(key(host, cwd));
    if (exact && exact.at > cutoff) return exact;
    let match;
    for (const [id, item] of cache) {
      if (item.at <= cutoff || !item.repo || !id.startsWith(host + ":")) continue;
      if (cwd !== item.root && !cwd.startsWith(item.root + "/")) continue;
      if (!match || item.root.length > match.root.length ||
          (item.root === match.root && item.at > match.at)) match = item;
    }
    return match;
  }

  function recent(host, cwd) {
    const entry = cached(host, cwd);
    if (!entry?.repo || !entry.items?.length) return [];
    return entry.items.map((item) => ({
      path: entry.root + "/" + item.path,
      kind: "file",
      status: item.status.trim() || "M",
      source: "git",
    }));
  }

  function summary(directories) {
    const repos = new Map();
    for (const { host, cwd } of directories) {
      const entry = cached(host, cwd);
      if (entry?.repo && entry.root) repos.set(key(host, entry.root), entry);
    }
    if (!repos.size) return null;
    let count = 0;
    for (const repo of repos.values()) count += repo.items?.length || 0;
    return {
      branch: repos.values().next().value.branch || tr("游离 HEAD"),
      count,
    };
  }

  gitStatus = { read, recent, summary, invalidate };
}

export { gitStatus };
