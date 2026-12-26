import { build, context } from "esbuild";
import { appOptions } from "./app-options.mjs";

// Only the disposable gateway overrides the production module with a probe.
// Keep the terminal adapters and editor lazy in both builds.
const probe = process.argv.includes("--probe");
const options = {
  entryPoints: [probe ? "tests/browser-probe.js" : "frontend/app/main.js"],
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
