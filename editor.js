// Loaded on demand by files.js. No editor code runs on terminal-only visits.
import { basicSetup } from "codemirror";
import { EditorView, keymap } from "@codemirror/view";
import { EditorState, Compartment, Prec } from "@codemirror/state";
import { indentWithTab } from "@codemirror/commands";
import {
  openSearchPanel,
  closeSearchPanel,
  searchPanelOpen,
} from "@codemirror/search";
import { StreamLanguage } from "@codemirror/language";
import { oneDark } from "@codemirror/theme-one-dark";
import { javascript } from "@codemirror/lang-javascript";
import { python } from "@codemirror/lang-python";
import { markdown } from "@codemirror/lang-markdown";
import { css } from "@codemirror/lang-css";
import { html } from "@codemirror/lang-html";
import { json } from "@codemirror/lang-json";
import { rust } from "@codemirror/lang-rust";
import { yaml } from "@codemirror/lang-yaml";
import { sql } from "@codemirror/lang-sql";
import { go } from "@codemirror/lang-go";
import { cpp } from "@codemirror/lang-cpp";
import { shell } from "@codemirror/legacy-modes/mode/shell";
import { toml } from "@codemirror/legacy-modes/mode/toml";
import MarkdownIt from "markdown-it";

const md = new MarkdownIt({ html: false, linkify: false, maxNesting: 32 });
// Never give the browser a local href. Project links are resolved against
// the originating file and opened via the same host's confined file API.
md.disable("image");
const external = /^https?:\/\//i;
md.validateLink = (url) =>
  external.test(url) || !/^(?:[a-z][\w+.-]*:|[/\\#])/i.test(url);
md.renderer.rules.link_open = (tokens, i, options, env, self) => {
  const token = tokens[i],
    href = token.attrGet("href");
  if (external.test(href)) {
    token.attrSet("rel", "noopener noreferrer");
    token.attrSet("target", "_blank");
  } else {
    token.attrSet("data-project", href);
    token.attrSet("href", "#");
  }
  return self.renderToken(tokens, i, options);
};
export function render(target, source, path, open) {
  target.innerHTML = md.render(source);
  target.onclick = (e) => {
    const link = e.target.closest("a[data-project]");
    if (!link) return;
    e.preventDefault();
    if (!path.startsWith("/")) return;
    const parts = path.split("/").slice(1, -1);
    let relative;
    try {
      relative = decodeURIComponent(link.dataset.project.split(/[?#]/)[0]);
    } catch {
      return;
    }
    if (!relative || relative.startsWith("/") || relative.includes("\\"))
      return;
    for (const part of relative.split("/")) {
      if (part === "..") {
        if (!parts.length) return;
        parts.pop();
      } else if (part && part !== ".") parts.push(part);
    }
    if (parts.length) open("/" + parts.join("/"));
  };
}
const modes = [
  [
    /\.([cm]?[jt]sx?)$/i,
    "JS / TS",
    (path) =>
      javascript({
        typescript: /\.([cm]?ts|tsx)$/i.test(path),
        jsx: /x$/i.test(path),
      }),
  ],
  [/\.pyw?$/i, "Python", python],
  [/\.(md|markdown)$/i, "Markdown", markdown],
  [/\.css$/i, "CSS", css],
  [/\.html?$/i, "HTML", html],
  [/\.json$/i, "JSON", json],
  [/\.rs$/i, "Rust", rust],
  [/\.ya?ml$/i, "YAML", yaml],
  [/\.sql$/i, "SQL", sql],
  [/\.go$/i, "Go", go],
  [/\.(c|h|cpp|hpp|cc)$/i, "C / C++", cpp],
  [/\.(sh|bash|zsh)$/i, "Shell", () => StreamLanguage.define(shell)],
  [/\.toml$/i, "TOML", () => StreamLanguage.define(toml)],
];
export function create(parent, path, text, changed, save) {
  const [, language, mode] = modes.find(([re]) => re.test(path)) || [
    null,
    "文本",
    () => [],
  ];
  const access = new Compartment(),
    theme = new Compartment(),
    wrapping = new Compartment();
  const lock = (value) => [
    EditorState.readOnly.of(value),
    EditorView.editable.of(!value),
  ];
  const locale = new Compartment();
  function localized() {
    const chinese = document.documentElement.lang === "zh-CN";
    return [
      EditorView.contentAttributes.of({
        "aria-label": chinese ? "文件内容" : "File contents",
        tabindex: "0",
        spellcheck: "false",
      }),
      EditorState.tabSize.of(4),
      EditorState.phrases.of(
        chinese
          ? {
              Find: "查找",
              Replace: "替换",
              previous: "上一个",
              next: "下一个",
              all: "全选",
              "match case": "区分大小写",
              regexp: "正则",
              "by word": "全字",
              replace: "替换",
              "replace all": "全部替换",
              close: "关闭",
              "Go to line": "跳转到行",
              go: "前往",
            }
          : {},
      ),
    ];
  }
  const view = new EditorView({
    parent,
    doc: text,
    extensions: [
      basicSetup,
      mode(path),
      theme.of([]),
      access.of(lock(true)),
      wrapping.of([]),
      locale.of(localized()),
      Prec.highest(
        keymap.of([
          {
            key: "Mod-s",
            run() {
              save();
              return true;
            },
          },
          indentWithTab,
        ]),
      ),
      EditorView.updateListener.of((u) => {
        if (u.docChanged || u.selectionSet) changed(u.docChanged);
      }),
    ],
  });
  const apply = (c, v) => view.dispatch({ effects: c.reconfigure(v) });
  return {
    get language() {
      return language === "文本" && document.documentElement.lang === "en"
        ? "Text"
        : language;
    },
    localize() {
      const searching = searchPanelOpen(view.state);
      if (searching) closeSearchPanel(view);
      apply(locale, localized());
      if (searching) openSearchPanel(view);
    },
    view,
    revealLine(number, truncated) {
      const { doc } = view.state;
      if (!Number.isSafeInteger(number) || number < 1 || number > doc.lines)
        return false;
      const anchor = doc.line(number).from;
      // A sample ending in a newline has no bytes from the following line.
      if (truncated && anchor === doc.length) return false;
      view.dispatch({
        selection: { anchor },
        effects: EditorView.scrollIntoView(anchor, { y: "center" }),
      });
      return true;
    },
    readingLine() {
      const { doc, selection } = view.state;
      const cursor = view.lineBlockAt(selection.main.head);
      const top = view.scrollDOM.scrollTop - view.documentPadding.top;
      const height = view.scrollDOM.clientHeight;
      // After scrolling away from the cursor, keep the passage in view.
      const block = cursor.bottom > top && cursor.top < top + height
        ? cursor : view.lineBlockAtHeight(top + height / 2);
      return doc.lineAt(block.from).number;
    },
    search: () => openSearchPanel(view),
    access: (locked) => apply(access, lock(locked)),
    dark: (dark) => apply(theme, dark ? oneDark : []),
    wrap: (value) => apply(wrapping, value ? EditorView.lineWrapping : []),
    text: () => view.state.doc.toString(),
    destroy: () => view.destroy(),
  };
}
