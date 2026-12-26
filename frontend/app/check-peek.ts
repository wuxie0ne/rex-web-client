import { samePane } from "../workspace/target.ts";
import { form } from "./auth.ts";
import { $, element, icon } from "./dom.ts";
import { acceptsDraft, addToDraft, draftUnavailable } from "./draft-target.ts";
import { tr } from "./i18n.ts";
import { displayHost } from "./machines.ts";
import { workInfo } from "./overview.ts";
import { taskChecks } from "./task-checks.ts";
import { taskStore } from "./task-store.ts";
import { downloadCapture } from "./terminal-tools.ts";
import { active, currentTarget, page, positionPopup } from "./workspace.ts";

let checkPeek;

export function initCheckPeek() {
  // Inspect a recorded check while the terminal keeps its exact grid. Neither
  // the original run nor the receiving draft follows later focus changes.


  function button(parent, label, glyph, action, compact = false) {
    const el = element("button", compact ? "" : tr(label), parent);
    el.type = "button";
    if (compact) el.title = tr(label);
    if (glyph) icon(el, glyph);
    el.onclick = action;
    return el;
  }

  // A pointer click borrows focus from the actual editor or terminal.
  // Keyboard activation leaves the trigger itself as the return address.
  function keepFocus(event) {
    if (page === "panes") event.preventDefault();
  }

  function show(task, run, panel, opener, previous = document.activeElement) {
    if (!form.hidden || !task || !run || task.id !== run.task_id) return;
    const target = panel?.target, generation = panel?.generation, origin = page;
    const destination = target && taskStore.find(target)?.id === task.id;
    const same = () => page === "panes" && active === panel &&
      panel?.generation === generation && samePane(currentTarget(), target);
    const canAppend = () => destination && same() && acceptsDraft(panel) &&
      taskStore.find(target)?.id === task.id;
    const card = element("section", "", $("main"));
    card.className = "floating checkSnapshot";
    card.popover = "auto";
    card.role = "dialog";
    card.setAttribute("aria-label", tr("验证结果") + " · " + run.name);
    card.dataset.run = run.id;
    card.dataset.state = run.state;
    const header = element("header", "", card);
    const state = taskChecks.status(run) +
      (Number.isInteger(run.exit_code) ? " · " + run.exit_code : "");
    element("strong", state, header);
    element("bdi", run.name, header);
    function restoreFocus() {
      const live = same();
      if (live && previous.isConnected && previous !== document.body) {
        (previous as HTMLElement).focus({ preventScroll: true });
        if (document.activeElement === previous) return;
      }
      // Acknowledgement can remove the alert. Never substitute a pane's
      // default input when the user was editing a now-absent comment.
      const trigger = opener?.offsetWidth && (!target || live) ? opener : $("#inboxOpen");
      (trigger.offsetWidth ? trigger : $("#sidebar")).focus({ preventScroll: true });
    }
    function close() {
      // hidePopover() can focus the previous PTY and reactivate its pane.
      // Restore first, unless focus moved while acknowledgement was pending.
      if (form.hidden && origin === page &&
          (card.contains(document.activeElement) || document.activeElement === document.body))
        restoreFocus();
      card.hidePopover();
    }
    button(header, "关闭", "x", close, true);
    const time = new Date(run.started).toLocaleString(document.documentElement.lang,
      { dateStyle: "short", timeStyle: "short" });
    const source = [displayHost(run.source.host), run.cwd, time];
    element("bdi", source.join(" · "), card).className = "checkSource";
    taskChecks.reviewInfo(card, task, run, (record) => {
      if (!card.matches(":popover-open") || origin !== page || (target && !same())) return;
      card.hidePopover();
      show(task, record, target ? panel : null, opener, previous);
    });
    if (run.state === "unknown")
      element("small", tr("请先核对会话列表，避免重复运行") + " · " + run.label, card);
    const output = element("pre", "", card);
    output.setAttribute("aria-label", tr("验证输出"));
    output.tabIndex = 0;
    const tools = element("div", "", card);
    const caption = element("small", "", tools);
    const download = button(tools, "下载输出", "download", () =>
      downloadCapture(data, run.target), true);
    download.hidden = true;
    const refresh = button(tools, "刷新", "refresh", read, true);
    const acknowledge = button(tools, "标记已读", "check", async () => {
      acknowledge.disabled = true;
      try {
        await taskStore.check(task.id, { action: "acknowledge", id: run.id });
        if (card.matches(":popover-open")) close();
      } catch (error) {
        acknowledge.disabled = false;
        caption.textContent = error.message;
      }
    });
    acknowledge.hidden = !taskChecks.summary(task).alerts.some((r) => r.id === run.id);
    const footer = element("footer", "", card);
    const to = element("div", "", footer);
    if (destination) {
      const hint = canAppend() ? "草稿目标" : draftUnavailable(panel);
      element("small", tr(hint), to);
      const info = workInfo(target);
      const name = info?.conversation || info?.work || info?.session || target.label;
      element("bdi", displayHost(target.host) + " / " + name, to);
    } else element("small", tr("请先打开此任务中的可编辑窗格"), to);
    const append = button(footer, "将摘要加入草稿", "pencil", () => {
      if (!canAppend()) {
        append.disabled = true;
        to.textContent = tr("草稿目标已变化，请重新打开验证结果");
        return;
      }
      card.hidePopover();
      addToDraft(panel, taskChecks.digest(task, [run]));
    });
    append.className = "primary";
    append.disabled = !canAppend();
    append.title = tr("仅附验证摘要，不含命令和输出");
    let request, data;
    async function read() {
      request?.abort();
      request = new AbortController();
      const { signal } = request;
      download.hidden = true;
      refresh.disabled = true;
      caption.textContent = "";
      output.textContent = tr("加载中…");
      try {
        const latest = await taskChecks.output(run.target,
          AbortSignal.any([signal, AbortSignal.timeout(15000)]));
        if (signal.aborted) return;
        data = latest.blob;
        output.textContent = latest.text;
        output.scrollTop = output.scrollHeight;
        caption.textContent = latest.caption || tr("验证输出");
        download.hidden = false;
      } catch {
        if (!signal.aborted) output.textContent = tr("无法读取验证输出");
      } finally {
        if (!signal.aborted) refresh.disabled = false;
      }
    }

    const place = () => {
      const rect = $("#terminalPanel").getBoundingClientRect();
      const left = same() && panel.root.getBoundingClientRect().left - rect.left > card.offsetWidth;
      positionPopup(card, left ? rect.left : innerWidth - card.offsetWidth - 12,
        rect.height ? rect.top : 12);
    };
    const observer = new ResizeObserver(place);
    card.onbeforetoggle = (e) => {
      if (e.newState !== "closed") return;
      request?.abort();
      observer.disconnect();
      window.removeEventListener("resize", place);
    };
    card.ontoggle = () => {
      if (!card.matches(":popover-open")) card.remove();
    };
    card.onkeydown = (event) => {
      if (event.key !== "Escape") return;
      event.preventDefault();
      event.stopPropagation();
      close();
    };
    card.showPopover();
    observer.observe(card);
    window.addEventListener("resize", place);
    place();
    output.focus({ preventScroll: true });
    if (run.target && !run.closed) read();
    else {
      output.textContent = tr("此验证没有可用的输出");
      refresh.hidden = true;
    }
  }
  checkPeek = { show, keepFocus };
}

export { checkPeek };
