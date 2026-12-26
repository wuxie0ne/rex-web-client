import { $, icons } from "./dom.ts";
import { tr } from "./i18n.ts";
import { paneHistory } from "./pane-history.ts";
import { active, contextActions, page, placeSettings, small } from "./workspace.ts";

// This is a local presentation choice. Keep the sidebar preference, split
// tree, maximized pane, and live views intact when changing the chrome.
export function isImmersive() {
  return $("main").classList.contains("immersive");
}

function render() {
  const mode = isImmersive();
  const button = $("#immersion");
  button.title = tr(mode ? "退出沉浸模式" : "进入沉浸模式");
  button.setAttribute("aria-label", button.title);
  button.setAttribute("aria-pressed", String(mode));
  button.querySelector("path").setAttribute("d", mode ? icons.leaveFocus : icons.focusMode);
}

export function toggleImmersive() {
  if (small.matches || page !== "panes") return;
  $("main").classList.toggle("immersive");
  placeSettings();
  render();
  active?.focus();
}

export function initImmersion() {
  $("#immersion").onclick = toggleImmersive;
  render();
  window.addEventListener("portico-language", render);
  small.addEventListener("change", () => {
    $("main").classList.remove("immersive");
    render();
  });

  // Reuse the exact actions and permissions of the full toolbar. A narrow
  // docked inspector can leave less room here than the viewport suggests.
  const more = $("#layoutMore");
  contextActions(more, () => {
    const actions = ["splitX", "splitY", "zoom", "paneChanges"].flatMap((id) => {
      const button = $("#" + id);
      if (button.getClientRects().length) return [];
      const label = button.getAttribute("aria-label") || button.title;
      return [[label, button.dataset.icon, button.disabled ? null : () => button.click()]];
    });
    const history = paneHistory.actions().map(({ label, glyph, run, detail }) =>
      [tr(label), glyph, run, false, detail]);
    return [...actions, null, ...history];
  }, more);
}
