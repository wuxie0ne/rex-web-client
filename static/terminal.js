// One retry belongs to one pane generation. A fresh connection starts read-only.
// Cancel the browser listener together with the timer on reset, switch or disposal.
function scheduleReconnect(attempt, reconnect) {
  const delay =
    Math.min(24000, 1500 * 2 ** attempt) * (0.8 + Math.random() * 0.4);
  const timer = setTimeout(run, delay);
  window.addEventListener("online", run);
  function cancel() {
    clearTimeout(timer);
    window.removeEventListener("online", run);
  }
  function run() {
    cancel();
    reconnect();
  }
  return cancel;
}

// Opt-in DevTools trace for platform IMEs that CDP cannot drive. Never
// log key values, composition text, textarea contents or terminal data.
function traceTerminalIME() {
  const term = window.term;
  if (!term?.textarea) return;
  const area = term.textarea;
  const start = performance.now();
  const controller = new AbortController();
  function record(event, length) {
    console.log(
      "[IME]",
      Math.round(performance.now() - start),
      event,
      length,
      area.value.length,
      area.selectionStart,
      area.selectionEnd,
    );
  }
  for (const type of [
    "keydown",
    "keyup",
    "compositionstart",
    "compositionupdate",
    "compositionend",
    "beforeinput",
    "input",
    "paste",
    "blur",
  ]) {
    window.addEventListener(
      type,
      (e) => {
        if (e.target !== area) return;
        let kind = e.inputType || "";
        if (e.keyCode === 229) kind = "process";
        if (e.keyCode === 252) kind = "IME-252";
        if (e.key === "Unidentified") kind += " Unidentified";
        record(
          [type, kind, e.isComposing ? "composing" : ""].join(" "),
          e.data?.length ?? 0,
        );
      },
      { capture: true, signal: controller.signal },
    );
  }
  const listener = term.onData((data) => record("onData", data.length));
  setTimeout(() => {
    controller.abort();
    listener.dispose();
    console.log("[IME] stopped");
  }, 30000);
  console.log(
    "[IME] 30s | ms, event, data length, textarea length, selection start/end",
  );
}

// xterm reads the textarea on the next task after compositionend. An
// insertText in that window is already included in the pending commit.
// A later IME correction can instead select and replace a committed suffix.
function trackTerminalComposition(term, accessEpoch) {
  const area = term.textarea;
  let composing = false,
    pending = false,
    timer,
    commit,
    replacement;
  function reset() {
    commit = replacement = null;
  }
  area.addEventListener("blur", () => {
    composing = false;
    reset();
  });
  // A voice hotkey can reach xterm while the underlined draft is still
  // changing. CompositionHelper.keydown would flush it immediately, then
  // send the corrected text again on compositionend. Leave the native
  // default intact so the IME can still accept, edit or cancel the draft.
  function guardComposition(e) {
    if (e.target === area && composing) e.stopPropagation();
  }
  term.element.addEventListener("keydown", guardComposition, true);
  term.element.addEventListener("keypress", guardComposition, true);
  term.element.addEventListener("pointerdown", reset, true);
  area.addEventListener("compositionstart", () => {
    clearTimeout(timer);
    composing = true;
    pending = false;
    reset();
  });
  area.addEventListener("compositionend", () => {
    composing = false;
    pending = true;
    clearTimeout(timer);
    timer = setTimeout(() => (pending = false), 0);
  });
  area.addEventListener("beforeinput", (e) => {
    replacement = null;
    if (
      !commit ||
      commit.epoch !== accessEpoch() ||
      !["insertText", "insertReplacementText"].includes(e.inputType) ||
      area.value !== commit.value ||
      area.selectionEnd !== area.value.length ||
      area.selectionStart < commit.start ||
      area.selectionStart === area.selectionEnd
    )
      return;
    replacement = { commit, start: area.selectionStart };
  });
  // Capture before xterm's own input listener on the textarea.
  term.element.addEventListener(
    "input",
    (e) => {
      if (
        e.target !== area ||
        !["insertText", "insertReplacementText"].includes(e.inputType)
      )
        return;
      if (composing || pending) {
        e.stopImmediatePropagation();
        return;
      }
      const edit = replacement;
      replacement = null;
      if (
        !edit ||
        edit.commit !== commit ||
        commit.epoch !== accessEpoch() ||
        !e.data ||
        area.value !== commit.value.slice(0, edit.start) + e.data
      )
        return;
      e.stopImmediatePropagation();
      const old = commit.value.slice(edit.start);
      if (old === e.data) return;
      // PTYs have no replace operation. Only erase the verified IME suffix.
      const count = Intl.Segmenter
        ? Array.from(new Intl.Segmenter().segment(old)).length
        : Array.from(old).length;
      const next = { ...commit, value: area.value };
      term.input("\x7f".repeat(count) + e.data);
      commit = next;
    },
    true,
  );
  return (data) => {
    reset();
    if (
      pending &&
      data &&
      !/[\x00-\x1f\x7f]/.test(data) &&
      area.value.endsWith(data)
    ) {
      commit = {
        epoch: accessEpoch(),
        value: area.value,
        start: area.value.length - data.length,
      };
      pending = false;
    }
  };
}

function bindTerminalInput(term, send, accessEpoch) {
  const track = trackTerminalComposition(term, accessEpoch);
  // Rex owns the PTY. Feeding the renderer’s device replies back to
  // it can execute Vim commands (e.g. the "y" ending a mode report).
  // xterm 6 fires onUserInput immediately before the matching onData
  // for keys, IME, paste and mouse. Focus reports are separate.
  let userInput = false;
  term._core.coreService.onUserInput(() => {
    userInput = true;
  });
  term.onData((data) => {
    const forward = userInput || data === "\x1b[I" || data === "\x1b[O";
    userInput = false;
    if (!forward) return;
    track(data);
    for (let i = 0; i < data.length; ) {
      let end = Math.min(data.length, i + 8192);
      if (end < data.length && /[\uD800-\uDBFF]/.test(data[end - 1])) end--;
      send({ type: "input", data: data.slice(i, end) });
      i = end;
    }
  });
}

const appleClipboard = /Mac|iPad|iPhone/.test(navigator.platform);
function selectionHint() {
  return appleClipboard ? tr("按住 Option 拖选") : tr("按住 Shift 拖选");
}

function bindTerminalKeys(t, copyText, paneActive) {
  // A mouse-tracking TUI receives the button press before contextmenu.
  // Reserve a right click on a selection (or Alt+right click) for the Web menu.
  t.element.addEventListener(
    "mousedown",
    (e) => {
      if (e.button === 2 && (e.altKey || e.shiftKey || t.hasSelection()))
        e.stopPropagation();
    },
    true,
  );
  t.attachCustomKeyEventHandler((e) => {
    if (
      e.key === "Enter" &&
      (e.shiftKey || e.ctrlKey) &&
      !e.altKey &&
      !e.metaKey &&
      !e.isComposing &&
      e.keyCode !== 229
    ) {
      e.preventDefault();
      if (e.type === "keydown" && paneActive() && !t.options.disableStdin) {
        // Paste a literal line break when supported. Otherwise encode
        // Shift+Enter for TUIs that decode extended keyboard sequences.
        t.input(
          t.modes.bracketedPasteMode ? "\x1b[200~\n\x1b[201~" : "\x1b[13;2u",
        );
      }
      return false;
    }
    // Without a selection Ctrl+C keeps its terminal meaning.
    if (!(e.ctrlKey || e.metaKey) || e.altKey) return true;
    const key = e.key.toLowerCase();
    if (key === "v") return false;
    const copyOnly =
      (key === "c" && (e.shiftKey || e.metaKey)) ||
      (key === "insert" && e.ctrlKey);
    if (!copyOnly && (key !== "c" || !t.hasSelection())) return true;
    if (e.type === "keydown") {
      e.preventDefault();
      if (!e.repeat) copyText(t.getSelection());
    }
    return false;
  });

  // Shell commands and editors can copy without a pointer gesture.
  // Only the active writable pane may write. Never answer OSC 52 queries.
  if (!t.parser?.registerOscHandler) return;
  t.parser.registerOscHandler(52, (data) => {
    if (!paneActive() || t.options.disableStdin) return true;
    if (data.length > 1_400_000 || !/^(?:c)?;[A-Za-z0-9+/]+={0,2}$/.test(data))
      return true;
    try {
      const bytes = Uint8Array.from(
        atob(data.slice(data.indexOf(";") + 1)),
        (c) => c.charCodeAt(0),
      );
      const text = new TextDecoder("utf-8", { fatal: true }).decode(bytes);
      if (text && !text.includes("\0")) copyText(text);
    } catch {
      /* Reject malformed base64 or UTF-8. */
    }
    return true;
  });
}

// The terminal cache can evict a pane while its draft is still useful.
// Move drafts between a pane and tab memory, never copy them into history.
// Otherwise an old Undo action could resurrect an already submitted draft.
let detachedDrafts = [];
function forgetTerminalDrafts(matches) {
  detachedDrafts = detachedDrafts.filter(({ target }) => !matches(target));
}
function terminalDraft(pane, writableTerminal) {
  const root = pane.root;
  const open = root.querySelector('[data-part="draftOpen"]');
  const mobile = root.querySelector('[data-part="draftMobile"]');
  const dialog = root.querySelector(".terminalDraft");
  const grip = dialog.querySelector(".draftGrip");
  const atMenu = dialog.querySelector(".draftAtMenu");
  const text = dialog.querySelector("textarea");
  const insert = dialog.querySelector(".draftInsert");
  const send = dialog.querySelector(".primary");
  const title = dialog.querySelector("header span");
  const attach = dialog.querySelector(".draftAttach");
  const picker = dialog.querySelector(".draftPaths");
  const files = dialog.querySelector(".draftFiles");
  const items = dialog.querySelector(".draftItems");
  const note = dialog.querySelector(".draftMessage");
  const cancel = dialog.querySelector(".draftCancel");
  let attachments = [],
    sending,
    atState = null,
    atTimer = null,
    atAbort = null;
  bindPathDrop(pane);
  function closeAtMenu() {
    clearTimeout(atTimer);
    atAbort?.abort();
    atAbort = null;
    atState = null;
    atMenu.hidden = true;
    atMenu.replaceChildren();
  }
  function renderAtMenu() {
    atMenu.replaceChildren();
    if (!atState?.items?.length) {
      atMenu.hidden = true;
      return;
    }
    atState.items.forEach((entry, index) => {
      const btn = element("button", "", atMenu);
      btn.type = "button";
      btn.setAttribute("role", "option");
      btn.setAttribute("aria-selected", String(index === atState.index));
      icon(btn, entry.kind === "dir" ? "folder" : "document");
      element("span", entry.name, btn);
      if (entry.tag)
        element("small", entry.tag, btn).className =
          "atTag " + (entry.source || "");
      btn.onmousedown = (e) => e.preventDefault();
      btn.onclick = () => acceptAtItem(index);
    });
    atMenu.hidden = false;
  }
  function acceptAtItem(index) {
    if (!atState?.items?.[index]) return;
    const entry = atState.items[index];
    const value = entry.name + (entry.kind === "dir" ? "/" : "");
    let token;
    try {
      token = quotePath(value);
    } catch {
      closeAtMenu();
      return;
    }
    const { start, end } = atState;
    text.setRangeText(token + " ", start, end, "end");
    closeAtMenu();
    update();
    text.focus();
  }
  function buildInstantAtItems(query) {
    const cwd = workInfo(pane.target)?.cwd;
    const hostId = pane.target.host;
    const q = query.toLowerCase();
    const seen = new Set();
    const items = [];
    for (const ch of window.recentChanges?.(hostId, cwd) || []) {
      if (!ch.name || seen.has(ch.name)) continue;
      if (q && !ch.name.toLowerCase().includes(q)) continue;
      seen.add(ch.name);
      items.push({
        name: ch.name,
        kind: "file",
        tag: ch.status,
        source: "git",
      });
    }
    for (const name of window.openFilePaths?.(hostId, cwd) || []) {
      if (!name || seen.has(name)) continue;
      if (q && !name.toLowerCase().includes(q)) continue;
      seen.add(name);
      items.push({
        name,
        kind: "file",
        tag: tr("已打开"),
        source: "open",
      });
    }
    return items.slice(0, 12);
  }
  function detectAtToken() {
    if (
      !dialog.open ||
      !pane.target ||
      text.selectionStart !== text.selectionEnd
    )
      return closeAtMenu();
    const caret = text.selectionStart;
    const before = text.value.slice(0, caret);
    const match = before.match(/(?:^|\s)@([^\s@]*)$/);
    if (!match) return closeAtMenu();
    const query = match[1];
    const start = caret - query.length - 1;
    clearTimeout(atTimer);
    atAbort?.abort();
    const instant = buildInstantAtItems(query);
    atState = { start, end: caret, query, items: instant, index: 0 };
    if (instant.length) renderAtMenu();
    else {
      atMenu.hidden = true;
      atMenu.replaceChildren();
    }
    if (!supportsTerminal(pane.target.host, "list_dir")) return;
    atTimer = setTimeout(async () => {
      const target = pane.target;
      const gen = pane.generation;
      const currentAt = atState;
      if (!currentAt || !dialog.open || !writableTerminal()) return;
      const slash = query.lastIndexOf("/");
      const subDir = slash >= 0 ? query.slice(0, slash) : "";
      const prefix = slash >= 0 ? query.slice(slash + 1) : query;
      const ctrl = (atAbort = new AbortController());
      try {
        const res = await fetch(
          terminalURL(target, "terminal/tree", {
            path: subDir,
            prefix,
          }),
          { signal: ctrl.signal },
        );
        if (!res.ok || ctrl.signal.aborted || gen !== pane.generation) return;
        const data = await res.json();
        if (atState !== currentAt || !Array.isArray(data.items)) return;
        const q = prefix.toLowerCase();
        const seen = new Set(instant.map((item) => item.name));
        const merged = [...instant];
        for (const item of data.items) {
          if (!item.name.toLowerCase().includes(q)) continue;
          const full = subDir
            ? subDir.replace(/\/$/, "") + "/" + item.name
            : item.name;
          if (seen.has(full)) continue;
          seen.add(full);
          merged.push({ ...item, name: full });
          if (merged.length >= 12) break;
        }
        currentAt.items = merged.slice(0, 12);
        currentAt.index = 0;
        renderAtMenu();
      } catch {
        if (!ctrl.signal.aborted && !instant.length) closeAtMenu();
      }
    }, 150);
  }
  if (localStorage.rexDraftHeight)
    dialog.style.setProperty(
      "--draft-height-desktop",
      localStorage.rexDraftHeight,
    );
  if (grip) {
    grip.onpointerdown = (e) => {
      grip.setPointerCapture(e.pointerId);
      e.preventDefault();
    };
    grip.onpointermove = (e) => {
      if (!grip.hasPointerCapture(e.pointerId)) return;
      const rect = root.getBoundingClientRect();
      const maxH = Math.max(120, Math.floor(rect.height * 0.55));
      const h = Math.max(110, Math.min(maxH, rect.bottom - e.clientY));
      dialog.style.setProperty("--draft-height-desktop", h + "px");
    };
    grip.onlostpointercapture = () => {
      const value = dialog.style.getPropertyValue("--draft-height-desktop");
      if (value) localStorage.rexDraftHeight = value;
    };
    grip.ondblclick = () => {
      dialog.style.removeProperty("--draft-height-desktop");
      localStorage.removeItem("rexDraftHeight");
    };
  }
  function update() {
    const busy = !!sending;
    const hasDraft = !!(text.value || attachments.length);
    for (const button of [open, mobile]) {
      const hint = hasDraft
        ? "继续编辑草稿"
        : button === mobile
          ? "写消息"
          : "打开输入框";
      if (button.dataset.msgTitle === hint) continue;
      button.classList.toggle("hasDraft", hasDraft);
      if (button === mobile) setMessage(button.querySelector("span"), hint);
      button.dataset.msgTitle = hint;
      button.title = tr(hint);
      button.setAttribute("aria-label", button.title);
    }
    insert.disabled = busy || !hasDraft;
    send.disabled = busy || (!text.value.trim() && !attachments.length);
    attach.disabled = picker.disabled = text.readOnly = busy;
    cancel.hidden = !busy;
    items.inert = busy;
  }
  function attachmentDir() {
    // Rex native transfers reserve more free space than most /tmp mounts have.
    return machine(pane.target.host)?.transport === "https"
      ? "/var/tmp"
      : "/tmp";
  }
  function draw() {
    items.replaceChildren();
    for (const item of attachments) {
      const button = element("button", "", items);
      element("span", item.file.name, button);
      icon(button, "x");
      button.setAttribute("aria-label", tr("移除附件") + " " + item.file.name);
      button.title = item.path || item.file.name;
      button.classList.toggle("uploaded", !!item.path);
      button.onclick = () => {
        attachments.splice(attachments.indexOf(item), 1);
        draw();
        text.focus();
      };
    }
    note.textContent = attachments.length
      ? tr("确认时上传到目标机器的 {dir}，文件会保留在该机器上").replace(
          "{dir}",
          attachmentDir(),
        )
      : "";
    update();
  }
  function show() {
    if (!writableTerminal()) return false;
    title.textContent = [
      displayHost(pane.target.host),
      terminalName(pane.target.label, workInfo(pane.target)),
      workInfo(pane.target)?.conversation,
    ]
      .filter(Boolean)
      .join(" · ");
    picker.hidden = !supportsTerminal(pane.target.host, "list_dir");
    title.title = title.textContent;
    update();
    if (!dialog.open) dialog.show();
    text.focus();
    return true;
  }
  function addFiles(selected) {
    if (sending || !show()) return;
    for (const file of selected) attachments.push({ file });
    draw();
  }
  function cancelSend() {
    if (!sending) return;
    const work = sending;
    sending = null;
    work.stop?.();
    note.textContent = tr("已取消发送，已上传的文件保留在目标机器");
    update();
  }
  function upload(work, item) {
    const host = pane.target.host;
    // A random, single-component name keeps attachments out of the project
    // and avoids treating the local filename as a path or executable text.
    const name = Array.from(item.file.name.replace(/[^\p{L}\p{N}._-]/gu, "_"))
      .slice(-48)
      .join("");
    const path = attachmentDir() + "/rex-" + crypto.randomUUID() + "-" + name;
    return new Promise((resolve, reject) => {
      const abort = transfers.enqueue(
        host,
        path,
        item.file,
        machine(host).transport === "https",
        (status) => {
          if (status === "上传完成") {
            if (work !== sending) return;
            item.path = path;
            resolve();
          } else reject(Error(tr(status)));
        },
      );
      work.stop = () => {
        abort();
        reject(Error(tr("已取消")));
      };
    });
  }
  async function submit(enter) {
    const term = writableTerminal();
    if (sending || !dialog.open || !term || (enter ? send : insert).disabled)
      return;
    if (!term.modes.bracketedPasteMode && text.value.includes("\n")) {
      const ok = await askConfirm(enter ? send : insert, {
        title: tr("确认多行粘贴"),
        detail: tr("多行文本可能执行命令，确认粘贴？"),
        accept: tr(enter ? "发送并回车" : "仅插入"),
      });
      if (!ok || sending || !dialog.open || term !== writableTerminal()) return;
    }
    const work = (sending = {});
    update();
    try {
      for (const [index, item] of attachments.entries()) {
        if (item.path) continue;
        note.textContent =
          tr("上传中") +
          " " +
          (index + 1) +
          " / " +
          attachments.length +
          " · " +
          item.file.name;
        await upload(work, item);
        if (work !== sending) return;
        if (!dialog.open || term !== writableTerminal())
          throw Error(tr("终端已变化，未发送"));
        draw();
      }
      if (!dialog.open || term !== writableTerminal())
        throw Error(tr("终端已变化，未发送"));
      if (attachments.length && (document.hidden || !document.hasFocus())) {
        note.textContent = tr("上传完成，请确认后发送");
        return;
      }
      const paths = attachments.map((item) => quotePath(item.path)).join(" ");
      const space = paths && text.value && !/\s$/.test(text.value) ? " " : "";
      term.paste(text.value + space + paths);
      if (enter) term.input("\r");
      text.value = "";
      attachments = [];
      draw();
      dialog.close();
    } catch (err) {
      if (work === sending)
        note.textContent = tr("上传未完成，未插入路径") + " · " + err.message;
    } finally {
      if (work === sending) {
        sending = null;
        update();
      }
    }
  }
  attach.onclick = () => files.click();
  files.onchange = () => {
    addFiles(files.files);
    files.value = "";
  };
  text.onpaste = (e) => {
    const images = Array.from(e.clipboardData.files);
    if (!images.length) return;
    e.preventDefault();
    addFiles(images);
  };
  picker.onclick = () => pickPaths(pane, text);
  mobile.onclick = open.onclick = show;
  dialog.querySelector("header button").onclick = () => dialog.close();
  cancel.onclick = cancelSend;
  dialog.onclose = () => {
    if (dialog.open) return;
    closeAtMenu();
    cancelSend();
    if (!small.matches && !open.hidden) writableTerminal()?.focus();
  };
  dialog.addEventListener("keydown", (e) => {
    if (e.isComposing || e.keyCode === 229) return;
    if (e.key === "Escape") {
      if (!atMenu.hidden) {
        e.preventDefault();
        e.stopPropagation();
        closeAtMenu();
        return;
      }
      if (
        $("#pathPicker").open ||
        document.querySelector(":popover-open")
      )
        return;
      e.preventDefault();
      e.stopPropagation();
      dialog.close();
    }
  });
  text.oninput = () => {
    update();
    detectAtToken();
  };
  text.onkeydown = (e) => {
    if (e.isComposing || e.keyCode === 229) return;
    if (!atMenu.hidden && atState?.items?.length) {
      if (e.key === "ArrowDown") {
        e.preventDefault();
        atState.index = (atState.index + 1) % atState.items.length;
        renderAtMenu();
        return;
      }
      if (e.key === "ArrowUp") {
        e.preventDefault();
        atState.index =
          (atState.index - 1 + atState.items.length) % atState.items.length;
        renderAtMenu();
        return;
      }
      if ((e.key === "Enter" && !e.ctrlKey && !e.metaKey) || e.key === "Tab") {
        e.preventDefault();
        acceptAtItem(atState.index);
        return;
      }
    }
    if (e.key === "Enter" && (e.ctrlKey || e.metaKey) && !e.altKey) {
      e.preventDefault();
      if (!e.repeat) submit(true);
    }
  };
  insert.onclick = () => submit(false);
  send.onclick = () => submit(true);
  function enable(writable) {
    open.hidden = mobile.hidden = !writable;
    if (!writable) {
      cancelPathPick(pane);
      cancelSend();
      dialog.close();
    }
  }
  return {
    enable,
    show,
    toggle() {
      if (dialog.open) dialog.close();
      else show();
    },
    attach: addFiles,
    restore() {
      const index = detachedDrafts.findIndex(({ target }) =>
        samePane(target, pane.target),
      );
      if (index < 0) return;
      const [saved] = detachedDrafts.splice(index, 1);
      text.value = saved.value;
      text.setSelectionRange(...saved.cursor);
      attachments = saved.items;
      draw();
    },
    append(value) {
      if (sending || !show()) return false;
      const end = text.value.length;
      text.setRangeText((end ? "\n" : "") + value, end, end, "end");
      update();
      return true;
    },
    insert(value) {
      if (sending || !show()) return;
      text.setRangeText(value, text.selectionStart, text.selectionEnd, "end");
      update();
    },
    reset() {
      enable(false);
      if (pane.target && (text.value || attachments.length)) {
        detachedDrafts.unshift({
          target: pane.target,
          value: text.value,
          cursor: [
            text.selectionStart,
            text.selectionEnd,
            text.selectionDirection,
          ],
          items: attachments,
        });
        if (detachedDrafts.length > 16) detachedDrafts.pop();
      }
      text.value = "";
      attachments = [];
      draw();
    },
  };
}
