import { form } from "./auth.js";
import { updateQuick } from "./commands.js";
import { $, icon } from "./dom.js";
import { tr } from "./i18n.js";
import { ade } from "./tasks.js";
import { terminalCache } from "./terminal-cache.js";
import { active, page, panels, small } from "./workspace.js";

let terminalInput;

// The switch belongs to the page. Only draft focus follows a cached target.
let resumeDraft = new WeakSet();
export function resetDraftFocus() {
  resumeDraft = new WeakSet();
}

export function initPageInput() {
  sessionStorage.removeItem("rexObservers");
  terminalInput = (() => {
    const button = $("#terminalInputToggle");
    let enabled = sessionStorage.rexTerminalInput == null
      ? !small.matches
      : sessionStorage.rexTerminalInput === "true";

    // Move one button between surfaces. A viewport change never changes input.
    function place() {
      if (!small.matches) {
        const tools = $("#inspectorActions");
        if (button.nextElementSibling !== tools) tools.before(button);
      } else if (page === "panes" && active) {
        const bar = active.root.querySelector(".replyBar");
        if (button.parentElement !== bar) bar.append(button);
      } else if (button.nextElementSibling !== $("#newSession")) {
        $("#newSession").before(button);
      }
    }
    function render() {
      button.title = tr(enabled ? "锁定本页终端输入" : "开启本页终端输入");
      button.setAttribute("aria-pressed", String(enabled));
      button.textContent = tr(enabled ? "允许输入" : "输入锁定");
      icon(button, enabled ? "unlock" : "lock");
      button.setAttribute("aria-label", tr("本页终端输入"));
    }
    function set(value) {
      if (enabled === value) return;
      enabled = value;
      if (!enabled) resetDraftFocus();
      sessionStorage.rexTerminalInput = String(enabled);
      render();
      for (const pane of panels) pane.syncInput?.();
      for (const pane of terminalCache) pane.syncInput?.();
      updateQuick?.();
      if (page === "taskBoard") ade.refresh();
    }
    function toggle() {
      set(!enabled);
    }

    // One capture listener per event, regardless of the number of live panes.
    function warnLocked(e) {
      if (enabled || page !== "panes" || !form.hidden || !active?.term) return;
      if (e.target !== document.body &&
          !active.root.querySelector('[data-part="screen"]').contains(e.target)) return;
      if (e.type === "keydown" && (e.altKey || e.ctrlKey || e.metaKey ||
          (e.key.length !== 1 && !["Enter", "Backspace", "Delete", "Process"].includes(e.key)))) return;
      e.preventDefault();
      e.stopPropagation();
      if (e.repeat) return;
      active.notice(
        small.matches
          ? tr("本页输入已锁定，请轻触底栏的锁形按钮")
          : tr("本页输入已锁定，请点击顶部的锁形按钮"),
        "lock", 2400,
      );
    }
    for (const type of ["keydown", "beforeinput", "paste"])
      document.addEventListener(type, warnLocked, true);
    button.onclick = toggle;
    place();
    render();
    small.addEventListener("change", () => {
      place();
      render();
    });
    window.addEventListener("portico-language", render);
    return {
      get enabled() { return enabled; },
      place,
      set,
      reset() {
        sessionStorage.removeItem("rexTerminalInput");
        enabled = !small.matches;
        render();
      },
    };
  })();
}

export { resumeDraft, terminalInput };
