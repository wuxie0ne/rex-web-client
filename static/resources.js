// Each read-only pane owns its requests and renders only its original host/path.
// The editor remains the single owner of editable documents and unsaved changes.
window.resources = (() => {
  Object.assign(messages, {
    在编辑器中打开: "Open in editor",
    "关闭预览（Esc）": "Close preview (Esc)",
    "树内预览（Alt+P）": "Preview in tree (Alt+P)",
    "单击文件预览，双击或按 Enter 在窗格中打开": "Click a file to preview. Double-click or press Enter to open in a pane.",
    "二进制或非 UTF-8 文件，无法预览": "No preview for binary or non-UTF-8 files",
    显示更多文件: "Show more files",
    关闭差异: "Close diff",
    文件差异: "File diff",
    文件内容: "File contents",
    "行号不在预览范围内": "Line outside preview",
    切换图片原始尺寸: "Toggle actual size",
    "自此提交以来": "Since",
    "与起始提交相比没有变更": "No changes since the starting commit",
    "原工作树已不可用，请检查目录": "The original worktree is unavailable. Check its path.",
    提交比较: "Commit comparison",
    "查看送审变更": "View original diff",
    "两个提交之间没有变更": "No changes between these commits",
    "无法确认提交范围，请检查仓库和主机版本": "Cannot verify the commit range. Check the repository and host version.",
    "原仓库不可用或主机不支持提交比较": "The original repository is unavailable or the host does not support commit comparisons.",
    "原仓库中找不到指定提交": "The requested commits are unavailable in the original repository.",
    "请在执行主机上为 ADE 配置 Git 2.41 或更高版本。": "Configure Git 2.41 or later for ADE on the execution host.",
    "无法比较提交，请检查主机上的 Git 版本和仓库": "Cannot compare commits. Check the host's Git version and repository.",
    "变更超过 500 项或包含不支持的路径，列表不完整": "Incomplete list. More than 500 changes or unsupported paths.",
  });

  function node(parent, tag, cls, text = "") {
    const el = element(tag, text, parent);
    el.className = cls;
    return el;
  }

  function action(parent, cls, label, glyph, run) {
    const el = node(parent, "button", cls);
    el.type = "button";
    el.dataset.msgTitle = label;
    el.title = tr(label);
    icon(el, glyph);
    el.onclick = run;
    return el;
  }

  function note(parent, key) {
    setMessage(node(parent, "div", "resourceNote"), key);
  }

  function url(host, method, path, { file, base, head } = {}) {
    const query = new URLSearchParams({ path });
    if (file) query.set("file", file);
    if (base) query.set("base", base);
    if (head) query.set("head", head);
    return "/api/" + encodeURIComponent(host) + "/files/" + method + "?" + query;
  }

  async function read(host, method, path, signal, options) {
    const res = await fetch(url(host, method, path, options), { signal, cache: "no-store" });
    if (res.status === 401 && !signal.aborted) login();
    if (!res.ok) throw res;
    const data = await res.json();
    signal.throwIfAborted();
    return data;
  }

  function loading(parent, signal, load, errors = {}) {
    const message = node(parent, "div", "resourceNote");
    message.role = "status";
    setMessage(message, "读取中…");
    load().then(() => message.remove(), (error) => {
      if (signal.aborted) return;
      message.classList.add("resourceError");
      setMessage(message, errors[error.status] || {
        403: "不允许访问此路径",
        404: "文件已移动或删除",
        409: "文件已变化，请刷新后重新审阅",
        413: "此目录条目过多",
        429: "请求较多，请稍后重试",
      }[error.status] || "读取失败，请重试");
    });
  }

  const join = (folder, file) => folder === "/" ? "/" + file : folder + "/" + file;

  // Only the mounted selection is eligible for a reference. A remembered
  // reading position may refer to a file that has since changed or vanished.
  const selections = new WeakMap();
  function reference(panel) {
    if (!panels.has(panel) || !isResource(panel.target)) return null;
    const { host, view } = panel.target;
    const source = view.kind === "preview"
      ? { kind: "file", host, path: view.path }
      : selections.get(panel);
    return source ? { ...source } : null;
  }

  // Remounts always fetch live data. Retain only local reading positions,
  // never DOM nodes, response bodies, editor instances or object URLs.
  const dormant = new Map();
  const readers = new Set();
  function position(element, state, key, signal) {
    const saved = state[key];
    let restoring = !!saved;
    if (saved) requestAnimationFrame(() => {
      if (!signal.aborted && element.isConnected && state[key] === saved)
        element.scrollTo(...saved);
      restoring = false;
    });
    const remember = () => { state[key] = [element.scrollLeft, element.scrollTop]; };
    const flush = () => {
      if (restoring || !element.clientHeight) return;
      remember();
      const [left, top] = state[key];
      if (left || top) return () => {
        if (!signal.aborted && element.isConnected) element.scrollTo(left, top);
      };
    };
    if (!state.embedded) {
      readers.add(flush);
      signal.addEventListener("abort", () => readers.delete(flush), { once: true });
    }
    element.addEventListener("scroll", () => {
      if (element.clientHeight) remember();
    }, { signal });
  }

  function quickFiles(panel, host, rows, selected, signal) {
    const sources = rows.map((row) => ({ kind: "file", host, path: row.dataset.path }));
    sourcePreview.quick(sources, rows.indexOf(selected), signal, (index, action) => {
      if (page !== "panes" || !form.hidden || active !== panel || !rows[index].isConnected)
        return;
      rows[index].focus();
      if (action === "open") openResource(panel, "preview", sources[index].path, host);
    });
  }

  function files({ host, path, area, panel, controls, signal, state }) {
    area.role = "tree";
    area.setAttribute("aria-label", tr("文件树"));
    area.dataset.msgAriaLabel = "文件树";
    const togglePreview = action(controls, "treeToggle", "树内预览（Alt+P）", "split", toggle);
    togglePreview.ariaPressed = String(!!state.inline);
    setMessage(node(togglePreview, "span", ""), "预览");
    const peek = action(controls, "resourceQuick", "快速预览（空格）", "eye", quick);
    const edit = action(controls, "resourceEdit", "在编辑器中打开", "pencil",
      () => openFileAt(host, selected.dataset.path));
    peek.disabled = edit.disabled = true;
    let selected;
    let restore = state.selected;
    let local, reading;

    // Reserve space before the first file click. Shrinking a list under
    // the pointer can send the second click to a link in the new preview.
    function toggle() {
      if (local) {
        reading?.abort();
        local.remove();
        local = state.inline = null;
      } else {
        state.inline = {};
        reserve();
        if (!edit.disabled) show(selected.dataset.path);
      }
      togglePreview.ariaPressed = String(!!local);
      (selected || area).focus();
      selected?.scrollIntoView({ block: "nearest" });
    }
    function reserve() {
      local = node(area.parentElement, "section", "treePreview");
      local.dataset.msgAriaLabel = "文件预览";
      local.setAttribute("aria-label", tr("文件预览"));
      hint();
    }
    function hint() {
      setMessage(node(local, "p", "resourceNote treeHint"),
        "单击文件预览，双击或按 Enter 在窗格中打开");
    }
    function show(file) {
      if (state.inline.path === file && (reading || !file)) return;
      reading?.abort();
      local.replaceChildren();
      if (state.inline.path !== file) state.inline = { path: file, wrap: state.inline.wrap };
      if (!file) return hint();
      if (!validResource("preview", file)) return note(local, "无法打开此路径");
      reading = new AbortController();
      const bar = node(local, "div", "resourceBar");
      node(bar, "bdi", "resourceName", file.split("/").pop()).title = file;
      const options = node(bar, "div", "resourceControls");
      action(bar, "treeKeep", "在窗格中打开", "split",
        () => openResource(panel, "preview", file, host));
      action(bar, "treeDismiss", "关闭预览（Esc）", "x", toggle);
      preview({ host, path: file, panel, area: node(local, "div", "resourceArea"),
        controls: options, signal: AbortSignal.any([signal, reading.signal]),
        state: state.inline, inline: true });
    }
    if (state.inline) reserve();
    signal.addEventListener("abort", () => local?.remove(), { once: true });
    area.parentElement.addEventListener("keydown", (event) => {
      if (event.defaultPrevented || event.isComposing || event.ctrlKey || event.metaKey ||
          event.shiftKey || small.matches) return;
      if (event.altKey ? event.code !== "KeyP" : event.key !== "Escape" || !local) return;
      event.preventDefault();
      event.stopPropagation();
      if (!event.repeat) toggle();
    }, { signal });

    function visibleRows() {
      return [...area.querySelectorAll(".resourceEntry:enabled")]
        .filter((row) => !row.closest("[hidden]"));
    }

    function quick() {
      const rows = visibleRows().filter((row) => row.dataset.kind === "file");
      quickFiles(panel, host, rows, selected, signal);
    }

    function select(row, restoring = false) {
      if (!restoring) restore = null;
      if (selected) {
        selected.tabIndex = -1;
        selected.ariaSelected = "false";
      }
      selected = row;
      row.tabIndex = 0;
      row.ariaSelected = "true";
      peek.disabled = edit.disabled = row.dataset.kind !== "file";
      if (edit.disabled) selections.delete(panel);
      else selections.set(panel, { kind: "file", host, path: row.dataset.path });
      if (!restore || row.dataset.path === restore) state.selected = row.dataset.path;
      if (local && !restoring) show(edit.disabled ? undefined : row.dataset.path);
    }

    function expand(parent, folder, depth) {
      loading(parent, signal, async () => {
        const { items, truncated } = await read(host, "tree", folder, signal);
        if (!items.length) return note(parent, "空目录");
        let offset = 0;
        function append() {
          const end = offset ? offset + 100 : state.pages.get(folder) || 100;
          const page = items.slice(offset, end);
          offset += page.length;
          if (offset > 100) state.pages.set(folder, offset);
          for (const item of page) {
            const child = join(folder, item.name);
            const dir = item.kind === "dir";
            const row = node(parent, "button", "resourceEntry");
            row.type = "button";
            row.role = "treeitem";
            row.ariaLevel = depth;
            row.dataset.kind = item.kind;
            icon(row, dir ? "folder" : item.kind === "file" ? "document" : "lock");
            row.title = row.dataset.path = child;
            node(row, "bdi", "", item.name);
            row.tabIndex = -1;
            row.disabled = !dir && item.kind !== "file";
            if (row.disabled) {
              row.title = tr("链接或特殊文件不可打开");
              row.dataset.msgTitle = "链接或特殊文件不可打开";
              continue;
            }
            row.onfocus = () => select(row);
            if (child === restore || !selected) select(row, true);
            if (child === restore) row.scrollIntoView({ block: "nearest" });
            if (dir) {
              const branch = node(parent, "div", "resourceBranch");
              branch.hidden = true;
              row.ariaExpanded = "false";
              const toggle = () => {
                branch.hidden = !branch.hidden;
                row.ariaExpanded = String(!branch.hidden);
                if (branch.hidden) state.expanded.delete(child);
                else {
                  state.expanded.add(child);
                  if (!branch.childElementCount) expand(branch, child, depth + 1);
                }
              };
              if (state.expanded.has(child)) toggle();
              row.onclick = () => {
                select(row);
                toggle();
              };
            } else {
              if (child === state.inline?.path) show(child);
              row.onclick = (event) => {
                select(row);
                // Keyboard and assistive activation have a zero click count.
                if (!local || !event.detail || event.detail === 2)
                  openResource(panel, "preview", child, host);
              };
            }
          }
          if (offset < items.length) {
            const more = node(parent, "button", "resourceMore");
            more.type = "button";
            setMessage(more, "显示更多文件");
            more.onclick = () => {
              const last = more.previousElementSibling;
              more.remove();
              append();
              last.nextElementSibling?.focus();
            };
          } else if (truncated) note(parent, "此目录条目过多");
        }
        append();
      });
    }

    area.onkeydown = (event) => {
      const row = event.target.closest(".resourceEntry");
      if (event.target === area && event.key === "ArrowDown") {
        event.preventDefault();
        return selected?.focus();
      }
      if (!row || event.ctrlKey || event.altKey || event.metaKey || event.shiftKey)
        return;
      const key = event.key;
      if (key === " " && row.dataset.kind === "file") {
        event.preventDefault();
        if (!event.repeat) quick();
        return;
      }
      if (!["ArrowUp", "ArrowDown", "Home", "End", "ArrowRight", "ArrowLeft"].includes(key))
        return;
      event.preventDefault();
      if (key === "ArrowLeft") {
        if (row.ariaExpanded === "true") row.click();
        else row.closest(".resourceBranch")?.previousElementSibling.focus();
      } else if (key === "ArrowRight") {
        if (row.ariaExpanded === "false") row.click();
        else if (row.ariaExpanded === "true")
          row.nextElementSibling.querySelector("button:enabled")?.focus();
      } else {
        const rows = visibleRows();
        const index = rows.indexOf(row);
        const next = key === "Home" ? 0 : key === "End" ? rows.length - 1
          : key === "ArrowDown" ? index + 1 : index - 1;
        rows[next]?.focus();
      }
    };
    expand(area, path, 1);
  }

  function patch(parent, data, state, signal) {
    if (!data.diff) return note(parent, "无文本差异");
    const lines = data.diff.split("\n");
    if (lines.at(-1) === "") lines.pop();
    // The file and repository are already labeled. Keep metadata for binary
    // and mode-only changes, where it can be the only meaningful result.
    const start = state ? Math.max(0, lines.findIndex((line) => line.startsWith("@@ "))) : 0;
    const pre = node(parent, "pre", "resourcePatch");
    if (state) position(pre, state, "diffScroll", signal);
    pre.tabIndex = 0;
    pre.role = "region";
    pre.setAttribute("aria-label", tr("文件差异"));
    pre.dataset.msgAriaLabel = "文件差异";
    // Bound DOM work even for a 256 KiB diff made up of very short lines.
    // The reference reader fingerprints the entire response, including Git
    // headers. Fall back to a single text node there for very large patches.
    if (!state && lines.length > 4000) {
      pre.dataset.plain = "";
      pre.textContent = data.diff;
      return pre;
    }
    for (const { raw, kind, before, after } of patchLines(lines.slice(start, start + 4000))) {
      const row = node(pre, "span", kind, raw + "\n");
      if (before || after) row.dataset.line = after || before;
      if (before) row.dataset.before = before;
      if (after) row.dataset.after = after;
    }
    if (data.truncated || lines.length - start > 4000)
      note(parent, "差异过长，已截断显示");
    return pre;
  }

  const comparisonErrors = {
    400: "无法确认提交范围，请检查仓库和主机版本",
    404: "原仓库不可用或主机不支持提交比较",
    409: "原仓库中找不到指定提交",
    501: "请在执行主机上为 ADE 配置 Git 2.41 或更高版本。",
    503: "无法比较提交，请检查主机上的 Git 版本和仓库",
  };

  function comparisonItem(item) {
    return ["A", "D", "M", "T"].includes(item?.status) &&
      typeof item.path === "string" && item.path && !/^\.git(?:\/|$)/.test(item.path) &&
      validResource("preview", "/" + item.path);
  }

  // Older hosts can ignore an unknown query parameter and return working
  // changes. Require both immutable endpoints on the list and every patch.
  function matchesComparison(data, { path, base, head }, file) {
    return data?.repo === true && data.root === path && data.base === base && data.head === head &&
      typeof data.truncated === "boolean" && (file
        ? data.file === file && typeof data.diff === "string"
        : Array.isArray(data.items) && data.items.every(comparisonItem));
  }

  // Persist the reference alongside the local reading position. A remount
  // verifies both commits again before marking a line in the new response.
  const locationReaders = new WeakMap();
  function openComparison(panel, { host, path, base, head }, reading) {
    openResource(panel, "changes", path, host, base, head);
    if (current?.host === host && current.view?.kind === "changes" &&
        current.view.path === path && current.view.base === base && current.view.head === head)
      locationReaders.get(active)?.(reading);
  }

  function openLocation(panel, source, report) {
    openComparison(panel, source, { selected: source.file, finding: { ...source }, report });
  }

  // The dialog has no pane or task reference. Only an explicit open carries
  // the location over, and the destination verifies the comparison afresh.
  function compare(area, host, { source: path, base, head }, signal) {
    if (signal.aborted) return { open() {} };
    if (!head || !validResource("changes", path, base, head)) {
      setMessage(node(area, "div", "resourceNote resourceError"), comparisonErrors[400]);
      return { open() {} };
    }
    const scope = { host, path, base, head }, state = { embedded: true };
    changes({ ...scope, area, signal, state });
    return {
      open(panel, report) {
        if (signal.aborted || active !== panel) return;
        const { selected, diffScroll } = state;
        openComparison(panel, scope, { selected, diffScroll, report });
      },
    };
  }

  function changes({ host, path, area, signal, panel, state, base, head }) {
    let pending;
    const errors = head ? comparisonErrors : undefined;
    const summary = node(area, "div", "resourceRepo");
    icon(summary, "branch");
    summary.hidden = !head || !panel;
    let jump;
    if (head && panel) {
      const range = node(summary, "button", "resourceRange", resourceRevision(base, head));
      range.type = "button";
      range.ariaExpanded = "false";
      range.title = base + " → " + head;
      range.onclick = () => {
        range.ariaExpanded = String(range.ariaExpanded !== "true");
        range.textContent = range.ariaExpanded === "true" ? range.title : resourceRevision(base, head);
      };
      let back;
      function origin() {
        back?.remove();
        const report = state.report;
        if (!report) return;
        back = action(summary, "resourceReport", "返回报告", "previous",
          () => window.agents.showReport(report.target, report.id));
        node(back, "span", "", tr("返回报告"));
        back.setAttribute("aria-label", tr("返回报告"));
        if (report.label) back.title += " · " + report.label;
      }
      origin();
      locationReaders.set(panel, ({ selected, finding, report, diffScroll }) => {
        Object.assign(state, { selected, finding, report, diffScroll });
        origin();
        jump?.();
      });
      signal.addEventListener("abort", () => locationReaders.delete(panel), { once: true });
    }

    function verify(data, file) {
      if (!matchesComparison(data, { path, base, head }, file))
        throw Object.assign(Error(), { status: 400 });
    }
    loading(area, signal, async () => {
      const data = await read(host, "git-status", path, signal, { base, head });
      if (head) verify(data);
      // A removed worktree can leave a path inside an unrelated parent repo.
      if (base && data.root !== path) return note(area, "原工作树已不可用，请检查目录");
      if (!data.repo) return note(area, "当前目录不是 Git 仓库");
      const { root, branch, items } = data;
      summary.title = root;
      if (!head) {
        summary.hidden = false;
        const name = node(summary, "bdi", "", branch);
        if (!branch) setMessage(name, "游离 HEAD");
        if (base)
          node(summary, "small", "resourceBase", tr("自此提交以来") + " " + base.slice(0, 10)).title = base;
      }
      node(summary, "small", "", String(items.length) + (data.truncated ? "+" : ""));
      const incomplete = head ? "变更超过 500 项或包含不支持的路径，列表不完整" : "变更条目过多，仅显示前 500 项";
      if (!items.length && head) return note(area, data.truncated ? incomplete : "两个提交之间没有变更");
      if (!items.length) return note(area, base ? "与起始提交相比没有变更" : "工作区干净，暂无变更");

      const list = node(area, "div", "resourceList");
      const detail = node(area, "div", "resourceDetail");
      detail.hidden = true;
      // Quick Look reads working files only. Opening it must leave the
      // current patch, its reading position and any selected reference intact.
      const files = [];
      function setTabStop(row) {
        if (row.tabIndex === 0) return;
        list.querySelector("[tabindex='0']").tabIndex = -1;
        row.tabIndex = 0;
      }
      function close(row) {
        pending?.abort();
        if (panel) selections.delete(panel);
        detail.replaceChildren();
        detail.hidden = true;
        state.selected = null;
        delete state.finding;
        list.querySelector('[aria-current="true"]')?.removeAttribute("aria-current");
        row?.focus();
      }
      // Only this mounted, verified commit pair can reuse complete patches.
      // Refresh, explicit re-read, report jumps and remounts go to the host.
      const patches = new Map();
      const address = machine(host)?.address;
      if (head) window.addEventListener("ade-host-access", (event) => {
        if (event.detail === host) patches.clear();
      }, { signal });

      function select(row, item) {
        pending?.abort();
        if (panel) selections.delete(panel);
        pending = new AbortController();
        const current = AbortSignal.any([signal, pending.signal]);
        if (state.selected !== item.path) {
          delete state.diffScroll;
          delete state.finding;
        }
        const location = state.finding;
        const revisit = state.selected !== item.path && !location;
        state.selected = item.path;
        setTabStop(row);
        list.querySelector('[aria-current="true"]')?.removeAttribute("aria-current");
        row.ariaCurrent = "true";
        detail.hidden = false;
        if (panel) row.scrollIntoView({ block: "nearest" });
        detail.replaceChildren();
        const bar = node(detail, "div", "resourceBar");
        const file = join(root, item.path);
        node(bar, "bdi", "resourceName", item.path).title = file;
        if (location) {
          const side = location.side === "before" ? "基准版本" : "评审版本";
          node(bar, "small", "resourceSide", tr(side) + " · L" + location.start);
        }
        if (row.dataset.path) {
          action(bar, "resourceQuick", "快速预览（空格）", "eye",
            () => quickFiles(panel, host, files, row, signal));
          action(bar, "resourcePreview", "在窗格中预览", "split",
            () => openResource(panel, "preview", file, host));
          action(bar, "resourceEdit", "在编辑器中打开", "pencil",
            () => openFileAt(host, file));
        }
        action(bar, "resourceClose", "关闭差异", "x", () => close(row));
        loading(detail, current, async () => {
          const reusable = () => head && !deniedHosts.has(host) &&
            machine(host)?.available && machine(host).address === address;
          const cached = revisit && reusable() && patches.get(item.path);
          patches.delete(item.path);
          const diff = cached || await read(host, "git-diff", root, current, { file: item.path, base, head });
          if (head) {
            verify(diff, item.path);
            if (reusable() && !diff.truncated && diff.diff.length <= 65536) {
              patches.set(item.path, diff);
              if (patches.size > 8) patches.delete(patches.keys().next().value);
            }
          } else if (!diff.repo || diff.root !== root || diff.file !== item.path ||
              diff.head !== undefined ||
              (diff.base !== undefined &&
                (!validResource("changes", root, diff.base) || (base && base !== diff.base))))
            throw Error();
          const pre = patch(detail, diff, state, current);
          if (location && (diff.truncated || !reportLocations.mark(pre, location, location.side, !state.diffScroll)))
            note(detail, diff.truncated ? "差异显示不完整，无法定位引用行" : "此差异未显示引用的行");
          if (panel && diff.base) selections.set(panel, {
            kind: "diff", host, path: root, file: item.path, base: diff.base,
            ...(head ? { head } : {}),
          });
        }, errors);
      }

      const byName = new Map();
      for (const item of items) {
        const row = node(list, "button", "resourceEntry");
        row.type = "button";
        row.tabIndex = list.firstElementChild === row ? 0 : -1;
        row.onfocus = () => setTabStop(row);
        const status = item.status;
        const style = status.includes("D") ? "deleted"
          : /[A?]/.test(status) ? "added" : "modified";
        node(row, "span", "gitBadge " + style, status.trim());
        node(row, "bdi", "", item.path);
        row.title = join(root, item.path);
        if (!head && item.stamp !== "missing" && validResource("preview", row.title)) {
          row.dataset.path = row.title;
          files.push(row);
        }
        if (!head && item.staged) setMessage(node(row, "small", ""), "已暂存");
        row.onclick = () => select(row, item);
        byName.set(item.path, { row, item });
      }
      jump = () => {
        if (!panel || (state.report && state.selected === undefined)) state.selected = items[0].path;
        const entry = byName.get(state.selected);
        if (entry) select(entry.row, entry.item);
        else if (state.finding) note(detail.hidden ? area : detail, "送审变更中没有此文件");
        else if (!detail.hidden) close();
      };
      jump();
      area.addEventListener("keydown", (event) => {
        if (event.altKey || event.ctrlKey || event.shiftKey || event.metaKey) return;
        const current = event.target;
        const first = current === area && event.key === "ArrowDown";
        if (!first && !list.contains(current)) return;
        if (event.key === " " && current.dataset.path) {
          event.preventDefault();
          if (!event.repeat) quickFiles(panel, host, files, current, signal);
          return;
        }
        const next = first ? list.querySelector("[tabindex='0']")
          : event.key === "Home" ? list.querySelector(".resourceEntry")
          : event.key === "End" ? list.querySelector(".resourceEntry:last-of-type")
          : event.key === "ArrowUp" ? current.previousElementSibling
          : event.key === "ArrowDown" ? current.nextElementSibling : null;
        if (next?.classList.contains("resourceEntry")) {
          event.preventDefault();
          next.focus();
        }
      }, { signal });
      if (data.truncated) note(list, incomplete);
    }, errors);
  }

  async function imageBlob(host, path, data, signal) {
    const invalid = (status) => Object.assign(Error(), { status });
    if (!["image/png", "image/jpeg", "image/gif", "image/webp"].includes(data.image))
      throw invalid(415);
    if (!Number.isSafeInteger(data.size) || data.size <= 0) throw invalid(409);
    if (data.size > 12 << 20) throw invalid(413);
    const res = await fetch(url(host, "download", path), {
      signal, cache: "no-store", redirect: "error",
    });
    if (res.status !== 200 || Number(res.headers.get("Content-Length")) !== data.size) {
      await res.body?.cancel();
      throw res.ok ? invalid(409) : res;
    }
    const blob = await res.blob();
    // Preview and download are separate reads. A same-size replacement can
    // even have a different format. Match the host's raster signatures.
    const header = String.fromCharCode(...new Uint8Array(await blob.slice(0, 12).arrayBuffer()));
    const matches = {
      "image/png": header.startsWith("\x89PNG\r\n\x1a\n"),
      "image/jpeg": header.startsWith("\xff\xd8\xff"),
      "image/gif": /^GIF8[79]a/.test(header),
      "image/webp": header.startsWith("RIFF") && header.slice(8) === "WEBP",
    };
    signal.throwIfAborted();
    if (blob.size !== data.size || !matches[data.image]) throw invalid(409);
    return blob.slice(0, blob.size, data.image);
  }

  async function image(area, host, path, data, signal, state) {
    let blob;
    try {
      blob = await imageBlob(host, path, data, signal);
    } catch (error) {
      if (signal.aborted) return;
      if (error.status === 401) login();
      return note(area, {
        413: "超过 12 MiB，请下载查看",
        415: "无法预览文件",
      }[error.status] || "图片已变化或无法读取，请刷新");
    }
    signal.throwIfAborted();
    const img = new Image();
    img.alt = path.split("/").pop();
    const src = URL.createObjectURL(blob);
    signal.addEventListener("abort", () => URL.revokeObjectURL(src), { once: true });
    img.src = src;
    try {
      await img.decode();
    } catch {
      URL.revokeObjectURL(src);
      if (!signal.aborted) note(area, "图片已变化或无法读取，请刷新");
      return;
    }
    signal.throwIfAborted();
    const zoom = node(area, "button", "resourceImage");
    zoom.type = "button";
    zoom.dataset.msgTitle = "切换图片原始尺寸";
    zoom.title = tr(zoom.dataset.msgTitle);
    zoom.ariaPressed = String(!!state.zoom);
    zoom.onclick = () => {
      state.zoom = !state.zoom;
      zoom.ariaPressed = String(state.zoom);
    };
    zoom.append(img);
    position(zoom, state, "imageScroll", signal);
  }

  const fileReaders = new WeakMap();
  function openFile(panel, host, path, lineNumber) {
    openResource(panel, "preview", path, host);
    if (current?.host === host && current.view?.kind === "preview" && current.view.path === path)
      fileReaders.get(active)?.(lineNumber);
  }

  function preview({ host, path, area, panel, controls, signal, state, inline }) {
    // Keep only the latest explicit jump during a read. A normal revisit
    // restores the scroll position without replaying a line request.
    let pending, jump, warning;
    if (!inline) {
      action(controls, "resourceEdit", "在编辑器中打开", "pencil",
        () => openFileAt(host, path));
      fileReaders.set(panel, (line) => {
        if (jump) jump(line);
        else pending = line;
      });
      signal.addEventListener("abort", () => fileReaders.delete(panel), { once: true });
    }
    function ready(cm, toggle, truncated) {
      jump = (line) => {
        warning?.remove();
        if (line == null) return;
        if (toggle?.ariaPressed === "false") toggle.click();
        if (!cm?.revealLine(line, truncated)) {
          warning = node(area, "div", "resourceNote resourceError");
          warning.role = "status";
          setMessage(warning, "行号不在预览范围内");
          return;
        }
        delete state.sourceScroll;
        if (active === panel && document.activeElement === area) cm.view.focus();
      };
      if (pending != null) jump(pending);
    }
    loading(area, signal, async () => {
      const data = await read(host, "preview", path, signal);
      if (data.image || data.text == null) ready();
      if (data.image) return image(area, host, path, data, signal, state);
      if (data.text == null) return note(area, "二进制或非 UTF-8 文件，无法预览");
      const { load } = await import("/editor.bundle.js");
      const lib = await load(path);
      signal.throwIfAborted();
      const source = node(area, "div", "resourceSource");
      const cm = lib.create(source, data.text, () => {}, () => {});
      const theme = () => cm.dark(document.documentElement.dataset.theme === "dark");
      const observer = new MutationObserver(theme);
      observer.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
      signal.addEventListener("abort", () => {
        observer.disconnect();
        cm.destroy();
      }, { once: true });
      window.addEventListener("portico-language", () => cm.localize(), { signal });
      theme();
      const wrap = action(controls, "resourceWrap", "自动换行", "wrap", () => {
        state.wrap = !state.wrap;
        wrap.ariaPressed = String(state.wrap);
        cm.wrap(state.wrap);
      });
      state.wrap ??= small.matches || !!inline;
      wrap.ariaPressed = String(state.wrap);
      if (state.wrap) cm.wrap(true);
      position(cm.view.scrollDOM, state, "sourceScroll", signal);

      let toggle;
      if (cm.language === "Markdown") {
        const rendered = node(area, "div", "resourceMarkdown markdown");
        position(rendered, state, "markdownScroll", signal);
        rendered.tabIndex = 0;
        lib.render(node(rendered, "div", ""), data.text, path,
          (next) => openResource(panel, "preview", next, host));
        toggle = action(controls, "resourceSourceToggle", "源码", "code", () => {
          rendered.hidden = state.source = !rendered.hidden;
          source.hidden = wrap.hidden = !rendered.hidden;
          toggle.ariaPressed = String(rendered.hidden);
          if (rendered.hidden) cm.view.requestMeasure();
        });
        toggle.ariaPressed = "false";
        source.hidden = wrap.hidden = true;
        if (state.source) toggle.click();
      }
      if (data.truncated) note(area, "仅前 128 KiB");
      if (!inline) ready(cm, toggle, data.truncated);
    });
  }

  function mount(panel, target) {
    const { host, view: { kind, path, base, head } } = target;
    panel.root.classList.add("resourcePane");
    const body = node(panel.root, "div", "resourceBody");
    body.dataset.kind = kind;
    const bar = node(body, "div", "resourceBar");
    node(bar, "bdi", "resourceHost", displayHost(host)).title = displayHost(host);
    const location = node(bar, "button", "resourcePath");
    location.type = "button";
    location.title = path;
    location.ariaExpanded = "false";
    node(node(location, "span", ""), "bdi", "", path).dir = "ltr";
    location.onclick = () => {
      location.ariaExpanded = String(location.ariaExpanded !== "true");
    };
    const controls = node(bar, "div", "resourceControls");
    const area = node(kind === "files" ? node(body, "div", "treeBrowser") : body, "div", "resourceArea");
    area.tabIndex = 0;
    const key = paneKey(target);
    const saved = dormant.get(key);
    dormant.delete(key);
    const state = samePane(saved?.target, target)
      ? saved.state : { expanded: new Set(), pages: new Map() };
    let task;
    function refresh() {
      task?.abort();
      selections.delete(panel);
      task = new AbortController();
      controls.replaceChildren();
      area.onkeydown = null;
      area.replaceChildren();
      const load = { files, changes, preview }[kind];
      load({ host, path, base, head, panel, controls, area, signal: task.signal, state });
    }
    action(bar, "resourceRefresh", "刷新", "refresh", refresh);
    refresh();
    return () => {
      task.abort();
      selections.delete(panel);
      dormant.set(key, { target, state });
      if (dormant.size > 32) dormant.delete(dormant.keys().next().value);
      body.remove();
      panel.root.classList.remove("resourcePane");
    };
  }

  function savePositions() {
    const kept = Array.from(readers, (flush) => flush()).filter(Boolean);
    return () => kept.forEach((restore) => restore());
  }
  return { mount, reference, imageBlob, patch, matchesComparison, compare, openLocation, openFile, savePositions, clear: () => dormant.clear() };
})();
