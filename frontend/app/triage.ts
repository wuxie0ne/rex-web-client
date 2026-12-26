import { isAgent, samePane } from "../workspace/target.ts";
import { agents } from "./agents.ts";
import { checkPeek } from "./check-peek.ts";
import { $, element, icon } from "./dom.ts";
import { tr } from "./i18n.ts";
import { displayHost, hostBadge, machine } from "./machines.ts";
import { activityTarget, openActivity, waitingPanes } from "./overview.ts";
import { terminalSnapshot } from "./sessions.ts";
import { taskChecks } from "./task-checks.ts";
import { ade } from "./tasks.ts";
import { active, currentTarget, page, prefs, small, visitPane } from "./workspace.ts";

let triageApi;
let nextWaitingPane;

export function initTriage() {
  // Owns persistent waiting-pane triage controls, the sidebar attention inbox
  // (with inline tail peek), and waiting-pane keyboard cycling.
  (() => {


    function next(step = 1) {
      const pending = waitingPanes?.() || [];
      if (!pending.length) return;
      const index = pending.findIndex((t) => samePane(t, currentTarget()));
      if (index < 0) return visitPane(step < 0 ? pending.at(-1) : pending[0]);
      visitPane(pending[(index + step + pending.length) % pending.length]);
    }

    // The shortcut cycles actual blocked panes, even when their task was snoozed.
    function waiting(count) {
      const triage = $("#triageWaiting");
      if (triage) {
        triage.hidden = !count;
        if (count) {
          const text = tr("待回复") + " " + count;
          triage.title = tr("下一个待处理") + " · " + text;
          triage.setAttribute("aria-label", triage.title);
          const label =
            triage.querySelector("span") || element("span", "", triage);
          label.textContent = text;
        }
      }
      for (const btn of document.querySelectorAll<HTMLButtonElement>(".phoneNextWaiting")) {
        btn.hidden = !count;
        if (count) {
          btn.dataset.tasks = count;
          btn.title = tr("下一个待处理") + " · " + count;
          btn.setAttribute("aria-label", btn.title);
        } else delete btn.dataset.tasks;
      }
    }

    const box = $("#attentionBox"),
      head = element("button", "", box),
      list = element("div", "", box);
    head.className = "attentionHead";
    list.className = "attentionList";
    const heading = element("b", "", head),
      count = element("span", "", head);
    count.className = "attentionCount";

    function collapse(value) {
      list.hidden = value;
      head.setAttribute("aria-expanded", String(!value));
      head.querySelector("svg")?.remove();
      icon(head, value ? "right" : "down");
    }
    collapse(false);
    head.onclick = () => collapse(!list.hidden);

    function visibility() {
      box.hidden =
        !list.childElementCount ||
        small.matches ||
        ["top", "bottom"].includes(prefs.placement) ||
        !!$("#search").value.trim();
    }

    function addPeek(wrap, item) {
      const peek = element("button", "", wrap);
      peek.type = "button";
      peek.className = "attentionPeek";
      icon(peek, "eye");
      let controller;
      peek.onclick = async () => {
        const existing = wrap.querySelector(".attentionSnippet");
        if (existing) {
          controller?.abort();
          existing.remove();
          return;
        }
        const pre = element("pre", tr("加载中…"), wrap);
        pre.className = "attentionSnippet";
        controller = new AbortController();
        const { signal } = controller;
        try {
          const res = await terminalSnapshot(activityTarget(item), signal);
          const text = await res.text();
          if (signal.aborted) return;
          const lines = text.split("\n").filter((line) => line.trim().length > 0);
          pre.textContent = lines.length ? lines.slice(-6).join("\n") : tr("无输出");
        } catch {
          if (!signal.aborted) pre.textContent = tr("读取失败，请重试");
        }
      };
      return () => controller?.abort();
    }

    function entry(group) {
      const wrap = element("div", "", list);
      wrap.className = "attentionWrap";
      const row = element("button", "", wrap);
      row.className = "attentionRow";
      const badge = element("i", "", row);
      const body = element("div", "", row);
      const name = element("b", "", body);
      const summary = element("small", "", body);
      const item = group.urgent[0];
      if (!group.multiple && isAgent(item) && item.state === "blocked")
        agents.permissionButton(wrap, activityTarget(item), true);
      const cancel = item && !group.multiple && !isAgent(item)
        ? addPeek(wrap, item)
        : null;
      return { wrap, row, badge, name, summary, cancel };
    }

    function update(view, group) {
      const { wrap, row, badge, name, summary } = view;
      const { title, label, alert, urgent, multiple, task } = group;
      const item = urgent[0];
      const host = alert?.source.host || item?.host || task?.targets[0]?.host;
      row.dataset.state = group.state;
      hostBadge(badge, host && machine(host));
      name.textContent = [title, multiple].filter(Boolean).join(" · ");
      const pane = item?.session;
      summary.textContent = [
        alert || !item ? label : item.status,
        alert?.name || (pane !== title && pane),
        host && displayHost(host),
      ].filter(Boolean).join(" · ");
      row.title = [
        title,
        ...urgent.map((i) => [i.status, i.session, displayHost(i.host), i.cwd].join(" · ")),
        ...group.runs.alerts.map((r) => [taskChecks.status(r), r.name, displayHost(r.source.host), r.cwd].join(" · ")),
        !item && !alert && label,
      ].filter(Boolean).join("\n");
      row.onmousedown = !multiple && alert ? checkPeek.keepFocus : null;
      row.onclick = () => {
        if (multiple || (!alert && !item)) return ade.open("inbox", group.id);
        if (alert)
          return checkPeek.show(task, alert, page === "panes" ? active : null, row);
        openActivity(item);
      };
      const peek = wrap.querySelector(".attentionPeek");
      if (peek) {
        peek.title = tr(isAgent(item) ? "核对授权" : "预览终端尾部");
        peek.setAttribute("aria-label", peek.title);
      }
    }

    const entries = new Map();
    function render(groups) {
      const total = groups.length;
      const badge = $("#inboxOpen b");
      badge.hidden = !total;
      badge.textContent = String(total);
      const open = $("#overviewOpen");
      if (total) open.dataset.tasks = total;
      else delete open.dataset.tasks;
      open.setAttribute(
        "aria-label",
        tr("总览") + (total ? " · " + tr("需要关注") + " " + total : ""),
      );
      const title = (total ? "(" + total + ") " : "") + tr("Portico · 工作台");
      if (document.title !== title) document.title = title;
      heading.textContent = tr("需要关注");
      box.setAttribute("aria-label", heading.textContent);
      count.textContent = String(total);

      // Keep focus, open inline previews and the check dialog's return target
      // across background activity. A changed incident gets a fresh button.
      const live = new Set(groups.map((group) => group.incident));
      for (const [key, view] of entries) {
        if (live.has(key)) continue;
        view.cancel?.();
        view.wrap.remove();
        entries.delete(key);
      }
      groups.forEach((group, i) => {
        const view = entries.get(group.incident) || entry(group);
        entries.set(group.incident, view);
        update(view, group);
        if (list.children[i] !== view.wrap)
          list.insertBefore(view.wrap, list.children[i]);
      });
      visibility();
    }

    function clear() {
      waiting(0);
      render([]);
    }

    triageApi = { render, waiting, next, clear };
    nextWaitingPane = next;
    $("#triageWaiting").onclick = () => next(1);
    $("#search").addEventListener("input", visibility);
  })();
}

export { triageApi as triage, nextWaitingPane };
