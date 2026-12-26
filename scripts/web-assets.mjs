// Stage only browser dependencies, never a checkout or configuration file.
import { readFileSync, writeFileSync, copyFileSync, mkdirSync, rmSync } from "node:fs";
import { brotliCompressSync, constants } from "node:zlib";

const out = "server/cmd/portico/public/ui";
rmSync(out, { recursive: true, force: true });
mkdirSync(out);
const copy = (name, source = "static/" + name) => copyFileSync(source, out + "/" + name);
const html = readFileSync("static/index.html", "utf8");
// The executable ships one application entry. Development and test overlays
// may replace this public name, but never extend the embedded file list.
for (const [, name] of html.matchAll(/href="\/([a-z0-9.-]+\.(?:svg|css))"/g)) copy(name);
for (const name of [
  "portico.webmanifest", "portico-192.png", "portico-512.png",
  "index.html", "app.bundle.js", "xterm-engine.js", "paint.js", "ghostty-engine.js",
  "ghostty-web.js", "ghostty.wasm", "ghostty.LICENSE", "ghostty-web.LICENSE",
  "nerd.LICENSE", "nerd.woff2", "symbols.woff2",
]) copy(name);

// Follow only the entry's current split chunks. Stale builds stay out of releases.
const modules = new Set(["editor.bundle.js"]);
for (const name of modules) {
  copy(name);
  for (const [chunk] of readFileSync("static/" + name, "utf8").matchAll(/editor-chunk-[A-Z0-9]{8}\.js/g))
    modules.add(chunk);
}
for (const name of ["xterm", "addon-webgl", "addon-search", "addon-fit"])
  copy(name + ".mjs", "node_modules/@xterm/" + name + "/lib/" + name + ".mjs");
copy("xterm.css", "node_modules/@xterm/xterm/css/xterm.css");
const fonts = "node_modules/@fontsource/jetbrains-mono/";
copy("font-license.txt", fonts + "LICENSE");
for (const [name, weight] of [["mono", 400], ["bold", 700]])
  copy(name + ".woff2", fonts + "files/jetbrains-mono-latin-" + weight + "-normal.woff2");

// The runtime and WASM are served byte-for-byte and dominate cold transfers.
// Compress once here so the gateway needs no Brotli library or warm-up.
for (const name of ["ghostty.wasm", "ghostty-web.js"]) {
  const path = out + "/" + name;
  writeFileSync(path + ".br", brotliCompressSync(readFileSync(path), {
    params: { [constants.BROTLI_PARAM_QUALITY]: 9 },
  }));
}
