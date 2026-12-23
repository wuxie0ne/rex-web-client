// All navigation stays in the browser buffer. Never synthesize PTY keys.
function terminalHistory(term, root) {
  const openButton = root.querySelector('[data-part="historyOpen"]');
  const bottom = root.querySelector('[data-part="historyBottom"]');
  const locked = root.querySelector(".lockedSearch");
  const bar = root.querySelector(".terminalFind");
  const input = bar.querySelector("input");
  const status = bar.querySelector("output");
  const viewport = root.querySelector('[data-part="viewport"]');
  const [prev, next, exit] = bar.querySelectorAll("button");
  let addon, timer, frame;
  // A phone can show only part of the grid owned by a desktop. Keep the
  // live line visible until the user pans up or enters scrollback.
  let panned = false,
    lastTop = 0,
    panBase = 0;
  function belowViewport() {
    const grid = term.grid;
    return (
      grid.getBoundingClientRect().top +
      (grid.clientHeight * (term.buffer.active.cursorY + 1)) / term.rows -
      viewport.getBoundingClientRect().bottom
    );
  }
  function revealCursor() {
    if (frame || panned) return;
    frame = requestAnimationFrame(() => {
      frame = null;
      const b = term.buffer.active;
      if (
        panned ||
        b.viewportY !== b.baseY ||
        !bar.hidden ||
        !viewport.clientHeight
      )
        return;
      const delta = belowViewport();
      if (delta > 0) {
        viewport.scrollTop += Math.ceil(delta) + 4;
        lastTop = viewport.scrollTop;
      }
    });
  }
  function onPan() {
    // Our own scroll event can arrive after the reply bar changes height.
    const upward = viewport.scrollTop < lastTop;
    lastTop = viewport.scrollTop;
    if ((!upward && !panned) || !small.matches || !viewport.clientHeight)
      return;
    panned = belowViewport() > 1;
    panBase = term.buffer.active.baseY;
    sync();
  }
  viewport.addEventListener("scroll", onPan);
  const cursor = term.onCursorMove(() => {
    if (small.matches && term.buffer.active.type === "normal") revealCursor();
  });
  function find(backward = false, incremental = false) {
    clearTimeout(timer);
    status.value = "";
    if (!input.value) {
      addon.clear();
      term.clearSelection();
      return;
    }
    const found = backward
      ? addon.findPrevious(input.value)
      : addon.findNext(input.value, { incremental });
    if (!found) status.value = tr("没有匹配文件");
  }
  function open() {
    addon ??= term.createSearch();
    // Realign the pixel viewport after a font or device-size change.
    term.alignViewport?.();
    bar.hidden = false;
    input.focus();
    input.select();
  }
  function close() {
    clearTimeout(timer);
    if (bar.hidden) return;
    bar.hidden = true;
    input.value = status.value = "";
    term.clearSelection();
    addon?.clear();
  }
  function dismiss() {
    close();
    if (!small.matches && !term.options.disableStdin) term.focus();
  }
  function key(e) {
    if (e.isComposing || e.target.closest?.(".terminalDraft")) return;
    if (
      e.shiftKey &&
      (e.ctrlKey || e.metaKey) &&
      !e.altKey &&
      e.key.toLowerCase() === "f" &&
      (root.contains(e.target) ||
        (e.target === document.body &&
          root.classList.contains("focused") &&
          page === "panes" &&
          root.isConnected))
    ) {
      e.preventDefault();
      e.stopPropagation();
      open();
    }
  }
  document.addEventListener("keydown", key, true);
  openButton.hidden = false;
  locked.onclick = openButton.onclick = open;
  input.oninput = () => {
    clearTimeout(timer);
    timer = setTimeout(() => find(false, true), 120);
  };
  input.onkeydown = (e) => {
    if (e.isComposing) return;
    if (e.key === "Escape" || e.key === "Enter") {
      e.preventDefault();
      e.stopPropagation();
      if (e.key === "Escape") dismiss();
      else find(e.shiftKey);
    }
  };
  // Keep a click on search controls from clearing the new selection.
  bar.onclick = (event) => event.stopPropagation();
  prev.onclick = () => find(true);
  next.onclick = () => find();
  exit.onclick = dismiss;
  bottom.onclick = () => {
    close();
    panned = false;
    term.scrollToBottom();
    sync();
    if (small.matches) revealCursor();
    if (!small.matches && !term.options.disableStdin) term.focus();
  };
  function sync() {
    const b = term.buffer.active;
    const hide = b.type !== "normal" || (!panned && b.viewportY === b.baseY);
    if (bottom.hidden !== hide) bottom.hidden = hide;
  }
  const scroll = term.onScroll(() => {
    // A newly opened grid may have no scrollback yet. Anchor the first
    // lines that scroll off it while the user is reading higher up.
    const b = term.buffer.active;
    if (panned && b.baseY > panBase) {
      const previous = panBase;
      panBase = b.baseY;
      if (b.viewportY === b.baseY) term.scrollToLine(previous);
    }
    sync();
  });
  function clearPan() {
    panned = false;
    sync();
  }
  small.addEventListener("change", clearPan);
  // Some engines expose only the active screen. Observe the screen actually
  // presented before clearing a search or stopping a scroll gesture.
  const touch = touchHistory(term, root);
  let screen = term.buffer.active.type;
  const change = term.onRender(() => {
    const next = term.buffer.active.type;
    if (screen === next) return;
    screen = next;
    touch.stop();
    if (bar.contains(document.activeElement)) dismiss();
    else close();
    clearPan();
  });
  const resize = term.onResize(() => {
    sync();
    if (small.matches) revealCursor();
  });
  return {
    open,
    revealCursor,
    dispose() {
      close();
      cancelAnimationFrame(frame);
      viewport.removeEventListener("scroll", onPan);
      small.removeEventListener("change", clearPan);
      cursor.dispose();
      scroll.dispose();
      change.dispose();
      resize.dispose();
      touch.dispose();
      document.removeEventListener("keydown", key, true);
      bottom.hidden = openButton.hidden = true;
      locked.onclick =
        bar.onclick =
        prev.onclick =
        next.onclick =
        exit.onclick =
        openButton.onclick =
        bottom.onclick =
        input.oninput =
        input.onkeydown =
          null;
    },
  };
}

function touchHistory(term, root) {
  const el = term.element;
  const viewport = root.querySelector('[data-part="viewport"]');
  const reduced = matchMedia("(prefers-reduced-motion: reduce)");
  const controller = new AbortController();
  let touch, frame, panning;
  function stop() {
    cancelAnimationFrame(frame);
    touch = null;
  }
  function available() {
    return (
      el.isConnected &&
      term.buffer.active.type === "normal" &&
      term.buffer.active.baseY > 0 &&
      (term.options.disableStdin || term.modes.mouseTrackingMode === "none")
    );
  }
  function move(delta) {
    // Scroll back inside the terminal first so new lines keep the text under
    // the finger still. Pan the taller grid once we reach the first line.
    const earlier = term.buffer.active.viewportY * touch.cell;
    const pan =
      delta < 0 ? Math.min(0, delta + touch.remainder + earlier) : delta;
    const top = viewport.scrollTop;
    if (pan) viewport.scrollTop += pan;
    touch.remainder += delta - (viewport.scrollTop - top);
    const lines = Math.trunc(touch.remainder / touch.cell);
    if (lines) {
      touch.remainder -= lines * touch.cell;
      term.scrollLines(lines);
    }
  }
  function coast(now) {
    if (!touch || !available()) return stop();
    const dt = Math.min(40, now - touch.time);
    touch.time = now;
    touch.speed *= Math.exp(-dt / 170);
    if (Math.abs(touch.speed) < 0.08) return stop();
    move(touch.speed * dt);
    frame = requestAnimationFrame(coast);
  }
  const options = { signal: controller.signal, passive: true };
  el.addEventListener(
    "touchstart",
    (e) => {
      stop();
      panning = e.touches.length !== 1;
      if (e.touches.length !== 1 || !available()) return;
      const cell = term.grid.clientHeight / term.rows;
      if (!cell) return;
      const t = e.touches[0];
      touch = {
        x: t.clientX,
        y: t.clientY,
        time: performance.now(),
        speed: 0,
        cell,
        remainder: 0,
      };
    },
    options,
  );
  el.addEventListener(
    "touchmove",
    (e) => {
      panning = true;
      if (!touch || e.touches.length !== 1 || !e.cancelable || !available())
        return stop();
      const t = e.touches[0],
        dy = touch.y - t.clientY;
      if (!touch.moving) {
        if (Math.abs(t.clientX - touch.x) > Math.abs(dy)) return stop();
        if (Math.abs(dy) < 4) return;
      }
      e.preventDefault();
      const now = performance.now();
      touch.moving = true;
      touch.speed = Math.max(
        -3,
        Math.min(3, dy / Math.max(8, now - touch.time)),
      );
      touch.y = t.clientY;
      touch.time = now;
      move(dy);
    },
    { ...options, passive: false },
  );
  el.addEventListener(
    "touchend",
    (e) => {
      // Ghostty focuses its hidden textarea on every canvas touchend.
      // Only a tap on a writable pane should open the software keyboard.
      if (panning || term.options.disableStdin) {
        e.stopPropagation();
        if (e.cancelable) e.preventDefault();
      }
      if (
        !touch?.moving ||
        reduced.matches ||
        performance.now() - touch.time > 80
      )
        return stop();
      frame = requestAnimationFrame(coast);
    },
    { ...options, capture: true, passive: false },
  );
  el.addEventListener("touchcancel", stop, options);
  root.addEventListener("pointerdown", stop, options);
  root.addEventListener("keydown", stop, options);
  return {
    stop,
    dispose() {
      stop();
      controller.abort();
    },
  };
}
