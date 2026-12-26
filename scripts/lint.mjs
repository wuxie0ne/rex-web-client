import { messages } from "../frontend/i18n/messages.ts";
import { readFileSync, readdirSync } from "node:fs";
import { build } from "esbuild";
import { Linter } from "eslint";
import globals from "globals";
import { appOptions } from "./app-options.mjs";

const read = (path) => readFileSync(path, "utf8");
const linter = new Linter();
const translations = new Set(Object.keys(messages));
const uses = [];

const translated = {
  create(context) {
    const names = new Map();
    const name = (node) => names.get(node?.name) ?? node?.name;
    function collect(node) {
      if (node?.type === "ConditionalExpression") {
        collect(node.consequent);
        collect(node.alternate);
      } else if (typeof node?.value === "string" && /\p{Script=Han}/u.test(node.value)) {
        const { line, column } = node.loc.start;
        uses.push({ key: node.value, location: context.filename + ":" + line + ":" + (column + 1) });
      }
    }
    return {
      ImportSpecifier(node) {
        names.set(node.local.name, node.imported.name);
      },
      CallExpression(node) {
        const callee = node.callee;
        const fn = callee.type === "MemberExpression" ? callee.property.name : name(callee);
        const index = { tr: 0, setMessage: 1, countLabel: 1 }[fn];
        if (typeof index === "number") collect(node.arguments[index]);
      },
    };
  },
};

// no-undef covers bare identifiers. Check explicit global access too, including
// aliases and Object.assign(window, ...), without rejecting a local named self.
const browserGlobals = {
  create(context) {
    return {
      "Program:exit"() {
        const scope = context.sourceCode.scopeManager.globalScope;
        for (const name of ["window", "globalThis", "self"]) {
          for (const { identifier } of scope.set.get(name).references) {
            const member = identifier.parent;
            if (member.type === "MemberExpression" && member.object === identifier) {
              const key = member.computed ? member.property.value : member.property.name;
              if (typeof key === "string" &&
                  (Object.hasOwn(globals.browser, key) || Object.hasOwn(globals.builtin, key))) continue;
            }
            const access = member.type === "MemberExpression" ? member : identifier;
            context.report({
              node: identifier,
              message: "Import application bindings explicitly instead of using " +
                context.sourceCode.getText(access),
            });
          }
        }
      },
    };
  },
};

function check(filename, probe = false) {
  const results = linter.verify(read(filename), {
    plugins: { portico: { rules: { translated, browserGlobals } } },
    languageOptions: { sourceType: "module", globals: globals.browser },
    rules: {
      "portico/browserGlobals": probe ? "off" : "error",
      "portico/translated": probe ? "off" : "error",
      "no-undef": ["error", { typeof: true }],
      "no-import-assign": "error",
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
  }, { filename });
  for (const result of results) {
    console.error(filename + ":" + result.line + ":" + result.column, result.message, result.ruleId);
    process.exitCode = 1;
  }
}

for (const name of readdirSync("frontend/app")) {
  if (!name.endsWith(".js")) continue;
  check("frontend/app/" + name);
  // Only the entry point may require a document at module evaluation time.
  if (name !== "main.js") await import("../frontend/app/" + name);
}
for (const file of ["editor.js", "markdown.js", "static/ghostty-engine.js", "static/xterm-engine.js", "static/paint.js"])
  check(file);

// The HTML supplies original text for the runtime template bindings.
const html = read("static/index.html");
for (const match of html.matchAll(/(?:title|aria-label|placeholder)="([^"]+)"|>([^<>]+)</g)) {
  const key = (match[1] || match[2]).trim().replace(/\s+/g, " ");
  if (key === "简体中文") continue; // Language names stay in their own language.
  if (/\p{Script=Han}/u.test(key))
    uses.push({ key, location: "static/index.html:" + html.slice(0, match.index).split("\n").length });
}
for (const { key, location } of uses) {
  if (!translations.has(key)) {
    console.error(location, "Missing translation for " + key);
    process.exitCode = 1;
  }
}

// ESLint checks lexical scope. Link the graph in memory to catch stale named
// imports across the JS/TypeScript boundary before any assets are generated.
const probe = "tests/browser-probe.js";
check(probe, true);
await build({
  ...appOptions,
  entryPoints: ["frontend/app/main.js", probe],
  write: false,
  outdir: "static",
});
