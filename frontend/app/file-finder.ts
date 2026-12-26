import { joinPath } from "../files/paths.ts";
import { createFileSearch } from "../files/search.ts";
import { validResource } from "../workspace/target.ts";
import { form, login } from "./auth.ts";
import { updateQuick } from "./commands.ts";
import { $ } from "./dom.ts";
import { openFileAt } from "./files.ts";
import { tr } from "./i18n.ts";
import { deniedHosts, machine, setHostDenied } from "./machines.ts";
import { workInfo } from "./overview.ts";
import { resources } from "./resources.ts";
import { terminalDirectory, undoNotice } from "./sessions.ts";
import { active, page, small } from "./workspace.ts";

let fileFinder;

export function initFileFinder() {
  // Use one bounded listing per explicit file search. Never search the last
  // inspected directory, another machine or a fixed comparison's checkout.
  const folder = $("#quickFolder");
  const message = $("#quickFileNote");
  let session;

  function available() {
    const target = active?.target;
    const host = target && machine(target.host);
    return !small.matches && page === "panes" && form.hidden && !!host?.available &&
      host.files && !deniedHosts.has(host.id) && !active.missing && !target.view?.head;
  }

  function close() {
    if (!session) return;
    session.request.abort();
    session = null;
    message.hidden = folder.hidden = true;
    folder.title = folder.firstElementChild.textContent = folder.lastElementChild.textContent = "";
    message.textContent = "";
  }

  function valid(job) {
    return session === job && !job.request.signal.aborted && available() && active === job.panel &&
      active.target === job.target && job.generation === active.generation &&
      machine(job.target.host) === job.host && workInfo(job.target)?.cwd === job.origin;
  }

  const display = (path) => path.replace(/[\x00-\x1f\x7f-\x9f\u2028-\u202e\u2066-\u2069]/g,
    (c) => "\\u" + c.charCodeAt(0).toString(16).padStart(4, "0"));

  async function list(job) {
    const { request, target } = job;
    const signal = AbortSignal.any([request.signal, AbortSignal.timeout(15000)]);
    try {
      const path = await terminalDirectory(target, signal);
      if (!valid(job)) return;
      if (!validResource("files", path)) throw Error();
      job.path = path;
      const url = "/api/" + encodeURIComponent(target.host) + "/files/git-files?" +
        new URLSearchParams({ path });
      const res = await fetch(url, { signal, cache: "no-store" });
      if (!valid(job)) return;
      if (res.status === 401) login();
      if (res.headers.get("X-ADE-Error") === "credentials") setHostDenied(target.host, true);
      if (!res.ok) throw res;
      const data = await res.json();
      if (!valid(job)) return;
      if (data.repo === false) {
        job.note = "当前目录不是 Git 仓库";
        return;
      }
      if (data.repo !== true || !validResource("files", data.root) ||
          !Array.isArray(data.items) || data.items.length > 20000 ||
          typeof data.truncated !== "boolean") throw Error();
      job.root = data.root;
      if (data.items.length) job.find = createFileSearch(data.root, data.items);
      job.note = data.truncated ? "文件列表不完整，其他文件可在目录树中查找"
        : !job.find ? "没有可搜索的文件" : "";
    } catch (error) {
      job.note = error.status === 404 ? "未找到目录或主机不支持文件查找"
        : job.path ? "读取失败，请重试" : "无法获取当前目录";
    } finally {
      if (session === job) updateQuick();
    }
  }

  function match(job, text) {
    const { rows, count, line } = job.find(text);
    const results = rows.map(({ name, path }) => ({
      path, glyph: "document", title: display(name),
      detail: display(path.slice(0, -name.length) || "./"),
      hint: line ? "L" + line : "",
      run(separate) {
        if (!valid(job)) return undoNotice(tr("窗格或目录已变化，请重新查找"), null, 3500);
        const full = joinPath(job.root, path);
        if (!validResource("preview", full) || /^\.git(?:\/|$)/.test(path))
          return undoNotice(tr("无法打开此路径"), null, 3500);
        if (separate) resources.openFile(job.panel, job.target.host, full, line);
        else openFileAt(job.target.host, full, line);
      },
    }));
    return { rows: results, count };
  }

  function search(text) {
    if (!session) {
      const { target, generation } = active;
      session = {
        panel: active, target, generation, origin: workInfo(target)?.cwd,
        host: machine(target.host), request: new AbortController(), note: "读取中…",
      };
      list(session);
    }
    const job = session;
    if (!valid(job)) {
      job.request.abort();
      job.find = job.results = null;
      job.note = "窗格或目录已变化，请重新查找";
    }
    folder.hidden = false;
    folder.firstElementChild.textContent = job.host.label;
    folder.lastElementChild.textContent = display(job.root || job.path || job.origin || job.target.label);
    folder.title = job.host.label + " · " + folder.lastElementChild.textContent;
    message.hidden = !job.note;
    message.textContent = tr(job.note);
    if (!job.find) return { rows: [], count: 0, waiting: true };
    if (!job.results || job.text !== text) {
      job.results = match(job, text);
      job.text = text;
    }
    return job.results;
  }

  fileFinder = { available, close, search, get active() { return !!session; } };
}

export { fileFinder };
