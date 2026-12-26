// Check repository references offline. Parse Markdown so examples of markup in
// code blocks never become links. The project uses plain GitHub heading anchors.
import { execFileSync } from "node:child_process";
import { existsSync, readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import MarkdownIt from "markdown-it";

const parser = new MarkdownIt({ html: true });
const files = new Set(execFileSync("git", ["ls-files", "-z"], { encoding: "utf8" })
  .split("\0").filter(file => file && existsSync(file)));
const directories = new Set<string>();
for (const file of files) {
  for (let dir = dirname(file); dir !== "."; dir = dirname(dir)) directories.add(dir);
}
const tasks = new Set(Array.from(readFileSync("mise.toml", "utf8")
  .matchAll(/^\[tasks\.([\w-]+)\]/gm), match => match[1]));
const headings = new Map<string, Set<string>>();
const links: { file: string; line: number; url: string }[] = [];

function fail(file: string, line: number, message: string) {
  console.error(`${file}:${line} ${message}`);
  process.exitCode = 1;
}

for (const file of files) {
  if (!file.endsWith(".md")) continue;
  const source = readFileSync(file, "utf8");
  const anchors = new Set<string>();
  headings.set(file, anchors);
  const tokens = parser.parse(source, {});
  for (const [i, block] of tokens.entries()) {
    const line = (block.map?.[0] ?? 0) + 1;
    if (block.type === "heading_open") {
      const title = tokens[i + 1].children?.map(child =>
        ["text", "code_inline"].includes(child.type) ? child.content : "").join("") ?? "";
      const base = title.toLowerCase().trim().replace(/[^\p{L}\p{N}_ -]/gu, "").replaceAll(" ", "-");
      let slug = base;
      for (let n = 1; anchors.has(slug); n++) slug = base + "-" + n;
      anchors.add(slug);
    }
    if (block.type === "html_block" || block.type === "inline") {
      for (const [, url] of block.content.matchAll(/<img\s[^>]*?src=["']([^"']+)["']/gi)) {
        if (!/^(?:[a-z]+:|\/\/)/i.test(url)) links.push({ file, line, url });
      }
    }
    for (const node of block.children ?? []) {
      const url = node.attrGet("href") ?? node.attrGet("src");
      if (typeof url === "string" && url && !/^(?:[a-z]+:|\/\/)/i.test(url)) links.push({ file, line, url });
    }
  }
  for (const [i, text] of source.split("\n").entries()) {
    for (const [, task] of text.matchAll(/\bmise run (?:--force )?([\w-]+)/g)) {
      if (!tasks.has(task)) fail(file, i + 1, "Unknown mise task " + task);
    }
    for (const [, name] of text.matchAll(/\b(?:python -m|mise run test) tests\.(\w+)/g)) {
      if (!files.has("tests/" + name + ".py")) fail(file, i + 1, "Missing test module tests." + name);
    }
  }
}

for (const { file, line, url } of links) {
  const [path, fragment] = url.split("#");
  const target = path ? join(dirname(file), decodeURIComponent(path)) : file;
  if (!files.has(target) && !directories.has(target.replace(/\/$/, ""))) {
    fail(file, line, "Missing repository path " + url);
  } else if (fragment && target.endsWith(".md") && !headings.get(target)?.has(decodeURIComponent(fragment))) {
    fail(file, line, "Missing heading " + url);
  }
}
console.log(`Checked ${headings.size} documents and ${links.length} local links against ${tasks.size} mise tasks.`);
