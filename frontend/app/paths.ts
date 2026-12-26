import { draftReference, joinPath, parentPath, relativePath, shellPath } from "../files/paths.ts";
import { isAgent } from "../workspace/target.ts";
import { login } from "./auth.ts";
import { $, element, icon, localKey } from "./dom.ts";
import { acceptsDraft, canTypeInTerminal } from "./draft-target.ts";
import { quoteFileToDraft, revealTerminal } from "./files.ts";
import { tr } from "./i18n.ts";
import { displayHost, hostBadge, machine } from "./machines.ts";
import { terminalDirectory, terminalURL } from "./sessions.ts";
import { mac } from "./shortcuts.ts";
import { active, focusPane, navigate, page, small } from "./workspace.ts";

let cancelPathPick;
let pickPaths;

// Path references never leave their source host. Quotes are for POSIX shells,
// and go through the same bracketed-paste path as text typed into a draft.
function checkedPath(value) {
  if (value === null) throw Error(tr("此路径包含控制字符，无法粘贴"));
  return value;
}
export function quotePath(path) {
  return checkedPath(shellPath(path));
}
export function fileReference(cwd, path, start, end) {
  return checkedPath(draftReference(cwd, path, start, end));
}
function addPaths(pane, paths, draft) {
  if (!canTypeInTerminal(pane)) return false;
  const value = paths.map(quotePath).join(" ");
  if (active !== pane) focusPane(pane);
  if (page !== "panes") navigate("panes");
  revealTerminal?.();
  if (draft) pane.draft.insert(value);
  else {
    pane.term.paste(value);
    pane.focus({ terminal: true });
  }
  return true;
}
export function pathActions(id, path) {
  const pane = active,
    target = pane.target,
    generation = pane.generation;
  if (!acceptsDraft(pane) || target.host !== id) return [];
  if (isAgent(target))
    return [[tr("插入到输入框"), "pencil", () => {
      if (active === pane && pane.generation === generation && pane.target === target)
        quoteFileToDraft?.(id, path);
    }]];
  const insert = (draft) => {
    if (
      pane !== active ||
      pane.generation !== generation ||
      target !== pane.target
    )
      return;
    try {
      addPaths(pane, [path], draft);
    } catch (e) {
      pane.notice(e.message, "error", 3500);
    }
  };
  return [
    [tr("插入到终端"), "terminal", () => insert(false)],
    [tr("插入到输入框"), "pencil", () => insert(true)],
  ];
}
let draggedPath;
export function draggablePath(el, host, path, size) {
  el.draggable = true;
  el.ondragstart = (e) => {
    e.dataTransfer.effectAllowed = "copy";
    e.dataTransfer.setData("application/x-portico-path", "1");
    draggedPath = { host, path, size };
  };
  el.ondragend = () => (draggedPath = null);
}
// Accept only files dragged from this document. External drags cannot
// supply a host or a path by forging a dataTransfer string.
export function draggedFile(event) {
  if (Number.isSafeInteger(draggedPath?.size) && draggedPath.size >= 0 &&
      event.dataTransfer.types.includes("application/x-portico-path"))
    return draggedPath;
}
export function bindPathDrop(pane) {
  const root = pane.root;
  const pathDrop = (e) =>
    draggedPath && e.dataTransfer.types.includes("application/x-portico-path");
  root.addEventListener("dragover", (e) => {
    if (!pathDrop(e) && !e.dataTransfer.types.includes("Files")) return;
    e.preventDefault();
    const valid =
      canTypeInTerminal(pane) &&
      (!pathDrop(e) || draggedPath.host === pane.target.host);
    e.dataTransfer.dropEffect = valid ? "copy" : "none";
    root.classList.toggle("dropPath", !!valid);
  });
  root.addEventListener("dragleave", (e) => {
    if (!root.contains(e.relatedTarget)) root.classList.remove("dropPath");
  });
  root.addEventListener(
    "drop",
    (e) => {
      root.classList.remove("dropPath");
      const drag = pathDrop(e) && draggedPath;
      if (drag && pane.target?.view?.kind === "files") return;
      const files = Array.from(e.dataTransfer.files);
      if (!drag && !files.length) return;
      e.preventDefault();
      e.stopPropagation();
      if (!canTypeInTerminal(pane)) return;
      if (!drag) {
        if (
          Array.from(e.dataTransfer.items as DataTransferItemList).some(
            (item) => item.webkitGetAsEntry?.()?.isDirectory,
          )
        ) {
          pane.notice(tr("仅支持添加文件，请先将文件夹打包"), "info", 3500);
          return;
        }
        if (active !== pane) focusPane(pane);
        pane.draft.attach(files);
        return;
      }
      if (drag.host !== pane.target.host)
        return pane.notice(tr("文件与终端位于不同机器"), "error", 3000);
      const draft =
        e.shiftKey ||
        !!e.target.closest('.terminalDraft,[data-part="draftOpen"]');
      try {
        addPaths(pane, [drag.path], draft);
      } catch (err) {
        pane.notice(err.message, "error", 3500);
      }
    },
    true,
  );
}

export function initPaths() {
  (() => {
    const dialog = $("#pathPicker"),
      list = $("#pathResults"),
      input = $("#pathQuery");
    const selected = $("#pathSelection"),
      apply = $("#pickApply"),
      folder = $("#pickFolder");
    const location = $("#pathLocation bdi"),
      format = $("#pathStyle");
    const [up, home] = dialog.querySelectorAll("#pathLocation button");
    const selection = new Map();
    let job,
      folderPath,
      base,
      files = [],
      controller,
      debounce,
      remoteFilter = false,
      truncated = false;
    function live(operation) {
      return (
        job === operation &&
        !!job &&
        dialog.open &&
        active === job.pane &&
        job.generation === active.generation &&
        job.target === active.target &&
        canTypeInTerminal(active)
      );
    }
    function cancelVerification() {
      job?.verify?.abort();
      if (job) job.verify = null;
      apply.disabled = !selection.size;
    }
    function close() {
      if (!job) return;
      const { draft, cursor } = job;
      cancelVerification();
      controller?.abort();
      clearTimeout(debounce);
      job = null;
      selection.clear();
      files = [];
      selected.replaceChildren();
      list.replaceChildren();
      input.value = "";
      if (dialog.open) dialog.close();
      if (draft) {
        draft.focus();
        draft.setSelectionRange(...cursor);
      }
    }
    dialog.querySelector(".closeTool").onclick = close;
    dialog.oncancel = close;
    dialog.onclose = () => {
      if (!dialog.open) close();
    };
    cancelPathPick = (pane) => {
      if (job?.pane === pane) close();
    };
    function drawSelection() {
      selected.replaceChildren();
      for (const [path, name] of selection) {
        const btn = element("button", "", selected);
        element("span", name, btn);
        icon(btn, "x");
        btn.title = path;
        btn.setAttribute("aria-label", tr("移除路径") + " " + name);
        btn.onclick = () => toggle(path);
      }
      apply.disabled = !selection.size || !!job?.verify;
      apply.textContent =
        tr("插入") + (selection.size ? " (" + selection.size + ")" : "");
      for (const b of list.querySelectorAll("[data-path]"))
        b.setAttribute("aria-pressed", String(selection.has(b.dataset.path)));
      folder.setAttribute("aria-pressed", String(selection.has(folderPath)));
    }
    function toggle(path) {
      cancelVerification();
      if (selection.has(path)) selection.delete(path);
      else selection.set(path, path.split("/").pop() || "/");
      drawSelection();
    }
    function draw() {
      list.replaceChildren();
      const q = input.value.trim().toLowerCase();
      const entries = files.filter((item) => item.name.toLowerCase().includes(q));
      if (truncated) element("p", tr("目录条目过多，请输入文件名前缀"), list);
      if (!entries.length) element("p", tr(q ? "没有匹配文件" : "空目录"), list);
      function more(start) {
        for (const { name, kind } of entries.slice(start, start + 100)) {
          const path = joinPath(folderPath, name);
          const row = element("div", "", list);
          const check = element("button", "", row);
          check.dataset.path = path;
          icon(check, "check");
          check.title = tr("选择") + " " + name;
          check.setAttribute("aria-label", check.title);
          check.onclick = () => toggle(path);
          const open = element("button", "", row);
          open.title = name;
          element("span", name, open);
          icon(open, kind === "dir" ? "folder" : "document");
          open.onclick = () => (kind === "dir" ? browse(path) : toggle(path));
          if (kind === "dir") icon(element("i", "", open), "right");
        }
        if (start + 100 < entries.length) {
          const next = element("button", tr("更多"), list);
          next.onclick = () => {
            next.remove();
            more(start + 100);
          };
        }
        drawSelection();
      }
      more(0);
      list.scrollTop = 0;
    }
    function message(value) {
      list.replaceChildren();
      element("p", value, list);
    }
    async function browse(path = "", prefix?) {
      if (!live(job)) return;
      cancelVerification();
      clearTimeout(debounce);
      controller?.abort();
      controller = new AbortController();
      const { signal } = controller,
        operation = job;
      const searching = prefix !== undefined;
      if (!searching) {
        remoteFilter = false;
        input.value = "";
      }
      files = [];
      folder.disabled = true;
      up.disabled = true;
      input.disabled = !searching && !!path;
      list.setAttribute("aria-busy", "true");
      message(tr("加载中…"));
      try {
        const res = await fetch(
          terminalURL(job.target, "terminal/tree", {
            path,
            prefix: prefix ?? "",
          }),
          { signal },
        );
        if (res.status === 401) return login();
        if (!res.ok) throw Error(tr("读取失败，请重试"));
        const data = await res.json();
        if (signal.aborted || !live(operation)) return;
        if (!data.items) throw Error(tr("读取失败，请重试"));
        folderPath = data.path;
        if (!path) base = folderPath;
        location.textContent = location.title = folderPath;
        location.scrollLeft = location.scrollWidth;
        files = data.items;
        truncated = !!data.truncated;
        remoteFilter = truncated || !!prefix;
        // The user can start typing before we know that the host returned
        // only part of the directory. Apply that first query on the host.
        if (!searching && truncated && input.value)
          return browse(folderPath, input.value);
        folder.disabled = false;
        up.disabled = folderPath === "/";
        draw();
      } catch (e) {
        if (!signal.aborted && live(operation)) {
          message(e.message);
          element("button", tr("重试"), list).onclick = () =>
            browse(path, prefix);
        }
      } finally {
        if (!signal.aborted && live(operation)) {
          list.removeAttribute("aria-busy");
          input.disabled = false;
          if (!small.matches && !searching) input.focus();
        }
      }
    }
    input.oninput = () => {
      if (remoteFilter) {
        controller?.abort();
        clearTimeout(debounce);
        list.setAttribute("aria-busy", "true");
        message(tr("加载中…"));
        debounce = setTimeout(() => browse(folderPath, input.value), 180);
      } else if (!list.hasAttribute("aria-busy")) draw();
    };
    dialog.onkeydown = (e) => {
      if (e.key === "Enter" && localKey(e, mac ? "Meta" : "Ctrl")) {
        e.preventDefault();
        if (!e.repeat) apply.click();
        return;
      }
      if (!localKey(e)) return;
      if (e.key === "Enter" && e.target === input) {
        e.preventDefault();
        if (!e.repeat) list.querySelector("div button:last-child")?.click();
      } else if (
        (e.key === "ArrowDown" || e.key === "ArrowUp") &&
        e.target !== format
      ) {
        e.preventDefault();
        const rows = [...list.querySelectorAll("div button:last-child")];
        const index = rows.indexOf(e.target);
        if (e.key === "ArrowUp" && index <= 0) input.focus();
        else rows[index + (e.key === "ArrowUp" ? -1 : 1)]?.focus();
      }
    };
    folder.onclick = () => toggle(folderPath);
    up.onclick = () =>
      browse(parentPath(folderPath));
    home.onclick = () => browse();
    format.onchange = cancelVerification;
    apply.onclick = async () => {
      const operation = job;
      if (!live(operation) || !selection.size || operation.verify) return;
      let paths = [...selection.keys()];
      try {
        if (format.value === "relative") {
          const verify = (operation.verify = new AbortController());
          apply.disabled = true;
          const cwd = await terminalDirectory(operation.target, verify.signal);
          if (verify.signal.aborted || !live(operation)) return;
          if (!base || cwd !== base)
            throw Error(tr("目录已变化，请重新选择或使用绝对路径"));
          paths = paths.map((path) => relativePath(base, path));
        }
        paths.forEach(quotePath);
        close();
        addPaths(operation.pane, paths, !!operation.draft);
      } catch (e) {
        if (live(operation) && e.name !== "AbortError") {
          cancelVerification();
          message(e.message);
          drawSelection();
        }
      }
    };
    pickPaths = (pane, draft = null) => {
      if (dialog.open || pane !== active || !canTypeInTerminal(pane)) return;
      job = {
        pane,
        draft,
        cursor: draft && [
          draft.selectionStart,
          draft.selectionEnd,
          draft.selectionDirection,
        ],
        target: pane.target,
        generation: pane.generation,
      };
      hostBadge(dialog.querySelector("header i"), machine(pane.target.host));
      dialog.querySelector("header small").textContent =
        displayHost(pane.target.host) + " · " + pane.target.label;
      folderPath = base = location.textContent = "";
      truncated = false;
      input.disabled = false;
      format.value = "relative";
      drawSelection();
      dialog.showModal();
      browse();
    };
  })();
}

export { cancelPathPick, pickPaths };
