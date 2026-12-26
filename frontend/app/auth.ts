import { agents } from "./agents.ts";
import { stopReview } from "./changes.ts";
import { $ } from "./dom.ts";
import { hasFileWork, revalidateDrafts, syncFiles } from "./files.ts";
import { setMessage, tr } from "./i18n.ts";
import { idleLock } from "./idle.ts";
import { layoutSync } from "./layout-sync.ts";
import { deniedHosts, machine, syncFleet } from "./machines.ts";
import { stopActivity } from "./overview.ts";
import { resetDraftFocus, terminalInput } from "./page-input.ts";
import { paneHistory } from "./pane-history.ts";
import { resources } from "./resources.ts";
import { clearHistoryFocus } from "./session-list.ts";
import { clearUndo } from "./sessions.ts";
import { tabPreview } from "./tab-preview.ts";
import { saveLayout, setLayoutReady } from "./tabs.ts";
import { ade } from "./tasks.ts";
import { terminalCache } from "./terminal-cache.ts";
import { forgetTerminalDrafts } from "./terminal.ts";
import { transfers } from "./transfers.ts";
import { askConfirm, panels } from "./workspace.ts";

let porticoSigningOut;
let form;
let logout;
let passwordSettings;
let passwordForm;
let passwordSubmit;
let passwordResult;
let currentPassword;
let suspended, resumeWithBrowser;
export function login(keepDrafts = true) {
  if (!form.hidden) return;
  idleLock?.stop();
  resumeWithBrowser = keepDrafts && !porticoSigningOut;
  $("#idleMessage").hidden = true;
  if (!$("main").hidden && !porticoSigningOut)
    suspended = [...panels].map((p) => [p, p.target]);
  form.querySelector("input").value = "";
  form.querySelector("p").textContent = "";
  passwordSettings.open = false;
  passwordForm.reset();
  tabPreview.hide();
  setLayoutReady(false);
  layoutSync.stop();
  ade?.stop();
  agents?.stop?.();
  stopReview?.();
  resetDraftFocus();
  transfers.reset();
  terminalCache.invalidate();
  stopActivity?.();
  deniedHosts.clear();
  clearUndo?.();
  $("#contextActions").hidden = true;
  for (const popup of document.querySelectorAll<HTMLElement>(":popover-open"))
    popup.hidePopover();
  for (const dialog of document.querySelectorAll<HTMLDialogElement>("dialog[open]"))
    dialog.close();
  for (const p of panels) p.reset();
  terminalInput.reset();
  resources?.clear();
  clearHistoryFocus();
  paneHistory.clear();
  if (!keepDrafts || porticoSigningOut) forgetTerminalDrafts(() => true);
  $("main").hidden = true;
  form.hidden = false;
}
async function resumeLogin(res) {
  const previous = suspended;
  suspended = null;
  form.hidden = true;
  idleLock?.start(res);
  if (!form.hidden) return;
  form.querySelector("input").value = "";
  $("main").hidden = false;
  try {
    await syncFleet(true);
  } catch {
    if (form.hidden) login();
    return;
  }
  if (!form.hidden) return;
  for (const [panel, target] of previous)
    if (target && machine(target.host)?.available) panel.open(target);
  setLayoutReady(true);
  layoutSync.watch();
  ade.watch();
  saveLayout();
  syncFiles?.();
  await revalidateDrafts?.();
}
let passwordRequest = 0;
function passwordMessage(key, error = false) {
  passwordResult.classList.toggle("error", error);
  setMessage(passwordResult, key);
}
function passwordMode(configured) {
  $("#currentField").hidden = !configured;
  currentPassword.required = configured;
  setMessage(passwordSubmit, configured ? "修改密码" : "设置密码");
}

export function initAuth() {
  form = $("#login");
  logout = $("#logout");
  logout.onclick = async () => {
    if (
      hasFileWork?.() &&
      !(await askConfirm(logout, {
        title: tr("退出登录"),
        detail: tr("退出将放弃未保存的修改或中断文件传输，继续吗？"),
        accept: tr("退出登录"),
        danger: true,
      }))
    )
      return;
    logout.disabled = true;
    try {
      const res = await fetch("/api/logout", { method: "POST" });
      if (!res.ok && res.status !== 401) throw Error();
      porticoSigningOut = true;
      login();
      // The next document owns sign-in. Don't accept credentials here while
      // reload is still waiting on the network.
      form.querySelector("input").disabled = true;
      form.querySelector("button").disabled = true;
      localStorage.porticoLogout = String(Date.now());
      location.reload();
    } catch {
      logout.disabled = false;
      setMessage(logout, "退出失败，请重试");
    }
  };
  window.addEventListener("storage", (e) => {
    if (e.key !== "porticoLogout") return;
    if (form.hidden) login(false);
    else {
      resumeWithBrowser = false;
      forgetTerminalDrafts(() => true);
    }
  });
  form.onsubmit = async (e) => {
    e.preventDefault();
    const submit = form.querySelector("button"),
      message = form.querySelector("p");
    if (submit.disabled) return;
    submit.disabled = true;
    let res;
    try {
      res = await fetch("/api/login", {
        headers: { "X-Portico-Lock-Minutes": idleLock?.minutes() ?? 60 },
        method: "POST",
        body: form.querySelector("input").value,
      });
      if (!res.ok)
        return setMessage(
          message,
          res.status === 429
            ? "请稍后重试，或使用一次性登录码"
            : res.status === 403
              ? "密码或登录码无效"
              : "请求失败",
        );
    } catch {
      return setMessage(message, "请求失败");
    } finally {
      submit.disabled = false;
    }
    const tag = res.headers.get("X-Portico-Login");
    if (tag) localStorage.porticoSignedIn = tag;
    if (!suspended) return location.reload();
    await resumeLogin(res);
  };

  // A sibling tab can reauthenticate this browser. Verify the new cookie
  // with the service before revealing suspended terminals or drafts.
  window.addEventListener("storage", async (e) => {
    if (
      e.key !== "porticoSignedIn" ||
      form.hidden ||
      !suspended ||
      !resumeWithBrowser
    )
      return;
    try {
      const res = await fetch("/api/auth");
      if (
        res.ok &&
        res.headers.get("X-Portico-Login") === e.newValue &&
        !form.hidden &&
        resumeWithBrowser &&
        suspended
      )
        await resumeLogin(res);
    } catch {
      // Leave the local sign-in form available if the service is unreachable.
    }
  });
  passwordSettings = $("#passwordSettings");
  passwordForm = $("#passwordForm");
  passwordSubmit = passwordForm.querySelector("button");
  passwordResult = passwordForm.querySelector("output");
  currentPassword = $("#currentPassword");
  passwordSettings.ontoggle = async () => {
    const id = ++passwordRequest;
    passwordForm.reset();
    passwordSubmit.disabled = true;
    if (!passwordSettings.open) return;
    passwordMessage("读取配置…");
    try {
      const res = await fetch("/api/password");
      if (res.status === 401) return login();
      if (!res.ok) throw Error();
      const data = await res.json();
      if (id !== passwordRequest) return;
      passwordMode(data.configured);
      passwordMessage("");
      passwordSubmit.disabled = false;
    } catch {
      if (id === passwordRequest) passwordMessage("请求失败", true);
    }
  };
  passwordForm.onsubmit = async (e) => {
    e.preventDefault();
    if (passwordSubmit.disabled) return;
    const password = $("#newPassword").value;
    if (
      [...password].length < 15 ||
      [...password].length > 128 ||
      !password.trim()
    )
      return passwordMessage("请输入 15 至 128 个可打印字符，不能全为空格", true);
    if (password !== $("#confirmPassword").value)
      return passwordMessage("两次输入的密码不一致", true);
    const id = ++passwordRequest;
    passwordSubmit.disabled = true;
    passwordMessage("保存中…");
    try {
      const res = await fetch("/api/password", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ current: currentPassword.value, password }),
      });
      if (id !== passwordRequest) return;
      if (res.status === 401) return login();
      if (!res.ok) {
        if (res.status === 403) passwordMode(true);
        return passwordMessage(
          {
            400: "请输入 15 至 128 个可打印字符，不能全为空格",
            403: "当前密码或登录码无效",
            429: "请稍后重试，或使用一次性登录码",
          }[res.status] || "保存失败，请重试",
          true,
        );
      }
      passwordForm.reset();
      passwordMode(true);
      passwordMessage("密码已保存");
    } catch {
      if (id === passwordRequest) passwordMessage("保存失败，请重试", true);
    } finally {
      if (id === passwordRequest) passwordSubmit.disabled = false;
    }
  };
}

export { form, porticoSigningOut };
