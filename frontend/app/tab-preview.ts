import { tabLeaves } from "../workspace/layout.ts";
import { isAgent } from "../workspace/target.ts";
import { form } from "./auth.ts";
import { $, element, icon } from "./dom.ts";
import { countLabel, tr } from "./i18n.ts";
import { displayHost } from "./machines.ts";
import { workInfo } from "./overview.ts";
import { paneLabel } from "./session-list.ts";
import { draggingTab, layoutReady, selectTab, selectedTab, tabStrip, terminalTabs } from "./tabs.ts";
import { resourceKinds, resourceRevision } from "./views.ts";
import { active, focusPaneIndex, page, small } from "./workspace.ts";

let tabPreview;

export function initTabPreview() {
  // A preview only reads the local split tree and the existing activity cache.
  // Even a read-only mount would resize or connect a terminal on another host.
  const box = $("#tabPreview");
  let shown, timer;
  function description(targets) {
    const panes = targets.map((t) => {
      const info = workInfo?.(t);
      return [paneLabel(t, info), displayHost(t.host), t.view?.path || info?.cwd]
        .filter(Boolean).join(" · ");
    });
    return [tr("按 ↓ 选择窗格"), ...panes].join(". ");
  }

  function hide() {
    clearTimeout(timer);
    if (!shown) return;
    shown = null;
    box.hidden = true;
    box.replaceChildren();
  }
  function leave() {
    clearTimeout(timer);
    if (!box.contains(document.activeElement))
      timer = setTimeout(hide, 160);
  }
  function available(tab) {
    return layoutReady && page === "panes" && form.hidden && !small.matches &&
      terminalTabs.includes(tab) && tab.button.offsetWidth && !draggingTab &&
      !tabStrip.querySelector("input") && $("#contextActions").hidden &&
      !$("dialog[open]:not(.terminalDraft),:popover-open");
  }
  function matches(state) {
    if (state !== shown || selectedTab !== state.owner || !available(state.tab)) return false;
    const live = tabLeaves(state.tab.layout);
    return live.length === state.rows.length && state.rows.every(({ leaf, target }, i) =>
      live[i] === leaf && live[i].target === target);
  }

  function open(state, index) {
    if (state !== shown) return;
    if (!matches(state)) return hide();
    const { tab, rows } = state;
    const { leaf } = rows[index];
    hide();
    if (tab !== selectedTab) selectTab(tab, { focus: leaf });
    else if (rows.length === 1) active.focus();
    else focusPaneIndex(index);
  }
  function position() {
    const rect = shown.tab.button.getBoundingClientRect();
    const strip = tabStrip.getBoundingClientRect();
    if (rect.right <= strip.left || rect.left >= strip.right) return hide();
    const top = Math.round(rect.bottom + 3);
    box.style.top = top + "px";
    box.style.maxHeight = Math.max(0, innerHeight - top - 8) + "px";
    box.style.left = Math.max(8, Math.min(rect.left, innerWidth - box.offsetWidth - 8)) + "px";
  }

  function sketch(parent, node, rows) {
    const el = element("span", "", parent);
    if (node.children) {
      el.style.flexDirection = node.direction === "horizontal" ? "row" : "column";
      const [a, b] = node.children.map((child) => sketch(el, child, rows));
      a.style.flexGrow = node.ratio;
      b.style.flexGrow = 2 - node.ratio;
    } else {
      const i = rows.findIndex((r) => r.leaf === node);
      const row = rows[i];
      row.tile = el;
      el.onclick = () => row.button.click();
      el.onpointerenter = () => row.button.classList.add("pointed");
      el.onpointerleave = () => row.button.classList.remove("pointed");
      row.button.onpointerenter = () => el.classList.add("pointed");
      row.button.onpointerleave = () => el.classList.remove("pointed");
      el.textContent = i + 1;
    }
    return el;
  }
  function paint(row) {
    const { target, leaf, button, name, host, path, status, program, tile } = row;
    const info = target && workInfo?.(target);
    const label = target ? paneLabel(target, info) : tr("空白窗格");
    const revision = target?.view?.base && resourceRevision(target.view.base, target.view.head);
    const secondary = info?.conversation === label ? info?.program : info?.conversation || info?.program;
    name.textContent = revision ? tr(target.view.head ? "提交比较" : "Git 变更") : label;
    host.textContent = target ? displayHost(target.host) : "";
    path.textContent = target?.view?.path || info?.cwd || "";
    path.title = path.textContent;
    program.textContent = revision || (secondary && secondary !== label ? secondary : "");
    program.classList.toggle("tabRevision", !!revision);
    status.textContent = info?.progressLabel || info?.status || "";
    status.dataset.state = info?.state || "";
    button.classList.toggle("lastFocus", !!leaf.active);
    tile?.classList.toggle("lastFocus", !!leaf.active);
    button.setAttribute("aria-label", [row.index + 1, name.textContent, host.textContent,
      program.textContent, path.textContent, status.textContent,
      leaf.active && tr(shown.tab === selectedTab ? "当前窗格" : "上次聚焦"),
    ].filter(Boolean).join(" · "));
  }
  function sync() {
    if (!shown) return;
    if (!matches(shown)) return hide();
    const { title, tab, rows, hint } = shown;
    title.textContent = tab.button.textContent;
    const active = rows.findIndex((r) => r.leaf.active);
    const last = active < 0 || rows.length === 1 ? "" :
      tr(tab === selectedTab ? "当前窗格" : "上次聚焦") + " " + (active + 1);
    hint.textContent = box.contains(document.activeElement) ? tr("↑ ↓ 选择 · Enter 打开 · Esc 返回")
      : tab.button === document.activeElement ? tr("按 ↓ 选择窗格")
      : [countLabel(rows.length, " 个窗格"), last].filter(Boolean).join(" · ");
    rows.forEach(paint);
    position();
  }

  function show(tab) {
    clearTimeout(timer);
    if (!available(tab)) return hide();
    if (shown?.tab === tab) return sync();
    hide();
    const header = element("div", "", box);
    const caption = element("div", "", header);
    const title = element("strong", "", caption);
    const hint = element("small", "", caption);
    box.setAttribute("aria-labelledby", tab.button.id);
    const rows = tabLeaves(tab.layout).map((leaf, index) => {
      const { target } = leaf;
      const button = element("button", "", box);
      button.type = "button";
      button.tabIndex = -1;
      const number = element("span", index + 1, button);
      number.className = "tabPaneNumber";
      const body = element("span", "", button);
      body.className = "tabPaneBody";
      const line = element("span", "", body);
      line.className = "tabPaneLine";
      icon(line, target?.view ? resourceKinds[target.view.kind][1] : isAgent(target) ? "chip" : "terminal");
      const name = element("bdi", "", line);
      const host = element("bdi", "", line);
      const status = element("small", "", line);
      const extra = element("span", "", body);
      extra.className = "tabPaneDetail";
      const program = element("bdi", "", extra);
      const tail = element("span", "", extra);
      tail.dir = "rtl";
      const path = element("bdi", "", tail);
      path.dir = "ltr";
      button.onclick = () => open(state, index);
      button.onkeydown = (e) => {
        if (e.ctrlKey || e.metaKey || e.altKey || e.shiftKey || e.isComposing) return;
        const { rows } = state;
        const step = { ArrowDown: 1, ArrowUp: -1 }[e.key];
        if (step) rows[(index + step + rows.length) % rows.length].button.focus();
        else if (e.key === "Home") rows[0].button.focus();
        else if (e.key === "End") rows.at(-1).button.focus();
        else if (/^[1-4]$/.test(e.key) && rows[e.key - 1]) open(state, e.key - 1);
        else return;
        e.preventDefault();
      };
      return { leaf, target, index, button, name, host, status, program, path };
    });
    const state = { tab, title, hint, owner: selectedTab, rows };
    shown = state;
    if (rows.length > 1) {
      const map = sketch(header, tab.layout, rows);
      map.className = "tabPaneMap";
      map.setAttribute("aria-hidden", "true");
    }
    box.hidden = false;
    sync();
  }
  function enter(tab) {
    show(tab);
    if (!shown) return;
    const rows = shown.rows;
    (rows.find((r) => r.leaf.active) || rows[0]).button.focus();
    if (shown) shown.hint.textContent = tr("↑ ↓ 选择 · Enter 打开 · Esc 返回");
  }
  function bind(tab) {
    const { button, close } = tab;
    button.onfocus = () => {
      if (button.matches(":focus-visible")) show(tab);
    };
    button.onpointerenter = (e) => {
      if (e.pointerType !== "mouse" || e.buttons || box.contains(document.activeElement)) return;
      clearTimeout(timer);
      if (shown) show(tab);
      else timer = setTimeout(() => show(tab), 350);
    };
    button.onpointerleave = leave;
    close.onpointerenter = leave;
  }

  box.onpointerenter = () => clearTimeout(timer);
  box.onpointerleave = leave;
  document.addEventListener("pointerdown", (e) => {
    if (!box.contains(e.target)) hide();
  }, true);
  document.addEventListener("focusin", (e) => {
    if (shown && e.target !== shown.tab.button && !box.contains(e.target)) hide();
  });
  document.addEventListener("keydown", (e) => {
    if (e.key !== "Escape" || e.isComposing) return;
    if (shown && box.contains(e.target)) {
      e.preventDefault();
      e.stopPropagation();
      shown.tab.button.focus({ preventScroll: true });
    }
    // A passive hover never consumes Escape from the foreground TUI.
    hide();
  }, true);
  document.addEventListener("beforetoggle", (e) => {
    if (e.newState === "open" && e.target instanceof Element && !e.target.matches(".terminalDraft")) hide();
  }, true);
  document.addEventListener("dragstart", hide, true);
  tabStrip.addEventListener("scroll", () => {
    if (shown && (shown.tab.button === document.activeElement || box.contains(document.activeElement)))
      position();
    else hide();
  });
  window.addEventListener("blur", hide);
  window.addEventListener("resize", hide);
  tabPreview = { bind, description, enter, hide, sync };
}

export { tabPreview };
