// Keep all legacy assets off the default path, including the stylesheet.
let fallbackStyles;
export async function loadTerminalEngine(name) {
  if (name === "ghostty") return import("/ghostty-engine.js");
  fallbackStyles ??= new Promise((resolve, reject) => {
    const link = document.createElement("link");
    link.rel = "stylesheet";
    link.href = "/xterm.css";
    link.onload = resolve;
    link.onerror = () => {
      link.remove();
      fallbackStyles = null;
      reject(Error("Could not load terminal styles"));
    };
    document.head.prepend(link);
  });
  const [engine] = await Promise.all([
    import("/xterm-engine.js"),
    fallbackStyles,
  ]);
  return engine;
}

// Dial without waiting for fonts. Measure the grid only once the text
// faces settle, so a fallback font cannot resize a shared PTY at startup.
let terminalFonts;
export function prepareTerminalFonts() {
  return (terminalFonts ??= Promise.all([
    document.fonts.load('bold 15px "JetBrains Mono"').catch(() => {}),
    document.fonts.load('15px "JetBrains Mono"').catch(() => {}),
    document.fonts.load('15px "Portico Symbols"', "⌘").catch(() => {}),
  ]));
}

// Compile in parallel with loading the adapter. Each pane gets independent
// mutable VT state, including when several panes open at once.
let terminalModule;
export function prepareTerminalWasm() {
  return (terminalModule ??= WebAssembly.compileStreaming(
    fetch("/ghostty.wasm"),
  ).catch((error) => {
    terminalModule = null;
    throw error;
  }));
}
export async function mountTerminal(engine, screen, options, current) {
  async function mount(name) {
    const [module, { createTerminal }] = await Promise.all([
      name === "ghostty" ? prepareTerminalWasm() : null,
      loadTerminalEngine(name),
      prepareTerminalFonts(),
    ]);
    if (!current()) return;
    const term = createTerminal(module, options);
    try {
      term.mount(screen);
      term.element.classList.add("terminalSurface");
      term.grid.classList.add("terminalGrid");
      term.textarea.classList.add("terminalInput");
      return term;
    } catch (error) {
      term.dispose();
      screen.replaceChildren();
      throw error;
    }
  }
  try {
    return await mount(engine);
  } catch (error) {
    // The fallback accepts the same VT redraw without requiring WASM.
    // Retry before binding input or consuming bytes on this connection.
    if (!current()) return;
    if (options.snapshot || engine !== "ghostty") throw error;
    return mount("xterm");
  }
}
