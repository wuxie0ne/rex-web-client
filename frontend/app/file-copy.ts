import { joinPath } from "../files/paths.ts";
import { tr } from "./i18n.ts";
import { displayHost } from "./machines.ts";
import { draggedFile } from "./paths.ts";
import { transfers } from "./transfers.ts";
import { confirmAction, small } from "./workspace.ts";

// Only the original tree can confirm the drop. Once queued, the transfer
// owns its host and paths even if the user closes the pane.
export function bindFileCopy({ area, host, path, signal, refresh }) {
  let highlight;
  function clearDrop() {
    highlight?.classList.remove("copyTarget");
    highlight = null;
  }
  function targetFor(e) {
    const source = draggedFile(e);
    if (!source || source.host === host || small.matches) return;
    const row = e.target.closest(".resourceEntry");
    if (row && row.dataset.kind !== "dir") return;
    e.stopPropagation();
    e.preventDefault();
    e.dataTransfer.dropEffect = "copy";
    return { source, anchor: row || area, folder: row?.dataset.path || path };
  }
  area.addEventListener("dragover", (event) => {
    const target = targetFor(event);
    if (target?.anchor === highlight) return;
    clearDrop();
    highlight = target?.anchor;
    highlight?.classList.add("copyTarget");
  }, { signal });
  area.addEventListener("dragleave", (e) => {
    if (!area.contains(e.relatedTarget)) clearDrop();
  }, { signal });
  area.addEventListener("drop", (event) => {
    clearDrop();
    const target = targetFor(event);
    if (!target) return;
    const { source, folder, anchor } = target;
    const destination = joinPath(folder, source.path.split("/").pop());
    const describe = (id, file) => displayHost(id) + " (" + id + ") · " + file;
    confirmAction(anchor, {
      title: tr("跨主机复制文件？"),
      detail: describe(source.host, source.path) + " → " + describe(host, destination)
        + " · " + tr("仅复制内容，不覆盖同名文件。"),
      accept: tr("复制"),
      run() {
        if (!signal.aborted) transfers.copy(source, host, destination, (key) => {
          if (key === "跨主机复制完成") refresh();
        });
      },
    });
  }, { signal });
  signal.addEventListener("abort", clearDrop, { once: true });
}
