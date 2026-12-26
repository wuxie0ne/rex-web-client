import { relativePath } from "../files/paths.ts";
import { login } from "./auth.ts";
import { element, icon } from "./dom.ts";
import { openFilePaths } from "./files.ts";
import { gitStatus } from "./git-status.ts";
import { tr } from "./i18n.ts";
import { workInfo } from "./overview.ts";
import { quotePath } from "./paths.ts";
import { terminalDirectory, terminalURL } from "./sessions.ts";

// @ starts a path lookup in a draft. The terminal never receives suggestion
// requests, navigation keystrokes or an implicit submit.
export function draftSuggestions(pane, dialog, text, menu, writable, update) {
  let current;
  menu.id = "suggestions-" + crypto.randomUUID();
  text.setAttribute("aria-autocomplete", "list");
  text.setAttribute("aria-controls", menu.id);

  function close() {
    current?.controller.abort();
    clearTimeout(current?.timer);
    current = null;
    menu.hidden = true;
    menu.replaceChildren();
    text.removeAttribute("aria-activedescendant");
  }

  function valid(job) {
    return (
      current === job &&
      job.target === pane.target &&
      job.generation === pane.generation &&
      writable() &&
      dialog.open &&
      !text.readOnly &&
      text.value === job.original &&
      text.selectionStart === job.end &&
      text.selectionEnd === job.end
    );
  }

  function highlight(job) {
    for (const [index, button] of [...menu.children].entries())
      button.setAttribute("aria-selected", String(job.index === index));
    const active = menu.children[job.index];
    if (active) {
      text.setAttribute("aria-activedescendant", active.id);
      active.scrollIntoView({ block: "nearest" });
    }
  }
  function render(job) {
    if (!valid(job) || job.accepting) return;
    menu.replaceChildren();
    job.items.forEach((entry, index) => {
      const button = element("button", "", menu);
      button.id = menu.id + "-" + index;
      button.type = "button";
      button.tabIndex = -1;
      button.setAttribute("role", "option");
      button.title = entry.path;
      icon(button, entry.kind === "dir" ? "folder" : "document");
      element("span", entry.name, button);
      if (entry.tag)
        element("small", entry.tag, button).className = "atTag " + entry.source;
      button.onmousedown = (e) => e.preventDefault();
      button.onclick = () => accept(job, entry);
    });
    menu.hidden = !job.items.length;
    if (!menu.hidden) {
      const top =
        dialog.getBoundingClientRect().top -
        (window.visualViewport?.offsetTop || 0);
      // Keep the selected suggestion reachable with the software keyboard
      // open. On a short screen the list can also use the sheet header.
      const extra =
        top < 90
          ? text.getBoundingClientRect().top -
            dialog.getBoundingClientRect().top
          : 0;
      menu.style.bottom = "calc(100% + " + (4 - extra) + "px)";
      menu.style.maxHeight =
        Math.max(52, Math.min(220, top + extra - 10)) + "px";
    }
    highlight(job);
  }

  async function accept(job, entry, continueDirectory = false) {
    if (!valid(job) || job.accepting) return;
    job.accepting = true;
    try {
      let path = entry.path;
      if (job.relative) {
        const cwd = await terminalDirectory(
          job.target,
          AbortSignal.any([job.controller.signal, AbortSignal.timeout(7000)]),
        );
        if (!valid(job)) return;
        if (cwd !== job.base)
          throw Error(tr("目录已变化，请重新选择或使用绝对路径"));
        path = relativePath(cwd, path);
      }
      const folder = entry.kind === "dir";
      if (folder) path += "/";
      const deeper = folder && continueDirectory && !/[\s@]/.test(path);
      const insertion = deeper ? "@" + path : quotePath(path) + " ";
      text.setRangeText(insertion, job.start, job.end, "end");
      close();
      text.focus();
      update();
      if (deeper) detect();
    } catch (error) {
      if (valid(job))
        pane.notice(error.message || tr("读取失败，请重试"), "error", 3000);
    } finally {
      if (current === job) close();
    }
  }

  function add(job, item) {
    if (job.items.length >= 12 || job.items.some((i) => i.path === item.path))
      return;
    const name = job.relative ? relativePath(job.base, item.path) : item.path;
    if (!name.toLowerCase().includes(job.query.toLowerCase()) && !item.listed)
      return;
    job.items.push({ ...item, name });
  }

  async function search(job) {
    if (!valid(job)) return;
    const { target, query } = job;
    const signal = AbortSignal.any([
      job.controller.signal,
      AbortSignal.timeout(7000),
    ]);
    const slash = query.lastIndexOf("/");
    let path = slash < 0 ? "" : query.slice(0, slash) || "/";
    const prefix = query.slice(slash + 1);
    try {
      if (job.relative) {
        // A watcher may have shortened the displayed directory to ~/… .
        // Use the block's absolute directory and recheck before inserting.
        job.base = await terminalDirectory(target, signal);
        if (!valid(job)) return;
        const parts = job.base.split("/").filter(Boolean);
        for (const part of path.split("/")) {
          if (part === "..") parts.pop();
          else if (part && part !== ".") parts.push(part);
        }
        path = "/" + parts.join("/");
        const displayed = workInfo(target)?.cwd;
        for (const item of gitStatus.recent(target.host, displayed))
          add(job, { ...item, tag: item.status });
        for (const name of openFilePaths?.(target.host) || [])
          add(job, {
            path: name,
            kind: "file",
            tag: tr("已打开"),
            source: "open",
          });
        if (job.items.length) render(job);
      }
      if (job.items.length === 12) return;
      const res = await fetch(
        terminalURL(target, "terminal/tree", { path, prefix }),
        { signal },
      );
      if (res.status === 401) return login();
      if (!res.ok) return;
      const data = await res.json();
      if (
        !valid(job) ||
        job.accepting ||
        !data.path?.startsWith("/") ||
        !Array.isArray(data.items)
      )
        return;
      for (const item of data.items) {
        if (!item.name.toLowerCase().includes(prefix.toLowerCase())) continue;
        add(job, {
          ...item,
          listed: true,
          path: data.path.replace(/\/$/, "") + "/" + item.name,
        });
        if (job.items.length === 12) break;
      }
      render(job);
    } catch {
      if (current === job && !job.items.length) close();
    }
  }

  function detect() {
    close();
    if (
      !writable() ||
      !dialog.open ||
      text.selectionStart !== text.selectionEnd
    )
      return;
    const end = text.selectionStart;
    const match = text.value.slice(0, end).match(/(?:^|\s)@([^\s@]*)$/);
    if (!match) return;
    const query = match[1];
    const job = (current = {
      target: pane.target,
      generation: pane.generation,
      original: text.value,
      query,
      start: end - query.length - 1,
      end,
      index: 0,
      items: [],
      timer: 0,
      relative: !query.startsWith("/") && !query.startsWith("~/"),
      controller: new AbortController(),
    });
    job.timer = setTimeout(() => search(job), 150);
  }
  function handle(e) {
    const job = current;
    if (!job) return false;
    if (!valid(job)) {
      close();
      return false;
    }
    if (e.key === "Escape") {
      e.preventDefault();
      e.stopPropagation();
      close();
      return true;
    }
    if (e.shiftKey || e.ctrlKey || e.metaKey || e.altKey || menu.hidden)
      return false;
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      const count = job.items.length;
      job.index =
        (job.index + count + (e.key === "ArrowDown" ? 1 : -1)) % count;
      highlight(job);
    } else if (e.key === "Enter" || e.key === "Tab") {
      accept(job, job.items[job.index], e.key === "Tab");
    } else return false;
    e.preventDefault();
    return true;
  }
  text.addEventListener("selectionchange", () => {
    if (current && !valid(current)) close();
  });
  text.addEventListener("blur", (event) => {
    if (!menu.contains(event.relatedTarget)) close();
  });
  return { detect, close, handle, busy: () => !!current?.accepting };
}
