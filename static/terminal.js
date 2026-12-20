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

function bindTerminalInput(term, send) {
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
    for (let i = 0; i < data.length; ) {
      let end = Math.min(data.length, i + 8192);
      if (end < data.length && /[\uD800-\uDBFF]/.test(data[end - 1])) end--;
      send({ type: "input", data: data.slice(i, end) });
      i = end;
    }
  });
}

function bindTerminalCopy(t, copyText, paneActive, accessEpoch) {
  // Let the browser copy an xterm selection instead of sending ETX to
  // the program. Without a selection Ctrl+C keeps its terminal meaning.
  t.attachCustomKeyEventHandler((e) => {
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
