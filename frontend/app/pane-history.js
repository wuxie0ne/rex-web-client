import { samePane } from "../workspace/target.ts";
import { form } from "./auth.js";
import { $ } from "./dom.js";
import { tr } from "./i18n.js";
import { machine } from "./machines.js";
import { routeName } from "./session-list.js";
import { layoutReady, locatePane, selectTab, selectedTab, useWorkspace } from "./tabs.js";
import { currentTarget, focusPane, navigate, panels } from "./workspace.js";

let paneHistory;

export function initPaneHistory() {
  // Desktop navigation stays in this page. A history entry identifies an
  // existing pane, never an instruction to reopen one or resume its input.

  const back = { button: $("#paneBack"), label: "后退到窗格", glyph: "back", list: [] };
  const forward = { button: $("#paneForward"), label: "前进到窗格", glyph: "right", list: [] };
  let here;

  function push(stack, target) {
    if (!target || samePane(stack.list.at(-1), target)) return;
    stack.list.push(target);
    if (stack.list.length > 32) stack.list.shift();
  }

  // Resolve again after moves or a layout update from another browser.
  // In particular, two revisions of the same path are different views.
  function locate(target) {
    if (!target || !machine(target.host)?.available) return;
    return locatePane(target);
  }

  function go(stack, expected) {
    if (!layoutReady || !form.hidden || !samePane(expected, stack.list.at(-1))) return;
    const found = locate(expected);
    if (!found || samePane(currentTarget(), expected)) return sync();
    const { tab, group, leaf } = found;
    const pane = tab === selectedTab &&
      [...panels].find((p) => samePane(p.target, leaf.target));
    if (!pane && tab === selectedTab) return;
    push(stack === back ? forward : back, currentTarget());
    here = stack.list.pop();
    // Select the existing location without filling a blank split.
    if (pane) {
      navigate("panes");
      focusPane(pane);
      pane.focus();
    } else {
      useWorkspace(group);
      selectTab(tab, { focus: leaf });
    }
  }

  function item(stack) {
    const target = stack.list.at(-1);
    const found = locate(target);
    if (!found) return;
    const live = found.leaf.target;
    const detail = [routeName(live), found.group.name, live.view?.path].filter(Boolean).join(" · ");
    return { label: stack.label, glyph: stack.glyph, detail, run: () => go(stack, target) };
  }

  function paint() {
    for (const stack of [back, forward]) {
      const action = item(stack);
      const button = stack.button;
      button.disabled = !action;
      button.setAttribute("aria-label", tr(stack.label));
      button.title = [tr(stack.label), action?.detail].filter(Boolean).join(" · ");
      button.onclick = action?.run || null;
    }
  }

  function sync(fromPeer = false) {
    // Called after the final layout is assembled. Hover previews, cached
    // connections and background events are not new user visits.
    if (!samePane(currentTarget(), here)) {
      if (!fromPeer && locate(here)) {
        push(back, here);
        forward.list.length = 0;
      }
      here = currentTarget();
    }
    for (const stack of [back, forward]) {
      stack.list = stack.list.filter(locate);
      while (samePane(stack.list.at(-1), currentTarget())) stack.list.pop();
    }
    paint();
  }

  function clear() {
    back.list.length = forward.list.length = 0;
    here = null;
    paint();
  }

  window.addEventListener("portico-language", paint);
  paint();
  paneHistory = { sync, clear, actions: () => [item(back), item(forward)].filter(Boolean) };
}

export { paneHistory };
