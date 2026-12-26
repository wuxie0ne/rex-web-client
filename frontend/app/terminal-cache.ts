import { terminalNetwork } from "../terminal/network.ts";
import { samePane, type Target } from "../workspace/target.ts";
import { resumeDraft } from "./page-input.ts";
import { small } from "./workspace.ts";

let terminalCache;

export function initTerminalCache() {
  // A warm terminal keeps its socket, renderer and draft together. Timers,
  // output budgets and optional pixel previews all expire in this one place.
  const lifetime = 90_000;
  const live = new Map();
  const frames = new Map();

  // A cache eviction can make even a quick return wait for a new paint.
  // Cache only pixels against the exact in-memory target, never VT state.
  function takeFrame(target) {
    const frame = frames.get(target);
    if (!frame) return;
    clearTimeout(frame.timer);
    frames.delete(target);
    if (Date.now() < frame.expires) return frame.canvas;
  }
  function rememberFrame(p) {
    const source = p.term.grid?.querySelector("canvas");
    if (!source?.width || !source.height) return;
    const canvas = document.createElement("canvas");
    // At most four megapixels across the desktop cache, one on mobile.
    const scale = Math.min(1, Math.sqrt(1e6 / (source.width * source.height)));
    canvas.width = Math.floor(source.width * scale);
    canvas.height = Math.floor(source.height * scale);
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    try {
      ctx.drawImage(source, 0, 0, canvas.width, canvas.height);
    } catch {
      // A discarded canvas must not interrupt WebSocket processing.
      return;
    }
    canvas.className = "parkedFrame";
    canvas.setAttribute("aria-hidden", "true");
    const target = p.target;
    takeFrame(target);
    while (frames.size >= (small.matches ? 1 : 4))
      takeFrame(frames.keys().next().value);
    frames.set(target, {
      canvas,
      expires: Date.now() + lifetime,
      timer: setTimeout(() => takeFrame(target), lifetime),
    });
  }

  function remove(panel) {
    const entry = live.get(panel);
    if (!entry) return false;
    clearTimeout(entry.timer);
    live.delete(panel);
    return true;
  }

  function drop(panel) {
    if (!remove(panel)) return false;
    panel.dispose();
    return true;
  }

  function evict(panel) {
    rememberFrame(panel);
    drop(panel);
  }

  function clearFrames(matches) {
    for (const target of frames.keys()) if (matches(target)) takeFrame(target);
  }

  function invalidate(matches: (target: Target) => boolean = () => true) {
    clearFrames(matches);
    for (const panel of live.keys()) if (matches(panel.target)) drop(panel);
  }

  function park(panel) {
    if (panel.draft.editingDraft()) resumeDraft.add(panel.target);
    else resumeDraft.delete(panel.target);
    // The next attach only restores 1,000 rows. Protect selections, searches
    // and scroll position from early eviction under heavy output.
    const preserveHistory = panel.term.hasSelection() ||
      panel.root.querySelector('[data-part="historyBottom"]:not([hidden]), .terminalFind:not([hidden])');
    panel.term.blur();
    panel.root.remove();
    panel.root.classList.remove("focused");
    live.set(panel, {
      timer: setTimeout(() => drop(panel), lifetime),
      exhausted: preserveHistory ? null : terminalNetwork.parkedBudget(panel.target.host),
    });
    panel.setParked(true);
  }

  function restore(target) {
    for (const panel of live.keys()) {
      if (!samePane(panel.target, target)) continue;
      if (!panel.reusable()) {
        drop(panel);
        return;
      }
      remove(panel);
      panel.target.label = target.label;
      panel.title();
      panel.setParked(false);
      return panel;
    }
  }

  function trim(previousCount) {
    // A quick return to a four-way split should restore every viewer.
    const limit = small.matches ? 1 : Math.max(3, previousCount);
    while (live.size > limit) evict(live.keys().next().value);
  }

  function retireOnOutput(panel, length) {
    const exhausted = live.get(panel)?.exhausted;
    if (!exhausted || !exhausted(panel.term.buffer.active.type, length) || !panel.reusable())
      return false;
    // Never skip bytes in a live VT parser. Retire the whole hidden viewer.
    evict(panel);
    return true;
  }

  terminalCache = {
    park, restore, drop, invalidate, trim, retireOnOutput, takeFrame, clearFrames,
    has: panel => live.has(panel),
    hasFrame: target => frames.has(target),
    [Symbol.iterator]: () => live.keys(),
  };
}

export { terminalCache };
