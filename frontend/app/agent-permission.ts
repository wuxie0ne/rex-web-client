import { agentDelivery } from "./agent-delivery.ts";
import { agentUI } from "./agent-dialog.ts";
import type { AgentView } from "./agents-store.ts";
import { form } from "./auth.ts";
import { $ } from "./dom.ts";
import { tr } from "./i18n.ts";
import { displayHost } from "./machines.ts";
import { taskStore } from "./task-store.ts";
import { page } from "./workspace.ts";

// The dialog observes a single request. It never mounts the conversation,
// and a new proposal cannot inherit the old proposal's keyboard focus.
export function agentPermission(host, target, subscribe, permissionCards) {
  const { node, action, title, displayName } = agentUI;
  const id = target.block_id;
  const agent = host.rows.get(id);
  if (!form.hidden || !agent || document.querySelector(".agentDialog[open]")) return;
  const task = taskStore.find(target);
  const connection = host.connection;
  // Removing a receipt button while it has focus can reset the selection
  // restored by showModal(). Only restore it in the unchanged original field.
  const focused = document.activeElement;
  const field = (focused instanceof HTMLInputElement || focused instanceof HTMLTextAreaElement) &&
    focused.matches("input[type=text], textarea:not(.terminalInput)") ? focused : null;
  const selection = field
    ? [field.selectionStart, field.selectionEnd, field.selectionDirection] as const : null;
  const value = selection && field.value;
  const dialog = node($("main"), "dialog", "agentDialog agentPermission");
  title(dialog, "核对授权");
  const header = node(dialog, "header");
  const heading = node(header, "h2", "", tr("核对授权"));
  heading.tabIndex = -1;
  const close = action(header, "", "", "x", dismiss);
  close.autofocus = true;
  title(close, "关闭");
  const name = displayName(host, id);
  node(dialog, "bdi", "agentSummaryTarget",
    [task?.title, name, agent.profile].filter(Boolean).join(" · "));
  const card = node(dialog, "div");
  const status = node(dialog, "output");
  status.role = "status";

  const view: AgentView = { id, render };
  const { draft, valid, reply, unsubscribe } = subscribe(host, target, view);
  let request, delivery, expired = false, sending = false, result = "";
  function current() {
    const row = host.rows.get(id);
    return valid() && host.online && host.connection === connection &&
      row?.permissions === 1 && row.turn === agent.turn &&
      (request || row.revision === agent.revision) &&
      taskStore.find(target)?.id === task?.id;
  }
  async function answer(permission, ...choice) {
    render();
    if (!dialog.open || expired || sending || result || draft.pending ||
        permission !== request || agentDelivery.blocked(draft, request.id)) return;
    sending = true;
    const accepted = await reply(permission, ...choice);
    sending = false;
    result = accepted ? tr("主机已收到本次授权回复")
      : draft.error || tr("授权请求已变化或不可用，请核对原对话。");
    render();
  }

  function render() {
    if (!dialog.open) return;
    const requests = view.detail?.permissions;
    expired ||= !current() || (view.detail !== undefined &&
      (requests?.length !== 1 || (request && requests[0].id !== request.id)));
    if (!expired && !request && requests) {
      request = requests[0];
      permissionCards(card, request, displayHost(host.id) + " · " + agent.cwd, answer);
      delivery = agentDelivery.mount(dialog, draft, host, id, (confirmed, focus) => {
        result = tr(confirmed ? "主机已收到本次授权回复" : "授权请求已变化或不可用，请核对原对话。");
        render();
        if (focus && dialog.open) close.focus({ preventScroll: true });
      }, request.id);
    }
    const pending = request && agentDelivery.blocked(draft, request.id);
    const disabled = !!(expired || result || sending || draft.pending || pending);
    if (disabled && card.contains(document.activeElement)) heading.focus({ preventScroll: true });
    for (const button of card.querySelectorAll("button")) button.disabled = disabled;
    delivery?.();
    if (document.activeElement === document.body) heading.focus({ preventScroll: true });
    status.textContent = pending ? "" : sending ? tr("发送中") : result ||
      (expired ? tr("授权请求已变化或不可用，请核对原对话。") : request ? "" : tr("加载中…"));
  }

  function dismiss() {
    dialog.close();
    if (selection && document.activeElement === field && field.value === value)
      field.setSelectionRange(...selection);
    // A resolved request can remove the button that opened this dialog.
    if (form.hidden && document.activeElement === document.body)
      $(page === "taskBoard" ? "#taskDetail" : "#inboxOpen").focus({ preventScroll: true });
  }
  dialog.oncancel = (event) => {
    event.preventDefault();
    dismiss();
  };
  const stop = () => dialog.close();
  host.lifetime.signal.addEventListener("abort", stop, { once: true });
  window.addEventListener("ade-tasks-changed", render);
  dialog.onclose = () => {
    host.lifetime.signal.removeEventListener("abort", stop);
    window.removeEventListener("ade-tasks-changed", render);
    unsubscribe();
    dialog.remove();
  };
  dialog.showModal();
  render();
}
