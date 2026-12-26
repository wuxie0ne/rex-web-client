import { isAgent, isTerminal } from "../workspace/target.ts";
import { tr } from "./i18n.js";
import { terminalInput } from "./page-input.js";
import { undoNotice } from "./sessions.js";

// Terminal drafts require a live input channel. Agent drafts are local text.
// Adding context must never unlock the page or submit a prompt.
export function canTypeInTerminal(pane) {
  return isTerminal(pane?.target) && !!pane.term && pane.socket?.readyState === WebSocket.OPEN &&
    !pane.term.options.disableStdin;
}
function agentDraftInput(pane) {
  return pane.root.querySelector(".agentComposer:not([hidden]) .agentInput:not([readonly]):enabled");
}
export function acceptsDraft(pane) {
  return isAgent(pane?.target) ? !!agentDraftInput(pane) : canTypeInTerminal(pane);
}
export function draftUnavailable(pane) {
  if (isAgent(pane?.target)) return "此对话暂时无法编辑";
  return terminalInput.enabled ? "终端暂不可用" : "请先开启本页终端输入后再引用";
}
export function requireDraft(pane) {
  if (acceptsDraft(pane)) return true;
  const message = tr(draftUnavailable(pane));
  if (isAgent(pane?.target)) undoNotice(message, null, 3000);
  else pane.notice(message, "lock", 3000);
  return false;
}
export function addToDraft(pane, text, insert = false) {
  if (!isAgent(pane?.target)) {
    if (!canTypeInTerminal(pane)) return false;
    return insert ? pane.draft.insert(text) : pane.draft.append(text);
  }
  const input = agentDraftInput(pane);
  if (!input) return false;
  const end = input.value.length;
  if (!insert && end) text = "\n" + text;
  input.setRangeText(text, insert ? input.selectionStart : end,
    insert ? input.selectionEnd : end, "end");
  input.dispatchEvent(new Event("input", { bubbles: true }));
  input.focus({ preventScroll: true });
  return true;
}
