import { build, context, type BuildOptions } from "esbuild";
import { appOptions } from "./app-options.ts";

// Only the disposable gateway overrides the production module with a probe.
// Keep the terminal adapters and editor lazy in both builds.
const probe = process.argv.includes("--probe");
if (probe) {
  // The isolated IME test loads these modules without the application shell.
  await build({
    entryPoints: ["frontend/app/engines.ts", "frontend/app/terminal-input.ts"],
    outdir: "dist/probe",
    format: "esm",
  });
}
const options: BuildOptions = {
  entryPoints: [probe ? "tests/browser-probe.ts" : "frontend/app/main.ts"],
  outfile: probe ? "dist/probe/app.bundle.js" : "static/app.bundle.js",
  ...appOptions,
  logLevel: "info",
};
if (process.argv.includes("--watch")) {
  const compiler = await context(options);
  await compiler.watch();
} else {
  await build(options);
}
