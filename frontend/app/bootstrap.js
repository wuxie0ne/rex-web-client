import { validTarget } from "../workspace/target.ts";
import { form, login } from "./auth.js";
import { $, storedJSON } from "./dom.js";
import { prepareTerminalFonts } from "./engines.js";
import { localizeTemplate, tr } from "./i18n.js";
import { idleLock } from "./idle.js";
import { layoutSync } from "./layout-sync.js";
import { fleet, machine, setFleet } from "./machines.js";
import { paintActivity } from "./overview.js";
import { makePane } from "./pane.js";
import { refresh } from "./session-list.js";
import { createSession, updateNewSession } from "./sessions.js";
import { restoreLayout, revealTab, saveLayout, setLayoutReady } from "./tabs.js";
import { ade } from "./tasks.js";
import { terminalCache } from "./terminal-cache.js";
import {
  active,
  contextActions,
  focusPane,
  navigate,
  openPane,
  panels,
  small,
  template,
  toggleSidebar,
} from "./workspace.js";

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

export async function bootstrap() {
  let auth, initial;
  try {
    auth = await fetch("/api/bootstrap", {
      headers: { "X-ADE-Layout": "commit-ranges" },
      signal: AbortSignal.timeout(10000),
    });
    if (auth.status === 401) return login();
    if (auth.ok) initial = await auth.json();
  } catch {
    // Retry only the independent reads, also used with an older gateway.
  }
  if (!initial) auth = await fetch("/api/auth");
  if (!auth.ok || !form.hidden) return login();
  idleLock?.start(auth);
  if (!form.hidden) return;
  $("main").hidden = false;
  prepareTerminalFonts();
  if (initial) setFleet(initial.fleet);
  const [layout] = await Promise.all([
    layoutSync.load(initial?.layout),
    initial ? undefined : refresh(false),
  ]);

  const saved = storedJSON(sessionStorage.pane);
  if (!form.hidden) return;
  const restored = restoreLayout(layout);
  layoutSync.watch();
  ade.watch();
  setLayoutReady(true);
  if (restored) {
    saveLayout();
    revealTab();
    if (small.matches && !active.target) toggleSidebar(true);
    if (!small.matches) toggleSidebar(localStorage.showSessions !== "false");
    return;
  }
  if (validTarget(saved) && machine(saved.host)?.available) openPane(saved);
  else if (small.matches) toggleSidebar(true);
  else navigate("panes");
  saveLayout();
  if (!small.matches)
    toggleSidebar(!validTarget(saved) || localStorage.showSessions !== "false");
}
