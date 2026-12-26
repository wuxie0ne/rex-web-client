import { $, element, icon, localKey } from "./dom.ts";
import { tr } from "./i18n.ts";
import { undoNotice } from "./sessions.ts";

// Unsaved text lives only in this page. Keep metadata and text, never a
// detached patch or a reference to the old pane and its connection.
export function inlineComments(changed, save, discard) {
  type Draft = ReturnType<typeof begin> & { from?: number; to?: number };
  const pending = new Set<Draft>();
  const edits = new Map<string, string>();
  const box = $("#reviewDrafts");
  let shown: Draft[] = [];

  function begin(
    key: string, host: string, root: string, file: string, version: string, old: boolean, line: number,
  ) {
    return {
      key, host, root, file, version, old, line,
      id: "comment-" + crypto.randomUUID(),
      start: line, end: String(line), text: "",
    };
  }

  function keep(note: Draft, start: number, end: string, input: HTMLInputElement) {
    note.start = start;
    note.end = end;
    note.text = input.value;
    note.from = input.selectionStart;
    note.to = input.selectionEnd;
    if (note.text) pending.add(note);
    else pending.delete(note);
  }

  function matching(key, host, root) {
    return [...pending].filter((n) => n.key === key && n.host === host && n.root === root);
  }

  function anchors(key, host, root, file, version) {
    const rows = new Map<string, Draft>();
    if (version) {
      for (const n of matching(key, host, root))
        if (n.file === file && n.version === version) rows.set((n.old ? "-" : "+") + n.line, n);
    }
    return rows;
  }

  // Unmatched notes cannot silently attach to a new hunk after a commit,
  // checkout or rewrite. Keep them readable even if the file is clean.
  function show(key, host, root) {
    const items = matching(key, host, root).filter((n) => !document.getElementById(n.id));
    if (items.length === shown.length && items.every((n, i) => n === shown[i])) return;
    shown = items;
    box.hidden = !items.length;
    box.replaceChildren();
    if (!items.length) {
      box.open = false;
      return;
    }
    element("summary", tr("未保存的评论") + " · " + items.length, box);
    for (const note of items) {
      const row = element("div", "", box);
      const range = note.end && Number(note.end) > note.start ? "–" + note.end : "";
      const side = note.old ? tr("旧版行号") + " " : "";
      const location = note.file + " · " + side + "L" + note.start + range;
      element("bdi", location, row);
      const text = element("input", "", row);
      text.readOnly = true;
      text.value = note.text;
      text.setAttribute("aria-label", location);
      text.onfocus = () => text.select();
      const discard = element("button", "", row);
      discard.title = tr("放弃修改");
      icon(discard, "x");
      discard.onclick = () => {
        pending.delete(note);
        changed();
        undoNotice(tr("已放弃评论草稿"), () => {
          pending.add(note);
          changed();
        }, 5000);
      };
    }
  }
  // A saved comment can be visible both inline and in the expanded queue.
  // Keep one working edit. A permissions or status update must not replace it.
  function paint(row, comment, meta, focus = false) {
    row.replaceChildren();
    if (!focus && !edits.has(comment.id)) {
      element("span", (meta ? meta + " · " : "") + comment.text, row);
      const edit = element("button", "", row);
      edit.title = tr("编辑");
      icon(edit, "pencil");
      edit.onclick = () => paint(row, comment, meta, true);
      const del = element("button", "", row);
      del.title = tr("删除");
      icon(del, "x");
      del.onclick = () => discard([comment]);
      return;
    }
    const copies = () => [...document.querySelectorAll<HTMLElement>("#changesPane .diffCommentItem")]
      .filter((el) => el.dataset.comment === comment.id);
    const input = element("input", "", row);
    input.type = "text";
    input.value = edits.get(comment.id) ?? comment.text;
    input.maxLength = 500;
    input.setAttribute("aria-label", tr("编辑") + " · " + meta);
    input.oninput = () => {
      const dirty = edits.has(comment.id);
      edits.set(comment.id, input.value);
      for (const other of copies()) {
        const field = other.querySelector("input");
        if (field && field !== input) field.value = input.value;
      }
      if (!dirty) changed();
    };
    const finish = (accept) => {
      if (accept && input.value.trim()) {
        comment.text = input.value.trim();
        save();
      }
      edits.delete(comment.id);
      for (const el of copies()) paint(el, comment, meta);
      changed();
    };
    const saveBtn = element("button", tr("保存"), row);
    saveBtn.className = "primary";
    saveBtn.onclick = () => finish(true);
    input.onkeydown = (e) => {
      if (!localKey(e) || !["Enter", "Escape"].includes(e.key)) return;
      e.preventDefault();
      e.stopPropagation();
      if (!e.repeat) finish(e.key === "Enter");
    };
    if (focus) {
      input.focus();
      input.select();
    }
  }

  return {
    begin, keep, anchors, show, paint,
    remove: (note) => pending.delete(note),
    editing: (item) => edits.has(item.id),
    forget: (item) => edits.delete(item.id),
    clear() { pending.clear(); edits.clear(); },
  };
}
