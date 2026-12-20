// Measure on the attached control connection, independently of terminal writes.
function paneFeedback(term, ws, badge, slowGraphics) {
  const cursor = cursorGlide(term);
  const stopPaint = terminalPaint(term, slowGraphics);
  let started = false,
    visible = false,
    seq = 0,
    next = 0,
    sent,
    timer,
    expiry;
  function stop() {
    clearTimeout(timer);
    clearTimeout(expiry);
    sent = undefined;
    badge.textContent = "—";
  }
  function sample() {
    if (ws.readyState !== 1) return;
    sent = performance.now();
    next = sent + 6500;
    ws.send(JSON.stringify({ type: "ping", seq: ++seq }));
    expiry = setTimeout(() => {
      sent = undefined;
      badge.textContent = "—";
    }, 6000);
    timer = setTimeout(sample, 12000);
  }
  function configure() {
    badge.hidden = !started || prefs.latencyMode !== "show";
    badge.title = tr(
      "经服务端到目标 Rex 的控制连接往返时间，不含按键回显和绘制时间",
    );
    if (badge.hidden || !visible || document.hidden) {
      stop();
      timer = null;
    } else if (!timer)
      timer = setTimeout(sample, Math.max(0, next - performance.now()));
  }
  const observer = new IntersectionObserver((entries) => {
    visible = entries.at(-1).isIntersecting;
    configure();
  });
  observer.observe(badge.closest("article"));
  document.addEventListener("visibilitychange", configure);
  return {
    configure,
    start() {
      started = true;
      // Let the initial snapshot and focus/resize work settle first.
      next = performance.now() + 600;
      configure();
    },
    input: cursor.input,
    pong(id) {
      if (id !== seq || sent === undefined) return;
      const ms = Math.round(performance.now() - sent);
      badge.textContent = ms ? ms + " ms" : "<1 ms";
      sent = undefined;
      clearTimeout(expiry);
    },
    dispose() {
      started = false;
      observer.disconnect();
      document.removeEventListener("visibilitychange", configure);
      configure();
      stopPaint?.();
      cursor.dispose();
    },
  };
}

// xterm 6.0 has no public paint-only cursor toggle. Scope the override to
// one synchronous draw (DOM and WebGL), never to input parsing or IME state.
// Fall back to the native cursor if the renderer contract changes.
function cursorGlide(term) {
  const screen = term.element?.querySelector(".xterm-screen");
  const core = term._core?.coreService;
  const service = term._core?._renderService;
  const draw = service?._renderRows;
  if (
    !screen?.animate ||
    typeof draw !== "function" ||
    typeof core?.isCursorHidden !== "boolean" ||
    !core.decPrivateModes
  )
    return { input() {}, dispose() {} };

  const layer = document.createElement("div");
  layer.className = "cursorGlide";
  screen.append(layer);
  const reduced = matchMedia("(prefers-reduced-motion: reduce)");
  let last,
    flight,
    until = 0,
    hiddenAt;

  // Some TUIs (including Pi) hide DECTCEM and draw a single inverted cell
  // exactly at the logical cursor. Do not animate inverted ranges or menus.
  function softwareCursor(b, x, y) {
    const row = b.getLine(b.baseY + y);
    if (
      !row?._line?.loadCell ||
      !row.getCell(x)?.isInverse() ||
      row.getCell(x - 1)?.isInverse() ||
      row.getCell(x + 1)?.isInverse()
    )
      return null;
    return row._line;
  }

  function stop() {
    if (!flight) return;
    cancelAnimationFrame(flight.frame);
    layer.style.opacity = "0";
    flight = null;
  }
  function reset() {
    stop();
    last = null;
    until = 0;
  }
  function paint(f) {
    layer.style.transform =
      "translate3d(" + 100 * f.x + "%," + 100 * f.y + "%,0)";
  }
  // Integrate a damped spring in elapsed milliseconds. A new target preserves
  // both position and velocity, even when a TUI redraws on every frame.
  function tick(t) {
    const f = flight;
    if (!f) return;
    if (
      prefs.cursorMotion === "off" ||
      reduced.matches ||
      term.options.disableStdin ||
      !screen.isConnected
    ) {
      stop();
      if (screen.isConnected) term.refresh(0, term.rows - 1);
      return;
    }
    const dt = Math.max(0, t - f.time);
    f.time = t;
    const spring = prefs.cursorMotion === "spring";
    const decay = (f.long ? 0.045 : 0.085) * (spring ? 0.76 : 1);
    const freq = spring ? decay * 1.1 : 0;
    const attenuation = Math.exp(-decay * dt);
    const c = Math.cos(freq * dt),
      s = freq ? Math.sin(freq * dt) / freq : dt;
    const k = decay * decay + freq * freq;
    const dx = f.x - last.x,
      dy = f.y - last.y;
    const pos = attenuation * (c + decay * s),
      vel = attenuation * (c - decay * s);
    f.x = last.x + dx * pos + f.vx * attenuation * s;
    f.y = last.y + dy * pos + f.vy * attenuation * s;
    f.vx = f.vx * vel - dx * k * attenuation * s;
    f.vy = f.vy * vel - dy * k * attenuation * s;
    // Limit overshoot at line boundaries without clamping ordinary travel.
    f.x = Math.max(0, Math.min(term.cols - 1, f.x));
    f.y = Math.max(0, Math.min(term.rows - 1, f.y));
    if (
      (Math.max(Math.abs(f.x - last.x), Math.abs(f.y - last.y)) < 0.025 &&
        Math.max(Math.abs(f.vx), Math.abs(f.vy)) < 0.003) ||
      t - f.retargeted > 245
    ) {
      f.x = last.x;
      f.y = last.y;
      f.done = true;
      term.refresh(last.y, last.y);
    } else f.frame = requestAnimationFrame(tick);
    paint(f);
  }
  function move(from, to) {
    const now = performance.now();
    if (!flight || flight.done) {
      stop();
      flight = {
        x: from.x,
        y: from.y,
        vx: 0,
        vy: 0,
        time: now,
        frame: requestAnimationFrame(tick),
      };
      layer.style.width = 100 / term.cols + "%";
      layer.style.height = 100 / term.rows + "%";
      layer.style.opacity = "1";
      paint(flight);
    }
    const f = flight;
    f.long = from.y !== to.y || Math.abs(to.x - from.x) > 5;
    f.retargeted = now;
    const style = to.software
      ? "block"
      : (core.decPrivateModes.cursorStyle ?? term.options.cursorStyle);
    layer.style.background = to.software
      ? term.options.theme.foreground
      : term.options.theme.cursor;
    layer.style.clipPath =
      style === "bar"
        ? "inset(0 80% 0 0)"
        : style === "underline"
          ? "inset(88% 0 0 0)"
          : "none";
  }
  function moving() {
    const b = term.buffer.active;
    if (b.baseY !== b.viewportY || !core.isCursorInitialized) {
      reset();
      return false;
    }
    const now = performance.now();
    const x = Math.min(term.cols - 1, b.cursorX),
      y = b.cursorY;
    const software = core.isCursorHidden && softwareCursor(b, x, y);
    if (core.isCursorHidden && !software) {
      hiddenAt ??= now;
      stop();
      return false;
    }
    const from = last;
    const to = { x, y, type: b.type, software: !!software };
    last = to;
    const longHide = hiddenAt !== undefined && now - hiddenAt > 120;
    hiddenAt = undefined;
    if (
      !from ||
      longHide ||
      from.type !== to.type ||
      from.software !== to.software ||
      prefs.cursorMotion === "off" ||
      reduced.matches ||
      term.options.disableStdin ||
      !document.hasFocus() ||
      !term.element.contains(document.activeElement)
    ) {
      stop();
      return false;
    }
    if (from.x !== x || from.y !== y) {
      if (now <= until) move(from, to);
      else stop();
    } else if (flight?.done) stop();
    return flight ? { line: software || null } : null;
  }
  service._renderRows = function (start, end) {
    const cursor = !core.decPrivateModes.synchronizedOutput && moving();
    if (!cursor) return draw.call(this, start, end);
    const hidden = core.isCursorHidden;
    const { line } = cursor;
    const load = line?.loadCell;
    const inherited = line && !Object.hasOwn(line, "loadCell");
    // Mask inversion only on the renderer's scratch cell. Leave the actual
    // buffer, selection, scrollback and terminal stream intact.
    if (line)
      line.loadCell = function (index, cell) {
        const result = load.call(this, index, cell);
        if (index === last.x) result.fg &= ~0x4000000;
        return result;
      };
    core.isCursorHidden = true;
    try {
      return draw.call(this, start, end);
    } finally {
      if (inherited) delete line.loadCell;
      else if (line) line.loadCell = load;
      core.isCursorHidden = hidden;
    }
  };
  const resize = term.onResize(reset);
  return {
    input() {
      until = performance.now() + 1000;
    },
    dispose() {
      service._renderRows = draw;
      resize.dispose();
      reset();
      layer.remove();
    },
  };
}
