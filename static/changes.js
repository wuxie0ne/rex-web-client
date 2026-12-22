(() => {
  const changesTab = $('#inspectorTabs [data-tab="changes"]'),
    changesBranch = $("#changesBranch"),
    changesNotice = $("#changesNotice"),
    changesList = $("#changesList"),
    scopeButtons = [...document.querySelectorAll("#changesScope button")],
    diffView = $("#diffView"),
    diffFile = $("#diffFile"),
    diffViewed = $("#diffViewed"),
    diffLines = $("#diffLines"),
    reviewBar = $("#reviewBar"),
    reviewCount = $("#reviewCount"),
    reviewClear = $("#reviewClear"),
    reviewSend = $("#reviewSend");
  const statusCache = new Map();
  const CACHE_TTL = 15000;
  let changesController = null,
    diffController = null,
    changesState = null,
    selectedFile = null,
    selectedHost = null,
    selectedRoot = null,
    notifyTimer = null,
    scope = "pane",
    activeForm = null;

  function loadStoredArray(key) {
    try {
      const value = JSON.parse(sessionStorage.getItem(key) || "[]");
      return Array.isArray(value) ? value : [];
    } catch {
      return [];
    }
  }
  let reviewComments = loadStoredArray("rexReviewComments");
  const viewedFiles = new Set(loadStoredArray("rexDiffViewed"));
  const collapsedRepos = new Set();

  function saveComments() {
    try {
      sessionStorage.setItem(
        "rexReviewComments",
        JSON.stringify(reviewComments),
      );
    } catch {
      // Ignore storage quota errors.
    }
  }
  function saveViewed() {
    try {
      sessionStorage.setItem(
        "rexDiffViewed",
        JSON.stringify([...viewedFiles]),
      );
    } catch {
      // Ignore storage quota errors.
    }
  }
  const viewedKey = (rootDir, relPath) => rootDir + ":" + relPath;

  function activeTarget() {
    const pane = window.activePane?.();
    const targetHost = pane?.target?.host || $("#fileHost").value;
    const cwd =
      pane?.target?.host === targetHost
        ? workInfo(pane.target)?.cwd || ""
        : "";
    return { pane, host: targetHost, cwd };
  }

  function updateBadge(count) {
    if (!changesTab) return;
    if (count > 0) changesTab.dataset.count = String(count);
    else delete changesTab.dataset.count;
  }

  function targetRootForReview() {
    return selectedRoot || changesState?.root || null;
  }

  function commentsForRoot(rootDir) {
    if (!rootDir) return [];
    return reviewComments.filter((c) => c.root === rootDir);
  }

  function renderReviewBar() {
    const items = commentsForRoot(targetRootForReview());
    reviewBar.hidden = !items.length;
    if (items.length)
      reviewCount.textContent = countLabel(items.length, " 条审阅意见");
  }

  function clearCommentsForRoot() {
    const rootDir = targetRootForReview();
    if (!rootDir) return;
    reviewComments = reviewComments.filter((c) => c.root !== rootDir);
    saveComments();
    renderReviewBar();
    for (const el of diffLines.querySelectorAll(".diffCommentItem"))
      el.remove();
  }

  function formatRange(start, end) {
    if (!start) return "";
    return end && end > start ? `#L${start}-L${end}` : `#L${start}`;
  }

  function compileReviewToDraft() {
    const rootDir = targetRootForReview();
    const items = commentsForRoot(rootDir);
    if (!items.length) return;
    const targetHost = items[0].host || selectedHost || changesState?.host;
    const pane = window.activePane?.();
    if (!pane?.target || pane.target.host !== targetHost) {
      pane?.notice?.(tr("请先在目标机器上打开终端"), "info", 2600);
      return;
    }
    if (!acceptsPaths(pane)) {
      pane.notice(tr("请先开启当前终端输入后再引用"), "lock", 2600);
      return;
    }
    const cwd = workInfo(pane.target)?.cwd;
    const lines = [tr("请根据以下审阅意见修改：")];
    for (const item of items) {
      const abs = item.root + "/" + item.file;
      const rel = cwd && abs.startsWith("/") ? relativePath(cwd, abs) : item.file;
      const ref = "@" + quotePath(rel) + formatRange(item.startLine, item.endLine);
      lines.push(`- ${ref}: ${item.text}`);
    }
    if (page !== "panes") navigate("panes");
    window.revealTerminal?.();
    pane.draft.insert(lines.join("\n") + "\n");
    clearCommentsForRoot();
  }

  function insertCommentElement(anchorRow, comment) {
    const box = element("div", "", anchorRow.parentElement);
    box.className = "diffCommentItem";
    const meta = formatRange(comment.startLine, comment.endLine);
    const label = element("span", `${meta ? meta + " · " : ""}${comment.text}`, box);
    const edit = element("button", "", box);
    edit.type = "button";
    edit.title = tr("编辑");
    edit.setAttribute("aria-label", edit.title);
    icon(edit, "pencil");
    edit.onclick = () => {
      if (box.querySelector("input")) return;
      const input = document.createElement("input");
      input.type = "text";
      input.value = comment.text;
      input.maxLength = 500;
      const saveBtn = document.createElement("button");
      saveBtn.type = "button";
      saveBtn.className = "primary";
      saveBtn.textContent = tr("保存");
      const restore = () => {
        label.textContent = `${meta ? meta + " · " : ""}${comment.text}`;
        label.hidden = false;
        edit.hidden = false;
        del.hidden = false;
        input.remove();
        saveBtn.remove();
      };
      const commitEdit = () => {
        const next = input.value.trim();
        if (next) {
          comment.text = next;
          saveComments();
        }
        restore();
      };
      saveBtn.onclick = commitEdit;
      input.onkeydown = (e) => {
        if (e.isComposing || e.keyCode === 229) return;
        if (e.key === "Enter") {
          e.preventDefault();
          commitEdit();
        } else if (e.key === "Escape") {
          e.preventDefault();
          e.stopPropagation();
          restore();
        }
      };
      label.hidden = true;
      edit.hidden = true;
      del.hidden = true;
      box.prepend(input, saveBtn);
      input.focus();
      input.select();
    };
    const del = element("button", "", box);
    del.type = "button";
    del.title = tr("删除");
    del.setAttribute("aria-label", del.title);
    icon(del, "x");
    del.onclick = () => {
      reviewComments = reviewComments.filter((c) => c.id !== comment.id);
      saveComments();
      box.remove();
      renderReviewBar();
    };
    anchorRow.after(box);
  }

  function openCommentForm(anchorRow, hostId, rootDir, relPath, lineNum, shift) {
    if (
      shift &&
      activeForm &&
      activeForm.rootDir === rootDir &&
      activeForm.relPath === relPath
    ) {
      const end = Math.max(activeForm.startLine, lineNum);
      const start = Math.min(activeForm.startLine, lineNum);
      activeForm.startLine = start;
      activeForm.endInput.value = String(end);
      activeForm.input.focus();
      return;
    }
    const next = anchorRow.nextElementSibling;
    if (next?.classList.contains("diffCommentForm")) {
      next.querySelector("input[type=text]").focus();
      return;
    }
    activeForm?.el?.remove();
    const formEl = element("div", "", anchorRow.parentElement);
    formEl.className = "diffCommentForm";
    const rangeLabel = element("span", `L${lineNum}–`, formEl);
    rangeLabel.className = "diffRangeLabel";
    const endInput = document.createElement("input");
    endInput.type = "number";
    endInput.className = "diffEndLine";
    endInput.min = String(lineNum);
    endInput.value = String(lineNum);
    endInput.title = tr("结束行号");
    endInput.setAttribute("aria-label", endInput.title);
    const input = document.createElement("input");
    input.type = "text";
    input.placeholder = tr("输入审阅意见…");
    input.maxLength = 500;
    const save = document.createElement("button");
    save.type = "button";
    save.className = "primary";
    save.textContent = tr("保存");
    const cancel = document.createElement("button");
    cancel.type = "button";
    cancel.textContent = tr("取消");
    formEl.append(endInput, input, save, cancel);
    anchorRow.after(formEl);

    const state = (activeForm = {
      el: formEl,
      rootDir,
      relPath,
      startLine: lineNum,
      endInput,
      input,
    });
    const close = () => {
      formEl.remove();
      if (activeForm === state) activeForm = null;
    };
    const commit = () => {
      const text = input.value.trim();
      if (!text) return close();
      const parsedEnd = Number(endInput.value);
      const endLine =
        Number.isInteger(parsedEnd) && parsedEnd >= state.startLine
          ? parsedEnd
          : state.startLine;
      const comment = {
        id: crypto.randomUUID(),
        host: hostId,
        root: rootDir,
        file: relPath,
        startLine: state.startLine,
        endLine,
        text,
      };
      reviewComments.push(comment);
      saveComments();
      close();
      insertCommentElement(anchorRow, comment);
      renderReviewBar();
    };
    save.onclick = commit;
    cancel.onclick = close;
    input.onkeydown = (e) => {
      if (e.isComposing || e.keyCode === 229) return;
      if (e.key === "Enter") {
        e.preventDefault();
        commit();
      } else if (e.key === "Escape") {
        e.preventDefault();
        e.stopPropagation();
        close();
      }
    };
    input.focus();
  }

  function appendWordDiff(codeEl, prefix, line, other) {
    codeEl.append(prefix);
    const a = line.slice(1);
    const b = other.slice(1);
    let p = 0;
    const minLen = Math.min(a.length, b.length);
    while (p < minLen && a[p] === b[p]) p++;
    let s = 0;
    while (s < minLen - p && a[a.length - 1 - s] === b[b.length - 1 - s]) s++;
    const midEnd = a.length - s;
    if (p > 0) codeEl.append(a.slice(0, p));
    if (midEnd > p && midEnd - p < a.length) {
      const mark = document.createElement("mark");
      mark.className = "diffWord";
      mark.textContent = a.slice(p, midEnd);
      codeEl.append(mark);
    } else if (midEnd > p) {
      codeEl.append(a.slice(p, midEnd));
    }
    if (s > 0) codeEl.append(a.slice(midEnd));
  }

  function renderDiff(text, hostId, rootDir, relPath) {
    diffLines.replaceChildren();
    activeForm = null;
    const rawLines = text.split("\n");
    // Pair adjacent single/matching delete+add blocks for inline word highlighting.
    const pairMap = new Map();
    for (let i = 0; i < rawLines.length; ) {
      if (rawLines[i].startsWith("-") && !rawLines[i].startsWith("--- ")) {
        let d = i;
        while (
          d < rawLines.length &&
          rawLines[d].startsWith("-") &&
          !rawLines[d].startsWith("--- ")
        )
          d++;
        let a = d;
        while (
          a < rawLines.length &&
          rawLines[a].startsWith("+") &&
          !rawLines[a].startsWith("+++ ")
        )
          a++;
        if (d - i === a - d && d - i > 0) {
          for (let k = 0; k < d - i; k++) {
            pairMap.set(i + k, rawLines[d + k]);
            pairMap.set(d + k, rawLines[i + k]);
          }
        }
        i = a;
      } else {
        i++;
      }
    }
    let oldLine = 0,
      newLine = 0,
      hunkStart = null;
    rawLines.forEach((raw, idx) => {
      if (raw.startsWith("@@")) {
        const m = raw.match(/@@ -(\d+)(?:,\d+)? \+(\d+)(?:,(\d+))? @@/);
        const head = element("div", "", diffLines);
        head.className = "diffHunk";
        element("span", raw, head);
        if (m) {
          oldLine = Number(m[1]);
          newLine = Number(m[2]);
          hunkStart = newLine;
          const count = Number(m[3] ?? 1);
          const endLine = count > 0 ? hunkStart + count - 1 : hunkStart;
          const btn = element("button", tr("引用到草稿"), head);
          btn.type = "button";
          btn.onclick = () =>
            window.quoteFileToDraft?.(
              hostId,
              rootDir + "/" + relPath,
              hunkStart,
              endLine,
            );
        }
        return;
      }
      if (
        raw.startsWith("diff --git ") ||
        raw.startsWith("index ") ||
        raw.startsWith("--- ") ||
        raw.startsWith("+++ ") ||
        raw.startsWith("new file ") ||
        raw.startsWith("deleted file ")
      )
        return;
      if (raw === "" && !oldLine && !newLine) return;
      const row = element("div", "", diffLines);
      row.className = "diffLine";
      let oldNum = "",
        newNum = "",
        commentLine = null;
      if (raw.startsWith("+")) {
        row.classList.add("add");
        commentLine = newLine;
        newNum = String(newLine++);
      } else if (raw.startsWith("-")) {
        row.classList.add("del");
        commentLine = oldLine;
        oldNum = String(oldLine++);
      } else if (raw.startsWith(" ")) {
        commentLine = newLine;
        oldNum = String(oldLine++);
        newNum = String(newLine++);
      }
      const oldCell = element("span", oldNum, row);
      oldCell.className = "diffNum";
      const newCell = element("span", newNum, row);
      newCell.className = "diffNum";
      const jumpLine = commentLine;
      if (jumpLine) {
        const hint = tr("跳转到编辑器对应行");
        if (newNum) {
          newCell.title = hint;
          newCell.onclick = () =>
            window.openFileAt?.(hostId, rootDir + "/" + relPath, Number(newNum));
        }
        if (oldNum) {
          oldCell.title = hint;
          oldCell.onclick = () =>
            window.openFileAt?.(hostId, rootDir + "/" + relPath, Number(oldNum));
        }
      }
      const code = document.createElement("code");
      const other = pairMap.get(idx);
      if (other && (raw.startsWith("+") || raw.startsWith("-"))) {
        appendWordDiff(code, raw[0], raw, other);
      } else {
        code.textContent = raw;
      }
      row.append(code);
      if (commentLine) {
        const addBtn = element("button", "+", code);
        addBtn.type = "button";
        addBtn.className = "diffCommentBtn";
        addBtn.title = tr("添加审阅意见");
        addBtn.setAttribute("aria-label", addBtn.title);
        addBtn.onclick = (e) => {
          e.stopPropagation();
          openCommentForm(row, hostId, rootDir, relPath, commentLine, e.shiftKey);
        };
        const existing = reviewComments.filter(
          (c) =>
            c.root === rootDir &&
            c.file === relPath &&
            c.startLine === commentLine,
        );
        for (const comment of existing.reverse())
          insertCommentElement(row, comment);
      }
    });
    if (!diffLines.childElementCount)
      element("p", tr("无文本差异"), diffLines).className = "diffEmpty";
    renderReviewBar();
  }

  function syncViewedButton() {
    if (!diffViewed || !selectedRoot || !selectedFile) return;
    const isViewed = viewedFiles.has(viewedKey(selectedRoot, selectedFile));
    diffViewed.setAttribute("aria-pressed", String(isViewed));
  }

  async function openDiff(item, hostId, rootDir) {
    diffController?.abort();
    diffController = new AbortController();
    const { signal } = diffController;
    selectedFile = item.path;
    selectedHost = hostId;
    selectedRoot = rootDir;
    for (const el of changesList.querySelectorAll("button[data-file]"))
      el.classList.toggle(
        "active",
        el.dataset.file === item.path && el.dataset.root === rootDir,
      );
    diffView.hidden = false;
    diffFile.textContent = item.path;
    diffFile.title = rootDir + "/" + item.path;
    syncViewedButton();
    diffLines.textContent = tr("加载中…");
    $("#diffOpenFile").onclick = () =>
      window.openFileAt?.(hostId, rootDir + "/" + item.path);
    $("#diffQuoteFile").onclick = () =>
      window.quoteFileToDraft?.(hostId, rootDir + "/" + item.path);
    try {
      const res = await fetch(
        "/api/" +
          hostId +
          "/files/git-diff?" +
          new URLSearchParams({ path: rootDir, file: item.path }),
        { signal },
      );
      if (res.status === 401) return login();
      if (!res.ok) throw Error();
      const data = await res.json();
      if (signal.aborted) return;
      renderDiff(data.diff || "", hostId, rootDir, item.path);
      if (data.truncated)
        element("p", tr("差异过长，已截断显示"), diffLines).className =
          "diffEmpty";
    } catch {
      if (!signal.aborted) diffLines.textContent = tr("读取失败，请重试");
    }
  }

  function renderFileButton(item, hostId, rootDir, parent) {
    const btn = element("button", "", parent);
    btn.type = "button";
    btn.dataset.file = item.path;
    btn.dataset.root = rootDir;
    const badge = element("span", item.status.trim() || "M", btn);
    badge.className =
      "gitBadge " +
      (item.status.includes("?")
        ? "untracked"
        : item.status.includes("D")
          ? "deleted"
          : item.status.includes("A")
            ? "added"
            : "modified");
    element("bdi", item.path, btn);
    btn.title = item.path;
    btn.classList.toggle(
      "active",
      selectedRoot === rootDir && selectedFile === item.path,
    );
    btn.classList.toggle("viewed", viewedFiles.has(viewedKey(rootDir, item.path)));
    btn.onclick = () => openDiff(item, hostId, rootDir);
  }

  function renderRepoItems(items, hostId, rootDir, parent) {
    const staged = items.filter((i) => i.staged);
    const unstaged = items.filter((i) => i.unstaged || !i.staged);
    if (staged.length && unstaged.length) {
      const sHead = element("div", "", parent);
      sHead.className = "changesGroupLabel";
      element("span", tr("已暂存"), sHead);
      element("span", String(staged.length), sHead);
      for (const item of staged)
        renderFileButton(item, hostId, rootDir, parent);
      const uHead = element("div", "", parent);
      uHead.className = "changesGroupLabel";
      element("span", tr("未暂存"), uHead);
      element("span", String(unstaged.length), uHead);
      for (const item of unstaged)
        renderFileButton(item, hostId, rootDir, parent);
    } else {
      for (const item of items)
        renderFileButton(item, hostId, rootDir, parent);
    }
  }

  async function fetchStatus(targetHost, targetPath, signal) {
    const res = await fetch(
      "/api/" +
        targetHost +
        "/files/git-status?" +
        new URLSearchParams({ path: targetPath }),
      { signal },
    );
    if (res.status === 401) {
      login();
      return null;
    }
    if (!res.ok) throw Error();
    const data = await res.json();
    statusCache.set(targetHost + ":" + targetPath, {
      ...data,
      at: Date.now(),
    });
    return data;
  }

  function renderStatusList(targetHost, data, quiet) {
    changesList.replaceChildren();
    changesNotice.hidden = true;
    if (!data.repo) {
      changesState = null;
      selectedFile = selectedRoot = selectedHost = null;
      diffView.hidden = true;
      updateBadge(0);
      renderReviewBar();
      changesBranch.textContent = displayHost(targetHost);
      changesNotice.textContent = tr("当前目录不是 Git 仓库");
      changesNotice.hidden = false;
      return;
    }
    const sameRoot = changesState?.root === data.root;
    changesState = { host: targetHost, root: data.root };
    updateBadge(data.items.length);
    changesBranch.textContent =
      (data.branch || tr("游离 HEAD")) +
      " · " +
      data.root.split("/").filter(Boolean).at(-1);
    changesBranch.title = data.root;
    if (!data.items.length) {
      selectedFile = null;
      diffView.hidden = true;
      renderReviewBar();
      changesNotice.textContent = tr("工作区干净，暂无变更");
      changesNotice.hidden = false;
      return;
    }
    renderRepoItems(data.items, targetHost, data.root, changesList);
    if (data.truncated) {
      changesNotice.textContent = tr("变更条目过多，仅显示前 500 项");
      changesNotice.hidden = false;
    }
    if (quiet && sameRoot && selectedFile) {
      const still = data.items.find((i) => i.path === selectedFile);
      if (still) openDiff(still, targetHost, data.root);
      else {
        selectedFile = null;
        diffView.hidden = true;
      }
    } else if (!quiet) {
      selectedFile = null;
      diffView.hidden = true;
    }
    renderReviewBar();
  }

  async function refreshWorkspaceChanges(quiet) {
    const group = currentWorkspace;
    const targets = new Map();
    for (const row of document.querySelectorAll("#hosts .paneRow")) {
      const btn = row.querySelector("button[data-session]");
      const hostId = row.parentElement.id;
      if (!machine(hostId)?.files) continue;
      const target = { host: hostId, session_id: btn.dataset.session };
      if (workspaceOf(target) !== group) continue;
      const cwd = btn.dataset.cwd || "";
      targets.set(hostId + ":" + cwd, { host: hostId, cwd });
    }
    changesList.replaceChildren();
    changesNotice.hidden = true;
    if (!targets.size) {
      changesBranch.textContent = workspaceLabel(group);
      changesNotice.textContent = tr("工作区中暂无本机终端");
      changesNotice.hidden = false;
      updateBadge(0);
      return;
    }
    changesController = new AbortController();
    const { signal } = changesController;
    if (!quiet) changesBranch.textContent = tr("读取中…");
    const results = await Promise.allSettled(
      [...targets.values()].map(async ({ host: h, cwd }) => {
        const data = await fetchStatus(h, cwd, signal);
        return { host: h, data };
      }),
    );
    if (signal.aborted) return;
    const repos = new Map();
    for (const r of results) {
      if (r.status !== "fulfilled" || !r.value.data?.repo) continue;
      const { host: h, data } = r.value;
      if (!repos.has(data.root)) repos.set(data.root, { host: h, data });
    }
    let total = 0;
    for (const { host: h, data } of repos.values()) {
      total += data.items.length;
      if (!data.items.length) continue;
      const head = element("button", "", changesList);
      head.type = "button";
      head.className = "changesRepoHead";
      const collapsed = collapsedRepos.has(data.root);
      icon(head, collapsed ? "right" : "down");
      element(
        "span",
        (data.branch || tr("游离 HEAD")) +
          " · " +
          data.root.split("/").filter(Boolean).at(-1) +
          " (" +
          data.items.length +
          ")",
        head,
      );
      head.onclick = () => {
        if (collapsedRepos.has(data.root)) collapsedRepos.delete(data.root);
        else collapsedRepos.add(data.root);
        window.refreshChanges(true);
      };
      if (!collapsed) renderRepoItems(data.items, h, data.root, changesList);
    }
    changesBranch.textContent =
      workspaceLabel(group) + (repos.size ? " · " + repos.size : "");
    updateBadge(total);
    if (!total) {
      changesNotice.textContent = tr(
        repos.size ? "工作区干净，暂无变更" : "当前目录不是 Git 仓库",
      );
      changesNotice.hidden = false;
      diffView.hidden = true;
    }
    renderReviewBar();
  }

  window.refreshChanges = async (quiet = false) => {
    changesController?.abort();
    diffController?.abort();
    for (const btn of scopeButtons)
      btn.setAttribute("aria-pressed", String(btn.dataset.scope === scope));
    if (scope === "workspace") {
      try {
        await refreshWorkspaceChanges(quiet);
      } catch {
        changesNotice.textContent = tr("读取失败，请重试");
        changesNotice.hidden = false;
      }
      return;
    }
    const { host: targetHost, cwd } = activeTarget();
    if (!machine(targetHost)?.files) {
      changesState = null;
      selectedFile = selectedRoot = selectedHost = null;
      diffView.hidden = true;
      changesList.replaceChildren();
      updateBadge(0);
      renderReviewBar();
      changesBranch.textContent = displayHost(targetHost) || "";
      changesNotice.textContent = tr("Git 变更预览仅支持本机主机");
      changesNotice.hidden = false;
      return;
    }
    changesController = new AbortController();
    const { signal } = changesController;
    if (!quiet) changesBranch.textContent = tr("读取中…");
    try {
      const data = await fetchStatus(targetHost, cwd, signal);
      if (!data || signal.aborted) return;
      renderStatusList(targetHost, data, quiet);
    } catch {
      if (!signal.aborted) {
        changesBranch.textContent = displayHost(targetHost);
        changesNotice.textContent = tr("读取失败，请重试");
        changesNotice.hidden = false;
      }
    }
  };

  window.notifyWorkChanged = (hostId) => {
    clearTimeout(notifyTimer);
    notifyTimer = setTimeout(async () => {
      for (const key of statusCache.keys())
        if (key.startsWith(hostId + ":")) statusCache.delete(key);
      window.checkExternalChanges?.();
      if (!machine(hostId)?.files || !form.hidden) return;
      const { host: targetHost, cwd } = activeTarget();
      if (targetHost !== hostId) return;
      if (window.inspectorTab?.() === "changes" && !$("#filesDialog").hidden) {
        window.refreshChanges(true);
        return;
      }
      try {
        const data = await fetchStatus(hostId, cwd);
        if (data?.repo) updateBadge(data.items.length);
        else updateBadge(0);
      } catch {
        // Passive background badge refresh ignores errors.
      }
    }, 400);
  };

  function cachedFor(hostId, cwd) {
    if (!hostId) return null;
    const direct = statusCache.get(hostId + ":" + (cwd || ""));
    if (direct && Date.now() - direct.at < CACHE_TTL * 4) return direct;
    let best = null;
    for (const [key, value] of statusCache) {
      if (!key.startsWith(hostId + ":") || !value.repo) continue;
      if (
        cwd &&
        value.root &&
        (cwd === value.root || cwd.startsWith(value.root + "/"))
      )
        return value;
      if (!best || value.at > best.at) best = value;
    }
    return best;
  }

  window.recentChanges = (hostId, cwd) => {
    const entry = cachedFor(hostId, cwd);
    if (!entry?.repo || !entry.items?.length) return [];
    return entry.items.map((item) => {
      const abs = entry.root + "/" + item.path;
      const name = cwd ? relativePath(cwd, abs) : item.path;
      return {
        name,
        kind: "file",
        status: item.status.trim() || "M",
        source: "git",
      };
    });
  };

  window.gitSummary = (hostId, cwd) => {
    const entry = cachedFor(hostId, cwd);
    if (!entry?.repo) return null;
    return {
      branch: entry.branch || tr("游离 HEAD"),
      count: entry.items?.length || 0,
      root: entry.root,
    };
  };

  const primeTimestamps = new Map();
  function localCwdsForWorkspace(group) {
    const targets = new Map();
    for (const row of document.querySelectorAll("#hosts .paneRow")) {
      const btn = row.querySelector("button[data-session]");
      const hostId = row.parentElement.id;
      if (!machine(hostId)?.files) continue;
      const target = { host: hostId, session_id: btn.dataset.session };
      if (workspaceOf(target) !== group) continue;
      const cwd = btn.dataset.cwd || "";
      if (!targets.has(hostId + ":" + cwd))
        targets.set(hostId + ":" + cwd, { host: hostId, cwd });
    }
    return [...targets.values()];
  }

  window.workspaceGitSummary = (group) => {
    if (!group) return null;
    const repos = new Map();
    for (const { host: h, cwd } of localCwdsForWorkspace(group)) {
      const entry = cachedFor(h, cwd);
      if (entry?.repo && entry.root && !repos.has(entry.root))
        repos.set(entry.root, entry);
    }
    if (!repos.size) return null;
    const first = [...repos.values()][0];
    let count = 0;
    for (const r of repos.values()) count += r.items?.length || 0;
    return {
      branch: first.branch || tr("游离 HEAD"),
      count,
      repos: repos.size,
    };
  };

  window.primeWorkspaceGit = (group) => {
    if (!group || !form.hidden) return;
    const key = group.id || group.name || "unassigned";
    const last = primeTimestamps.get(key) || 0;
    if (Date.now() - last < 30000) return;
    const targets = localCwdsForWorkspace(group).slice(0, 3);
    if (!targets.length) return;
    primeTimestamps.set(key, Date.now());
    Promise.allSettled(
      targets.map(({ host: h, cwd }) => fetchStatus(h, cwd)),
    ).then((results) => {
      if (results.some((r) => r.status === "fulfilled" && r.value?.repo))
        window.renderWorkspaces?.();
    });
  };

  window.reviewTaskChanges = (target) => {
    if (!samePane(current, target)) return;
    scope = "pane";
    window.openInspector("changes");
  };

  for (const btn of scopeButtons) {
    btn.onclick = () => {
      scope = btn.dataset.scope;
      window.refreshChanges(false);
    };
  }
  diffViewed.onclick = () => {
    if (!selectedRoot || !selectedFile) return;
    const key = viewedKey(selectedRoot, selectedFile);
    if (viewedFiles.has(key)) viewedFiles.delete(key);
    else viewedFiles.add(key);
    saveViewed();
    syncViewedButton();
    for (const el of changesList.querySelectorAll("button[data-file]"))
      if (el.dataset.root === selectedRoot && el.dataset.file === selectedFile)
        el.classList.toggle("viewed", viewedFiles.has(key));
  };
  $("#changesRefresh").onclick = () => window.refreshChanges(false);
  reviewClear.onclick = clearCommentsForRoot;
  reviewSend.onclick = compileReviewToDraft;
})();
