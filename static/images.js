// Optional static Kitty images. Keep terminal text usable if a placement is
// unsupported, incomplete or too large. Never resolve a path from terminal data.
function terminalImages(term) {
  const screen = term.element.querySelector(".xterm-screen");
  const layer = document.createElement("div");
  layer.className = "terminalImages";
  screen.append(layer);
  const images = new Map();
  let total = 0,
    parts,
    prefix = 0;
  const limit = 32_000_000;
  function detach(item) {
    item.marker?.dispose();
    item.marker = null;
    item.el.remove();
  }
  function forget(id) {
    const item = images.get(id);
    if (!item) return;
    images.delete(id);
    total -= item.pixels;
    detach(item);
    if (item.url) URL.revokeObjectURL(item.url);
  }
  function clear() {
    parts = null;
    for (const id of images.keys()) forget(id);
  }
  function cache(id, el, pixels, url) {
    forget(id);
    while (images.size >= 24 || total + pixels > limit)
      forget(images.keys().next().value);
    images.set(id, { el, pixels, url });
    total += pixels;
  }
  function paint(item) {
    const b = term.buffer.active;
    const line = item.marker?.line ?? item.line;
    const y = line - b.viewportY;
    const el = item.el;
    el.hidden = b.type !== item.type || y + item.rows <= 0 || y >= term.rows;
    if (el.hidden) return;
    Object.assign(el.style, {
      left: (100 * item.x) / term.cols + "%",
      top: (100 * y) / term.rows + "%",
      width: (100 * item.cols) / term.cols + "%",
      height: (100 * item.rows) / term.rows + "%",
    });
  }
  function place(
    id,
    cols,
    rows,
    x = term.buffer.active.cursorX,
    y = term.buffer.active.cursorY,
  ) {
    const item = images.get(id);
    if (!item || !(cols > 0 && cols <= 600 && rows > 0 && rows <= 240)) return;
    item.marker?.dispose();
    const b = term.buffer.active;
    const marker =
      b.type === "normal" ? term.registerMarker(y - b.cursorY) : null;
    Object.assign(item, {
      marker,
      cols,
      rows,
      x,
      line: b.baseY + y,
      type: b.type,
    });
    if (!item.el.parentNode) layer.append(item.el);
    paint(item);
  }
  function draw() {
    for (const [id, item] of images) {
      if (!item.el.parentNode) continue;
      if (item.marker?.isDisposed) forget(id);
      else paint(item);
    }
  }
  term.onRender(draw);
  term.onScroll(draw);
  term.onResize(draw);
  term.buffer.onBufferChange(draw);
  // A full repaint can reuse previously transmitted pixels with a=p.
  term.parser.registerCsiHandler({ final: "J" }, (params) => {
    if (params[0] === 2)
      for (const item of images.values()) {
        if (item.type === term.buffer.active.type) detach(item);
      }
    return false;
  });
  function packet(data) {
    const cut = data.indexOf(";");
    const header = cut < 0 ? data : data.slice(0, cut);
    if (header.length > 256) return;
    const h = Object.fromEntries(
      header.split(",").map((pair) => pair.split("=")),
    );
    if (h.a === "d") {
      if (h.d === "I") forget(+h.i);
      else if (h.d === "i" && images.has(+h.i)) detach(images.get(+h.i));
      else if (h.d === "A") clear();
      else if (!h.d || h.d === "a")
        for (const item of images.values()) detach(item);
      return;
    }
    if (h.a === "p") {
      place(+h.i, +h.c, +h.r);
      return;
    }
    if (h.a) {
      parts = null;
      if (h.a !== "T" || h.f !== "100" || (h.t && h.t !== "d") || h.o) return;
      parts = { h, chunks: [], length: 0 };
    }
    if (!parts || cut < 0) return;
    const chunk = data.slice(cut + 1);
    if (
      !chunk.length ||
      parts.chunks.length >= 8192 ||
      (parts.length += chunk.length) > 16 << 20
    ) {
      parts = null;
      return;
    }
    parts.chunks.push(chunk);
    if (h.m === "1") return;
    const { h: first, chunks } = parts;
    parts = null;
    const encoded = chunks.join("");
    const bytes = Uint8Array.fromBase64
      ? Uint8Array.fromBase64(encoded)
      : Uint8Array.from(atob(encoded), (ch) => ch.charCodeAt(0));
    if (
      bytes.length < 24 ||
      bytes.length > 12 << 20 ||
      bytes[0] !== 137 ||
      new TextDecoder().decode(bytes.subarray(1, 8)) !== "PNG\r\n\x1a\n" ||
      new TextDecoder().decode(bytes.subarray(12, 16)) !== "IHDR"
    )
      return;
    const view = new DataView(bytes.buffer);
    const pixels = view.getUint32(16) * view.getUint32(20);
    if (!pixels || pixels > limit) return;
    const id = Number(first.i || 0);
    const previous = images.get(id);
    const b = term.buffer.active;
    // For repeated frames at the same placement let the browser keep the
    // decoded pixels until the next PNG loads. Never reuse across screens.
    const reuse =
      previous?.el instanceof HTMLImageElement &&
      previous.el.parentNode === layer &&
      previous.type === b.type &&
      previous.x === b.cursorX &&
      (previous.marker?.line ?? previous.line) === b.baseY + b.cursorY &&
      previous.cols === +first.c &&
      previous.rows === +first.r &&
      previous.pixels === pixels;
    const img = reuse ? previous.el : new Image();
    img.alt = tr("终端图片");
    const url = URL.createObjectURL(new Blob([bytes], { type: "image/png" }));
    img.onerror = () => {
      if (images.get(id)?.url === url) forget(id);
    };
    img.src = url;
    if (reuse) {
      URL.revokeObjectURL(previous.url);
      previous.url = url;
      return;
    }
    cache(id, img, pixels, url);
    place(id, +first.c, +first.r);
  }
  // xterm.js 6 exposes OSC callbacks but no APC callback. Convert only
  // ESC _ G into a private OSC so the parser supplies exact cursor ordering.
  const apc = [27, 95, 71],
    osc = new TextEncoder().encode("\x1b]98351;");
  term.parser.registerOscHandler(98351, (data) => {
    try {
      packet(data);
    } catch {
      parts = null;
    }
    return true;
  });
  function convert(bytes) {
    if (prefix) {
      const joined = new Uint8Array(prefix + bytes.length);
      joined.set(apc.slice(0, prefix));
      joined.set(bytes, prefix);
      bytes = joined;
      prefix = 0;
    }
    const hits = [];
    for (let i = bytes.indexOf(27); i !== -1; i = bytes.indexOf(27, i + 1)) {
      if (i + 1 === bytes.length) {
        prefix = 1;
        break;
      }
      if (bytes[i + 1] !== 95) continue;
      if (i + 2 === bytes.length) {
        prefix = 2;
        break;
      }
      if (bytes[i + 2] === 71) hits.push(i);
    }
    if (prefix) bytes = bytes.subarray(0, bytes.length - prefix);
    if (!hits.length) return bytes;
    const result = new Uint8Array(
      bytes.length + hits.length * (osc.length - 3),
    );
    let src = 0,
      dst = 0;
    for (const i of hits) {
      result.set(bytes.subarray(src, i), dst);
      dst += i - src;
      result.set(osc, dst);
      dst += osc.length;
      src = i + 3;
    }
    result.set(bytes.subarray(src), dst);
    return result;
  }
  function restoreImages(snapshot) {
    try {
      for (const item of snapshotGraphics(snapshot)) {
        const { id, width, height, format, data, cols, rows, x, y } = item;
        const count = width * height;
        const channels = [3, 4, 0, 2, 1][format];
        if (
          !channels ||
          !count ||
          count > limit ||
          data.length !== channels * count ||
          y + rows <= 0 ||
          y >= term.rows
        )
          continue;
        const canvas = document.createElement("canvas");
        canvas.width = width;
        canvas.height = height;
        const rgba = new ImageData(width, height);
        if (channels === 4) rgba.data.set(data);
        else
          for (let i = 0, j = 0; i < data.length; i += channels, j += 4) {
            rgba.data[j] = data[i];
            rgba.data[j + 1] = data[i + (channels === 3 ? 1 : 0)];
            rgba.data[j + 2] = data[i + (channels === 3 ? 2 : 0)];
            rgba.data[j + 3] = channels === 2 ? data[i + 1] : 255;
          }
        canvas.getContext("2d").putImageData(rgba, 0, 0);
        cache(id, canvas, count);
        place(id, cols, rows, x, y);
      }
    } catch {
      /* Ignore optional records not understood by this client. */
    }
  }
  return { convert, restoreImages, dispose: clear };
}

// After the pinned Ghostty decoder has validated the snapshot, extract the
// subset missing from its VT formatter. GHOSTSNP v1 snapshot.ksy, little endian.
function* snapshotGraphics(bytes) {
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  if (view.getUint16(8, true) !== 1) return;
  let active,
    key,
    history,
    rows = 0,
    pages = [];
  const stored = new Map();
  for (let i = 10; i + 10 <= bytes.length; ) {
    const tag = view.getUint16(i, true),
      size = view.getUint32(i + 2, true);
    const record = new DataView(bytes.buffer, bytes.byteOffset + i + 10, size);
    i += 10 + size;
    const u16 = (p) => record.getUint16(p, true),
      u32 = (p) => record.getUint32(p, true);
    if (tag === 6) return;
    if (tag === 1) active = u16(21);
    if (tag === 2) {
      key = u16(0);
      history = Number(record.getBigUint64(4, true));
      rows = 0;
      pages = [];
    }
    if (tag === 3) {
      pages.push(rows);
      rows += u16(2);
    }
    if (tag === 8 && key === active && u16(0) === active) {
      let pos = 19;
      for (let n = u32(10); n > 0; n--, pos += 27) {
        if (record.getUint8(pos + 26)) return; // animation
        stored.set(u32(pos), {
          width: u32(pos + 8),
          height: u32(pos + 12),
          format: record.getUint8(pos + 16),
        });
      }
      for (let n = u32(14); n > 0; n--, pos += 52) {
        if (record.getUint8(pos + 9) !== 0) return; // virtual or relative
        const item = stored.get(u32(pos));
        if (!item) continue;
        Object.assign(item, {
          y: pages[u16(pos + 10)] + u16(pos + 12) - history,
          x: u16(pos + 14),
          cols: u32(pos + 40),
          rows: u32(pos + 44),
        });
      }
    }
    if (tag === 9 && u16(0) === active && u32(6) === 1) {
      const id = u32(2),
        item = stored.get(id);
      if (item?.cols && item.rows)
        yield { ...item, id, data: bytes.subarray(i - size + 18, i) };
    }
  }
}
