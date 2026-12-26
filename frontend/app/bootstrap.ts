import { scheduleReconnect } from "../transport/reconnect.ts";
import { form, login } from "./auth.ts";
import { $, element } from "./dom.ts";
import { prepareTerminalFonts } from "./engines.ts";
import { localizeTemplate, tr } from "./i18n.ts";
import { idleLock } from "./idle.ts";
import { layoutSync } from "./layout-sync.ts";
import { fleet, setFleet } from "./machines.ts";
import { paintActivity } from "./overview.ts";
import { makePane } from "./pane.ts";
import { refresh } from "./session-list.ts";
import { createSession, updateNewSession } from "./sessions.ts";
import { restoreLayout, revealTab, saveLayout, setLayoutReady } from "./tabs.ts";
import { ade } from "./tasks.ts";
import { terminalCache } from "./terminal-cache.ts";
import {
  active,
  contextActions,
  focusPane,
  navigate,
  panels,
  small,
  template,
  toggleSidebar,
} from "./workspace.ts";

export function initApp() {
  contextActions($("aside"), () => [
    [tr("新建会话"), "plus", () => createSession()],
    [tr("刷新会话"), "refresh", refresh],
    null,
    [tr("项目文件"), "folder", () => $("#filesButton").click()],
    [tr("设置"), "settings", () => $("#machineOpen").click()],
  ]);
  focusPane(makePane(template));
  window.addEventListener("portico-language", () => {
    if (!form.hidden) return;
    updateNewSession();
    for (const p of terminalCache) {
      localizeTemplate(p.root);
      p.localize();
    }
    for (const p of panels) p.localize();
    for (const host of fleet.hosts) paintActivity(host.id);
  });
}

export async function bootstrap(attempt = 0) {
  let auth, initial;
  try {
    auth = await fetch("/api/bootstrap", {
      signal: AbortSignal.timeout(10000),
    });
    if (auth.status === 401) return login();
    if (!auth.ok) throw Error();
    initial = await auth.json();
    if (!initial?.layout || !Array.isArray(initial.fleet?.hosts)) throw Error();
  } catch {
    if (!form.hidden) return;
    // Keep the workspace hidden until both login state and layout arrive.
    const notice = element("p", tr("无法连接网关，将自动重试"), document.body);
    notice.setAttribute("role", "status");
    scheduleReconnect(attempt, () => {
      notice.remove();
      if (form.hidden) bootstrap(attempt + 1);
    });
    return;
  }
  if (!form.hidden) return;
  idleLock?.start(auth);
  if (!form.hidden) return;
  $("main").hidden = false;
  prepareTerminalFonts();
  setFleet(initial.fleet);
  const layout = layoutSync.load(initial.layout);
  const restored = restoreLayout(layout);
  layoutSync.watch();
  ade.watch();
  setLayoutReady(true);
  if (!restored && !small.matches) navigate("panes");
  saveLayout();
  if (restored) revealTab();
  if (small.matches && !active.target) toggleSidebar(true);
  if (!small.matches) toggleSidebar(!restored || localStorage.showSessions !== "false");
}
