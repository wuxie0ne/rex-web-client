// Match index.html's classic script scope. Per-file linting would either
// reject shared bindings or miss references left behind by a rename.
import { readFileSync } from "node:fs";
import { Linter } from "eslint";
import globals from "globals";
import * as model from "../frontend/index.ts";

const read = (path) => readFileSync(path, "utf8");
const html = read("static/index.html");
const scripts = [...html.matchAll(/<script src="\/([^"]+)"><\/script>/g)]
  .filter(([, name]) => name !== "model.bundle.js")
  .map(([, name]) => "static/" + name);
const linter = new Linter();
const translations = new Set();
// Check the adapter boundary from source, even before the first build.
const modelAPI = {
  create(context) {
    return {
      MemberExpression(node) {
        if (node.object.name !== "adeModel") return;
        if (node.computed || !Object.hasOwn(model, node.property.name))
          context.report({ node, message: "Unknown TypeScript model export" });
      },
    };
  },
};
const translated = {
  create(context) {
    const uses = [];
    return {
      ObjectExpression(node) {
        const parent = node.parent;
        if (parent.id?.name === "gatewayErrors")
          for (const { value } of node.properties) uses.push(value);
        if (parent.id?.name !== "messages" && parent.arguments?.[0]?.name !== "messages") return;
        for (const { key } of node.properties)
          if (key) translations.add(key.name ?? key.value);
      },
      CallExpression(node) {
        const index = { tr: 0, setMessage: 1, countLabel: 1 }[node.callee.name];
        if (typeof index !== "number") return;
        function visit(arg) {
          if (arg?.type === "ConditionalExpression") {
            visit(arg.consequent);
            visit(arg.alternate);
          } else if (typeof arg?.value === "string" && /\p{Script=Han}/u.test(arg.value)) {
            uses.push(arg);
          }
        }
        visit(node.arguments[index]);
      },
      "Program:exit"() {
        for (const node of uses)
          if (!translations.has(node.value))
            context.report({ node, message: "Missing translation for " + node.value });
      },
    };
  },
};
function check(files, sourceType) {
  const locations = [];
  let line = 1;
  const source = files.map((file) => {
    const text = read(file);
    locations.unshift({ file, line });
    line += text.split("\n").length + 1;
    return text;
  }).join("\n;\n");
  const classic = sourceType === "script";
  // workspace.js exposes current via a getter. Other shared APIs are
  // assigned directly on window. The fallback modules read two globals.
  const bindings = classic ? ["current", "adeModel", ...Array.from(
    source.matchAll(/\bwindow\.(\w+)\s*=(?!=)/g), ([, name]) => name,
  )] : ["prefs", "hardwareWebGL"];
  const results = linter.verify(source, {
    plugins: { portico: { rules: { translated, modelAPI } } },
    languageOptions: {
      sourceType,
      globals: { ...globals.browser, ...Object.fromEntries(bindings.map(name => [name, "readonly"])) },
    },
    rules: {
      "portico/modelAPI": "error",
      "portico/translated": classic ? "error" : "off",
      "no-undef": "error",
      "no-redeclare": "error",
      "no-const-assign": "error",
      "no-dupe-keys": "error",
      "no-dupe-args": "error",
      "no-dupe-class-members": "error",
      "no-unreachable": "error",
      "no-func-assign": "error",
      "no-unsafe-finally": "error",
      "no-unused-vars": ["error", { args: "none", caughtErrors: "none", ignoreRestSiblings: true }],
    },
  });
  for (const result of results) {
    const start = locations.find((entry) => entry.line <= result.line);
    console.error(start.file + ":" + (result.line - start.line + 1) + ":" + result.column,
      result.message, result.ruleId);
    process.exitCode = 1;
  }
}
check(scripts, "script");
for (const file of ["editor.js", "markdown.js", "static/ghostty-engine.js", "static/xterm-engine.js", "static/paint.js"])
  check([file], "module");

// index.html contains the original text for the runtime template bindings.
for (const match of html.matchAll(/(?:title|aria-label|placeholder)="([^"]+)"|>([^<>]+)</g)) {
  const key = (match[1] || match[2]).trim().replace(/\s+/g, " ");
  if (key === "简体中文") continue; // Language names stay in their own language.
  if (/\p{Script=Han}/u.test(key) && !translations.has(key)) {
    console.error("static/index.html:" + html.slice(0, match.index).split("\n").length,
      "Missing translation for " + key);
    process.exitCode = 1;
  }
}
