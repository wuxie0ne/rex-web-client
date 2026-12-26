// Loaded on demand by files.ts. No editor code runs on terminal-only visits.
import { basicSetup } from "codemirror";
import { EditorView, keymap } from "@codemirror/view";
import { EditorState, Compartment, Prec, type Extension } from "@codemirror/state";
import { indentWithTab } from "@codemirror/commands";
import {
  openSearchPanel,
  closeSearchPanel,
  searchPanelOpen,
} from "@codemirror/search";
import { StreamLanguage } from "@codemirror/language";
import { oneDark } from "@codemirror/theme-one-dark";

type Mode = readonly [
  pattern: RegExp,
  label: string,
  load: (path: string) => Promise<Extension>,
];

type EditorArgs = [
  parent: HTMLElement,
  text: string,
  changed: (docChanged: boolean) => void,
  save: () => void,
];

const modes: readonly Mode[] = [
  [
    /\.([cm]?[jt]sx?)$/i,
    "JS / TS",
    async (path) =>
      (await import("@codemirror/lang-javascript")).javascript({
        typescript: /\.([cm]?ts|tsx)$/i.test(path),
        jsx: /x$/i.test(path),
      }),
  ],
  [/\.pyw?$/i, "Python", async () => (await import("@codemirror/lang-python")).python()],
  [/\.(md|markdown)$/i, "Markdown", async () => (await import("@codemirror/lang-markdown")).markdown()],
  [/\.css$/i, "CSS", async () => (await import("@codemirror/lang-css")).css()],
  [/\.html?$/i, "HTML", async () => (await import("@codemirror/lang-html")).html()],
  [/\.json$/i, "JSON", async () => (await import("@codemirror/lang-json")).json()],
  [/\.rs$/i, "Rust", async () => (await import("@codemirror/lang-rust")).rust()],
  [/\.ya?ml$/i, "YAML", async () => (await import("@codemirror/lang-yaml")).yaml()],
  [/\.sql$/i, "SQL", async () => (await import("@codemirror/lang-sql")).sql()],
  [/\.go$/i, "Go", async () => (await import("@codemirror/lang-go")).go()],
  [/\.(c|h|cpp|hpp|cc)$/i, "C / C++", async () => (await import("@codemirror/lang-cpp")).cpp()],
  [/\.(sh|bash|zsh)$/i, "Shell", async () => StreamLanguage.define((await import("@codemirror/legacy-modes/mode/shell")).shell)],
  [/\.toml$/i, "TOML", async () => StreamLanguage.define((await import("@codemirror/legacy-modes/mode/toml")).toml)],
];
// Finish imports before allocating a view so the caller can abandon a
// closed tab or a superseded preview without leaving an editor behind.
export async function load(path: string) {
  const mode = modes.find(([re]) => re.test(path));
  const language = mode?.[1] ?? "文本";
  const [extension, preview] = await Promise.all([
    mode ? mode[2](path) : [],
    language === "Markdown" ? import("./markdown.ts") : null,
  ]);
  return {
    render: preview?.render,
    create: (...args: EditorArgs) => create(language, extension, ...args),
  };
}

function create(
  language: string,
  extension: Extension,
  ...[parent, text, changed, save]: EditorArgs
) {
  const access = new Compartment(),
    theme = new Compartment(),
    wrapping = new Compartment();
  const lock = (value: boolean): Extension => [
    EditorState.readOnly.of(value),
    EditorView.editable.of(!value),
  ];
  const locale = new Compartment();
  function localized(): Extension {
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
      extension,
      theme.of([]),
      access.of(lock(true)),
      wrapping.of([]),
      locale.of(localized()),
      Prec.highest(
        keymap.of([
          // The former session switcher must never fall through to
          // basicSetup's deleteLine when workspace shortcuts are disabled.
          { key: "Shift-Mod-k", run: () => true },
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
  const apply = (compartment: Compartment, value: Extension) =>
    view.dispatch({ effects: compartment.reconfigure(value) });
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
    revealLine(number: number, truncated = false) {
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
    access: (locked: boolean) => apply(access, lock(locked)),
    dark: (dark: boolean) => apply(theme, dark ? oneDark : []),
    wrap: (value: boolean) => apply(wrapping, value ? EditorView.lineWrapping : []),
    text: () => view.state.doc.toString(),
    destroy: () => view.destroy(),
  };
}
