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

function bindTerminalKeys(t, copyText, paneActive, accessEpoch) {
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
    if (key !== "c" || !t.hasSelection()) return true;
    if (e.type === "keydown") {
      e.preventDefault();
      if (!e.repeat) copyText(t.getSelection());
    }
    return false;
  });

  // Pi sends OSC 52 on mouse release. Grant one write only after a real
  // drag in this live, writable pane. Never answer clipboard queries.
  if (!t.parser?.registerOscHandler) return;
  let start, grant;
  t.element.addEventListener(
    "pointerdown",
    (e) => {
      grant = start = null;
      if (
        e.isTrusted &&
        e.button === 0 &&
        e.isPrimary &&
        !e.shiftKey &&
        paneActive() &&
        t.modes.mouseTrackingMode !== "none"
      )
        start = {
          x: e.clientX,
          y: e.clientY,
          pointer: e.pointerId,
          epoch: accessEpoch(),
        };
    },
    true,
  );
  t.element.addEventListener(
    "pointerup",
    (e) => {
      const down = start;
      start = null;
      if (
        down &&
        e.isTrusted &&
        e.pointerId === down.pointer &&
        down.epoch === accessEpoch() &&
        paneActive() &&
        Math.hypot(e.clientX - down.x, e.clientY - down.y) >= 4
      )
        grant = { epoch: accessEpoch(), expires: performance.now() + 2000 };
    },
    true,
  );
  t.element.addEventListener("pointercancel", () => {
    start = grant = null;
  });
  t.parser.registerOscHandler(52, (data) => {
    if (
      !grant ||
      !paneActive() ||
      grant.epoch !== accessEpoch() ||
      performance.now() > grant.expires
    )
      return true;
    grant = null;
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

// Keep native editing local to one pane. Only explicit confirmation writes
// to the PTY, and a new connection never inherits another session's draft.
function terminalDraft(root, writableTerminal) {
  const open = root.querySelector('[data-part="draftOpen"]');
  const mobile = root.querySelector('[data-part="draftMobile"]');
  const dialog = root.querySelector(".terminalDraft");
  const text = dialog.querySelector("textarea");
  const insert = dialog.querySelector(".draftInsert");
  const send = dialog.querySelector(".primary");
  const title = dialog.querySelector("header span");
  function update() {
    insert.disabled = !text.value;
    send.disabled = !text.value.trim();
  }
  function submit(enter) {
    const term = writableTerminal();
    if (!dialog.open || !term || !text.value || (enter && !text.value.trim()))
      return;
    if (
      !term.modes.bracketedPasteMode &&
      text.value.includes("\n") &&
      !confirm(tr("多行文本可能执行命令，确认粘贴？"))
    )
      return;
    term.paste(text.value);
    if (enter) term.input("\r");
    text.value = "";
    dialog.close();
  }
  mobile.onclick = open.onclick = () => {
    if (!writableTerminal()) return;
    title.textContent = root.querySelector('[data-part="route"]').textContent;
    update();
    dialog.showModal();
    text.focus();
  };
  dialog.querySelector("header button").onclick = () => dialog.close();
  dialog.onclose = () => {
    if (!dialog.open && !open.hidden) writableTerminal()?.focus();
  };
  text.oninput = update;
  text.onkeydown = (e) => {
    if (e.isComposing || e.keyCode === 229) return;
    if (e.key === "Enter" && (e.ctrlKey || e.metaKey) && !e.altKey) {
      e.preventDefault();
      if (!e.repeat) submit(true);
    }
  };
  insert.onclick = () => submit(false);
  send.onclick = () => submit(true);
  function enable(writable) {
    open.hidden = mobile.hidden = !writable;
    if (!writable) dialog.close();
  }
  return {
    enable,
    reset() {
      enable(false);
      text.value = "";
    },
  };
}
