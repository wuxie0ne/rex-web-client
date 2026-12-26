import { joinPath } from "./paths.ts";

type EditorLocation = { host: string; path: string; start: number; end: number; text: string };

export function workingFile<T extends { path: string }>(
  location: EditorLocation, host: string, root: string, items: readonly T[],
) {
  if (location.host !== host) return;
  return items.find(item => joinPath(root, item.path) === location.path);
}

// CodeMirror normalizes line endings. Do not infer coordinates from the
// nearest hunk or an old-side line when the working copy cannot be verified.
export function workingRange(location: EditorLocation, snapshot: unknown, after: Pick<ReadonlySet<number>, "size" | "has">) {
  if (typeof snapshot !== "string" || snapshot.replace(/\r\n?/g, "\n") !== location.text) return;
  const { start, end } = location;
  if (end < start || end - start >= after.size) return;
  for (let n = start; n <= end; n++) if (!after.has(n)) return;
  return { start, end };
}
