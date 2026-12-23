// Owns persistent waiting-pane triage controls, the sidebar attention inbox
// (with inline tail peek), and waiting-pane keyboard cycling.
(() => {
  const priorities = ["blocked", "error", "review", "working", "done", "idle", "unknown"];
  let attentionCollapsed = false;
  let lastItems = [];

  function targetOf(item) {
    return {
      host: item.host,
      session_id: item.session_id,
      block_id: item.block_id,
      label: item.session,
    };
  }

  function next(step = 1) {
    const pending = window.waitingPanes?.() || [];
    if (!pending.length) return;
    const index = pending.findIndex((t) => samePane(t, current));
    if (index < 0) return visitPane(step < 0 ? pending.at(-1) : pending[0]);
    visitPane(pending[(index + step + pending.length) % pending.length]);
  }

  function renderBadges(count) {
    const triage = $("#triageWaiting");
    if (triage) {
      triage.hidden = !count;
      if (count) {
        const text = tr("待处理") + " " + count;
        triage.title = tr("下一个待处理") + " · " + text;
        triage.setAttribute("aria-label", triage.title);
        const label =
          triage.querySelector("span") || element("span", "", triage);
        label.textContent = text;
      }
    }
    for (const btn of document.querySelectorAll(".phoneNextWaiting")) {
      btn.hidden = !count;
      if (count) {
        btn.dataset.tasks = count;
        btn.title = tr("下一个待处理") + " · " + count;
        btn.setAttribute("aria-label", btn.title);
      } else delete btn.dataset.tasks;
    }
  }

  function renderAttention(items) {
    const box = $("#attentionBox");
    if (!box) return;
    const urgent = items
      .filter((item) => item.waitSince)
      .sort(
        (a, b) => priorities.indexOf(a.state) - priorities.indexOf(b.state),
      );
    const horizontal =
      !small.matches && ["top", "bottom"].includes(prefs.placement);
    const searching = !!$("#search")?.value?.trim();
    if (!urgent.length || horizontal || searching || small.matches) {
      box.hidden = true;
      box.replaceChildren();
      return;
    }
    box.hidden = false;
    const frag = document.createDocumentFragment();
    const head = element("button", "", frag);
    head.className = "attentionHead";
    head.setAttribute("aria-expanded", String(!attentionCollapsed));
    icon(head, attentionCollapsed ? "right" : "down");
    element("b", tr("需要关注"), head);
    element("span", String(urgent.length), head).className = "attentionCount";
    head.onclick = () => {
      attentionCollapsed = !attentionCollapsed;
      renderAttention(lastItems);
    };
    if (!attentionCollapsed) {
      const listEl = element("div", "", frag);
      listEl.className = "attentionList";
      for (const item of urgent.slice(0, 6)) {
        const wrap = element("div", "", listEl);
        wrap.className = "attentionWrap";
        const row = element("button", "", wrap);
        row.className = "attentionRow";
        row.dataset.state = item.state;
        const badge = element("i", "", row);
        hostBadge(badge, machine(item.host));
        const body = element("div", "", row);
        const task = window.ade?.find(item)?.title;
        const title = item.conversation || (task && item.session) || item.work || item.session;
        element("b", terminalName(title, item), body);
        element(
          "small",
          [item.status, displayHost(item.host), task].filter(Boolean).join(" · "),
          body,
        );
        row.title = [title, item.status, displayHost(item.host), item.cwd, task]
          .filter(Boolean)
          .join(" · ");
        row.onclick = (e) => item.state === "review" && isAgent(item)
          ? window.agents.showReport(targetOf(item)) : visitPane(targetOf(item), e.shiftKey);
        if (isAgent(item)) continue;
        const peek = element("button", "", wrap);
        peek.type = "button";
        peek.className = "attentionPeek";
        peek.title = tr("预览终端尾部");
        peek.setAttribute("aria-label", peek.title);
        icon(peek, "eye");
        let peekCtrl = null;
        peek.onclick = async (e) => {
          e.stopPropagation();
          const existing = wrap.querySelector(".attentionSnippet");
          if (existing) {
            peekCtrl?.abort();
            existing.remove();
            return;
          }
          const pre = element("pre", tr("加载中…"), wrap);
          pre.className = "attentionSnippet";
          if (!supportsTerminal(item.host, "format")) {
            pre.textContent = tr("需要支持此功能的 Rex 版本");
            return;
          }
          peekCtrl = new AbortController();
          try {
            const res = await fetch(
              terminalURL(targetOf(item), "terminal/capture", {
                format: "text",
              }),
              { signal: peekCtrl.signal },
            );
            if (!res.ok) throw Error();
            const text = await res.text();
            if (peekCtrl.signal.aborted) return;
            const lines = text
              .split("\n")
              .filter((line) => line.trim().length > 0);
            pre.textContent = lines.length
              ? lines.slice(-6).join("\n")
              : tr("无输出");
          } catch {
            if (!peekCtrl.signal.aborted)
              pre.textContent = tr("读取失败，请重试");
          }
        };
      }
    }
    box.replaceChildren(frag);
  }

  function render(items, blockedCount) {
    lastItems = items || [];
    const count =
      blockedCount ?? lastItems.filter((item) => item.state === "blocked").length;
    renderBadges(count);
    renderAttention(lastItems);
  }

  function clear() {
    lastItems = [];
    renderBadges(0);
    renderAttention([]);
  }

  window.triage = { render, next, clear };
  window.nextWaitingPane = next;
  if ($("#triageWaiting")) $("#triageWaiting").onclick = () => next(1);
  $("#search")?.addEventListener("input", () => renderAttention(lastItems));
})();
