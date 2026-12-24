// Use one bounded listing per explicit file search. Never search the last
// inspected directory, another machine or a fixed comparison's checkout.
window.fileFinder = (() => {
  const folder = $("#quickFolder");
  const message = $("#quickFileNote");
  const limit = 50;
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

  const join = (root, path) => root === "/" ? "/" + path : root + "/" + path;
  const display = (path) => path.replace(/[\x00-\x1f\x7f-\x9f\u2028-\u202e\u2066-\u2069]/g,
    (c) => "\\u" + c.charCodeAt(0).toString(16).padStart(4, "0"));
  const fold = (text) => text.normalize("NFC").toLowerCase();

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
      job.files = data.items.map((path) => {
        const name = path.slice(path.lastIndexOf("/") + 1);
        return { path, name, key: fold(path), leaf: fold(name) };
      });
      job.note = data.truncated ? "文件列表不完整，其他文件可在目录树中查找"
        : !job.files.length ? "没有可搜索的文件" : "";
    } catch (error) {
      job.note = error.status === 404 ? "未找到目录或主机不支持文件查找"
        : job.path ? "读取失败，请重试" : "无法获取当前目录";
    } finally {
      if (session === job) updateQuick();
    }
  }

  // Respect literal colons in filenames. A suffix on a path fragment
  // becomes a line number only if no such file is present in the listing.
  function match(job, text) {
    const { files, root } = job;
    let query = text.trim();
    if (query.startsWith("/")) {
      if (!query.startsWith(join(root, ""))) return { rows: [], count: 0 };
      query = query.slice(join(root, "").length);
    }
    query = query.replace(/^\.\//, "");
    const suffix = /:([1-9]\d{0,8})$/.exec(query);
    let line;
    if (suffix && !files.some((file) => file.path === query || file.name === query)) {
      line = Number(suffix[1]);
      query = query.slice(0, suffix.index);
    }
    const key = fold(query);
    const terms = /[\s/]/.test(key) && key.split(/[\s/]+/).filter(Boolean);
    // Collect just enough for the visible results, without sorting the
    // complete repository on every keystroke.
    const groups = Array.from({ length: 6 }, () => []);
    // A longer query cannot add matches. A deletion, replacement or
    // literal filename ending in digits can widen the search again.
    const candidates = job.key && key.startsWith(job.key) ? job.matches : files;
    job.key = key;
    job.matches = [];
    for (const file of candidates) {
      const rank = !key || file.path === query ? 0 : file.key === key || file.leaf === key ? 1
        : file.leaf.startsWith(key) ? 2 : file.leaf.includes(key) ? 3
        : file.key.includes(key) ? 4
        : terms && terms.every((part) => file.key.includes(part)) ? 5 : -1;
      if (rank < 0) continue;
      job.matches.push(file);
      if (groups[rank].length < limit) groups[rank].push(file);
    }
    const rows = groups.flat().slice(0, limit).map(({ name, path }) => ({
      path, glyph: "document", title: display(name),
      detail: display(path.slice(0, -name.length) || "./"),
      hint: line ? "L" + line : "",
      run(separate) {
        if (!valid(job)) return undoNotice(tr("窗格或目录已变化，请重新查找"), null, 3500);
        const full = join(root, path);
        if (!validResource("preview", full) || /^\.git(?:\/|$)/.test(path))
          return undoNotice(tr("无法打开此路径"), null, 3500);
        if (separate) resources.openFile(job.panel, job.target.host, full, line);
        else openFileAt(job.target.host, full, line);
      },
    }));
    return { rows, count: job.matches.length };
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
      job.files = job.matches = job.results = null;
      job.note = "窗格或目录已变化，请重新查找";
    }
    folder.hidden = false;
    folder.firstElementChild.textContent = job.host.label;
    folder.lastElementChild.textContent = display(job.root || job.path || job.origin || job.target.label);
    folder.title = job.host.label + " · " + folder.lastElementChild.textContent;
    message.hidden = !job.note;
    message.textContent = tr(job.note);
    if (!job.files?.length) return { rows: [], count: 0, waiting: true };
    if (!job.results || job.text !== text) {
      job.results = match(job, text);
      job.text = text;
    }
    return job.results;
  }

  return { available, close, search, get active() { return !!session; } };
})();
