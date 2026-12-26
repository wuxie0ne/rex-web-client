import { joinPath } from "./paths.ts";

const fold = (text: string) => text.normalize("NFC").toLowerCase();

function indexFile(path: string) {
  const name = path.slice(path.lastIndexOf("/") + 1);
  return { path, name, key: fold(path), leaf: fold(name) };
}

type IndexedFile = ReturnType<typeof indexFile>;

export function createFileSearch(root: string, paths: readonly string[]) {
  const files = paths.map(indexFile);
  const prefix = joinPath(root, "");
  const limit = 50;
  let previous = "";
  let matches: IndexedFile[] = [];

  return (text: string) => {
    let query = text.trim();
    if (query.startsWith("/")) {
      if (!query.startsWith(prefix)) return { rows: [], count: 0, line: undefined };
      query = query.slice(prefix.length);
    }
    query = query.replace(/^\.\//, "");
    // A literal colon in a filename takes precedence over a line suffix.
    const suffix = /:([1-9]\d{0,8})$/.exec(query);
    let line: number | undefined;
    if (suffix && !files.some((file) => file.path === query || file.name === query)) {
      line = Number(suffix[1]);
      query = query.slice(0, suffix.index);
    }
    const key = fold(query);
    const terms = /[\s/]/.test(key) && key.split(/[\s/]+/).filter(Boolean);
    // Reuse matches only for a refinement, retaining even the hidden results.
    const candidates = previous && key.startsWith(previous) ? matches : files;
    previous = key;
    matches = [];
    const groups = Array.from({ length: 6 }, (): IndexedFile[] => []);
    for (const file of candidates) {
      const rank = !key || file.path === query ? 0 : file.key === key || file.leaf === key ? 1
        : file.leaf.startsWith(key) ? 2 : file.leaf.includes(key) ? 3
        : file.key.includes(key) ? 4
        : terms && terms.every((part) => file.key.includes(part)) ? 5 : -1;
      if (rank < 0) continue;
      matches.push(file);
      const group = groups[rank]!;
      if (group.length < limit) group.push(file);
    }
    return { rows: groups.flat().slice(0, limit), count: matches.length, line };
  };
}
