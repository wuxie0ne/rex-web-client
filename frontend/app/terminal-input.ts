// Opt-in DevTools trace for platform IMEs that CDP cannot drive. Never
// log key values, composition text, textarea contents or terminal data.
export function traceTerminalIME(term) {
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
        let kind = e instanceof InputEvent ? e.inputType : "";
        if (e instanceof KeyboardEvent) {
          if (e.keyCode === 229) kind = "process";
          if (e.keyCode === 252) kind = "IME-252";
          if (e.key === "Unidentified") kind += " Unidentified";
        }
        const composing = (e instanceof KeyboardEvent || e instanceof InputEvent) && e.isComposing;
        const data = e instanceof InputEvent || e instanceof CompositionEvent ? e.data : null;
        record([type, kind, composing ? "composing" : ""].join(" "), data?.length ?? 0);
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

// The same IME commit can reach the engine through compositionend and
// insertText. A later correction can select and replace a committed suffix.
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
  // Keep voice hotkeys out of the terminal while the underlined draft is
  // changing. Leave native defaults intact for acceptance or cancellation.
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
  area.addEventListener(
    "beforeinput",
    (e) => {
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
      // Ghostty normally consumes beforeinput. Let the browser apply this
      // replacement first so we can check the resulting value on input.
      e.stopImmediatePropagation();
    },
    true,
  );
  // Capture before the engine's own input listener on the textarea.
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
export function bindTerminalInput(term, send, accessEpoch) {
  const track = trackTerminalComposition(term, accessEpoch);
  term.onUserData((data) => {
    track(data);
    for (let i = 0; i < data.length; ) {
      let end = Math.min(data.length, i + 8192);
      if (end < data.length && /[\uD800-\uDBFF]/.test(data[end - 1])) end--;
      send({ type: "input", data: data.slice(i, end) });
      i = end;
    }
  });
}
export function bindTerminalPaste(term, pasteText, pasteImage) {
  // Ghostty also accepts insertFromPaste directly. Keep both browser paths
  // behind the same input grant and multiline confirmation, once per gesture.
  let pasted = false;
  function paste(event: ClipboardEvent | InputEvent) {
    const before = event instanceof InputEvent;
    if (before && event.inputType !== "insertFromPaste") return;
    event.preventDefault();
    event.stopImmediatePropagation();
    if (before && pasted) return;
    const transfer = before ? event.dataTransfer : event.clipboardData;
    const image = Array.from(transfer?.files ?? []).find(
      (file) => file.type === "image/png",
    );
    const text = transfer?.getData("text/plain") || (before && event.data);
    if (!image && !text) return;
    if (!before) {
      pasted = true;
      setTimeout(() => (pasted = false), 0);
    }
    if (image) pasteImage(image);
    else pasteText(text);
  }
  term.element.addEventListener("paste", paste, true);
  term.element.addEventListener("beforeinput", paste, true);
}

export function bindTerminalKeys(t, copyText, paneActive) {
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
    if (key === "v") {
      // Keep native paste events for Ctrl+Shift+V and Command+V.
      if (e.metaKey || e.shiftKey) return false;
      if (e.isComposing || e.keyCode === 229) return true;
      e.preventDefault();
      if (e.type === "keydown" && paneActive() && !t.options.disableStdin)
        t.input("\x16");
      return false;
    }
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
  t.onClipboardWrite((text) => {
    if (
      paneActive() &&
      !t.options.disableStdin &&
      text &&
      text.length <= 1_048_576 &&
      !text.includes("\0")
    )
      copyText(text);
  });
}
