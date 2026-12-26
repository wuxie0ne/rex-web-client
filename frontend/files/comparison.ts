import { record, validResource } from "../workspace/target.ts";

interface Comparison {
  path: string;
  base?: string;
  head?: string;
}

function comparisonItem(item: unknown) {
  return record(item) && typeof item.status === "string" && ["A", "D", "M", "T"].includes(item.status) &&
    typeof item.path === "string" && !!item.path && !/^\.git(?:\/|$)/.test(item.path) &&
    validResource("preview", "/" + item.path);
}

// Older hosts may ignore an unknown parameter and return working changes.
// Match the requested pair independently on both the list and the patch.
export function matchesComparison(data: unknown, { path, base, head }: Comparison, file?: string) {
  return record(data) && data.repo === true && data.root === path && data.base === base &&
    data.head === head && typeof data.truncated === "boolean" && (file
      ? data.file === file && typeof data.diff === "string"
      : Array.isArray(data.items) && data.items.every(comparisonItem));
}

// A reference to a working diff can acquire its base from the first read.
// Never let that exception substitute a different pinned comparison.
export function readPatchReference(source: Comparison & { file: string }, data: unknown) {
  if (!record(data) || data.repo !== true || data.root !== source.path || data.file !== source.file)
    return "changed";
  if (!Object.hasOwn(data, "base")) return "unsupported";
  if (typeof data.base !== "string" || !validResource("changes", source.path, data.base, source.head) ||
      !matchesComparison(data, { ...source, base: source.base ?? data.base }, source.file) ||
      typeof data.diff !== "string" || typeof data.truncated !== "boolean") return "changed";
  if (data.diff.length > 256 << 10) return "large";
  return { base: data.base, partial: data.truncated, text: data.diff };
}
