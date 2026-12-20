// xterm 6 already honors DEC synchronized output (2026). Some TUIs send
// erase-display and the replacement as separate writes without that mode.
// Keep the last paint for at most 40 ms only if the cleared screen is empty.
// Parsing, control messages and input continue during the hold.
function terminalPaint(term, slowGraphics) {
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
