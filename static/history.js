// All navigation stays in the browser buffer. Never synthesize PTY keys.
function terminalHistory(term, root) {
  const openButton = root.querySelector('[data-part="historyOpen"]');
  const bottom = root.querySelector('[data-part="historyBottom"]');
  const locked = root.querySelector(".lockedSearch");
  const bar = root.querySelector(".terminalFind");
  const input = bar.querySelector("input");
  const status = bar.querySelector("output");
  const [prev, next, exit] = bar.querySelectorAll("button");
  let addon, timer;
  function find(backward = false, incremental = false) {
    clearTimeout(timer);
    status.value = "";
    if (!input.value) {
      term.clearSelection();
      return;
    }
    const found = backward
      ? addon.findPrevious(input.value)
      : addon.findNext(input.value, { incremental });
    if (!found) status.value = tr("没有匹配文件");
  }
  function open() {
    if (!addon) {
      addon = new SearchAddon.SearchAddon();
      term.loadAddon(addon);
    }
    // Realign the pixel viewport after a font or device-size change.
    term._core?._viewport?.scrollToLine?.(term.buffer.active.viewportY, true);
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
    addon?.clearDecorations();
  }
  function dismiss() {
    close();
    if (!term.options.disableStdin) term.focus();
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
  prev.onclick = () => find(true);
  next.onclick = () => find();
  exit.onclick = dismiss;
  bottom.onclick = () => {
    close();
    term.scrollToBottom();
    if (!term.options.disableStdin) term.focus();
  };
  function sync() {
    const b = term.buffer.active;
    const hide = b.type !== "normal" || b.viewportY === b.baseY;
    if (bottom.hidden !== hide) bottom.hidden = hide;
  }
  const scroll = term.onScroll(sync);
  const change = term.buffer.onBufferChange(() => {
    close();
    sync();
  });
  const resize = term.onResize(sync);
  const disposeTouch = touchHistory(term, root);
  return {
    open,
    dispose() {
      close();
      scroll.dispose();
      change.dispose();
      resize.dispose();
      disposeTouch();
      document.removeEventListener("keydown", key, true);
      bottom.hidden = openButton.hidden = true;
      locked.onclick =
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
  let touch, frame;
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
    // A read-only pane may be taller than the phone. Pan it before
    // crossing its top/bottom edge into the local line buffer.
    const top = viewport.scrollTop;
    viewport.scrollTop += delta;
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
      if (e.touches.length !== 1 || !available()) return;
      const cell = el.querySelector(".xterm-screen").clientHeight / term.rows;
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
    () => {
      if (
        !touch?.moving ||
        reduced.matches ||
        performance.now() - touch.time > 80
      )
        return stop();
      frame = requestAnimationFrame(coast);
    },
    options,
  );
  el.addEventListener("touchcancel", stop, options);
  root.addEventListener("pointerdown", stop, options);
  root.addEventListener("keydown", stop, options);
  const change = term.buffer.onBufferChange(stop);
  return () => {
    stop();
    controller.abort();
    change.dispose();
  };
}
