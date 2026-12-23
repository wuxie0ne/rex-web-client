// xterm 6 already honors DEC synchronized output (2026). Some TUIs send
// erase-display and the replacement as separate writes without that mode.
// Keep the last paint for at most 40 ms only if the cleared screen is empty.
// Parsing, control messages and input continue during the hold.
export function terminalPaint(term, slowGraphics) {
  let slowAt = -Infinity;
  const service = term._core?._renderService;
  const render = service?._renderRows;
  if (typeof render !== "function") return;
  let deadline = 0,
    timer,
    deferred = false;
  const clear = term.parser.registerCsiHandler({ final: "J" }, ([mode]) => {
    if (mode === 2 && !deadline && !term.modes.synchronizedOutputMode)
      deadline = performance.now() + 40;
    return false;
  });
  const rows = blockRows(term, service);
  service._renderRows = function (start, end) {
    if (deadline) {
      const remaining = deadline - performance.now();
      if (remaining > 0 && emptyScreen(term)) {
        deferred = true;
        timer ??= setTimeout(() => {
          timer = undefined;
          deadline = 0;
          term.refresh(0, term.rows - 1);
        }, remaining);
        return;
      }
      clearTimeout(timer);
      timer = undefined;
      deadline = 0;
    }
    if (deferred) {
      start = 0;
      end = term.rows - 1;
      deferred = false;
    }
    rows.install();
    const startTime = performance.now();
    const result = render.call(this, start, end);
    // An atlas full of differently colored glyphs can stall some WebGL
    // drivers. Measure actual renderer work, never the application's FPS.
    const now = performance.now();
    if (
      prefs.renderer === "auto" &&
      !service._renderer?.value?._rowFactory &&
      now - startTime > 16 &&
      end - start >= 3 &&
      !term.modes.synchronizedOutputMode &&
      denseArtwork(term, start, end)
    ) {
      if (now - slowAt < 1000) {
        slowAt = -Infinity;
        queueMicrotask(slowGraphics);
      } else slowAt = now;
    }
    return result;
  };
  return () => {
    clearTimeout(timer);
    clear.dispose();
    rows.dispose();
    service._renderRows = render;
  };
}
function emptyScreen(term) {
  const b = term.buffer.active;
  if (b.viewportY !== b.baseY) return false;
  for (let i = 0; i < term.rows; i++) {
    if (
      b
        .getLine(b.baseY + i)
        ?.translateToString(true)
        .trim()
    )
      return false;
  }
  return true;
}

// Dense true-color block art can cost thousands of spans per frame on the
// DOM renderer. Rasterize only plain block rows. Leave the underlying xterm
// cells untouched for input, selection, search, reflow and accessibility.
function blockRows(term, service) {
  let installed, native;
  const cell = term.buffer.active.getNullCell();
  function dispose() {
    if (installed) installed.createRow = native;
    installed = null;
  }
  function install() {
    const factory = service._renderer?.value?._rowFactory;
    if (
      !factory ||
      installed === factory ||
      typeof factory.createRow !== "function"
    )
      return;
    dispose();
    installed = factory;
    native = factory.createRow;
    const strips = new Map();
    factory.createRow = function (...args) {
      const [line, row, cursor] = args;
      const width = line.getNoBgTrimmedLength?.() || 0;
      if (
        width >= 24 &&
        width <= term.cols &&
        !cursor &&
        !term.hasSelection() &&
        args[9] === -1 &&
        line.loadCell
      ) {
        const index = row - term.buffer.active.viewportY;
        const strip = paintBlocks(line, width, cell, strips.get(index));
        if (strip) {
          strips.set(index, strip);
          return [strip.canvas];
        }
      }
      return native.apply(this, args);
    };
  }
  return { install, dispose };
}
function denseArtwork(term, start, end) {
  const b = term.buffer.active;
  const cell = b.getNullCell();
  let rows = 0;
  for (let y = start; y <= end; y++) {
    const line = b.getLine(b.viewportY + y)?._line;
    if (
      line?.loadCell &&
      blockLine(line, line.getNoBgTrimmedLength?.(), cell) &&
      ++rows >= 4
    )
      return true;
  }
  return false;
}
function paintBlocks(line, width, cell, strip) {
  function pixel(data, i, c) {
    data[i] = c >> 16;
    data[i + 1] = (c >> 8) & 255;
    data[i + 2] = c & 255;
    data[i + 3] = c < 0 ? 0 : 255;
  }
  if (!blockLine(line, width, cell)) return;
  if (!strip || strip.canvas.width !== width) {
    const canvas = document.createElement("canvas");
    canvas.width = width;
    canvas.height = 2;
    canvas.style.cssText =
      "position:static;display:block;height:100%;image-rendering:pixelated;vertical-align:top;pointer-events:none";
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    strip = { canvas, ctx, image: ctx.createImageData(width, 2) };
  }
  for (let x = 0; x < width; x++) {
    line.loadCell(x, cell);
    const code = cell.getCode();
    const bg = cell.getBgColor(),
      fg = cell.getFgColor();

    pixel(
      strip.image.data,
      4 * x,
      code === 0x2580 || code === 0x2588 ? fg : bg,
    );
    pixel(
      strip.image.data,
      4 * (x + width),
      code === 0x2584 || code === 0x2588 ? fg : bg,
    );
  }

  strip.canvas.style.width = (100 * width) / line.length + "%";
  strip.ctx.putImageData(strip.image, 0, 0);
  return strip;
}

function blockLine(line, width, cell) {
  if (!width || width < 24) return false;
  let blocks = 0;
  for (let x = 0; x < width; x++) {
    line.loadCell(x, cell);
    const code = cell.getCode();
    if (
      cell.getWidth() !== 1 ||
      cell.isCombined() ||
      (code !== 0 &&
        code !== 32 &&
        code !== 0x2580 &&
        code !== 0x2584 &&
        code !== 0x2588) ||
      cell.isInverse() ||
      cell.isInvisible() ||
      cell.isDim() ||
      cell.isBold() ||
      cell.isUnderline() ||
      cell.isStrikethrough() ||
      cell.isOverline() ||
      cell.hasExtendedAttrs() ||
      cell.isBlink() ||
      cell.isItalic() ||
      (!cell.isBgRGB() && !cell.isBgDefault())
    )
      return;
    if (code > 32 && !cell.isFgRGB()) return;
    if (code > 32) blocks++;
  }
  return blocks >= 24;
}

// xterm 6.0 has no public paint-only cursor toggle. Scope the override to
// one synchronous draw (DOM and WebGL), never to input parsing or IME state.
// Fall back to the native cursor if the renderer contract changes.
export function cursorGlide(term) {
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
