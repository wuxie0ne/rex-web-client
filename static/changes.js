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
    owner = null,
    base = null,
    reviewKey = null,
    opened = null,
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
  const viewedFiles = new Map(loadStoredArray("rexReviewVersions").filter(Array.isArray));
  const snapshots = new Map();
  const sinceViewed = $("#sinceViewed");
  const queue = $("#reviewQueue");
  const notes = inlineComments(renderReviewBar, saveComments, discard);
  let queued = [];
  const collapsedRepos = new Set();
  const positions = new Map();
  let position = null;

  // Keep a location, never a second copy of a working tree. Returning to a
  // review always requires a fresh status and patch from the original host.
  function selectFile(host, root, file, comparing) {
    const id = JSON.stringify([reviewKey, host, root, file, comparing]);
    const entry = positions.get(id) || { reviewKey, host, root, file, comparing, top: 0, left: 0 };
    positions.delete(id);
    positions.set(id, entry);
    if (positions.size > 64) positions.delete(positions.keys().next().value);
    return entry;
  }
  function lastFile() {
    return [...positions.values()].findLast((saved) => saved.reviewKey === reviewKey);
  }
  function rememberPosition() {
    if (position && opened && diffLines.getClientRects().length) {
      position.top = diffLines.scrollTop;
      position.left = diffLines.scrollLeft;
    }
  }
  diffLines.onscroll = rememberPosition;

  // Only one line action belongs in the tab order, even on a large patch.
  diffLines.onfocusin = (event) => {
    const button = event.target;
    if (!button.matches(".diffCommentBtn") || !button.tabIndex) return;
    const old = diffLines.querySelector('.diffCommentBtn[tabindex="0"]');
    if (old) old.tabIndex = -1;
    button.tabIndex = 0;
  };
  diffLines.onkeydown = (event) => {
    if (!event.target.matches(".diffCommentBtn") || event.isComposing ||
        event.ctrlKey || event.metaKey || event.altKey || event.shiftKey ||
        !["ArrowUp", "ArrowDown", "Home", "End"].includes(event.key)) return;
    const buttons = [...diffLines.querySelectorAll(".diffCommentBtn")];
    const index = buttons.indexOf(event.target);
    const next = event.key === "Home" ? 0 : event.key === "End" ? buttons.length - 1 :
      index + (event.key === "ArrowUp" ? -1 : 1);
    event.preventDefault();
    buttons[next]?.focus();
  };

  function restoreFile(host, data) {
    const saved = lastFile();
    if (!saved || host !== saved.host || data.root !== saved.root) return false;
    const item = data.items.find((i) => i.path === saved.file);
    if (!item) return false;
    const comparing = saved.comparing && snapshots.has(viewedKey(data.root, saved.file, host));
    openDiff(item, host, data.root, comparing);
    return true;
  }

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
        "rexReviewVersions",
        JSON.stringify([...viewedFiles]),
      );
    } catch {
      // Ignore storage quota errors.
    }
  }
  function identity(target) {
    return target && JSON.stringify([paneKey(target), window.ade.find(target)?.id]);
  }
  function reviewTarget() {
    const launch = taskStore.checkout(current);
    if (!launch && scope === "task") scope = "pane";
    const commit = scope === "task" ? launch.base : null;
    const next = identity(current);
    const key = JSON.stringify([
      next, scope, commit, scope === "workspace" ? currentWorkspace.id : null,
    ]);
    return { launch, commit, next, key };
  }
  // Same paths on different machines are distinct reviews. Preserve the
  // original keys for files on the focused pane's own host.
  const viewedKey = (root, file, host = selectedHost) =>
    JSON.stringify(host === current?.host ? [owner, root, file, base] :
      [owner, root, file, base, host]);
  const viewed = (key, stamp) => !!stamp && viewedFiles.get(key) === stamp;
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
    window.syncInspectorPane?.();
    if (!changesTab) return;
    if (count > 0) changesTab.dataset.count = String(count);
    else delete changesTab.dataset.count;
  }

  function targetRootForReview() {
    return selectedRoot || changesState?.root || null;
  }

  window.reviewLocation = () => {
    if (scope !== "workspace" && changesState)
      return { kind: "changes", host: changesState.host, path: changesState.root, base: base || undefined };
  };

  function commentsForRoot(rootDir) {
    if (!rootDir || !owner) return [];
    const host = selectedHost || changesState?.host;
    return reviewComments.filter((c) =>
      c.host === host && c.root === rootDir && c.owner === owner);
  }

  function renderReviewBar() {
    const root = targetRootForReview();
    notes.show(reviewKey, selectedHost || changesState?.host, root);
    const items = commentsForRoot(root);
    reviewBar.hidden = !items.length;
    reviewCount.textContent = countLabel(items.length, " 条审阅意见");
    if (!items.length) reviewCount.setAttribute("aria-expanded", "false");
    queue.hidden = reviewCount.getAttribute("aria-expanded") !== "true";
    const visible = queue.hidden ? [] : items;
    if (queued.length !== visible.length || visible.some((item, index) => item !== queued[index])) {
      queued = visible;
      queue.replaceChildren();
      for (const item of visible) {
        const marker = element("small", item.file, queue);
        insertCommentElement(marker, item);
      }
    }
    const pane = window.activePane();
    const same = pane?.target && pane.target.host === items[0]?.host &&
      !isResource(pane.target) && owner === identity(pane.target) &&
      (!isAgent(pane.target) || acceptsDraft(pane));
    const changing = items.some(notes.editing);
    const key = changing ? "请先保存评论" : !same ? "原终端不可用" :
      acceptsDraft(pane) ? "汇总到草稿" : "开启输入";
    reviewSend.disabled = !same || changing;
    reviewSend.replaceChildren(tr(key));
    icon(reviewSend, acceptsDraft(pane) ? "pencil" : "unlock");
    reviewSend.title = reviewSend.disabled ? tr(key) : [displayHost(pane.target.host), pane.target.label].join(" / ");
  }
  window.updateReviewPermission = () => {
    if (!reviewBar.hidden) renderReviewBar();
  };
  reviewCount.onclick = () => {
    reviewCount.setAttribute("aria-expanded", String(queue.hidden));
    renderReviewBar();
  };

  function discard(items) {
    const ids = new Set(items.map((c) => c.id));
    for (const item of items) notes.forget(item);
    reviewComments = reviewComments.filter((c) => !ids.has(c.id));
    saveComments();
    for (const el of diffLines.querySelectorAll(".diffCommentItem"))
      if (ids.has(el.dataset.comment)) el.remove();
    renderReviewBar();
  }

  function formatRange(start, end) {
    if (!start) return "";
    return end && end > start ? "#L" + start + "-L" + end : "#L" + start;
  }

  async function compileReviewToDraft() {
    const root = targetRootForReview();
    const items = commentsForRoot(root);
    const pane = window.activePane();
    const target = pane?.target;
    if (!target || !items.length || owner !== identity(target) ||
        items.some((item) => item.host !== target.host || notes.editing(item))) return;
    if (!acceptsDraft(pane)) {
      if (pane.reusable()) pane.permission(true);
      return;
    }
    const key = owner, generation = pane.generation;
    const original = JSON.stringify(items);
    reviewSend.disabled = true;
    try {
      const cwd = await terminalDirectory(target, AbortSignal.timeout(5000));
      if (active !== pane || generation !== pane.generation || !acceptsDraft(pane) ||
          key !== owner || key !== identity(current) || targetRootForReview() !== root ||
          $("#filesDialog").hidden || $("#changesPane").hidden ||
          items.some(notes.editing) ||
          JSON.stringify(commentsForRoot(root)) !== original ||
          !(cwd === root || cwd.startsWith(root + "/")))
        throw Error();
      const lines = [tr("请根据以下审阅意见修改：")];
      for (const item of items) {
        const rel = relativePath(cwd, root + "/" + item.file);
        const ref = "@" + quotePath(rel) + formatRange(item.startLine, item.endLine);
        const side = item.old ? " (" + tr("旧版行号") + ")" : "";
        lines.push("- " + ref + side + ": " + item.text);
      }
      if (page !== "panes") navigate("panes");
      window.revealTerminal();
      if (addToDraft(pane, lines.join("\n") + "\n")) {
        discard(items);
        undoNotice(tr("已将审阅意见加入草稿"), () => {
          reviewComments.push(...items);
          saveComments();
          renderReviewBar();
        }, 5000);
      }
    } catch {
      if (form.hidden) undoNotice(tr("请核对原终端和仓库，审阅意见已保留"), null, 5000);
    } finally {
      renderReviewBar();
    }
  }

  function insertCommentElement(anchorRow, comment) {
    const box = element("div", "", anchorRow.parentElement);
    box.className = "diffCommentItem";
    box.dataset.comment = comment.id;
    const meta = (comment.old ? tr("旧版行号") + " " : "") + formatRange(comment.startLine, comment.endLine);
    notes.paint(box, comment, meta);
    anchorRow.after(box);
  }

  function patchVersion() {
    const origin = opened?.comparing
      ? viewedFiles.get(viewedKey(selectedRoot, selectedFile)) : opened?.base;
    return opened?.stamp && origin && JSON.stringify([opened.stamp, origin, opened.comparing]);
  }

  function openCommentForm(anchorRow, hostId, rootDir, relPath, lineNum, shift, restored) {
    const old = anchorRow.classList.contains("del");
    const original = owner;
    if (
      shift &&
      activeForm &&
      activeForm.old === old &&
      activeForm.rootDir === rootDir &&
      activeForm.relPath === relPath
    ) {
      const start = Math.min(activeForm.note.line, lineNum);
      activeForm.label.textContent = "L" + start + "–";
      activeForm.endInput.min = String(start);
      activeForm.endInput.value = String(Math.max(activeForm.note.line, lineNum));
      activeForm.keep();
      activeForm.input.focus();
      return;
    }
    const next = anchorRow.nextElementSibling;
    if (next?.classList.contains("diffCommentForm")) {
      next.querySelector("input[type=text]").focus();
      return;
    }
    if (!activeForm?.input.value) activeForm?.el.remove();
    const note = restored || notes.begin(reviewKey, hostId, rootDir, relPath, patchVersion(), old, lineNum);
    const formEl = element("div", "", anchorRow.parentElement);
    formEl.id = note.id;
    formEl.className = "diffCommentForm";
    const rangeLabel = element("span", `L${note.start}–`, formEl);
    rangeLabel.className = "diffRangeLabel";
    const endInput = document.createElement("input");
    endInput.type = "number";
    endInput.className = "diffEndLine";
    endInput.min = String(note.start);
    endInput.value = note.end;
    endInput.title = tr("结束行号");
    endInput.setAttribute("aria-label", endInput.title);
    const input = document.createElement("input");
    input.type = "text";
    input.placeholder = tr("输入审阅意见…");
    input.value = note.text;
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
      old,
      rootDir,
      relPath,
      note, label: rangeLabel,
      keep: () => formEl.isConnected && notes.keep(note, Number(endInput.min), endInput.value, input),
      endInput,
      input,
    });
    input.oninput = input.onselect = endInput.oninput = state.keep;
    input.onfocus = () => { activeForm = state; };
    const close = () => {
      const focused = formEl.contains(document.activeElement);
      notes.remove(note);
      formEl.remove();
      if (activeForm === state) activeForm = null;
      if (focused) anchorRow.querySelector(".diffCommentBtn")?.focus({ preventScroll: true });
    };
    const commit = () => {
      const text = input.value.trim();
      if (!text) return close();
      const parsedEnd = Number(endInput.value);
      const endLine =
        Number.isInteger(parsedEnd) && parsedEnd >= note.start
          ? parsedEnd
          : note.start;
      const comment = {
        id: crypto.randomUUID(),
        host: hostId,
        owner: original,
        old,
        root: rootDir,
        file: relPath,
        startLine: note.start,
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
    if (restored) input.setSelectionRange(note.from, note.to);
    else input.focus();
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
    const drafts = notes.anchors(reviewKey, hostId, rootDir, relPath, patchVersion());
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
      inHunk = false,
      firstAction = true;
    const canComment = owner && current?.host === hostId && !isResource(current);
    diffLines.classList.toggle("canComment", !!canComment);
    rawLines.forEach((raw, idx) => {
      if (raw.startsWith("@@")) {
        const m = raw.match(/@@ -(\d+)(?:,\d+)? \+(\d+)(?:,(\d+))? @@/);
        const head = element("div", "", diffLines);
        head.className = "diffHunk";
        element("span", raw, head);
        if (m) {
          oldLine = Number(m[1]);
          newLine = Number(m[2]);
          inHunk = true;
          const hunkStart = newLine;
          const count = Number(m[3] ?? 1);
          if (!count) return;
          const endLine = hunkStart + count - 1;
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
        !inHunk && (raw.startsWith("diff --git ") ||
        raw.startsWith("index ") ||
        raw.startsWith("--- ") ||
        raw.startsWith("+++ ") ||
        raw.startsWith("new file ") ||
        raw.startsWith("deleted file "))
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
      // Both gutters on a context line open the working file. A deletion
      // has an old coordinate only, even when the same number still exists.
      if (newNum) {
        row.dataset.after = newNum;
        newCell.title = tr("跳转到编辑器对应行");
        newCell.onclick = () =>
          window.openFileAt?.(hostId, rootDir + "/" + relPath, Number(newNum));
        if (oldNum) {
          oldCell.title = newCell.title;
          oldCell.onclick = newCell.onclick;
        }
      } else if (oldNum) oldCell.title = tr("旧版行号");
      const code = document.createElement("code");
      const other = pairMap.get(idx);
      if (other && (raw.startsWith("+") || raw.startsWith("-"))) {
        appendWordDiff(code, raw[0], raw, other);
      } else {
        code.textContent = raw;
      }
      row.append(code);
      if (commentLine && canComment) {
        const addBtn = element("button", "+", row);
        addBtn.type = "button";
        addBtn.className = "diffCommentBtn";
        addBtn.tabIndex = firstAction ? 0 : -1;
        firstAction = false;
        addBtn.title = tr("添加审阅意见");
        addBtn.setAttribute("aria-label", addBtn.title + " · " +
          (newNum ? "" : tr("旧版行号") + " ") + "L" + commentLine);
        addBtn.onclick = (e) => {
          e.stopPropagation();
          openCommentForm(row, hostId, rootDir, relPath, commentLine, e.shiftKey);
        };
        const existing = reviewComments.filter(
          (c) =>
            c.host === hostId && c.owner === owner && !!c.old === row.classList.contains("del") &&
            c.root === rootDir &&
            c.file === relPath &&
            c.startLine === commentLine,
        );
        for (const comment of existing.reverse())
          insertCommentElement(row, comment);
        const draft = drafts.get((row.classList.contains("del") ? "-" : "+") + commentLine);
        if (draft) openCommentForm(row, hostId, rootDir, relPath, commentLine, false, draft);
      }
    });
    if (!diffLines.childElementCount)
      element("p", tr("无文本差异"), diffLines).className = "diffEmpty";
    diffLines.style.setProperty("--line-number", Math.max(3, String(Math.max(oldLine, newLine)).length) + "ch");
    renderReviewBar();
  }

  function syncDiffActions() {
    $("#diffOpenFile").disabled = $("#diffQuoteFile").disabled =
      !opened || opened.stamp === "missing";
    const key = viewedKey(selectedRoot, selectedFile);
    const checked = viewed(key, opened?.stamp);
    diffViewed.disabled = !opened?.stamp || opened.truncated;
    diffViewed.setAttribute("aria-pressed", String(checked));
    sinceViewed.hidden = !opened || checked || !snapshots.has(key);
    sinceViewed.setAttribute("aria-pressed", String(!!opened?.comparing));
    sinceViewed.replaceChildren(tr(opened?.comparing ? "查看完整变更" : "仅看上次审阅后的修改"));
    icon(sinceViewed, "previous");
    for (const button of changesList.querySelectorAll("button[data-file]")) {
      if (button.dataset.host !== selectedHost || button.dataset.root !== selectedRoot || button.dataset.file !== selectedFile) continue;
      button.classList.toggle("viewed", checked);
      button.classList.toggle("revised", !checked && viewedFiles.has(key));
    }
  }

  function clearDiff() {
    diffController?.abort();
    rememberPosition();
    selectedHost = selectedRoot = selectedFile = opened = activeForm = position = null;
    window.syncInspectorPane?.();
    diffView.hidden = true;
    diffLines.replaceChildren();
    renderReviewBar();
  }

  async function openDiff(item, hostId, rootDir, comparing = false) {
    rememberPosition();
    const previous = selectedHost === hostId && selectedRoot === rootDir &&
      selectedFile === item.path && opened?.comparing === comparing ? opened : null;
    diffController?.abort();
    diffController = new AbortController();
    const { signal } = diffController;
    selectedFile = item.path;
    selectedHost = hostId;
    selectedRoot = rootDir;
    position = selectFile(hostId, rootDir, item.path, comparing);
    opened = previous;
    const key = viewedKey(rootDir, item.path, hostId);
    for (const el of changesList.querySelectorAll("button[data-file]"))
      el.classList.toggle(
        "active",
        el.dataset.host === hostId && el.dataset.file === item.path && el.dataset.root === rootDir,
      );
    diffView.hidden = false;
    diffFile.textContent = item.path;
    diffFile.title = rootDir + "/" + item.path;
    if (!previous) diffLines.textContent = tr("加载中…");
    syncDiffActions();
    renderReviewBar();
    $("#diffOpenFile").onclick = () =>
      window.openFileAt?.(hostId, rootDir + "/" + item.path);
    $("#diffQuoteFile").onclick = () =>
      window.quoteFileToDraft?.(hostId, rootDir + "/" + item.path);
    try {
      const params = new URLSearchParams({ path: rootDir, file: item.path });
      if (base) params.set("base", base);
      const res = await fetch("/api/" + hostId + "/files/git-diff?" + params, {
        signal,
        ...(comparing ? { method: "POST", body: snapshots.get(key) } : {}),
      });
      if (res.status === 401) return login();
      if (res.status === 409) {
        if (!signal.aborted) showDiffFailure(tr("文件已变化，请刷新后重新审阅"));
        return;
      }
      if (!res.ok) throw Error();
      const data = await res.json();
      if (signal.aborted || key !== viewedKey(selectedRoot, selectedFile)) return;
      if (!data.repo || data.root !== rootDir || data.file !== item.path) throw Error();
      opened = { ...data, comparing, hostId, item };
      syncDiffActions();
      // A file stamp alone does not tell us whether HEAD moved. Keep the
      // exact DOM (including the caret and scroll) only for the same patch.
      if (previous && previous.stamp === data.stamp && previous.base === data.base &&
          previous.diff === data.diff && previous.truncated === data.truncated) return;
      renderDiff(data.diff || "", hostId, rootDir, item.path);
      if (data.truncated)
        element("p", tr("差异过长，已截断显示"), diffLines).className =
          "diffEmpty";
      diffLines.scrollTo(position.left, position.top);
    } catch {
      if (!signal.aborted) showDiffFailure(tr("读取失败，请重试"));
    }
  }

  function showDiffFailure(message) {
    opened = activeForm = null;
    diffLines.textContent = message;
    syncDiffActions();
    renderReviewBar();
  }

  function renderFileButton(item, hostId, rootDir, parent) {
    const btn = element("button", "", parent);
    btn.type = "button";
    btn.dataset.file = item.path;
    btn.dataset.host = hostId;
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
      selectedHost === hostId && selectedRoot === rootDir && selectedFile === item.path,
    );
    const key = viewedKey(rootDir, item.path, hostId);
    btn.classList.toggle("viewed", viewed(key, item.stamp));
    if (viewedFiles.has(key) && !viewed(key, item.stamp)) {
      btn.classList.add("revised");
      btn.title += " · " + tr("审阅后有更新");
    }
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

  async function fetchStatus(targetHost, targetPath, signal, commit) {
    const res = await fetch(
      "/api/" +
        targetHost +
        "/files/git-status?" +
        new URLSearchParams({ path: targetPath, ...(commit ? { base: commit } : {}) }),
      { signal },
    );
    if (res.status === 401) {
      login();
      return null;
    }
    if (!res.ok) throw Error();
    const data = await res.json();
    if (!commit && !signal?.aborted) statusCache.set(targetHost + ":" + targetPath, {
      ...data,
      at: Date.now(),
    });
    return data;
  }

  function renderStatusList(targetHost, data) {
    const top = changesList.scrollTop;
    changesList.replaceChildren();
    changesNotice.hidden = true;
    if (!data.repo) {
      changesState = null;
      clearDiff();
      updateBadge(0);
      renderReviewBar();
      changesBranch.textContent = displayHost(targetHost);
      changesNotice.textContent = tr("当前目录不是 Git 仓库");
      changesNotice.hidden = false;
      return;
    }
    const sameRoot = changesState?.host === targetHost && changesState.root === data.root;
    if (!sameRoot) clearDiff();
    changesState = { host: targetHost, root: data.root };
    updateBadge(data.items.length);
    changesBranch.textContent =
      (data.branch || tr("游离 HEAD")) +
      " · " +
      data.root.split("/").filter(Boolean).at(-1);
    changesBranch.title = data.root;
    if (!data.items.length) {
      clearDiff();
      changesNotice.textContent = tr("工作区干净，暂无变更");
      changesNotice.hidden = false;
      return;
    }
    renderRepoItems(data.items, targetHost, data.root, changesList);
    if (data.truncated) {
      changesNotice.textContent = tr("变更条目过多，仅显示前 500 项");
      changesNotice.hidden = false;
    }
    changesList.scrollTop = top;
    if (!restoreFile(targetHost, data)) clearDiff();
    renderReviewBar();
  }

  async function refreshWorkspaceChanges(quiet) {
    const group = currentWorkspace;
    const targets = workspaceDirectories(group);
    changesNotice.hidden = true;
    if (!targets.length) {
      changesList.replaceChildren();
      clearDiff();
      changesBranch.textContent = workspaceLabel(group);
      changesNotice.textContent = tr("工作区中没有可检查的目录");
      changesNotice.hidden = false;
      updateBadge(0);
      return;
    }
    changesController = new AbortController();
    const { signal } = changesController;
    if (!quiet) changesBranch.textContent = tr("读取中…");
    const results = await Promise.allSettled(
      targets.map(async ({ host: h, cwd }) => {
        const data = await fetchStatus(h, cwd, signal);
        return { host: h, data };
      }),
    );
    if (signal.aborted) return;
    changesList.replaceChildren();
    const repos = new Map();
    for (const r of results) {
      if (r.status !== "fulfilled" || !r.value.data?.repo) continue;
      const { host: h, data } = r.value;
      repos.set(h + ":" + data.root, { host: h, data });
    }
    let total = 0;
    for (const [repo, { host: h, data }] of repos) {
      total += data.items.length;
      if (!data.items.length) continue;
      const head = element("button", "", changesList);
      head.type = "button";
      head.className = "changesRepoHead";
      const collapsed = collapsedRepos.has(repo);
      icon(head, collapsed ? "right" : "down");
      element(
        "span",
        displayHost(h) + " · " + (data.branch || tr("游离 HEAD")) +
          " · " +
          data.root.split("/").filter(Boolean).at(-1) +
          " (" +
          data.items.length +
          ")",
        head,
      );
      head.onclick = () => {
        if (collapsedRepos.has(repo)) collapsedRepos.delete(repo);
        else collapsedRepos.add(repo);
        window.refreshChanges(true);
      };
      if (!collapsed) renderRepoItems(data.items, h, data.root, changesList);
    }
    changesBranch.textContent =
      workspaceLabel(group) + (repos.size ? " · " + repos.size : "");
    updateBadge(total);
    const saved = lastFile();
    const repo = saved && repos.get(saved.host + ":" + saved.root);
    if (!repo || !restoreFile(repo.host, repo.data)) clearDiff();
    if (results.some((r) => r.status === "rejected")) {
      changesNotice.textContent = tr("变更未能全部加载，请重试");
      changesNotice.hidden = false;
    } else if (!total) {
      changesNotice.textContent = tr(
        repos.size ? "工作区干净，暂无变更" : "当前目录不是 Git 仓库",
      );
      changesNotice.hidden = false;
      clearDiff();
    }
    renderReviewBar();
  }

  window.refreshChanges = async (quiet = false) => {
    const { next, launch, commit, key } = reviewTarget();
    changesController?.abort();
    diffController?.abort();
    owner = next;
    base = commit;
    if (reviewKey !== key) {
      reviewKey = key;
      changesState = null;
      changesList.replaceChildren();
      clearDiff();
      changesNotice.hidden = true;
      changesBranch.title = "";
      updateBadge(0);
      quiet = false;
    }
    const context = $("#reviewContext");
    const task = window.ade.find(current);
    context.hidden = !task;
    if (task) {
      context.querySelector("bdi").textContent = task.title + " · " + current.label;
      context.querySelector("small").textContent = base ? tr("从任务创建时的提交开始") + " " + base.slice(0, 10) : displayHost(current.host);
    }
    $('#changesScope [data-scope="task"]').hidden = !launch;
    for (const btn of scopeButtons)
      btn.setAttribute("aria-pressed", String(btn.dataset.scope === scope));
    window.syncInspectorActions?.();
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
      clearDiff();
      changesList.replaceChildren();
      updateBadge(0);
      renderReviewBar();
      changesBranch.textContent = displayHost(targetHost) || "";
      changesNotice.textContent = tr("此主机不提供 Git 变更");
      changesNotice.hidden = false;
      return;
    }
    changesController = new AbortController();
    const { signal } = changesController;
    if (!quiet) changesBranch.textContent = tr("读取中…");
    try {
      const directory = commit ? launch.cwd : cwd || (current && await terminalDirectory(current,signal));
      if (!directory) throw Error();
      const data = await fetchStatus(targetHost, directory, signal, commit);
      if (!data || signal.aborted || owner !== identity(current)) return;
      if (commit && data.root !== directory) throw Error();
      renderStatusList(targetHost, data);
    } catch {
      if (!signal.aborted) {
        changesState = null;
        changesList.replaceChildren();
        clearDiff();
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
    if (!cwd) return null;
    for (const [key, value] of statusCache) {
      if (!key.startsWith(hostId + ":") || !value.repo) continue;
      if (
        cwd &&
        value.root &&
        (cwd === value.root || cwd.startsWith(value.root + "/"))
      )
        return value;
    }
    return null;
  }

  window.recentChanges = (hostId, cwd) => {
    const entry = cachedFor(hostId, cwd);
    if (!entry?.repo || !entry.items?.length) return [];
    return entry.items.map((item) => {
      const abs = entry.root + "/" + item.path;
      return {
        path: abs,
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
  function workspaceDirectories(group) {
    const targets = new Map();
    function add(target, cwd) {
      if (cwd && machine(target.host)?.files && workspaceOf(target) === group)
        targets.set(target.host + ":" + cwd, { host: target.host, cwd });
    }
    for (const row of document.querySelectorAll("#hosts .paneRow")) {
      const btn = row.querySelector("button[data-session]");
      add({ host: row.parentElement.dataset.host, session_id: btn.dataset.session }, btn.dataset.cwd);
    }
    for (const target of window.agents.targets()) add(target, workInfo(target)?.cwd);
    for (const { target } of openResources()) add(target, resourceInfo(target).cwd);
    return [...targets.values()];
  }

  window.workspaceGitSummary = (group) => {
    if (!group) return null;
    const repos = new Map();
    for (const { host: h, cwd } of workspaceDirectories(group)) {
      const entry = cachedFor(h, cwd);
      if (entry?.repo && entry.root) repos.set(h + ":" + entry.root, entry);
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
    const targets = workspaceDirectories(group).slice(0, 3);
    if (!targets.length) return;
    primeTimestamps.set(key, Date.now());
    Promise.allSettled(
      targets.map(({ host: h, cwd }) => fetchStatus(h, cwd)),
    ).then((results) => {
      if (results.some((r) => r.status === "fulfilled" && r.value?.repo))
        window.renderWorkspaces?.();
    });
  };

  window.reviewingPane = () => scope === "pane" && owner === identity(current);
  window.inspectPaneChanges = (target) => {
    if (!samePane(current, target) || !machine(target.host)?.files ||
        !form.hidden || page !== "panes" || active?.missing) return;
    scope = "pane";
    window.openInspector("changes");
  };
  $("#paneChanges").onclick = () => {
    if ($("#paneChanges").getAttribute("aria-pressed") === "true")
      $("#inspectorClose").click();
    else window.inspectPaneChanges(current);
  };
  window.reviewTaskChanges = (target) => {
    if (!samePane(current, target)) return;
    scope = taskStore.checkout(target) ? "task" : "pane";
    window.openInspector("changes");
  };

  for (const btn of scopeButtons) {
    btn.onclick = () => {
      scope = btn.dataset.scope;
      window.refreshChanges(false);
    };
  }
  diffViewed.onclick = () => {
    if (!opened || !selectedRoot || !selectedFile) return;
    const key = viewedKey(selectedRoot, selectedFile);
    const wasViewed = viewed(key, opened.stamp);
    viewedFiles.delete(key);
    snapshots.delete(key);
    if (!wasViewed) {
      viewedFiles.set(key, opened.stamp);
      if (typeof opened.snapshot === "string") snapshots.set(key, opened.snapshot);
      // Persist only identity stamps. Source text stays in this browser
      // document and only the last 32 explicitly viewed files are kept.
      while (snapshots.size > 32) snapshots.delete(snapshots.keys().next().value);
      while (viewedFiles.size > 1000) viewedFiles.delete(viewedFiles.keys().next().value);
    }
    saveViewed();
    syncDiffActions();
    if (opened.comparing) openDiff(opened.item, opened.hostId, selectedRoot);
  };
  sinceViewed.onclick = () => {
    if (opened) openDiff(opened.item, opened.hostId, selectedRoot, !opened.comparing);
  };
  window.stopReview = () => {
    changesController?.abort();
    clearTimeout(notifyTimer);
    snapshots.clear();
    notes.clear();
    positions.clear();
    changesState = owner = base = reviewKey = null;
    clearDiff();
  };
  window.syncReviewTarget = (entering = false) => {
    if (!$("#filesDialog").hidden && !$("#changesPane").hidden &&
        (entering || reviewTarget().key !== reviewKey))
      window.refreshChanges(true);
  };
  $("#changesRefresh").onclick = () => window.refreshChanges(false);
  reviewClear.onclick = async () => {
    const items = commentsForRoot(targetRootForReview());
    if (await askConfirm(reviewClear, {
      title: tr("确认清空当前审阅意见？"), accept: tr("清空"), danger: true,
    })) discard(items);
  };
  reviewSend.onclick = compileReviewToDraft;
})();
