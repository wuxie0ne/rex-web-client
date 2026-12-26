import { tr } from "./i18n.ts";

interface ImageResource {
  url: string;
  pixels: number;
  refs: number;
  encoded?: string;
}

// Optional static Kitty images. Keep terminal text usable if a placement is
// unsupported, incomplete or too large. Never resolve a path from terminal data.
export function terminalImages(term) {
  const screen = term.grid;
  const layer = document.createElement("div");
  layer.className = "terminalImages";
  screen.append(layer);
  const images = new Map();
  // IDs describe placements, not immutable content. Match the complete PNG
  // payload, including across different IDs, without trusting a short hash.
  const payloads = new Map<string, ImageResource>();
  const payloadLimit = 8 << 20;
  let retained = 0;
  function unindex(resource) {
    if (!resource.encoded) return;
    payloads.delete(resource.encoded);
    retained -= resource.encoded.length;
    resource.encoded = null;
  }
  function release(resource) {
    if (!resource || --resource.refs) return;
    unindex(resource);
    URL.revokeObjectURL(resource.url);
  }
  function pngResource(encoded) {
    const hit = payloads.get(encoded);
    if (hit) {
      payloads.delete(encoded);
      payloads.set(hit.encoded, hit);
      return hit;
    }
    const { fromBase64 } = Uint8Array as Uint8ArrayConstructor & {
      fromBase64?: (value: string) => Uint8Array<ArrayBuffer>;
    };
    const bytes = fromBase64
      ? fromBase64(encoded)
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
    const url = URL.createObjectURL(new Blob([bytes], { type: "image/png" }));
    const resource: ImageResource = { url, pixels, refs: 0 };
    if (encoded.length <= payloadLimit) {
      while (retained + encoded.length > payloadLimit)
        unindex(payloads.values().next().value);
      resource.encoded = encoded;
      payloads.set(encoded, resource);
      retained += encoded.length;
    }
    return resource;
  }
  let total = 0, parts;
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
    release(item.resource);
  }
  function clear() {
    parts = null;
    for (const id of images.keys()) forget(id);
  }
  function cache(id, el, pixels, resource) {
    forget(id);
    while (images.size >= 24 || total + pixels > limit)
      forget(images.keys().next().value);
    images.set(id, { el, pixels, resource });
    total += pixels;
  }
  function paint(item) {
    const b = term.buffer.active;
    const line = item.marker?.line ?? item.line;
    const y = line - b.viewportY;
    const el = item.el;
    const hidden = b.type !== item.type || y + item.rows <= 0 || y >= term.rows;
    if (el.hidden !== hidden) el.hidden = hidden;
    if (hidden) return;
    if (item.screenCols !== term.cols || item.screenRows !== term.rows) {
      item.screenCols = term.cols;
      item.screenRows = term.rows;
      el.style.left = (100 * item.x) / term.cols + "%";
      el.style.width = (100 * item.cols) / term.cols + "%";
      el.style.height = (100 * item.rows) / term.rows + "%";
    }
    if (item.paintedY !== y) {
      item.paintedY = y;
      el.style.transform = "translateY(" + (100 * y) / item.rows + "%)";
    }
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
    const b = term.buffer.active;
    if (
      item.el.parentNode &&
      item.type === b.type &&
      !item.marker?.isDisposed &&
      (item.marker?.line ?? item.line) === b.baseY + y &&
      item.x === x &&
      item.cols === cols &&
      item.rows === rows
    )
      return;
    if (item.x !== x || item.cols !== cols || item.rows !== rows) {
      item.screenCols = item.paintedY = null;
    }
    item.marker?.dispose();
    const marker =
      b.type === "normal" ? term.registerMarker?.(y - b.cursorY) : null;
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
  let scrollFrame;
  function draw() {
    cancelAnimationFrame(scrollFrame);
    scrollFrame = null;
    for (const [id, item] of images) {
      if (!item.el.parentNode) continue;
      if (item.marker?.isDisposed) forget(id);
      else paint(item);
    }
  }
  term.onRender(draw);
  term.onScroll(() => {
    if (images.size) scrollFrame ??= requestAnimationFrame(draw);
  });
  term.onResize(draw);
  // A full repaint can reuse previously transmitted pixels with a=p.
  const write = term.createWriter(
    (data) => {
      try {
        packet(data);
      } catch {
        parts = null;
      }
    },
    () => {
      for (const item of images.values()) {
        if (item.type === term.buffer.active.type) detach(item);
      }
    },
  );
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
    const resource = pngResource(chunks.join(""));
    if (!resource) return;
    const { url, pixels } = resource;
    const id = Number(first.i || 0);
    const previous = images.get(id);
    if (previous?.resource === resource) {
      place(id, +first.c, +first.r);
      return;
    }
    resource.refs++;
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
    img.onerror = () => {
      if (images.get(id)?.resource === resource) forget(id);
    };
    img.src = url;
    if (reuse) {
      release(previous.resource);
      previous.resource = resource;
      return;
    }
    cache(id, img, pixels, resource);
    place(id, +first.c, +first.r);
  }
  return {
    write,
    dispose() {
      cancelAnimationFrame(scrollFrame);
      clear();
    },
  };
}
