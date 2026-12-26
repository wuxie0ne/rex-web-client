import { Terminal } from "./xterm.mjs";
import { FitAddon } from "./addon-fit.mjs";
import { SearchAddon } from "./addon-search.mjs";
import { WebglAddon } from "./addon-webgl.mjs";
import { cursorGlide, terminalPaint } from "./paint.js";

let accelerated;
function hardwareWebGL() {
  if (accelerated !== undefined) return accelerated;
  accelerated = false;
  try {
    const gl = document
      .createElement("canvas")
      .getContext("webgl2", { failIfMajorPerformanceCaveat: true });
    if (gl) {
      const ext = gl.getExtension("WEBGL_debug_renderer_info");
      accelerated =
        !/SwiftShader|llvmpipe|software|Microsoft Basic Render/i.test(
          gl.getParameter(ext?.UNMASKED_RENDERER_WEBGL ?? gl.RENDERER),
        );
      gl.getExtension("WEBGL_lose_context")?.loseContext();
    }
  } catch {}
  return accelerated;
}

export function createTerminal(_module, { automaticReply, ...options }) {
  const term = new XtermTerminal({
    ...options,
    macOptionClickForcesSelection: true,
  });
  term.automaticReply = automaticReply;
  return term;
}

class XtermTerminal extends Terminal {
  engine = "xterm";
  fit = new FitAddon();

  mount(screen) {
    this.loadAddon(this.fit);
    this.open(screen);
    this.grid = this.element.querySelector(".xterm-screen");
  }

  proposeDimensions() {
    return this.fit.proposeDimensions();
  }

  createSearch() {
    const addon = new SearchAddon();
    this.loadAddon(addon);
    addon.clear = () => addon.clearDecorations();
    return addon;
  }

  alignViewport() {
    this._core?._viewport?.scrollToLine?.(this.buffer.active.viewportY, true);
  }

  registerPathProvider(provider) {
    return this.registerLinkProvider(provider);
  }

  useDOM() {
    this.gpu?.dispose();
    this.gpu = null;
    this.root.dataset.renderer = "dom";
  }

  applyAppearance(options, root, { renderer, cursorMotion }) {
    this.cursorMotion = cursorMotion;
    this.root = root;
    if (options) this.options = options;
    if (this.renderMode === renderer) return;
    this.renderMode = renderer;
    this.useDOM();
    if (this.renderMode === "dom" || (this.renderMode === "auto" && !hardwareWebGL()))
      return;
    try {
      const addon = new WebglAddon();
      addon.onContextLoss(() => {
        if (this.gpu === addon) this.useDOM();
      });
      this.loadAddon(addon);
      this.gpu = addon;
      root.dataset.renderer = "webgl";
    } catch {
      /* WebGL is optional. xterm keeps its DOM renderer. */
    }
  }

  bindPaint() {
    const cursor = cursorGlide(this);
    const stop = terminalPaint(this, () => {
      if (this.renderMode === "auto" && this.gpu) this.useDOM();
    });
    return {
      input: cursor.input,
      dispose() {
        stop?.();
        cursor.dispose();
      },
    };
  }

  onUserData(listener) {
    // xterm 6 fires onUserInput immediately before the matching onData
    // for keys, IME, paste and mouse. Focus reports are separate.
    let userInput = false;
    this._core.coreService.onUserInput(() => {
      userInput = true;
    });
    this.onData((data) => {
      const forward = userInput || data === "\x1b[I" || data === "\x1b[O";
      userInput = false;
      if (forward) listener(data);
      else this.automaticReply?.(data);
    });
  }

  onClipboardWrite(listener) {
  return this.parser.registerOscHandler(52, (data) => {
    if (data.length > 1_400_000 || !/^(?:c)?;[A-Za-z0-9+/]+={0,2}$/.test(data))
      return true;
    try {
      const bytes = Uint8Array.from(
        atob(data.slice(data.indexOf(";") + 1)),
        (c) => c.charCodeAt(0),
      );
      const text = new TextDecoder("utf-8", { fatal: true }).decode(bytes);
      listener(text);
    } catch {
      /* Reject malformed base64 or UTF-8. */
    }
    return true;
  });
  }

  createWriter(packet, erase) {
    const term = this;
    let prefix = 0;
    term.parser.registerCsiHandler({final: "J"}, ([mode]) => {
      if (mode === 2) erase();
      return false;
    });
  // xterm.js 6 exposes OSC callbacks but no APC callback. Convert only
  // ESC _ G into a private OSC so the parser supplies exact cursor ordering.
  const apc = [27, 95, 71],
    encoder = new TextEncoder(),
    decoder = new TextDecoder("utf-8", { ignoreBOM: true }),
    osc = encoder.encode("\x1b]98351;");
  // Keep large, complete ASCII payloads out of xterm's character parser.
  // The OSC placeholder stays at the exact cursor position. Its random
  // namespace is private to this terminal and references live for one write.
  const token =
    "!" + crypto.getRandomValues(new Uint32Array(4)).join("-") + ":";
  const packets = [];
  term.parser.registerOscHandler(98351, (data) => {
    if (data.startsWith(token)) {
      const key = Number(data.slice(token.length));
      data = packets[key];
      packets[key] = null;
    }
    if (data) packet(data);
    return true;
  });
  function compact(bytes, start) {
    const end = bytes.indexOf(27, start);
    // Forward incomplete packets unchanged. The xterm OSC parser handles
    // fragmentation and cancellation, including a split terminator.
    if (end - start < 512 || end - start > 65536 || bytes[end + 1] !== 92)
      return;
    const payload = decoder.decode(bytes.subarray(start, end));
    if (!/^[A-Za-z0-9=,]{1,256};[A-Za-z0-9+/=]+$/.test(payload)) return;
    const marker = encoder.encode(token + packets.length);
    packets.push(payload);
    return { end, marker };
  }
  async function write(bytes) {
    try {
      const data = convert(bytes);
      if (data.length)
        await new Promise((resolve) => term.write(data, resolve));
    } finally {
      packets.length = 0;
    }
  }
  function convert(bytes) {
    if (prefix) {
      const joined = new Uint8Array(prefix + bytes.length);
      joined.set(apc.slice(0, prefix));
      joined.set(bytes, prefix);
      bytes = joined;
      prefix = 0;
    }
    const hits = [];
    let savings = 0;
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
      if (bytes[i + 2] === 71) {
        const short = compact(bytes, i + 3);
        if (short) savings += short.end - i - 3 - short.marker.length;
        hits.push({ i, short });
      }
    }
    if (prefix) bytes = bytes.subarray(0, bytes.length - prefix);
    if (!hits.length) return bytes;
    const result = new Uint8Array(
      bytes.length + hits.length * (osc.length - 3) - savings,
    );
    let src = 0,
      dst = 0;
    for (const { i, short } of hits) {
      result.set(bytes.subarray(src, i), dst);
      dst += i - src;
      result.set(osc, dst);
      dst += osc.length;
      src = i + 3;
      if (short) {
        result.set(short.marker, dst);
        dst += short.marker.length;
        src = short.end;
      }
    }
    result.set(bytes.subarray(src), dst);
    return result;
  }
    return write;
  }
}
