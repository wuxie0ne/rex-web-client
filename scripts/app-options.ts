import type { BuildOptions } from "esbuild";

// Build and lint resolve the same graph. The gateway fingerprints these
// lazy modules separately from the main application.
export const appOptions = {
  format: "esm",
  bundle: true,
  minify: true,
  external: ["/ghostty-engine.js", "/editor.bundle.js"],
  logOverride: { "import-is-undefined": "error" },
} satisfies BuildOptions;
