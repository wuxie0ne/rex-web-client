import { Ghostty, SearchAddon, Terminal } from "./ghostty-web.js";

// Rex already answers device queries. ghostty-web combines replies and user
// input on onData. Filter the typed host events before that merge, preserving
// focus reports and real keystrokes even when their bytes match a reply.
// Remove when upstream exposes a switch or separate channel for replies.
class RexVT extends Ghostty {
  restoreTerminal(snapshot, config) {
    const vt = super.restoreTerminal(snapshot, config);
    const take = vt.takeHostEvents.bind(vt);
    vt.takeHostEvents = () => take().filter((event) => event.type !== "reply");
    return vt;
  }
}

export function createTerminal(module, options) {
  return new GhosttyTerminal({
    ...options,
    ghostty: new RexVT(new WebAssembly.Instance(module)),
    autoFocus: false,
    copyOnSelect: false,
  });
}

class GhosttyTerminal extends Terminal {
  engine = "ghostty";

  mount(screen) {
    this.grid = document.createElement("div");
    this.grid.className = "ghostty";
    screen.append(this.grid);
    this.open(this.grid);
    // Each blank cell otherwise goes through text shaping on every redraw.
    // Ghostty paints backgrounds, selections, decorations and the cursor
    // separately. Scope this to the pane's text canvas. Remove when the
    // upstream renderer skips spaces or "check rendering" shows no gain.
    const ctx = this.grid.querySelector("canvas").getContext("2d");
    const fillText = ctx.fillText.bind(ctx);
    ctx.fillText = (text, x, y, maxWidth) => {
      if (text === " ") return;
      if (maxWidth === undefined) fillText(text, x, y);
      else fillText(text, x, y, maxWidth);
    };
    this.initialTitle = this.wasmTerm.getSnapshotMetadata().title;
    this.onUserData = this.onData;
    // Upstream deduplicates insertText for 100 ms after compositionend,
    // swallowing deliberate repeats. Limit that guard to the commit task.
    // Remove once the repeated-IME case in "check input" passes without it.
    this.textarea.addEventListener("compositionend", () => {
      setTimeout(() => {
        if (this.inputHandler) this.inputHandler.lastCompositionData = null;
      }, 0);
    });
  }

  applyAppearance(options, root) {
    const { theme, fontSize, fontFamily, scrollback } = options;
    Object.assign(this.options, { theme, fontSize, fontFamily, scrollback });
    root.dataset.renderer = "canvas";
  }

  proposeDimensions() {
    // A local fit must never resize a read-only or externally owned PTY.
    const parent = this.grid.parentElement;
    const { width, height } = this.renderer.getMetrics();
    return {
      cols: Math.floor(parent.clientWidth / width),
      rows: Math.floor(parent.clientHeight / height),
    };
  }

  createSearch() {
    const addon = new SearchAddon();
    this.loadAddon(addon);
    return addon;
  }

  focus() {
    this.textarea?.focus({ preventScroll: true });
  }

  get modes() {
    return {
      applicationCursorKeysMode: this.getMode(1),
      bracketedPasteMode: this.hasBracketedPaste(),
      mouseTrackingMode: this.hasMouseTracking() ? "any" : "none",
    };
  }

  paste(data) {
    // A CRLF paste must produce one return, including on Windows clients.
    super.paste(data.replace(/\r?\n/g, "\r"));
  }

  input(data) {
    super.input(data, true);
  }

  attachCustomKeyEventHandler(handle) {
    // Returning "handled" to Ghostty also prevents the browser default.
    // Native paste needs propagation stopped but its default left intact.
    this.element.addEventListener(
      "keydown",
      (event) => {
        if (!handle(event) || (event.key === "Insert" && event.shiftKey)) {
          event.stopImmediatePropagation();
          return;
        }
        // Keep Tab and Return aliases for shells without the Kitty keyboard
        // protocol. libghostty encodes Ctrl+I/M as CSI-u even in legacy mode.
        if (
          event.ctrlKey &&
          !event.altKey &&
          !event.shiftKey &&
          !event.metaKey &&
          !event.isComposing &&
          event.keyCode !== 229 &&
          /^[im]$/i.test(event.key) &&
          !this.wasmTerm.getKittyKeyboardFlags()
        ) {
          event.preventDefault();
          event.stopImmediatePropagation();
          this.input(event.key.toLowerCase() === "i" ? "\t" : "\r");
        }
      },
      true,
    );
  }

  registerPathProvider(provider) {
    // Ghostty uses zero-based cells and passes only the event to activate.
    const point = ({ x, y }) => ({ x: x - 1, y: y - 1 });
    this.registerLinkProvider({
      provideLinks(row, done) {
        provider.provideLinks(row + 1, (links) =>
          done(
            links?.map((link) => ({
              text: link.text,
              range: {
                start: point(link.range.start),
                end: point(link.range.end),
              },
              hover: (over) => (over ? link.hover() : link.leave()),
              activate: (event) => link.activate(event, link.text),
            })),
          ),
        );
      },
    });
  }

  // Some unsynchronized TUIs send the erase and replacement separately.
  // Coalesce a trailing full clear with the next delta before Canvas paints.
  coalesceOutput(bytes) {
    return (
      bytes.at(-1) === 74 &&
      bytes.at(-2) === 50 &&
      bytes.at(-3) === 91 &&
      bytes.at(-4) === 27 &&
      !this.getMode(2026)
    );
  }

  createWriter(packet, erase) {
    // Let libghostty identify APC boundaries, including split introducers and
    // cancellations. The cursor at each stop is the image's exact placement.
    const decoder = new TextDecoder();
    const clear = [27, 91, 50, 74]; // CSI 2 J
    let match = 0,
      pending = null;
    return (bytes) => {
      while (bytes.length) {
        const { consumed, reached, end } = this.writeUntil(bytes, [
          "apc-start",
          "apc-end",
        ]);
        if (!consumed) throw Error("VT parser stalled");
        const chunk = bytes.subarray(0, consumed);
        bytes = bytes.subarray(consumed);
        if (pending !== null) {
          if (pending.length + consumed > (16 << 20) + 258) pending = null;
          else pending += decoder.decode(end ? chunk.subarray(0, -1) : chunk);
          if (end) {
            if (
              pending?.startsWith("G") &&
              (end === "st_esc" || end === "st_c1")
            )
              packet(pending.slice(1));
            pending = null;
          }
        } else {
          for (let i = 0; i < chunk.length; i++) {
            if (!match) {
              i = chunk.indexOf(27, i);
              if (i < 0) break;
            }
            if (chunk[i] === clear[match]) match++;
            else match = chunk[i] === 27 ? 1 : 0;
            if (match === clear.length) {
              erase();
              match = 0;
            }
          }
        }
        if (reached.includes("apc-start")) pending = "";
      }
    };
  }
}
