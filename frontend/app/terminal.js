import { samePane } from "../workspace/target.ts";
import { $, element, icon } from "./dom.js";
import { draftSuggestions } from "./draft-suggestions.js";
import { setMessage, tr } from "./i18n.js";
import { displayHost } from "./machines.js";
import { workInfo } from "./overview.js";
import { resumeDraft } from "./page-input.js";
import { bindPathDrop, cancelPathPick, pickPaths, quotePath } from "./paths.js";
import { routeName } from "./session-list.js";
import { transfers } from "./transfers.js";
import { askConfirm, closePane, small } from "./workspace.js";

let appleClipboard;
let commandModifier;

// A lost connection and a host that has lost the PTY both leave the
// original view in place. Neither can receive input through this surface.
export function terminalRecovery(panel) {
  const bar = element("div", "", panel.root);
  bar.className = "paneRecovery";
  bar.hidden = true;
  const label = element("span", "", bar);
  label.setAttribute("role", "status");
  const screen = element("small", "", bar);
  setMessage(screen, "断线前的画面");
  function button(parent, cls, message) {
    const b = element("button", "", parent);
    b.className = cls;
    setMessage(b, message);
    return b;
  }
  const draft = button(bar, "recoveryDraft", "查看草稿");
  const retry = button(bar, "recoveryRetry", "重试");
  const close = button(bar, "recoveryClose", "关闭视图");
  let preview;

  draft.onclick = () => {
    if (bar.hidden || preview) return;
    const { value, files } = panel.draft.read();
    const dialog = preview = element("dialog", "", panel.root);
    dialog.className = "recoveryPreview";
    dialog.setAttribute("aria-label", tr("未发送的草稿"));
    element("h2", tr("未发送的草稿"), dialog);
    element("bdi", routeName(panel.target), dialog);
    element("p", tr("仅在此页面保留，可复制文本或保存附件。"), dialog);
    const text = element("textarea", "", dialog);
    text.readOnly = true;
    text.hidden = !value;
    text.value = value;
    text.setAttribute("aria-label", tr("未发送的草稿"));
    const links = files.map((file) => {
      const link = element("a", file.name, dialog);
      link.download = file.name;
      link.href = URL.createObjectURL(file);
      return link.href;
    });
    const actions = element("footer", "", dialog);
    const status = element("span", "", actions);
    status.setAttribute("role", "status");
    const copy = button(actions, "primary", "复制");
    copy.hidden = !value;
    copy.onclick = async () => {
      text.select();
      try {
        await navigator.clipboard.writeText(value);
        setMessage(status, "已复制");
      } catch {
        setMessage(status, "浏览器不允许写剪贴板");
      }
    };
    button(actions, "", "关闭").onclick = () => dialog.close();
    dialog.onclose = () => {
      for (const url of links) URL.revokeObjectURL(url);
      dialog.remove();
      preview = null;
    };
    dialog.showModal();
    if (value) text.select();
  };

  return {
    get missing() {
      // Neither case provides an identity we can safely rename or destroy.
      return ["missing", "credentials"].includes(bar.dataset.state);
    },
    show(state, retryNow) {
      const { generation, target } = panel;
      const valid = () => !bar.hidden && panel.generation === generation && panel.target === target;
      bar.dataset.state = state;
      const exited = state === "exited";
      const denied = state === "credentials";
      if (denied) panel.root.querySelector(".parkedFrame")?.remove();
      setMessage(label, state === "syncing" ? "同步中" : exited ? "进程已退出" :
        denied ? "ADE 主机拒绝了连接凭证" :
        this.missing ? "此主机找不到原终端" : "已断开 · 等待重连");
      screen.hidden = exited || !panel.root.querySelector('[data-part="screen"] canvas');
      draft.hidden = !panel.draft.hasDraft();
      retry.hidden = exited || state === "syncing";
      setMessage(retry, denied ? "机器管理" : "重试");
      retry.disabled = !retryNow;
      retry.onclick = () => {
        if (valid()) retryNow?.();
      };
      close.hidden = !this.missing;
      close.onclick = () => {
        if (valid() && this.missing) closePane(panel);
      };
      bar.hidden = false;
    },
    clear() {
      panel.root.querySelector(".parkedFrame")?.remove();
      preview?.close();
      bar.hidden = true;
      delete bar.dataset.state;
      retry.onclick = close.onclick = null;
    },
  };
}

export function selectionHint(term) {
  return appleClipboard && term.engine !== "ghostty"
    ? tr("按住 Option 拖选")
    : tr("按住 Shift 拖选");
}

// The terminal cache can evict a pane while its draft is still useful.
// Move drafts between a pane and tab memory, never copy them into history.
// Otherwise an old Undo action could resurrect an already submitted draft.
let detachedDrafts = [];
export function forgetTerminalDrafts(matches) {
  detachedDrafts = detachedDrafts.filter(({ target }) => !matches(target));
}
export function terminalDraft(pane, writableTerminal) {
  const root = pane.root;
  const open = root.querySelector('[data-part="draftOpen"]');
  const mobile = root.querySelector('[data-part="draftMobile"]');
  const dialog = root.querySelector(".terminalDraft");
  const grip = dialog.querySelector(".draftGrip");
  const atMenu = dialog.querySelector(".draftAtMenu");
  const text = dialog.querySelector("textarea");
  const insert = dialog.querySelector(".draftInsert");
  const send = dialog.querySelector(".primary");
  const title = dialog.querySelector("header span");
  const attach = dialog.querySelector(".draftAttach");
  const picker = dialog.querySelector(".draftPaths");
  const files = dialog.querySelector(".draftFiles");
  const items = dialog.querySelector(".draftItems");
  const note = dialog.querySelector(".draftMessage");
  const cancel = dialog.querySelector(".draftCancel");
  let attachments = [], sending;
  // A non-modal draft stays open when the user clicks back into the TUI.
  // Track only this pane's two inputs, across focus changes and DOM moves.
  let editing = false, returning = false;
  root.addEventListener("focusin", (e) => {
    if (dialog.contains(e.target)) editing = true;
    else if (e.target === pane.term?.textarea) editing = false;
    else return;
    returning = false;
  });
  bindPathDrop(pane);
  const suggestions = draftSuggestions(pane, dialog, text, atMenu, writableTerminal, update);
  if (localStorage.rexDraftHeight)
    dialog.style.setProperty(
      "--draft-height-desktop",
      localStorage.rexDraftHeight,
    );
  if (grip) {
    grip.onpointerdown = (e) => {
      grip.setPointerCapture(e.pointerId);
      e.preventDefault();
    };
    grip.onpointermove = (e) => {
      if (!grip.hasPointerCapture(e.pointerId)) return;
      const rect = root.getBoundingClientRect();
      const maxH = Math.max(120, Math.floor(rect.height * 0.55));
      const h = Math.max(110, Math.min(maxH, rect.bottom - e.clientY));
      dialog.style.setProperty("--draft-height-desktop", h + "px");
    };
    grip.onlostpointercapture = () => {
      const value = dialog.style.getPropertyValue("--draft-height-desktop");
      if (value) localStorage.rexDraftHeight = value;
    };
    grip.ondblclick = () => {
      dialog.style.removeProperty("--draft-height-desktop");
      localStorage.removeItem("rexDraftHeight");
    };
  }
  function update() {
    const busy = !!sending;
    const hasDraft = !!(text.value || attachments.length);
    for (const button of [open, mobile]) {
      const hint = hasDraft
        ? "继续编辑草稿"
        : button === mobile
          ? "写消息"
          : root.classList.contains("slowLink") ? "本地编辑" : "打开输入框";
      if (button.dataset.msgTitle === hint) continue;
      button.classList.toggle("hasDraft", hasDraft);
      if (button === mobile) setMessage(button.querySelector("span"), hint);
      button.dataset.msgTitle = hint;
      button.title = tr(hint);
      button.setAttribute("aria-label", button.title);
    }
    insert.disabled = busy || !hasDraft;
    send.disabled = busy || (!text.value.trim() && !attachments.length);
    attach.disabled = picker.disabled = text.readOnly = busy;
    cancel.hidden = !busy;
    items.inert = busy;
  }
  const attachmentDir = "/tmp";
  function draw() {
    items.replaceChildren();
    for (const item of attachments) {
      const button = element("button", "", items);
      element("span", item.file.name, button);
      icon(button, "x");
      button.setAttribute("aria-label", tr("移除附件") + " " + item.file.name);
      button.title = item.path || item.file.name;
      button.classList.toggle("uploaded", !!item.path);
      button.onclick = () => {
        attachments.splice(attachments.indexOf(item), 1);
        draw();
        text.focus();
      };
    }
    note.textContent = attachments.length
      ? tr("确认时上传到目标机器的 {dir}，文件会保留在该机器上").replace(
          "{dir}",
          attachmentDir,
        )
      : "";
    update();
  }
  function show() {
    if (!writableTerminal()) return false;
    title.textContent = [
      displayHost(pane.target.host),
      pane.target.label,
      workInfo(pane.target)?.conversation,
    ]
      .filter(Boolean)
      .join(" · ");
    title.title = title.textContent;
    update();
    if (!dialog.open) dialog.show();
    text.focus();
    return true;
  }
  function addFiles(selected) {
    if (sending || !show()) return;
    for (const file of selected) attachments.push({ file });
    draw();
  }
  function cancelSend() {
    if (!sending) return;
    const work = sending;
    sending = null;
    work.stop?.();
    note.textContent = tr("已取消发送，已上传的文件保留在目标机器");
    update();
  }
  function upload(work, item) {
    const host = pane.target.host;
    // A random, single-component name keeps attachments out of the project
    // and avoids treating the local filename as a path or executable text.
    const name = Array.from(item.file.name.replace(/[^\p{L}\p{N}._-]/gu, "_"))
      .slice(-48)
      .join("");
    const path = attachmentDir + "/portico-" + crypto.randomUUID() + "-" + name;
    return new Promise((resolve, reject) => {
      const abort = transfers.enqueue(
        host,
        path,
        item.file,
        (status) => {
          if (status === "上传完成") {
            if (work !== sending) return;
            item.path = path;
            resolve();
          } else reject(Error(tr(status)));
        },
      );
      work.stop = () => {
        abort();
        reject(Error(tr("已取消")));
      };
    });
  }
  async function submit(enter) {
    const term = writableTerminal();
    if (sending || suggestions.busy() || !dialog.open || !term || (enter ? send : insert).disabled)
      return;
    if (!term.modes.bracketedPasteMode && text.value.includes("\n")) {
      const ok = await askConfirm(enter ? send : insert, {
        title: tr("确认多行粘贴"),
        detail: tr("多行文本可能执行命令，确认粘贴？"),
        accept: tr(enter ? "发送并回车" : "仅插入"),
      });
      if (!ok || sending || !dialog.open || term !== writableTerminal()) return;
    }
    const work = (sending = {});
    update();
    try {
      for (const [index, item] of attachments.entries()) {
        if (item.path) continue;
        note.textContent =
          tr("上传中") +
          " " +
          (index + 1) +
          " / " +
          attachments.length +
          " · " +
          item.file.name;
        await upload(work, item);
        if (work !== sending) return;
        if (!dialog.open || term !== writableTerminal())
          throw Error(tr("终端已变化，未发送"));
        draw();
      }
      if (!dialog.open || term !== writableTerminal())
        throw Error(tr("终端已变化，未发送"));
      if (attachments.length && (document.hidden || !document.hasFocus())) {
        note.textContent = tr("上传完成，请确认后发送");
        return;
      }
      const paths = attachments.map((item) => quotePath(item.path)).join(" ");
      const space = paths && text.value && !/\s$/.test(text.value) ? " " : "";
      term.paste(text.value + space + paths);
      if (enter) term.input("\r");
      text.value = "";
      attachments = [];
      draw();
      dialog.close();
    } catch (err) {
      if (work === sending)
        note.textContent = tr("上传未完成，未插入路径") + " · " + err.message;
    } finally {
      if (work === sending) {
        sending = null;
        update();
      }
    }
  }
  attach.onclick = () => files.click();
  files.onchange = () => {
    addFiles(files.files);
    files.value = "";
  };
  text.onpaste = (e) => {
    const images = Array.from(e.clipboardData.files);
    if (!images.length) return;
    e.preventDefault();
    addFiles(images);
  };
  picker.onclick = () => pickPaths(pane, text);
  mobile.onclick = open.onclick = show;
  dialog.querySelector("header button").onclick = () => dialog.close();
  cancel.onclick = cancelSend;
  dialog.onclose = () => {
    if (dialog.open) return;
    suggestions.close();
    cancelSend();
    if (!small.matches && !open.hidden) writableTerminal()?.focus();
  };
  dialog.addEventListener("keydown", (e) => {
    if (e.isComposing || e.keyCode === 229) return;
    if (e.key === "Escape") {
      if (!atMenu.hidden) {
        e.preventDefault();
        e.stopPropagation();
        suggestions.close();
        return;
      }
      if (
        $("#pathPicker").open ||
        document.querySelector(":popover-open")
      )
        return;
      e.preventDefault();
      e.stopPropagation();
      dialog.close();
    }
  });
  text.oninput = (e) => {
    update();
    if (e.isComposing) suggestions.close();
    else suggestions.detect();
  };
  text.onkeydown = (e) => {
    if (e.isComposing || e.keyCode === 229 || suggestions.handle(e)) return;
    if (e.key === "Enter" && (e.ctrlKey || e.metaKey) && !e.altKey && !e.shiftKey) {
      e.preventDefault();
      if (!e.repeat) submit(true);
    }
  };
  insert.onclick = () => submit(false);
  send.onclick = () => submit(true);
  function enable(writable) {
    // A tab can resume several writers. Reopen the editor only when this
    // pane is focused, even if the access reply arrives much later.
    returning =
      writable && !small.matches && resumeDraft.has(pane.target);
    if (writable) resumeDraft.delete(pane.target);
    open.hidden = mobile.hidden = !writable;
    if (!writable) {
      suggestions.close();
      cancelPathPick(pane);
      cancelSend();
      dialog.close();
    }
  }
  return {
    enable,
    cancelSend,
    show,
    update,
    editingDraft() {
      return !small.matches && !sending && (returning || (editing && dialog.open));
    },
    restoreFocus() {
      if (returning) return show();
      if (!editing || !dialog.open || !writableTerminal()) return false;
      text.focus({ preventScroll: true });
      return true;
    },
    hasDraft: () => !!(text.value || attachments.length),
    read: () => ({ value: text.value, files: attachments.map((item) => item.file) }),
    toggle() {
      if (dialog.open) dialog.close();
      else show();
    },
    attach: addFiles,
    restore() {
      const index = detachedDrafts.findIndex(({ target }) =>
        samePane(target, pane.target),
      );
      if (index < 0) return;
      const [saved] = detachedDrafts.splice(index, 1);
      text.value = saved.value;
      text.setSelectionRange(...saved.cursor);
      attachments = saved.items;
      draw();
    },
    append(value) {
      if (sending || !show()) return false;
      suggestions.close();
      const end = text.value.length;
      text.setRangeText((end ? "\n" : "") + value, end, end, "end");
      update();
      return true;
    },
    insert(value) {
      if (sending || !show()) return;
      suggestions.close();
      text.setRangeText(value, text.selectionStart, text.selectionEnd, "end");
      update();
    },
    reset() {
      enable(false);
      if (pane.target && (text.value || attachments.length)) {
        detachedDrafts.unshift({
          target: pane.target,
          value: text.value,
          cursor: [
            text.selectionStart,
            text.selectionEnd,
            text.selectionDirection,
          ],
          items: attachments,
        });
        if (detachedDrafts.length > 16) detachedDrafts.pop();
      }
      text.value = "";
      attachments = [];
      draw();
    },
  };
}

export function initTerminal() {
  appleClipboard = /Mac|iPad|iPhone/.test(navigator.platform);
  commandModifier = appleClipboard ? "⌘⇧" : "Ctrl+Shift+";
}

export { appleClipboard, commandModifier, detachedDrafts };
