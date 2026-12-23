// Ghostty's wasm32 C ABI. Use an isolated instance per snapshot so all
// decoder allocations (including failed restores) are reclaimed together.
export function restore(module, snapshot, onTitle) {
  const g = new WebAssembly.Instance(module).exports;
  const alloc = g.ghostty_wasm_alloc;
  const ptr = alloc(4);
  const word = () => new DataView(g.memory.buffer).getUint32(ptr, true);
  function check(rc) {
    if (rc !== 0) throw Error("Ghostty snapshot: " + rc);
  }
  const src = alloc(snapshot.length);
  new Uint8Array(g.memory.buffer, src, snapshot.length).set(snapshot);
  check(g.ghostty_snapshot_decoder_new_buf(0, ptr, src, snapshot.length));
  check(g.ghostty_snapshot_decoder_decode(word(), ptr));
  const terminal = word();
  if (onTitle) {
    // GhosttyString (pointer, byte length) for GHOSTTY_TERMINAL_DATA_TITLE.
    const str = alloc(8);
    if (g.ghostty_terminal_get(terminal, 12, str) === 0) {
      const view = new DataView(g.memory.buffer);
      const start = view.getUint32(str, true),
        len = view.getUint32(str + 4, true);
      if (len && start + len <= view.byteLength)
        onTitle(
          new TextDecoder().decode(
            new Uint8Array(g.memory.buffer, start, Math.min(len, 1024)),
          ),
        );
    }
  }
  const capacity = 8 << 20;
  const dst = alloc(capacity);
  function format() {
    check(g.ghostty_formatter_terminal_new(0, ptr, terminal));
    const formatter = word();
    function set(key, value) {
      new DataView(g.memory.buffer).setUint32(ptr, value, true);
      check(g.ghostty_formatter_set(formatter, key, ptr));
    }
    set(1, 1); // VT
    // Keep empty screen rows below the prompt. With scrollback, trimming them
    // shifts text downward while the absolute cursor row stays unchanged.
    set(3, 0); // GHOSTTY_FORMATTER_OPT_TRIM
    set(5, 0x8ee); // modes, margins, tabs, keyboard, cursor, style, charsets
    check(g.ghostty_formatter_format_buf(formatter, dst, capacity, ptr));
    return new Uint8Array(g.memory.buffer, dst, word()).slice();
  }
  const active = format();
  // ACTIVE_SCREEN (6) in the pinned Ghostty ABI. The formatter emits only
  // the active grid. Switch the isolated decoder back to its primary screen
  // after saving the alternate VT, never writing anything to the real PTY.
  if (g.ghostty_terminal_get(terminal, 6, ptr) === 0 && word() === 1) {
    try {
      const leave = new TextEncoder().encode("\x1b[?1049l");
      new Uint8Array(g.memory.buffer, dst, leave.length).set(leave);
      g.ghostty_terminal_vt_write(terminal, dst, leave.length);
      check(g.ghostty_terminal_get(terminal, 6, ptr));
      if (word() === 0) {
        const primary = format();
        const both = new Uint8Array(primary.length + active.length);
        both.set(primary);
        both.set(active, primary.length);
        return both;
      }
    } catch {
      // Oversized primary history must not prevent attaching to a live TUI.
    }
  }
  return active;
}
