export type Session = { host: string; session_id: string };
type Resource = { path: string } & (
  | { kind: "preview" | "files" | "changes"; base?: never; head?: never }
  | { kind: "changes"; base: string; head?: string }
);
export type Target = Session & { block_id: string; label?: string | null; view?: Resource };

export function record(value: unknown): value is Record<string, unknown> {
  return !!value && typeof value === "object" && !Array.isArray(value);
}

const resourceKinds = new Set(["files", "changes", "preview"]);

// Match the host file API. A malformed path must not prevent future layout updates.
export function validResource(kind: unknown, path: unknown, base?: unknown, head?: unknown) {
  const commit = (id: unknown): id is string =>
    typeof id === "string" && /^[0-9a-f]{40}(?:[0-9a-f]{24})?$/.test(id);
  return typeof kind === "string" && resourceKinds.has(kind) &&
    (base === undefined ? head === undefined : kind === "changes" && commit(base) &&
      (head === undefined || (commit(head) && head.length === base.length))) &&
    typeof path === "string" && path.startsWith("/") &&
    !/[\\\0]/.test(path) && new TextEncoder().encode(path).length <= 4095 &&
    (path === "/" || path.slice(1).split("/").every(part => part && part !== "." && part !== ".."));
}

export function isResource(t: unknown): t is Target & { view: Resource } {
  return record(t) && t.view !== undefined && validTarget(t);
}

export function validTarget(t: unknown): t is Target {
  if (!record(t) ||
      typeof t.host !== "string" || !t.host ||
      typeof t.session_id !== "string" || !t.session_id ||
      typeof t.block_id !== "string" || !t.block_id ||
      (t.label != null && typeof t.label !== "string")) return false;
  if (t.view === undefined) return !t.session_id.startsWith("view:");
  return t.session_id === "view:" + t.block_id && record(t.view) &&
    validResource(t.view.kind, t.view.path, t.view.base, t.view.head);
}

export function agentTarget(host: string, id: string, label?: string): Target {
  return { host, session_id: "agent:" + id, block_id: id, label };
}
export function isAgent(t?: Target | null) {
  return !!t && t.session_id === "agent:" + t.block_id;
}
export function isHostTerminal(t?: Target | null) {
  return !!t && t.session_id === "term:" + t.block_id;
}
export function isTerminal(t?: Target | null) {
  return !!t && !isAgent(t) && !isResource(t);
}

export const sessionKey = (t: Session) => JSON.stringify([t.host, t.session_id]);
export const paneKey = (t: Target) => JSON.stringify([t.host, t.session_id, t.block_id]);
export function sameSession(a?: Session | null, b?: Session | null) {
  return !!a && !!b && a.host === b.host && a.session_id === b.session_id;
}

// A pinned comparison can change without changing the view's storage key.
export function samePane(a?: Target | null, b?: Target | null) {
  return !!a && !!b && sameSession(a, b) && a.block_id === b.block_id &&
    a.view?.kind === b.view?.kind && a.view?.path === b.view?.path &&
    a.view?.base === b.view?.base && a.view?.head === b.view?.head;
}
