import { samePane } from "../workspace/target.ts";
import { agentStore } from "./agents-store.js";
import { agents } from "./agents.js";
import { form } from "./auth.js";
import { showQuick } from "./commands.js";
import { setMessage, tr } from "./i18n.js";
import { deniedHosts, displayHost, machine, openMachines } from "./machines.js";
import { workInfo } from "./overview.js";
import { routeName } from "./session-list.js";
import { createSession, lastHost, terminalDirectory } from "./sessions.js";
import { taskForm } from "./task-form.js";
import { commandModifier } from "./terminal.js";
import { openResource, openResources } from "./views.js";
import { active, page, panels } from "./workspace.js";

let paneStart;

export function initPaneStart() {
  // Empty panes are launch points. Their originating view is local to this
  // browser, never a directory or launch instruction in the shared layout.
  const origins = new WeakMap();
  const views = new WeakMap();

  function sourceOf(panel) {
    const origin = origins.get(panel.leaf);
    if (!origin) return;
    const h = machine(origin.target.host);
    if (!h?.available || h.runtime !== origin.runtime || h.address !== origin.address ||
        deniedHosts.has(h.id)) return;
    return [...panels].find((p) => samePane(p.target, origin.target) && !p.missing);
  }

  function bind(panel) {
    const el = panel.root.querySelector('[data-part="welcome"]');
    const start = el.querySelector('[data-part="start"]');
    const choose = el.querySelector('[data-part="choose"]');
    const agent = el.querySelector(".welcomeAgent");
    const context = el.querySelector(".launchContext");
    const here = el.querySelector(".startHere");
    const files = el.querySelector(".startFiles");
    const changes = el.querySelector(".startChanges");
    const localAgent = el.querySelector(".startAgent");
    const note = el.querySelector(".launchNote");
    let host, pending;

    function render(searchable) {
      const source = sourceOf(panel);
      if (active !== panel || !source) pending?.abort();
      host = source?.target.host || lastHost;
      const name = host ? displayHost(host) : "";
      const profile = agents && agentStore.hosts.get(host);
      const canLaunch = profile?.online && profile.profiles.length && !deniedHosts.has(host);
      agent.hidden = !!source || !canLaunch;
      localAgent.hidden = !canLaunch;
      agent.title = tr("新建 Agent") + " · " + name;
      choose.hidden = !searchable;
      start.classList.toggle("primary", !source);
      const label = source ? "在默认目录新建终端" : host ? "新建终端" : "添加机器";
      setMessage(start.querySelector("span"), label);
      const badge = start.querySelector("bdi");
      badge.hidden = !!source || !host;
      badge.textContent = name;
      start.title = host ? tr(label) + " · " + name : tr(label);
      context.hidden = !source;
      if (!source) return;
      const origin = origins.get(panel.leaf);
      const path = origin.cwd || routeName(source.target);
      const directory = context.querySelector("bdi");
      const title = context.querySelector("strong");
      title.title = title.textContent = name;
      directory.textContent = path;
      directory.title = path;
      const supported = machine(host).files;
      const view = source.target.view;
      files.hidden = !supported || view?.kind === "files";
      changes.hidden = !supported || (view?.kind === "changes" && !view.base);
      el.querySelector(".launchViews").hidden = files.hidden && changes.hidden && localAgent.hidden;
    }

    async function open(kind) {
      const source = sourceOf(panel);
      if (pending || !source || active !== panel || panel.target) return;
      const origin = origins.get(panel.leaf);
      const { target, generation } = source;
      const controller = pending = new AbortController();
      const same = () => !controller.signal.aborted && form.hidden && page === "panes" &&
        !panel.target && !document.querySelector("dialog[open]") &&
        active === panel && sourceOf(panel) === source && source.target === target &&
        source.generation === generation && origins.get(panel.leaf) === origin;
      note.textContent = "";
      context.setAttribute("aria-busy", "true");
      let cwd;
      try {
        cwd = await terminalDirectory(target,
          AbortSignal.any([controller.signal, AbortSignal.timeout(6000)]));
      } catch {
        if (same()) note.textContent = tr("无法获取当前目录");
        return;
      } finally {
        pending = null;
        context.removeAttribute("aria-busy");
      }
      if (!same()) return;
      if (origin.cwd && cwd !== origin.cwd) {
        origin.cwd = cwd;
        refresh();
        note.textContent = tr("目录已更改，请核对后重新选择。");
        return;
      }
      if (kind === "terminal") return createSession(target.host, { cwd });
      if (kind === "agent") return agents.create(target.host, cwd);
      openResource(source, kind, cwd, target.host);
    }

    here.onclick = () => open("terminal");
    files.onclick = () => open("files");
    changes.onclick = () => open("changes");
    localAgent.onclick = () => open("agent");
    start.onclick = () => {
      pending?.abort();
      return host ? createSession(host) : openMachines();
    };
    choose.onclick = () => {
      pending?.abort();
      showQuick();
    };
    choose.querySelector("kbd").textContent = commandModifier + "K";
    agent.onclick = () => agents.create(host);
    el.querySelector(".welcomeTask").onclick = () => taskForm.open();
    views.set(panel, { render, focus: () => (context.hidden ? start : here).focus() });
  }

  function refresh() {
    let searchable;
    for (const panel of panels) {
      if (panel.target) continue;
      searchable ??= !!(document.querySelector("#hosts .paneRow, #agents .agentRow") ||
        openResources().length);
      views.get(panel)?.render(searchable);
    }
  }

  function remember(leaf, target) {
    const h = machine(target?.host);
    if (!h?.available || deniedHosts.has(h.id)) return;
    const { runtime, address } = h;
    origins.set(leaf, { target, runtime, address, cwd: workInfo(target)?.cwd });
  }

  function focus(panel) {
    if (!panel.root.querySelector('[data-part="welcome"]').contains(document.activeElement))
      views.get(panel)?.focus();
  }

  window.addEventListener("ade-agents-changed", () => refresh());
  paneStart = { bind, refresh, remember, focus };
}

export { paneStart };
