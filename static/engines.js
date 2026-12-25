// Keep all legacy assets off the default path, including the stylesheet.
let fallbackStyles;
async function loadTerminalEngine(name) {
  if (name === "ghostty") return import("./ghostty-engine.js");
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
    import("./xterm-engine.js"),
    fallbackStyles,
  ]);
  return engine;
}

// Dial without waiting for fonts. Measure the grid only once the text
// faces settle, so a fallback font cannot resize a shared PTY at startup.
let terminalFonts;
function prepareTerminalFonts() {
  return (terminalFonts ??= Promise.all([
    document.fonts.load('bold 15px "JetBrains Mono"').catch(() => {}),
    document.fonts.load('15px "JetBrains Mono"').catch(() => {}),
    document.fonts.load('15px "Rex Symbols"', "⌘").catch(() => {}),
  ]));
}

// Compile in parallel with loading the adapter. Each pane gets independent
// mutable VT state, including when several panes open at once.
let terminalModule;
function prepareTerminalWasm() {
  return (terminalModule ??= WebAssembly.compileStreaming(
    fetch("/ghostty.wasm"),
  ).catch((error) => {
    terminalModule = null;
    throw error;
  }));
}
async function mountTerminal(engine, screen, options, current) {
  const wasm = prepareTerminalWasm();
  async function mount(name) {
    const [module, { createTerminal }] = await Promise.all([
      wasm,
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
    // Both paths require the same WASM binary. Retry only before attaching
    // input listeners or consuming output, and only on the same connection.
    if (!current()) return;
    if (!options.snapshot || engine !== "ghostty" || wasm !== terminalModule)
      throw error;
    return mount("xterm");
  }
}
