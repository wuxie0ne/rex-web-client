// Dial without waiting for fonts. Measure the grid only once the text
// faces settle, so a fallback font cannot resize a shared PTY at startup.
let terminalFonts: Promise<(FontFace[] | void)[]> | undefined;
export function prepareTerminalFonts() {
  return (terminalFonts ??= Promise.all([
    document.fonts.load('bold 15px "JetBrains Mono"').catch(() => {}),
    document.fonts.load('15px "JetBrains Mono"').catch(() => {}),
    document.fonts.load('15px "Portico Symbols"', "⌘").catch(() => {}),
  ]));
}

// Compile in parallel with loading the adapter. Each pane gets independent
// mutable VT state, including when several panes open at once.
let terminalModule: Promise<WebAssembly.Module> | undefined;
export function prepareTerminalWasm() {
  return (terminalModule ??= WebAssembly.compileStreaming(
    fetch("/ghostty.wasm"),
  ).catch((error) => {
    terminalModule = undefined;
    throw error;
  }));
}
export function loadTerminalEngine() {
  return import("/ghostty-engine.js");
}

export async function mountTerminal(
  screen: HTMLElement,
  options: import("/ghostty-engine.js").TerminalOptions,
  current: () => boolean,
) {
  const [module, { createTerminal }] = await Promise.all([
    prepareTerminalWasm(),
    loadTerminalEngine(),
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
