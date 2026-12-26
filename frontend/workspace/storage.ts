// One-way import for data written by the last split-layout release. All
// controllers read and write only the current namespace. Never transfer a
// login, activity timestamp or lock notification to the new session.
type Store = Pick<Storage, "getItem" | "setItem" | "removeItem">;

function move(store: Store, name: string, keys = ["rex" + name]) {
  const destination = "portico" + name;
  if (store.getItem(destination) !== null) return;
  for (const key of keys) {
    const value = store.getItem(key);
    if (value === null) continue;
    store.setItem(destination, value);
    for (const old of keys) store.removeItem(old);
    return;
  }
}

export function importWorkspaceData(device: Store, tab: Store) {
  for (const key of ["TerminalInput", "ReviewComments", "ReviewVersions", "ReadAgentFailures", "LayoutConflict"])
    move(tab, key);
  move(tab, "Layout", ["rexCommitLayout", "layout"]);
  move(tab, "PendingRevision");
  move(device, "Layout", ["rexCommitLayout", "rexLayout"]);
  for (const key of ["Appearance", "Language", "Idle", "Notifications", "SessionView", "DraftHeight"])
    move(device, key);

  if (device.getItem("porticoWorkspacePresets") !== null) return;
  const plain = device.getItem("rexWorkspacePresets");
  const pinned = device.getItem("rexCommitPresets");
  if (plain === null && pinned === null) return;
  let presets: unknown, comparisons: unknown;
  try {
    presets = JSON.parse(plain ?? "[]");
    comparisons = JSON.parse(pinned ?? "[]");
  } catch {
    return;
  }
  if (!Array.isArray(presets) || !Array.isArray(comparisons)) return;
  for (const entry of comparisons) {
    if (!entry || !Number.isInteger(entry.index)) return;
    const { index, ...item } = entry;
    presets.splice(index, 0, item);
  }
  device.setItem("porticoWorkspacePresets", JSON.stringify(presets));
  device.removeItem("rexWorkspacePresets");
  device.removeItem("rexCommitPresets");
}
