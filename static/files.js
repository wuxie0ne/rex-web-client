(() => {
  const tree = $("#fileTree"),
    picker = $("#fileHost"),
    dock = $("#fileDock"),
    panel = $("#filesDialog"),
    editor = $("#editor"),
    preview = $("#preview"),
    link = $("#download"),
    info = $("#fileInfo");
  const tabs = [];
  const listings = new WeakMap();
  let host,
    shown = false,
    reading = false,
    full = false,
    activeInspector = "files",
    tab,
    lastPane,
    lastSyncAt = 0;
  const dirty = (t) =>
    t.cm &&
    t.cm.view.state.doc !== t.initial &&
    !t.cm.view.state.doc.eq(t.initial);
  function canEdit(t) {
    return !!(t?.version && !t.source && machine(t.host)?.files);
  }
  function canBrowse(id) {
    return (
      machine(id)?.files ||
      (supportsTerminal(id, "list_dir") &&
        supportsTerminal(id, "download_begin") &&
        (window.current?.host === id ||
          !!hostSection(id)?.querySelector(".paneRow")))
    );
  }
  async function canDrop(t) {
    if (t.saving) return false;
    if (!dirty(t)) return true;
    return askConfirm(t.label || $("#filesDialog"), {
      title: tr("关闭标签"),
      detail:
        tr("放弃 ") +
        displayHost(t.host) +
        " · " +
        t.path +
        tr(" 的未保存修改？"),
      accept: tr("放弃修改"),
      danger: true,
    });
  }
  const edited = () => tabs.some((t) => dirty(t) || t.saving);
  window.hasFileWork = () => edited() || !!active || transfers.busy;
  window.addEventListener("beforeunload", (e) => {
    if (window.hasFileWork() && !window.rexSigningOut) {
      e.preventDefault();
      e.returnValue = true;
    }
  });
  function terminalSource(id) {
    if (machine(id)?.transport !== "https" || machine(id).files) return null;
    if (window.current?.host === id) return window.current;
    const row = hostSection(id)?.querySelector(".paneRow");
    if (!row) throw Error(tr("请先在这台机器上打开一个终端"));
    return {
      host: id,
      session_id: row.querySelector("[data-session]").dataset.session,
      block_id: row.dataset.block,
    };
  }
  function url(action, path, machine = host, source = null) {
    if (source) return terminalURL(source, "terminal/" + action, { path });
    return (
      "/api/" +
      machine +
      "/files/" +
      action +
      "?" +
      new URLSearchParams({ path })
    );
  }
  async function read(action, path, signal, machine = host, source = null) {
    const res = await fetch(url(action, path, machine, source), { signal });
    if (res.status === 401) login();
    if (!res.ok)
      throw Error(
        {
          403: tr("不允许访问此路径"),
          404: tr("文件已移动或删除"),
          413: tr("此目录条目过多"),
          429: tr("请求较多，请稍后重试"),
          501: tr("需要支持此功能的 Rex 版本"),
        }[res.status] || tr("读取失败，请重试"),
      );
    return res.json();
  }
  function highlightFile() {
    for (const el of tree.querySelectorAll("[data-path]"))
      el.classList.toggle(
        "active",
        reading && tab?.host === host && el.dataset.path === tab.path,
      );
  }
  async function copyText(text) {
    try {
      await navigator.clipboard.writeText(text);
      if (!active) notifyFile(tr("已复制"), "check", 1400);
    } catch {
      notifyFile(tr("无法写入剪贴板，请检查浏览器权限"));
    }
  }
  let quoteRequest;
  async function quoteFileToDraft(fileHost, filePath, startLine, endLine) {
    const pane = window.activePane?.();
    if (!pane?.target || pane.target.host !== fileHost) {
      notifyFile(tr("请先在目标机器上打开终端"));
      return;
    }
    if (!acceptsDraft(pane)) {
      pane.notice(tr(isAgent(pane.target) ? "此对话暂时无法编辑" : "请先开启当前终端输入后再引用"), "lock", 2600);
      return;
    }
    quoteRequest?.abort();
    quoteRequest = new AbortController();
    const { signal } = quoteRequest;
    const { target, generation } = pane;
    const task = window.ade.find(target)?.id;
    const source = page;
    const live = () =>
      !signal.aborted && pane === window.activePane() && page === source &&
      target === pane.target && generation === pane.generation &&
      task === window.ade.find(target)?.id && acceptsDraft(pane);
    try {
      // The overview abbreviates HOME and can be stale after a foreground
      // process change. Never use it to compute a relative file reference.
      const cwd = await terminalDirectory(target, AbortSignal.any([signal, AbortSignal.timeout(5000)]));
      if (!live()) return;
      const safe = quotePath(filePath.startsWith("/") ? relativePath(cwd, filePath) : filePath);
      const range =
        Number.isInteger(startLine) && startLine > 0
          ? endLine && endLine > startLine
            ? "#L" + startLine + "-L" + endLine
            : "#L" + startLine
          : "";
      if (page !== "panes") navigate("panes");
      window.revealTerminal?.();
      addToDraft(pane, "@" + safe + range + " ", true);
    } catch (e) {
      if (live()) pane.notice(e.message || tr("无法获取当前目录"), "error", 3000);
    }
  }
  window.quoteFileToDraft = quoteFileToDraft;
  window.openFilePaths = (hostId) =>
    tabs.filter(t => t.host === hostId && t.path.startsWith("/")).map(t => t.path);
  function currentSelectionRange(t) {
    if (!t?.cm || t.rendered) return [];
    const { from, to } = t.cm.view.state.selection.main;
    if (from === to) return [];
    const doc = t.cm.view.state.doc;
    return [doc.lineAt(from).number, doc.lineAt(Math.max(from, to - 1)).number];
  }
  function fileActions(t) {
    return [
      [tr("复制路径"), "copy", () => copyText(t.path)],
      [
        tr("引用到草稿"),
        "pencil",
        () => quoteFileToDraft(t.host, t.path, ...currentSelectionRange(t)),
      ],
      ...pathActions(t.host, t.path),
      [tr("下载文件"), "download", () => downloadFile(t)],
    ];
  }
  function downloadFile(t) {
    if (!t.source) return transfers.download(t.host, t.path, t.size);
    const link = document.createElement("a");
    link.href = url("download", t.path, t.host, t.source);
    link.download = t.path.split("/").pop();
    link.click();
  }
  contextActions($(".reader"), () => {
    const t = tab;
    if (!t) return;
    const view = !t.rendered && t.cm?.view;
    const state = view?.state;
    const selected = view
      ? state.sliceDoc(state.selection.main.from, state.selection.main.to)
      : getSelection().toString();
    const editable = t.editing && canEdit(t) && !t.saving && view;
    return [
      [tr("复制"), "copy", selected && (() => copyText(selected))],
      editable && [
        tr("粘贴"),
        "document",
        async () => {
          try {
            const text = await navigator.clipboard.readText();
            if (
              !text ||
              tab !== t ||
              t.cm?.view !== view ||
              view.state.doc !== state.doc ||
              !view.state.selection.eq(state.selection) ||
              !t.editing ||
              !canEdit(t) ||
              t.saving
            )
              return;
            view.dispatch(state.replaceSelection(text));
            view.focus();
          } catch {
            info.textContent = tr("无法读取剪贴板，请使用系统粘贴");
          }
        },
      ],
      view && [
        tr("全选"),
        "rows",
        () => {
          view.focus();
          view.dispatch({
            selection: { anchor: 0, head: view.state.doc.length },
          });
        },
      ],
      view && [tr("查找"), "search", () => t.cm.search()],
      null,
      canEdit(t) &&
        !t.editing && [
          tr("编辑文件"),
          "pencil",
          () => tab === t && $("#edit").click(),
        ],
      editable && [tr("保存文件"), "document", () => tab === t && saveFile(t)],
      ...fileActions(t),
      null,
      [tr("关闭标签"), "x", () => remove(t)],
    ];
  });
  function fileTab(t) {
    const wrap = element("div", "", $("#fileTabs"));
    wrap.className = "fileTab";
    const open = element("button", "", wrap);
    icon(open, "document");
    const caption = element("span", "", open);
    open.onclick = () => activate(t);
    const close = element("button", "", wrap);
    icon(close, "x");
    close.onclick = () => remove(t);
    contextActions(wrap, () => [
      ...fileActions(t),
      null,
      [tr("关闭标签"), "x", close.onclick],
    ]);
    t.label = wrap;
    return { wrap, open, caption, close };
  }
  function drawTabs() {
    const bar = $("#fileTabs");
    for (const [index, t] of tabs.entries()) {
      const { wrap, open, caption, close } = t.controls ??= fileTab(t);
      if (bar.children[index] !== wrap) bar.insertBefore(wrap, bar.children[index]);
      wrap.classList.toggle("selected", t === tab);
      wrap.classList.toggle("dirty", !!dirty(t));
      const title = displayHost(t.host) + " · " + t.path.split("/").pop();
      if (caption.textContent !== title) caption.textContent = title;
      open.title = displayHost(t.host) + " · " + t.path;
      close.title = tr("关闭 ") + t.path;
    }
  }
  function release(t) {
    t.label?.remove();
    t.controller?.abort();
    if (t.imageURL) URL.revokeObjectURL(t.imageURL);
    t.cm?.destroy();
  }
  async function remove(t) {
    if (!(await canDrop(t))) return;
    const idx = tabs.indexOf(t);
    if (idx < 0) return;
    tabs.splice(idx, 1);
    release(t);
    if (tab === t) activate(tabs[Math.min(idx, tabs.length - 1)]);
    else drawTabs();
  }
  function status(t) {
    t.label?.classList.toggle("dirty", !!dirty(t));
    if (t !== tab) return;
    syncInspectorPane();
    info.textContent = t.note
      ? tr(t.note) + (t.note === "已保存 · " ? t.path : "")
      : t.meta?.() || tr("读取中…");
    $("#cursorInfo").textContent = "";
    if (t.cm) {
      const state = t.cm.view.state,
        pos = state.selection.main.head,
        line = state.doc.lineAt(pos);
      if (!t.rendered)
        $("#cursorInfo").textContent =
          tr("行 ") + line.number + tr("  列 ") + (pos - line.from + 1);
      if (!t.note)
        info.textContent =
          t.cm.language +
          " · " +
          countLabel(state.doc.lines, " 行") +
          " · " +
          (t.truncated ? tr("仅前 128 KiB") : "UTF-8") +
          " · " +
          (dirty(t)
            ? tr("未保存")
            : t.editing
              ? tr("编辑中")
              : canEdit(t)
                ? tr("可编辑")
                : tr("只读"));
    }
    if (t.lineError) info.textContent = tr("行号不在预览范围内") + " · " + info.textContent;
  }
  function show(t) {
    if (t !== tab || !t) return;
    const md = t.md && t.cm;
    const source = t.cm && !t.rendered;
    $("#fileName").textContent = t.path;
    $("#fileName").title = t.path;
    $("#fileOrigin").textContent = displayHost(t.host);
    $("#reloadFile").disabled = !!t.saving;
    $("#findFile").hidden = $("#lineWrap").hidden = !source;
    $("#lineWrap").classList.toggle("selected", !!t.wrap);
    const writable = canEdit(t);
    $("#edit").hidden = !writable || !!t.editing;
    $("#save").hidden = $("#discard").hidden = !t.editing;
    $("#save").disabled = !writable || !!t.saving;
    $("#discard").disabled = !!t.saving;
    $("#mdToggle").hidden = !md;
    $("#quoteToDraft").hidden = !t.loaded;
    $("#sourceMode").classList.toggle("selected", !t.rendered);
    $("#renderMode").classList.toggle("selected", !!t.rendered);
    $("#conflict").hidden = !t.conflict;
    $("#diskText").textContent = t.conflict?.text ?? "";
    $("#adopt").hidden = !t.conflict?.version;
    link.href = url("download", t.path, t.host, t.source);
    link.hidden = !t.loaded || !machine(t.host)?.available;
    link.onclick = (e) => {
      e.preventDefault();
      downloadFile(t);
    };
    editor.hidden = !source;
    preview.hidden = !!source;
    if (editor.firstChild !== t.node) editor.replaceChildren(t.node);
    if (t.cm) {
      t.cm.access(!t.editing || !writable || !!t.saving);
      t.cm.view.requestMeasure();
    }
    preview.classList.toggle("markdown", !!t.rendered);
    if (preview.firstChild !== t.content) preview.replaceChildren(t.content);
    if (md && t.rendered && t.renderDoc !== t.cm.view.state.doc) {
      t.lib.render(t.content, t.cm.text(), t.path, (path) =>
        select(path, t.host, t.source),
      );
      t.renderDoc = t.cm.view.state.doc;
    }
    preview.scrollTop = t.scroll || 0;
    status(t);
    if (t.editing && !writable)
      info.textContent = tr("已失去写入权限，草稿仍可复制");
  }
  function activate(t) {
    if (tab) tab.scroll = preview.scrollTop;
    tab = t;
    reading = !!t;
    if (!reading) full = false;
    syncFiles();
    drawTabs();
    // Host refreshes must respect a user scrolling to a different file tab.
    t?.label.scrollIntoView({ block: "nearest", inline: "nearest" });
    if (!t) {
      editor.replaceChildren();
      preview.replaceChildren();
      return;
    }
    show(t);
  }
  async function load(t) {
    const controller = (t.controller = new AbortController()),
      signal = controller.signal;
    try {
      const data = await read("preview", t.path, signal, t.host, t.source);
      if (signal.aborted) return;
      t.loaded = true;
      t.size = data.size;
      const size = () => countLabel(data.size, " 字节");
      t.meta = size;
      if (data.image) {
        if (data.size > 12 << 20) throw Error(tr("超过 12 MiB，请下载查看"));
        t.note = "正在加载图片…";
        show(t);
        const response = await fetch(
          url("download", t.path, t.host, t.source) +
            (t.source ? "&image=1" : ""),
          {
            signal,
          },
        );
        if (
          !response.ok ||
          Number(response.headers.get("Content-Length")) !== data.size
        )
          throw Error(tr("图片已变化或无法读取，请刷新"));
        const blob = await response.blob();
        if (blob.size !== data.size)
          throw Error(tr("图片已变化或无法读取，请刷新"));
        if (signal.aborted) return;
        const img = new Image();
        img.alt = t.path;
        img.src = t.imageURL = URL.createObjectURL(
          blob.slice(0, blob.size, data.image),
        );
        await img.decode();
        if (signal.aborted) return;
        t.note = "";
        t.meta = () =>
          size() +
          " · " +
          img.naturalWidth +
          " × " +
          img.naturalHeight +
          tr(" · 点击切换原图");
        img.onclick = () => img.classList.toggle("actual");
        t.content.append(img);
      } else if (data.text === null)
        t.meta = () => size() + tr(" · 二进制或非 UTF-8，请下载查看");
      else {
        const lib = await import("/editor.bundle.js");
        if (signal.aborted) return;
        t.lib = lib;
        t.cm = lib.create(
          t.node,
          t.path,
          data.text,
          (change) => {
            t.lineError = false;
            if (change && !t.conflict) t.note = "";
            status(t);
          },
          () => saveFile(t),
        );
        t.initial = t.cm.view.state.doc;
        t.md = t.cm.language === "Markdown";
        t.rendered = t.md;
        t.truncated = data.truncated;
        t.eol =
          data.text.includes("\r\n") &&
          !data.text.replaceAll("\r\n", "").includes("\n")
            ? "\r\n"
            : "\n";
        t.version = data.version;
        t.cm.dark(document.documentElement.dataset.theme === "dark");
      }
    } catch (e) {
      if (signal.aborted) return;
      t.note = e.message || tr("无法预览文件");
    }
    show(t);
  }
  async function select(path, hostId = host, source = treeSource) {
    const existing = tabs.find((t) => t.host === hostId && t.path === path);
    if (existing) {
      existing.lineError = false;
      activate(existing);
      // A new session may offer a different read path. Never discard edits
      // when switching between local and native Rex previews.
      if (
        !existing.saving &&
        !existing.editing &&
        (!!existing.source !== !!source ||
          (source && !samePane(source, existing.source)))
      )
        return reloadFile();
      return existing.loading;
    }
    if (tabs.length >= 10) {
      const spare = tabs.find((t) => t !== tab && !t.editing && !t.saving);
      if (!spare) {
        notifyFile(tr("请先关闭一个文件标签"));
        return;
      }
      await remove(spare);
    }
    const t = {
      host: hostId,
      source,
      path,
      node: document.createElement("div"),
      content: document.createElement("div"),
    };
    tabs.push(t);
    activate(t);
    t.loading = load(t);
    return t.loading;
  }
  let fileRequest = 0;
  window.openFileAt = async (hostId, filePath, lineNumber) => {
    if (!machine(hostId)?.available) return;
    if (active && host !== hostId) {
      window.activePane()?.notice(tr("请等待当前文件操作完成"), "error", 3000);
      return;
    }
    inspector.start();
    shown = true;
    activeInspector = "files";
    if (small.matches) {
      navigate("filesDialog");
    } else {
      navigate("panes");
    }
    let source;
    try {
      source = terminalSource(hostId);
    } catch (e) {
      const pane = window.activePane?.();
      if (pane?.notice) pane.notice(e.message, "error", 3000);
      else notifyFile(e.message);
      return;
    }
    // Switching via an editor link must also cancel the previous machine's
    // directory read and invalidate its tree, selection and write destination.
    const request = ++fileRequest, target = window.current;
    lastPane = target;
    if (host !== hostId || !folder) openPath(parent(filePath), hostId);
    syncFiles();
    if (!small.matches) focusInspectorTab();
    await select(filePath, hostId, source);
    if (lineNumber == null || request !== fileRequest || window.current !== target ||
        panel.hidden || activeInspector !== "files" || !reading || !tab?.loaded ||
        tab.path !== filePath || tab.host !== hostId) return;
    if (tab.rendered) {
      tab.rendered = false;
      show(tab);
    }
    tab.lineError = !tab.cm?.revealLine(lineNumber, tab.truncated);
    status(tab);
    // Keep a later keyboard destination, including another tool in the inspector.
    if (!tab.lineError && document.activeElement === $('#inspectorTabs [data-tab="files"]'))
      tab.cm.view.focus();
  };
  async function reloadFile() {
    if (!(await canDrop(tab))) return;
    const { host, path } = tab;
    let source;
    try {
      source = terminalSource(host);
    } catch (e) {
      return notifyFile(e.message);
    }
    release(tab);
    const t = {
      host,
      source,
      path,
      node: document.createElement("div"),
      content: document.createElement("div"),
    };
    tabs[tabs.indexOf(tab)] = t;
    activate(t);
    t.loading = load(t);
    return t.loading;
  }
  window.revalidateDrafts = async () => {
    for (const t of tabs.filter(dirty)) {
      const base = t.version;
      if (!machine(t.host)?.files) continue;
      try {
        const disk = await read("preview", t.path, undefined, t.host);
        if (
          !tabs.includes(t) ||
          t.version !== base ||
          !dirty(t) ||
          disk.version === base
        )
          continue;
        t.note = "保存冲突 · 文件已变化，未覆盖，草稿已保留";
        t.conflict = {
          text: disk.text ?? tr("无法读取文本版本"),
          version: disk.version,
        };
      } catch {
        if (t.version !== base || !dirty(t)) continue;
        t.conflict = { text: tr("磁盘文件已移动、删除或不可读") };
      }
      show(t);
    }
  };
  window.checkExternalChanges = async () => {
    if (document.hidden || !form.hidden || !tabs.length) return;
    const now = Date.now();
    if (now - lastSyncAt < 2000) return;
    lastSyncAt = now;
    for (const t of [...tabs]) {
      if (
        !t.loaded ||
        t.saving ||
        !canEdit(t) ||
        dirty(t) ||
        t.editing ||
        !t.cm
      )
        continue;
      try {
        const disk = await read("preview", t.path, undefined, t.host);
        if (
          !tabs.includes(t) ||
          t.saving ||
          t.editing ||
          dirty(t) ||
          !disk.version ||
          disk.version === t.version ||
          disk.text == null
        )
          continue;
        t.cm.view.dispatch({
          changes: {
            from: 0,
            to: t.cm.view.state.doc.length,
            insert: disk.text,
          },
        });
        t.initial = t.cm.view.state.doc;
        t.version = disk.version;
        t.note = "已同步磁盘更新";
        if (t.md && t.rendered) t.renderDoc = null;
        show(t);
      } catch {
        // Ignore transient read errors during passive background sync.
      }
    }
    await window.revalidateDrafts();
  };
  window.addEventListener("focus", () => {
    if (!panel.hidden && tab) window.checkExternalChanges();
  });
  async function saveFile(t) {
    if (!t?.editing || !canEdit(t) || t.saving) return;
    const text = t.cm.text().replaceAll("\n", t.eol);
    if (new TextEncoder().encode(text).length > 131072) {
      t.note = "超过 128 KiB，草稿已保留";
      status(t);
      return;
    }
    t.saving = true;
    t.note = "保存中…";
    show(t);
    try {
      const res = await fetch(url("save", t.path, t.host), {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ base: t.version, text }),
      });
      if (res.status === 401) login();
      if (res.status === 409) {
        t.note = "保存冲突 · 文件已变化，未覆盖，草稿已保留";
        t.conflict = { text: tr("正在读取磁盘版本…") };
        show(t);
        try {
          const disk = await read("preview", t.path, undefined, t.host);
          t.conflict = {
            text: disk.text ?? tr("无法读取文本版本"),
            version: disk.version,
          };
        } catch {
          t.conflict = { text: tr("磁盘文件已移动、删除或不可读") };
        }
      } else {
        if (!res.ok) throw Error();
        const saved = await res.json();
        t.version = saved.version;
        if (t.host === host) {
          for (const body of tree.querySelectorAll("[data-listing]")) {
            const listing = listings.get(body);
            if (listing?.path === parent(t.path)) {
              const entry = listing.items.find(
                (e) => join(listing.path, e.name) === t.path,
              );
              if (entry) entry.identity = saved.identity;
            }
          }
          for (const el of tree.querySelectorAll("[data-path]"))
            if (el.dataset.path === t.path)
              el.dataset.identity = saved.identity;
        }
        t.initial = t.cm.view.state.doc;
        t.conflict = null;
        t.note = "已保存 · ";
      }
    } catch {
      t.note = "保存未确认，草稿已保留，请核对磁盘版本";
    } finally {
      t.saving = false;
      show(t);
    }
  }
  $("#adopt").onclick = () => {
    if (!tab.conflict?.version) return;
    tab.version = tab.conflict.version;
    tab.conflict = null;
    tab.note = "已更新比较基准，核对后再保存";
    show(tab);
  };
  $("#save").onclick = () => saveFile(tab);
  $("#edit").onclick = () => {
    if (!canEdit(tab)) return;
    tab.editing = true;
    tab.rendered = false;
    show(tab);
    tab.cm.view.focus();
  };
  $("#discard").onclick = $("#reloadFile").onclick = reloadFile;
  $("#sourceMode").onclick = () => {
    tab.rendered = false;
    show(tab);
  };
  $("#renderMode").onclick = () => {
    tab.rendered = true;
    show(tab);
  };
  $("#lineWrap").onclick = () => {
    tab.wrap = !tab.wrap;
    tab.cm.wrap(tab.wrap);
    show(tab);
  };
  $("#findFile").onclick = () => tab.cm.search();
  panel.addEventListener("keydown", (e) => {
    if (
      activeInspector === "files" && reading && tab?.editing &&
      (e.ctrlKey || e.metaKey) &&
      e.key.toLowerCase() === "s"
    ) {
      e.preventDefault();
      saveFile(tab);
    }
  });
  function entryActions(button, container, entry, path, child, id) {
    const directory = entry.kind === "dir";
    const editable = machine(id)?.files;
    const valid = () =>
      button.isConnected &&
      id === host &&
      !active &&
      !tree.inert &&
      machine(id)?.available;
    function targetDirectory() {
      if (!valid()) return false;
      const branch = button.nextElementSibling;
      if (branch.hidden) button.click();
      else destination(child, branch);
      return true;
    }
    async function mutate(name) {
      if (!valid() || !editable) return;
      const deleting = name === undefined;
      const belongs = (t) =>
        t.host === id && (t.path === child || t.path.startsWith(child + "/"));
      const affected = tabs.filter(belongs);
      if (affected.some((t) => t.saving || dirty(t)))
        throw Error(tr("请先保存或关闭相关草稿"));
      const payload = {
        identity: button.dataset.identity,
        ...(deleting ? { confirm: child, permanent: true } : { name }),
      };
      active = true;
      busy(true);

      tree.inert = panel.inert = true;
      let uncertain = deleting && directory;
      try {
        const response = await fetch(
          url(deleting ? "delete" : "rename", child, id),
          {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(payload),
          },
        );
        if (response.status === 401) return login();
        if (response.headers.get("X-Delete-State") === "unstarted")
          uncertain = false;
        if (!response.ok)
          throw Error(
            tr(
              {
                400: "名称不能包含路径",
                403: "路径或权限不允许",
                404: "文件已移动或删除",
                409: "同名文件或目录已存在，未覆盖",
                412: "目标已变化，请刷新后重试",
                422: "遇到挂载点，已停止删除，请刷新核对",
              }[response.status] || "操作失败，请重试",
            ),
          );
        const changed = await response.json();
        uncertain = false;
        for (const t of affected) {
          if (deleting) remove(t);
          else {
            release(t);
            const replacement = {
              host: id,
              path: changed.path + t.path.slice(child.length),
              node: document.createElement("div"),
              content: document.createElement("div"),
            };
            tabs[tabs.indexOf(t)] = replacement;
            if (tab === t) activate(replacement);
            replacement.loading = load(replacement);
          }
        }
        drawTabs();
        if (id === host && container.isConnected) {
          if (container.contains(box)) destination(path, container);
          expand(container, path);
        }
        notifyFile(
          tr(deleting ? "已永久删除 " : "已重命名为 ") + changed.path,
          "check",
          3200,
        );
      } catch (err) {
        if (!uncertain) throw err;
        if (id === host && container.isConnected) {
          if (container.contains(box)) destination(path, container);
          expand(container, path);
        }
        throw Error(tr("无法确认删除结果，部分内容可能已删除，请核对目录"));
      } finally {
        tree.inert = panel.inert = false;
        busy(false);
        active = null;
      }
    }
    return [
      editable && [
        tr(directory ? "在窗格中打开文件树" : "在窗格中预览"),
        directory ? "folder" : "eye",
        valid() && (() => {
          if (valid()) openInPane(directory ? "files" : "preview", child, id);
        }),
      ],
      null,
      directory && [
        tr("新建目录"),
        "newDir",
        valid() &&
          (() => {
            if (targetDirectory())
              namePopup(button, "", (value) => transfer(value));
          }),
      ],
      directory && [
        tr("上传文件"),
        "upload",
        valid() && (() => targetDirectory() && $("#upload").click()),
      ],
      editable && [
        tr("重命名"),
        "pencil",
        valid() &&
          (() =>
            namePopup(button, entry.name, (name) => {
              if (name !== entry.name)
                mutate(name).catch((e) => notifyFile(e.message));
            })),
      ],
      editable && [
        tr("删除…"),
        "trash",
        valid() &&
          (() =>
            confirmAction(button, {
              title:
                tr(directory ? "删除目录 · " : "删除文件 · ") + displayHost(id),
              detail:
                child +
                " · " +
                tr(
                  directory
                    ? "此目录及其全部内容将被永久删除，无法撤销。"
                    : "此文件将被永久删除，无法撤销。",
                ),
              accept: tr("永久删除"),
              danger: true,
              run: () => mutate().catch((e) => notifyFile(e.message)),
            })),
        true,
      ],
    ];
  }
  async function expand(container, path, loaded) {
    const id = host;
    const body = document.createElement("div");
    container.replaceChildren(body);
    body.textContent = tr("加载中…");
    try {
      const source = treeSource;
      const { items, truncated } =
        loaded ?? (await read("tree", path, request?.signal, id, source));
      if (!body.isConnected) return;
      body.dataset.listing = "";
      listings.set(body, { items, path });
      if (items.length) body.textContent = "";
      else setMessage(body, "空目录");
      const pageSize = 80;
      const rows = element("div", "", body);
      let offset = 0,
        filtered = items;
      function render() {
        if (!active && !tree.inert && rows.contains(box))
          destination(path, body.parentElement);
        delete rows.dataset.msg;
        rows.replaceChildren();
        for (const entry of filtered.slice(offset, offset + pageSize)) {
          const child = join(path, entry.name);
          const directory = entry.kind === "dir";
          const button = element("button", entry.name, rows);
          button.dataset.kind = entry.kind;
          button.dataset.path = child;
          button.dataset.identity = entry.identity || "";
          button.classList.toggle(
            "active",
            reading && tab?.host === host && tab.path === child,
          );
          if (directory) icon(button, "folder");
          else if (entry.kind === "file") icon(button, "document");
          button.title = entry.name;
          if (directory || entry.kind === "file")
            draggablePath(button, id, child);
          if (directory || entry.kind === "file")
            contextActions(button, () => [
              [
                directory
                  ? button.getAttribute("aria-expanded") === "true"
                    ? tr("折叠目录")
                    : tr("展开目录")
                  : tr("打开文件"),
                directory ? "folder" : "document",
                button.onclick,
              ],
              ...(directory
                ? [
                    [
                      tr("在此目录打开终端"),
                      "folderTerm",
                      () => createSession(id, { cwd: child }),
                    ],
                    [tr("复制路径"), "copy", () => copyText(child)],
                    ...pathActions(id, child),
                  ]
                : fileActions({
                    path: child,
                    host: id,
                    size: entry.size,
                    source,
                  })),
              ...entryActions(button, container, entry, path, child, id),
            ]);
          if (directory) {
            const branch = element("div", "", rows);
            branch.className = "branch";
            branch.hidden = true;
            button.setAttribute("aria-expanded", "false");
            button.onclick = () => {
              if (!active)
                destination(
                  branch.hidden ? child : path,
                  branch.hidden ? branch : container,
                );
              branch.hidden = !branch.hidden;
              button.setAttribute("aria-expanded", String(!branch.hidden));
              if (!branch.hidden && !branch.childElementCount)
                expand(branch, child);
            };
          } else if (entry.kind === "file")
            button.onclick = () => {
              select(child, id, source);
            };
          else {
            button.disabled = true;
            button.dataset.msgTitle = "链接或特殊文件不可打开";
            button.title = tr("链接或特殊文件不可打开");
          }
        }
        if (filtered.length > pageSize) {
          const pager = element("div", "", rows);
          pager.className = "pager";
          const back = element("button", "‹", pager);
          back.disabled = !offset;
          element(
            "span",
            offset +
              1 +
              "–" +
              Math.min(offset + pageSize, filtered.length) +
              " / " +
              filtered.length,
            pager,
          );
          const next = element("button", "›", pager);
          next.disabled = offset + pageSize >= filtered.length;
          for (const [btn, delta] of [
            [back, -pageSize],
            [next, pageSize],
          ])
            btn.onclick = () => {
              offset += delta;
              render();
              body.scrollIntoView({ block: "start" });
            };
        }
        if (!filtered.length && items.length) setMessage(rows, "没有匹配文件");
      }
      if (items.length) {
        const search = document.createElement("input");
        search.dataset.count = items.length;
        search.placeholder =
          tr("筛选当前目录 · ") + countLabel(items.length, " 项");
        search.type = "search";
        search.hidden = !truncated && items.length <= pageSize;
        if (truncated)
          search.placeholder = tr("目录条目过多，请输入文件名前缀");
        body.prepend(search);
        let timeout;
        search.oninput = () => {
          clearTimeout(timeout);
          timeout = setTimeout(async () => {
            const query = search.value.toLowerCase();
            if (truncated && source) {
              try {
                const res = await fetch(
                  terminalURL(source, "terminal/tree", { path, prefix: query }),
                  { signal: request.signal },
                );
                if (!res.ok) throw Error();
                const data = await res.json();
                if (!search.isConnected || query !== search.value.toLowerCase())
                  return;
                filtered = data.items;
                offset = 0;
                render();
              } catch (e) {
                if (e.name !== "AbortError" && search.isConnected)
                  notifyFile(tr("读取失败，请重试"));
              }
              return;
            }
            filtered = items.filter((item) =>
              item.name.toLowerCase().includes(query),
            );
            offset = 0;
            render();
          }, 120);
        };
      }
      render();
    } catch (e) {
      body.textContent = e.message;
      element("button", tr("重试"), body).onclick = () =>
        expand(container, path);
    }
  }
  const result = $("#result"),
    pick = $("#pick");
  let folder = "",
    box = tree,
    active;
  let resultTimer;
  function notifyFile(message, tone = "error", duration = 5000) {
    clearTimeout(resultTimer);
    renderNotice(result, message, tone);
    resultTimer = setTimeout(() => {
      if (!active) result.textContent = "";
    }, duration);
  }
  contextActions(dock, () =>
    !machine(host)?.available || tree.hidden
      ? []
      : [
          [tr("刷新目录"), "refresh", !active && reload],
          folder && [
            tr("在此目录打开终端"),
            "folderTerm",
            !active && (() => createSession(host, { cwd: folder })),
          ],
          [tr("复制路径"), "copy", () => copyText(folder)],
          ...(folder ? pathActions(host, folder) : []),
          folder && [
            tr("新建目录"),
            "newDir",
            !active && (() => $("#mkdir").click()),
          ],
          folder && [
            tr("上传文件"),
            "upload",
            !active && (() => $("#upload").click()),
          ],
        ],
  );
  function destination(path, branch) {
    folder = path;
    syncInspectorPane();
    box = branch;
    if (document.activeElement !== address) address.value = path;
    if (treeSource && !$("#nativeTransfer").open) nativeDir.value = path;
    $("#rootTarget").disabled = path === "/";
  }
  function busy(value) {
    for (const id of [
      "upload",
      "mkdir",
      "rootTarget",
      "target",
      "followFolder",
      "treeReload",
      "filesClose",
      "fileHost",
      "nativeDir",
      "nativePath",
      "nativeUpload",
      "nativeDownload",
    ])
      $("#" + id).disabled = value;
  }
  let treeSource;
  const nativeDir = $("#nativeDir"),
    nativePath = $("#nativePath");
  const literalPath = (path) =>
    /^(~)?\//.test(path) && !/[?*\[\]\\]/.test(path);
  async function downloadNative() {
    if (active || machine(host)?.transport !== "https") return;
    const path = nativePath.value;
    if (!literalPath(path) || path.endsWith("/"))
      return notifyFile(tr("请输入绝对路径或 ~/ 路径，不支持通配符"));
    transfers.enqueue(host, path, null, true);
  }
  $("#nativeDownload").onclick = downloadNative;
  nativePath.onkeydown = (e) => {
    if (e.key === "Enter" && !e.isComposing) downloadNative();
  };
  function transfer(filename, file, manual = false) {
    if (active || !filename || !machine(host)?.available) return;
    const native = machine(host).transport === "https";
    if (manual) {
      if (!file || !native) return;
    } else if (tree.hidden || tree.inert || !folder || address.value !== folder)
      return;
    if ([".", ".."].includes(filename) || /[\/]/.test(filename)) {
      notifyFile(tr("名称不能包含路径"));
      return;
    }
    const path = join(
      manual ? nativeDir.value.replace(/\/+$/, "") || "/" : folder,
      filename,
    );
    const id = host,
      branch = box,
      dest = folder;
    function refresh() {
      if (host !== id || tree.hidden || dest !== folder || tree.inert) return;
      if (branch.isConnected) expand(branch, dest);
      else reload();
    }
    if (file) {
      const original = nativePath.value,
        dir = nativeDir.value;
      transfers.enqueue(id, path, file, native, (key) => {
        if (key !== "上传完成") return;
        if (!manual || path === join(dest, filename)) refresh();
        if (
          manual &&
          host === id &&
          nativeDir.value === dir &&
          nativePath.value === original
        )
          nativePath.value = path;
      });
      return;
    }
    const endpoint = new URL(
      "/api/" + id + (native ? "/native/write" : "/files/write"),
      location.href,
    );
    endpoint.protocol = location.protocol === "https:" ? "wss:" : "ws:";
    const ws = (active = new WebSocket(endpoint));
    busy(true);
    ws.onopen = () =>
      ws.send(JSON.stringify({ action: "mkdir", path, size: 0 }));
    ws.onclose = () => {
      if (active !== ws) return;
      active = null;
      busy(false);
      notifyFile(tr("连接中断，请刷新核对结果"));
    };
    ws.onmessage = (e) => {
      const m = JSON.parse(e.data);
      active = null;
      busy(false);
      ws.close();
      if (m.done) {
        notifyFile(tr("已创建 ") + filename, "check");
        refresh();
      } else
        notifyFile(
          tr(
            {
              409: "同名文件或目录已存在，未覆盖",
              403: "路径或权限不允许",
              507: "磁盘空间不足",
            }[m.error] || "操作失败，请重试",
          ),
        );
    };
  }
  const address = $("#target");
  const join = (dir, name) => (dir === "/" ? "/" : dir + "/") + name;
  const parent = (path) => path.slice(0, path.lastIndexOf("/")) || "/";
  let home, request;
  function resolvePath(value) {
    if (!value || value === "~") return "~";
    if (value.startsWith("~/") && home) value = join(home, value.slice(2));
    if (!value.startsWith("/") && !value.startsWith("~/"))
      value = join(folder || "~", value);
    const parts = [];
    for (const part of value.split("/")) {
      if (part === "..") parts.pop();
      else if (part && part !== ".") parts.push(part);
    }
    return (value.startsWith("/") ? "/" : "") + parts.join("/");
  }
  address.onfocus = () => address.select();
  address.onkeydown = (e) => {
    if (e.isComposing) return;
    if (e.key === "Enter") {
      e.preventDefault();
      openPath(resolvePath(address.value));
      address.blur();
    } else if (e.key === "Escape") {
      e.preventDefault();
      address.value = folder;
      if (inspector.floating) focusInspectorTab();
      else address.blur();
    }
  };
  address.oninput = () => {
    $("#upload").disabled = $("#mkdir").disabled =
      tree.inert || !folder || address.value !== folder;
  };
  address.onblur = () => {
    if (folder && !tree.inert) {
      address.value = folder;
      address.oninput();
    }
  };
  $("#rootTarget").onclick = () => openPath(parent(folder));
  $("#followFolder").onclick = () => openPath(null);
  $("#filterFiles").onclick = () => {
    const search = box.querySelector(":scope > div > input");
    if (!search) return;
    search.hidden = !search.hidden && !search.value;
    if (!search.hidden) {
      search.scrollIntoView({ block: "nearest" });
      search.focus();
      search.select();
    }
  };
  let picked;
  $("#nativeUpload").onclick = $("#upload").onclick = (event) => {
    const manual = event.currentTarget.id === "nativeUpload";
    if (manual && nativeDir.value !== "~" && !literalPath(nativeDir.value))
      return notifyFile(tr("请输入绝对路径或 ~/ 路径，不支持通配符"));
    picked = { host, manual, dir: manual ? nativeDir.value : folder };
    pick.click();
  };
  pick.oncancel = () => (picked = null);
  pick.onchange = () => {
    const files = [...pick.files];
    pick.value = "";
    const target = picked;
    picked = null;
    if (
      target &&
      (host !== target.host ||
        target.dir !== (target.manual ? nativeDir.value : folder))
    )
      return notifyFile(tr("目录已变化，请重新选择或使用绝对路径"));
    for (const f of files) transfer(f.name, f, target?.manual);
  };
  const dir = $("#newFolder input");
  function namePopup(anchor, original, apply) {
    const popup = $("#newFolder"),
      id = host,
      parentPath = folder;
    const label = original ? "重命名" : "新建目录";
    popup.setAttribute("aria-label", tr(label));
    dir.placeholder = tr(original ? "新名称" : "新目录名称");
    setMessage($("#folderAccept"), original ? "重命名" : "创建");
    dir.value = original;
    showPopup(popup, anchor);
    dir.focus();
    dir.select();
    $("#folderAccept").onclick = () => {
      if (
        !dir.value ||
        id !== host ||
        !anchor.isConnected ||
        folder !== parentPath
      )
        return;
      const value = dir.value;
      popup.hidePopover();
      if ([".", ".."].includes(value) || /[\/]/.test(value))
        return notifyFile(tr("名称不能包含路径"));
      apply(value);
    };
  }
  $("#mkdir").onclick = () =>
    namePopup($("#mkdir"), "", (value) => transfer(value));
  $("#folderCancel").onclick = () => $("#newFolder").hidePopover();
  dir.onkeydown = (e) => {
    if (!e.isComposing && e.key === "Enter") $("#folderAccept").click();
  };
  async function sessionPath(id, signal) {
    const t = window.current;
    if (t?.host !== id) return "~";
    try {
      return await terminalDirectory(t,signal);
    } catch {
      // The caller checks signal.aborted before applying the fallback.
    }
    return "~";
  }
  // Cancel stale directory results when another pane or machine wins the race.
  async function openPath(path, id = host) {
    if (active || !machine(id)?.available) return;
    request?.abort();
    request = new AbortController();
    const { signal } = request;
    $("#newFolder").hidePopover();
    const changedHost = id !== host;
    if (changedHost) {
      host = id;
      address.value = "";
      home = null;
      folder = "";
      tree.replaceChildren();
      syncFiles();
    }
    picker.value = host;
    const remote = machine(id).transport === "https";
    const browse = canBrowse(id);
    for (const el of [
      tree,
      $("#operations"),
      $("#treeReload"),
      $("#mkdir"),
      $("#upload"),
    ])
      el.hidden = !browse;
    $("#treeAccess").hidden = !remote;
    if (remote)
      setMessage(
        $("#treeAccess"),
        browse
          ? "Rex · 可上传新文件和新建目录"
          : "目录树需要可用的终端会话，仍可按路径传输文件",
      );
    const manual = $("#nativeTransfer");
    manual.hidden = !remote;
    if (changedHost) {
      manual.open = !browse;
      nativeDir.value = "~";
      nativePath.value = "";
    }
    treeSource = null;
    if (!browse) {
      manual.open = true;
      folder = "";
      tree.replaceChildren();
      tree.inert = false;
      tree.removeAttribute("aria-busy");
      reading = full = false;
      result.textContent = "";
      syncFiles();
      return;
    }
    delete tree.dataset.msg;
    const follow = path === null;
    tree.inert = true;
    syncInspectorPane();
    tree.setAttribute("aria-busy", "true");
    $("#upload").disabled = $("#mkdir").disabled = true;
    result.textContent = "";
    clearTimeout(resultTimer);
    try {
      treeSource = terminalSource(id);
      if (follow) path = await sessionPath(id, signal);
      if (signal.aborted) return;
      if (document.activeElement !== address) address.value = path;
      let data, file;
      try {
        data = await read("tree", path, signal, id, treeSource);
      } catch (e) {
        if (signal.aborted || !follow || path === "~") throw e;
        data = await read("tree", "~", signal, id, treeSource);
        if (!signal.aborted) notifyFile(tr("无法打开会话目录，已回到主目录"));
      }
      if (data.kind === "file") {
        file = data.path;
        data = await read("tree", parent(file), signal, id, treeSource);
      }
      if (signal.aborted) return;
      home = data.home;
      destination(data.path, tree);
      expand(tree, data.path, data);
      tree.parentElement.scrollTop = 0;
      if (file) select(file, id);
    } catch (e) {
      if (signal.aborted) return;
      notifyFile(e.message);
      if (document.activeElement !== address)
        address.value = folder || path || "~";
    } finally {
      if (!signal.aborted) {
        tree.inert = false;
        syncInspectorPane();
        tree.removeAttribute("aria-busy");
        $("#upload").disabled = $("#mkdir").disabled = !folder;
      }
    }
  }
  function reload() {
    openPath(folder || null);
  }
  window.syncFileSource = (id) => {
    if (
      shown &&
      !active &&
      id === host &&
      machine(id)?.transport === "https" &&
      tree.hidden === canBrowse(id)
    )
      openPath(null, id);
  };
  window.updateFileHosts = () => {
    picker.replaceChildren(
      ...activeHosts().map((h) => new Option(h.label, h.id)),
    );
    if (machine(host)?.available) {
      picker.value = host;
      window.syncFileSource(host);
    } else if (!active) {
      request?.abort();
      folder = "";
      host = null;
      tree.replaceChildren();
      if (shown) openPath(null, picker.value);
    }
    drawTabs();
    if (tab) show(tab);
  };
  const inspector = inspectorLayout(panel, returnToPane);
  const pairGrip = $("#pairGrip");
  const inspectorTabs = [...document.querySelectorAll("#inspectorTabs [role=tab]")];
  const filesPane = $("#filesPane"),
    changesPane = $("#changesPane"),
    detailsPane = $("#detailsPane");
  window.inspectorTab = () => activeInspector;
  function focusInspectorTab() {
    inspectorTabs.find((button) => button.dataset.tab === activeInspector)?.focus({ preventScroll: true });
  }
  window.openInspector = (tabName = "files") => {
    const opening = panel.hidden;
    // Explicit opens must give the inspector focus before navigate's frame
    // can route the next keystroke to a terminal or an unsent ACP draft.
    inspector.start();
    activeInspector = tabName;
    shown = true;
    if (small.matches) {
      reading = false;
      navigate("filesDialog");
    } else {
      navigate("panes");
    }
    if (!small.matches) focusInspectorTab();
    // Returning to the same pane should keep the folder the user browsed to.
    if (tabName === "files") followFiles((opening && !inspector.floating) || !folder);
  };
  for (const [index, btn] of inspectorTabs.entries()) {
    btn.onclick = () => window.openInspector(btn.dataset.tab);
    btn.onkeydown = (event) => {
      if (event.altKey || event.ctrlKey || event.metaKey || event.isComposing) return;
      const count = inspectorTabs.length;
      const next = { ArrowLeft: (index + count - 1) % count, ArrowRight: (index + 1) % count,
        Home: 0, End: count - 1 }[event.key];
      if (next === undefined) return;
      event.preventDefault();
      inspectorTabs[next].click();
    };
  }
  function openInPane(kind, path, id, base, line) {
    const pane = window.activePane();
    if (!pane || !layoutReady || !form.hidden || !machine(id)?.files) return;
    closeFiles();
    if (kind === "preview") window.resources.openFile(pane, id, path, line);
    else openResource(pane, kind, path, id, base);
  }
  function inspectorLocation() {
    if (activeInspector === "changes") return window.reviewLocation?.();
    if (activeInspector !== "files") return;
    if (reading) {
      if (tab?.loaded && !dirty(tab) && !tab.saving)
        return { kind: "preview", path: tab.path, host: tab.host };
    } else if (!tree.inert) return { kind: "files", path: folder, host };
  }
  function syncInspectorPane() {
    const location = inspectorLocation();
    $("#inspectorPane").hidden = !location?.path?.startsWith("/") ||
      !machine(location.host)?.files;
  }
  window.syncInspectorPane = syncInspectorPane;
  $("#inspectorPane").onclick = () => {
    const location = inspectorLocation();
    if (location?.path?.startsWith("/")) {
      const line = location.kind === "preview" && !tab.rendered && !tab.lineError
        ? tab.cm?.readingLine() : undefined;
      openInPane(location.kind, location.path, location.host, location.base, line);
    }
  };
  function returnToPane() {
    closeFiles();
    window.activePane()?.focus();
  }
  $("#inspectorClose").onclick = returnToPane;
  $("#quoteToDraft").onclick = () => {
    if (tab) quoteFileToDraft(tab.host, tab.path, ...currentSelectionRange(tab));
  };
  window.addEventListener("rex-language", () => {
    pairGrip.title = tr("拖动调整目录和编辑区宽度，双击均分");
    for (const t of tabs) t.cm?.localize();
    for (const search of tree.querySelectorAll("input[data-count]"))
      search.placeholder =
        tr("筛选当前目录 · ") + countLabel(search.dataset.count, " 项");
    drawTabs();
    if (tab) status(tab);
    syncFiles();
  });
  window.fitFiles = inspector.fit;
  let darkMode;
  window.syncFiles = () => {
    const phone = small.matches;
    const focused = panel.contains(document.activeElement);
    const visible =
      shown && (phone ? page === "filesDialog" : page === "panes");
    const tabKey = phone && activeInspector === "details" ? "files" : activeInspector;
    const enteringReview = panel.hidden || changesPane.hidden;
    for (const btn of inspectorTabs)
      btn.setAttribute("aria-selected", String(btn.dataset.tab === tabKey));
    filesPane.hidden = tabKey !== "files";
    changesPane.hidden = tabKey !== "changes";
    detailsPane.hidden = tabKey !== "details";
    dock.hidden = !visible || tabKey !== "files" || (phone && reading);
    // Keep the inspector's footprint across tabs so switching never resizes the PTY.
    panel.classList.toggle("paired", !phone && reading);
    panel.hidden = !visible;
    panel.classList.toggle("showReader", tabKey === "files" && reading);
    panel.dataset.inspector = tabKey;
    if (visible && tabKey === "changes") window.syncReviewTarget?.(enteringReview);
    window.syncTerminalDetails?.();
    syncInspectorPane();
    $("#openTabs").hidden = !tab || reading;
    $("#openTabs").textContent =
      tr("已打开 · ") + countLabel(tabs.length, " 个文件");
    document.body.classList.toggle("filesOpen", visible);
    const dark = document.documentElement.dataset.theme === "dark";
    if (dark !== darkMode) {
      darkMode = dark;
      for (const t of tabs) t.cm?.dark(dark);
    }
    inspector.sync(full && reading);
    if (focused && visible && !phone &&
        (!panel.contains(document.activeElement) || !document.activeElement.getClientRects().length))
      focusInspectorTab();
    highlightFile();
  };
  window.followFiles = (force = false) => {
    if (inspector.moved()) return closeFiles();
    window.syncTerminalDetails?.();
    if (!shown) return;
    if (!small.matches && page === "panes") {
      if (activeInspector === "changes") {
        window.refreshChanges?.(true);
        return;
      }
      if (activeInspector === "details") return;
    }
    if (active || (!force && lastPane === window.current)) return;
    lastPane = window.current;
    const id = machine(lastPane?.host)?.available
      ? lastPane.host
      : picker.value;
    openPath(null, id);
  };
  window.revealTerminal = () => {
    if (!small.matches && shown && (inspector.floating || !$("#panes").offsetWidth)) closeFiles();
  };
  function closeFiles() {
    fileRequest++;
    shown = false;
    full = false;
    if (small.matches) {
      if (activeInspector === "changes" && window.current) navigate("panes");
      else goBack();
    }
    syncFiles();
  }
  function openFiles() {
    if (shown && !small.matches && page === "panes" && activeInspector === "files") {
      return returnToPane();
    }
    window.openInspector("files");
  }
  $("#openTabs").onclick = () => activate(tab);
  $("#hideReader").onclick = $("#fileBack").onclick = () => {
    reading = false;
    full = false;
    syncFiles();
  };
  $("#expandReader").onclick = () => {
    full = !full;
    syncFiles();
  };
  $("#filesClose").onclick = closeFiles;
  $("#filesButton").onclick = openFiles;
  $("#treeReload").onclick = reload;
  picker.onchange = () => openPath(null, picker.value);
  drag(
    pairGrip,
    "treeShare",
    (e) => {
      const d = dock.getBoundingClientRect(),
        r = $(".reader").getBoundingClientRect();
      return (100 * (e.clientX - d.left)) / (r.right - d.left);
    },
    20,
    75,
  );
  function drag(el, key, calc, low, high) {
    const apply = (v) => document.body.style.setProperty("--" + key, v);
    if (localStorage[key]) apply(localStorage[key]);
    el.onpointerdown = (e) => {
      el.setPointerCapture(e.pointerId);
      e.preventDefault();
    };
    el.onpointermove = (e) => {
      if (!el.hasPointerCapture(e.pointerId)) return;
      apply(Math.max(low, Math.min(high, calc(e))) + "%");
    };
    el.onlostpointercapture = () =>
      (localStorage[key] = document.body.style.getPropertyValue("--" + key));
    el.ondblclick = () => {
      apply("");
      localStorage.removeItem(key);
    };
  }
  drag(
    $("#readerGrip"),
    "readerWidth",
    (e) => {
      const r = $("#work").getBoundingClientRect();
      const width =
        prefs.placement === "right" ? e.clientX - r.left : r.right - e.clientX;
      return (100 * width) / r.width;
    },
    24,
    75,
  );
  small.addEventListener("change", () => {
    if (small.matches && shown && page === "panes") navigate("filesDialog");
    if (!small.matches && page === "filesDialog") navigate("panes");
    syncFiles();
  });
  syncFiles();
})();
