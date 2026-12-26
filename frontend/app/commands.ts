import { actions as actionTitles, ids, type Action } from "../keyboard/bindings.ts";
import { messages } from "../i18n/messages.ts";
import { isResource, isTerminal, paneKey, samePane } from "../workspace/target.ts";
import { agents } from "./agents.ts";
import { arrangeView, detachPane, paneSource } from "./arrange.ts";
import { form } from "./auth.ts";
import { inspectPaneChanges } from "./changes.ts";
import { $, element, icon, localKey } from "./dom.ts";
import { canTypeInTerminal } from "./draft-target.ts";
import { editorCommands } from "./files.ts";
import { canSearchPrompts, promptSearch } from "./history.ts";
import { isImmersive, toggleImmersive } from "./immersion.ts";
import { fileFinder } from "./file-finder.ts";
import { countLabel, tr } from "./i18n.ts";
import { activeHosts, displayHost, fleet, hostBadge, hostSection, machine } from "./machines.ts";
import { waitingPanes, workInfo } from "./overview.ts";
import { paneHistory } from "./pane-history.ts";
import { pickPaths } from "./paths.ts";
import { paneLabel, previousTarget, recent, refresh, routeName } from "./session-list.ts";
import { createHere, createSession, lastClosedView, undoNotice } from "./sessions.ts";
import { cycleTab, locatePane, openPaneLabels, selectedTab, terminalTabs, workspaceOf } from "./tabs.ts";
import { taskForm } from "./task-form.ts";
import { taskReferences } from "./task-references.ts";
import { ade } from "./tasks.ts";
import { captureTerminal, showTerminalDetails } from "./terminal-tools.ts";
import { hint, initShortcuts, mac as appleClipboard, shortcut } from "./shortcuts.ts";
import { nextWaitingPane } from "./triage.ts";
import { directoryCommands, openResources } from "./views.ts";
import {
  active,
  currentTarget,
  focusPaneDirection,
  focusPaneIndex,
  openPane,
  page,
  panels,
  small,
  visitPane,
} from "./workspace.ts";
import { openPresetDialog } from "./workspaces.ts";

let updateQuick;
let showQuick;

export function initCommands() {
  // The switcher and palette share one keyboard surface and never send keys to a PTY.
  (() => {
    const dialog = $("#quick"),
      input = $("#quickQuery"),
      results = $("#quickResults"),
      modes = $("#quickModes"),
      trigger = $("#quickOpen"),
      openInPane = $("#quickOpenInPane");
    const modKey = appleClipboard ? "⌘" : "Ctrl+";
    const shortcutGroups = [
      [
        "终端",
        [
          ["插入换行", "Shift+Enter", "Ctrl+Enter"],
          [
            "复制选区",
            ...(appleClipboard ? ["⌘C"] : ["Ctrl+Insert", "Ctrl+Shift+C"]),
          ],
          ["粘贴文字", appleClipboard ? "⌘V" : "Ctrl+Shift+V"],
          ["粘贴图片", appleClipboard ? "⌘V" : "Shift+Insert"],
        ],
      ],
      [
        "标签栏获得焦点时",
        [
          ["切换标签页", "←", "→"],
          ["跳到首个或末个标签页", "Home", "End"],
          ["移动标签页", "Shift+←", "Shift+→"],
          ["只移动焦点", modKey + "←", modKey + "→"],
          ["选择标签页中的窗格", "↓"],
          ["打开标签页菜单", "Shift+F10"],
          ["标签页改名", "F2"],
          ["关闭标签页", "Delete"],
          ["激活标签页", "Enter"],
        ],
      ],
      [
        "快速切换与命令面板",
        [
          ["选择结果", "↑", "↓"],
          ["查看会话或执行命令", "Enter"],
          ["在窗格中打开文件", "Shift+Enter"],
          ["命令面板", ">"],
          ["待处理", "!"],
          ["程序", "@"],
          ["查找仓库文件", "#"],
          ["命令历史", "%"],
        ],
      ],
      [
        "搜索终端",
        [
          ["下一个匹配", "Enter", "F3"],
          ["上一个匹配", "Shift+Enter", "Shift+F3"],
          ["关闭搜索", "Esc"],
        ],
      ],
      [
        "消息草稿",
        [
          ["草稿换行", "Enter"],
          ["发送并回车", modKey + "Enter"],
          ["关闭并保留草稿", "Esc"],
        ],
      ],
      [
        "文件与路径",
        [
          ["保存文件", modKey + "S"],
          ["在路径列表中移动", "↑", "↓"],
          ["插入所选路径", modKey + "Enter"],
          ["预览", appleClipboard ? "⌃⌘P" : "Alt+P"],
        ],
      ],
    ];

    function renderShortcuts() {
      const groups = $("#shortcutGroups");
      groups.replaceChildren();
      for (const [title, entries] of shortcutGroups) {
        const group = element("div", "", groups);
        element("h3", tr(title), group);
        if (title === "标签栏获得焦点时")
          element("p", tr("在命令面板中选择「聚焦标签栏」。"), group);
        const list = element("dl", "", group);
        for (const [action, ...keys] of entries) {
          element("dt", tr(action), list);
          const value = element("dd", "", list);
          for (const key of keys) if (key) element("kbd", key, value);
        }
      }
    }
    let rows = [],
      selection = 0;
    const searchable = (value) =>
      String(value || "")
        .normalize("NFKC")
        .toLowerCase();

    function sessions() {
      const all = [];
      const opened = openPaneLabels();
      for (const host of activeHosts()) {
        const section = hostSection(host.id);
        for (const el of section?.querySelectorAll<HTMLElement>(".paneRow") || []) {
          const btn = el.querySelector<HTMLButtonElement>("[data-session]");
          const t = {
            host: host.id,
            session_id: btn.dataset.session,
            block_id: el.dataset.block,
            label: btn.dataset.label,
          };
          const info = workInfo(t);
          const programs = [
            ...new Set(
              [
                info?.program,
                ...(info?.records || []).map((r) => r.effective_app || r.app),
              ].filter(Boolean),
            ),
          ];
          const title = info?.work || t.label;
          const tab = opened.get(paneKey(t));
          const context = [
            ade.find(t)?.title,
            workspaceOf(t).name,
            tab !== title && tab !== t.label && tab,
            host.label,
            title !== t.label && t.label,
            info?.cwd,
          ].filter(Boolean);
          const detail = [info?.conversation && info.program, ...context]
            .filter(Boolean)
            .join("  /  ");
          const programDetail = [
            programs
              .filter((name) => !title.split(" · ").includes(name))
              .join(" · "),
            ...context,
          ]
            .filter(Boolean)
            .join("  /  ");
          const index = recent.findIndex((other) => samePane(other, t));
          const isCurrent = samePane(t, currentTarget());
          const rank = isCurrent
            ? 100
            : info?.state === "blocked"
              ? -2
              : info?.state === "error"
                ? -1
                : index === -1
                  ? 9
                  : index;
          all.push({
            target: t,
            title,
            detail,
            programDetail,
            programs,
            state: info?.state,
            hint: info?.status,
            text: [title, detail, host.id, ...programs, btn.dataset.detail],
            recentIndex: isCurrent ? -1 : index,
            rank,
            run: () => openPane(t),
          });
        }
      }
      for (const t of agents.targets()) {
        const info = workInfo(t);
        if (!info || info.state === "done") continue;
        const title = paneLabel(t, info);
        const detail = [displayHost(t.host), info.program, info.cwd].join("  /  ");
        const index = recent.findIndex((other) => samePane(other, t));
        const here = samePane(t, currentTarget());
        all.push({
          target: t, title, detail, programDetail: detail,
          programs: [info.program], state: info.state, hint: info.status,
          text: [title, detail, t.host, "ACP", ade.find(t)?.title],
          recentIndex: here ? -1 : index,
          rank: here ? 100 : info.state === "blocked" ? -2 : index === -1 ? 9 : index,
          run: () => openPane(t),
        });
      }
      for (const { target, detail } of openResources()) {
        const title = target.label;
        all.push({
          target, title, detail, programs: [], text: [title, detail, target.host],
          recentIndex: -1, rank: samePane(target, currentTarget()) ? 100 : 10,
          run: () => {
            if (locatePane(target)) openPane(target);
          },
        });
      }
      return all.sort((a, b) => a.rank - b.rank);
    }
    function previous(rows = sessions()) {
      if (previousTarget && !samePane(previousTarget, currentTarget())) {
        const row = rows.find((r) => samePane(r.target, previousTarget));
        if (row) return row;
      }
      return rows
        .filter((r) => r.recentIndex >= 0)
        .sort((a, b) => a.recentIndex - b.recentIndex)[0];
    }
    function visitPrevious(row) {
      // A peer may have closed a resource while the palette was open.
      if (!row || (isResource(row.target) && !locatePane(row.target))) return;
      visitPane(row.target);
    }
    // Bindings and palette rows use the same actions and availability rules.
    // A direct shortcut must not enumerate every session on every key press.
    function workspaceCommands(request?: Action) {
      const pane = active, target = pane?.target;
      const inside = page === "panes" && !!$("#panes").offsetWidth;
      const desktop = inside && !small.matches;
      const split = desktop && panels.size > 1;
      const tabs = desktop && terminalTabs.length > 1;
      const writable = inside && canTypeInTerminal(pane);
      const last = !request || request === "back" ? previous() : null;
      const waiting = (!request || request === "next" || request === "previous") && waitingPanes().length;
      const click = (selector: string) => () => $(selector).click();
      const focus = (direction: string) => () => focusPaneDirection(direction);
      const zoomed = $("#panes").classList.contains("zoomed");
      const entry = (glyph: string, run: false | (() => void), title?: string, detail = "", aliases = "") =>
        ({ glyph, run, title, detail, aliases });
      return {
        switcher: entry("search", () => showQuick()),
        palette: entry("command", () => showQuick(">")),
        back: entry("previous", !!last && (() => visitPrevious(last)), undefined, last?.title, "上一个会话 Previous session"),
        next: entry("next", !!waiting && (() => nextWaitingPane(1))),
        previous: entry("previous", !!waiting && (() => nextWaitingPane(-1))),
        inbox: entry("inbox", () => ade.open("inbox")),
        prevTab: entry("back", tabs && (() => cycleTab(-1))),
        nextTab: entry("right", tabs && (() => cycleTab(1))),
        left: entry("back", split && focus("left")),
        right: entry("right", split && focus("right")),
        up: entry("up", split && focus("up")),
        down: entry("down", split && focus("down")),
        pane1: entry("split", split && (() => focusPaneIndex(0))),
        pane2: entry("split", split && (() => focusPaneIndex(1))),
        pane3: entry("split", split && panels.size >= 3 && (() => focusPaneIndex(2))),
        pane4: entry("split", split && panels.size >= 4 && (() => focusPaneIndex(3))),
        newTab: entry("plus", desktop && click("#addTab")),
        splitX: entry("split", desktop && panels.size < 4 && click("#splitX")),
        splitY: entry("rows", desktop && panels.size < 4 && click("#splitY")),
        zoom: entry("zoom", split && click("#zoom"), zoomed ? "还原窗格" : "最大化窗格"),
        composer: entry("pencil", writable && (() => pane.draft.toggle()), "打开输入框"),
        paths: entry("folder", writable && (() => pickPaths(pane)), undefined, writable ? workInfo(target)?.cwd : ""),
        find: entry("search", inside && !!pane?.term && (() => pane.root.querySelector('[data-part="historyOpen"]').click())),
        files: entry("folder", click("#filesButton")),
        fileFinder: entry("search", fileFinder.available() && (() => showQuick("#")), undefined,
          target && routeName(target), "quick open 快速打开文件"),
        git: entry("branch", desktop && !!target && !pane.missing && !!machine(target.host)?.files && (() => {
          if (active === pane && pane.target === target) inspectPaneChanges(target);
        }), "查看当前窗格的 Git 变更", target && routeName(target), "diff inspector"),
        sidebar: entry("sidebar", desktop && !isImmersive() && click("#sidebar")),
        immersion: entry("focusMode", desktop && toggleImmersive, isImmersive() ? "退出沉浸模式" : "进入沉浸模式"),
        settings: entry("settings", click("#machineOpen")),
      } satisfies Record<Action, ReturnType<typeof entry>>;
    }
    function commands() {
      const keyHint = hint("switcher");
      const pane = active, target = pane.target;
      const connected = target && pane.socket?.readyState === 1 && pane.term;
      const writable = connected && !pane.term.options.disableStdin;
      const inside = page === "panes" && !!$("#panes").offsetWidth;
      const canSplit = !small.matches && panels.size < 4;
      const cwd = target && workInfo(target)?.cwd;
      const items = [];
      function add(key, glyph, run, detail = "", hint = "", aliases = "") {
        if (!run) return;
        items.push({
          title: tr(key),
          glyph,
          run,
          detail,
          hint,
          text: [key, messages[key], detail, aliases],
        });
      }
      const bindings = workspaceCommands();
      for (const id of ids) {
        if (id === "palette") continue;
        const { title, glyph, run, detail, aliases } = bindings[id];
        const shortcutHint = hint(id) || (id === "fileFinder" && keyHint ? keyHint + " #" : "");
        add(title || actionTitles[id], glyph, run, detail, shortcutHint, aliases);
      }
      if (!small.matches && page === "panes") {
        for (const [label, glyph, run, detail] of editorCommands()) add(label, glyph, run, detail);
        if (canSearchPrompts())
          add("搜索命令历史", "search", () => showQuick("%"), routeName(target), keyHint && keyHint + " %");
      }
      if (!small.matches)
        for (const { label, glyph, run, detail } of paneHistory.actions())
          add(label, glyph, run, detail);
      add("任务", "tasks", () => ade.open());
      add("新建任务", "plus", () => taskForm.open());
      if (activeHosts().length)
        add("新建 Agent", "chip", () => agents.create(), "", "", "ACP");
      if (ade.find(target))
        add("任务详情", "tasks", () => ade.forPane(target), ade.find(target).title);
      const reference = inside && taskReferences.command(pane);
      if (reference)
        add(reference.label, "paperclip", reference.run, reference.detail, "", "资料 reference");
      const reopen = lastClosedView();
      add(
        "重新打开关闭的视图",
        "previous",
        reopen && (() => reopen.restore()),
        reopen?.target.label,
      );
      // Tab belongs to the foreground program while the terminal has focus.
      if (inside && !small.matches)
        add("聚焦标签栏", "keyboard", () => selectedTab.button.focus());
      if (target) {
        const here = [displayHost(target.host), cwd]
          .filter(Boolean)
          .join("  /  ");
        add("在当前目录新建终端", "folderTerm", () => createHere(target), here);
        if (inside)
          for (const [label, glyph, run] of directoryCommands(pane))
            add(label, glyph, run, here);
        if (canSplit) {
          add(
            "在当前目录左右分屏",
            "split",
            () => createHere(target, "horizontal"),
            here,
          );
          add(
            "在当前目录上下分屏",
            "rows",
            () => createHere(target, "vertical"),
            here,
          );
        }
        if (inside) {
          add(
            "终端详情",
            "info",
            connected && (() => showTerminalDetails(pane)),
            tr("终端尺寸") + " · " + tr("终端输出"),
            "",
            "历史 导出 尺寸 size history export",
          );
          add(
            "复制当前屏幕",
            "copy",
            connected && (() => captureTerminal(pane, "screen")),
          );
          add(
            "复制历史输出",
            "copy",
            connected && (() => captureTerminal(pane, "copy")),
          );
          add(
            "导出终端历史",
            "download",
            connected && (() => showTerminalDetails(pane, true)),
            "TXT",
          );
          if (connected?.canJumpToPrompt) {
            for (const [title, glyph, step] of [
              ["上一个提示符", "up", -1],
              ["下一个提示符", "down", 1],
            ])
              add(
                title,
                glyph,
                () => {
                  if (
                    pane === active &&
                    pane.term === connected &&
                    connected.canJumpToPrompt
                  )
                    connected.scrollPrompts(step);
                },
                tr("搜索框为空时，按 ↑ 或 ↓ 跳转"),
              );
          }
          add("适应窗口", "fit", writable && (() => pane.setSizeControl("fit")));
          if (!small.matches && (panels.size > 1 || terminalTabs.length > 1)) {
            add("移动窗格…", "split", () => arrangeView(paneSource(pane)));
            if (panels.size > 1) {
              add("移至新标签页", "external", () => detachPane(pane));
            }
          }
          add(
            "重新连接",
            "refresh",
            isTerminal(target) && (() => pane.target === target && pane.open(target)),
            target.label,
          );
        }
      }
      for (const h of activeHosts())
        add("新建会话", "plus", () => createSession(h.id), h.label);
      if (!small.matches)
        add("工作区布局预设", "split", () => openPresetDialog?.());
      add("活动总览", "activity", () => $("#overviewOpen").click());
      add("刷新会话", "refresh", () => refresh());
      add("切换明暗主题", "theme", () => {
        const select = $("#theme");
        select.value =
          document.documentElement.dataset.theme === "dark" ? "light" : "dark";
        select.dispatchEvent(new Event("change"));
      });
      if (!small.matches)
        add(
          "键盘快捷键",
          "keyboard",
          () => {
            $("#machineOpen").click();
            const help = $("#shortcutHelp");
            help.open = true;
            help.querySelector("summary").focus();
            help.scrollIntoView({ block: "start" });
          },
          tr("设置"),
          "",
          "帮助 help hotkeys",
        );
      if (fleet.adePairing)
        add("添加 ADE 主机", "remote", () => {
          $("#machineOpen").click();
          $("#pairOpen").click();
        }, tr("设置"), "", "pair tailscale 配对");
      return items;
    }
    let prompts;
    function mode() {
      if (input.value.startsWith("%") && (prompts || canSearchPrompts())) return "%";
      if (input.value.startsWith("#") && (fileFinder.active || fileFinder.available())) return "#";
      return /^[>@!]/.test(input.value) ? input.value[0] : "";
    }
    function focusQuery() {
      input.focus();
      // Dialog autofocus can put the caret before the command prefix in WebKit.
      input.setSelectionRange(input.value.length, input.value.length);
      render();
    }
    function choose(value) {
      input.value = value + input.value.slice(mode().length).trimStart();
      focusQuery();
    }
    let lostSelection = false;
    function select(index, scroll = true) {
      results.children[selection]?.setAttribute("aria-selected", "false");
      lostSelection = index === null;
      $("#quickLost").hidden = !lostSelection;
      if (!rows.length || lostSelection) {
        selection = -1;
        openInPane.hidden = true;
        input.removeAttribute("aria-activedescendant");
        return;
      }
      selection = (index + rows.length) % rows.length;
      openInPane.hidden = !rows[selection].path;
      const option = results.children[selection];
      option.setAttribute("aria-selected", "true");
      input.setAttribute("aria-activedescendant", option.id);
      if (scroll) option.scrollIntoView({ block: "nearest" });
    }
    function accept(inPane = false) {
      const row = rows[selection];
      if (!row) return;
      dialog.close();
      row.run(inPane);
    }
    function render(retain = false) {
      const prefix = mode();
      const actions = prefix === ">";
      const apps = prefix === "@";
      const attention = prefix === "!";
      const files = prefix === "#";
      const history = prefix === "%";
      if (!history) prompts = null;
      else prompts ??= promptSearch();
      modes.querySelector('[data-mode="%"]').hidden = !history && !canSearchPrompts();
      if (!files) fileFinder.close();
      modes.querySelector('[data-mode="#"]').hidden = !files && !fileFinder.available();
      const selected = retain && rows[selection];
      const query = input.value.slice(prefix.length);
      input.placeholder = tr({
        "%": "搜索提示符行，回车定位",
        "#": "输入文件名或路径，可加 :行号",
        ">": "搜索命令…",
        "@": "搜索前台程序或应用…",
        "!": "筛选待处理或错误会话…",
        "": "搜索会话、机器、标题或路径…",
      }[prefix]);
      $("#quickPrompt").textContent =
        prefix && input.value === prefix ? input.placeholder : "";
      for (const el of modes.querySelectorAll("button"))
        el.setAttribute("aria-pressed", String(el.dataset.mode === prefix));
      const matches = files ? fileFinder.search(query) : null;
      const terms = !files && searchable(query).trim().split(/\s+/);
      rows = matches?.rows ?? (history ? prompts() : actions ? commands() : sessions()).filter((row) => {
        if (apps && !row.programs.length) return false;
        if (attention && !["blocked", "error"].includes(row.state)) return false;
        const value = searchable((apps ? row.programs : row.text).join(" "));
        return terms.every((term) => value.includes(term));
      });
      if (!input.value) {
        const last = previous(rows);
        if (last) {
          rows.splice(rows.indexOf(last), 1);
          rows.unshift({ ...last, hint: tr("上一个窗格"), run: () => visitPrevious(last) });
        }
      }
      const fragment = document.createDocumentFragment();
      rows.forEach((row, i) => {
        const option = element("div", "", fragment);
        option.id = "quickResult" + i;
        option.setAttribute("role", "option");
        option.setAttribute("aria-selected", "false");
        const glyph = element("i", "", option);
        if (row.target) hostBadge(glyph, machine(row.target.host));
        else icon(glyph, row.glyph);
        const label = element("div", "", option);
        const title = row.title;
        element("b", title, label);
        const detail = apps ? row.programDetail : row.detail;
        if (detail) element("small", detail, label);
        option.title = [title, detail].filter(Boolean).join("\n");
        if (row.hint)
          element(actions ? "kbd" : "span", row.hint, option).className =
            row.state || "";
        if (samePane(row.target, currentTarget())) {
          const check = element("i", "", option);
          icon(check, "check");
          check.title = tr("当前窗格");
        }
        option.onpointermove = (e) => {
          if (e.pointerType === "mouse" && (e.movementX || e.movementY))
            select(i, false);
        };
        option.onmousedown = (e) => e.preventDefault();
        option.onclick = (e) => {
          select(i, false);
          accept(e.shiftKey);
        };
      });
      $("#quickEmpty").hidden = !!rows.length || !!matches?.waiting;
      modes.querySelector("small").textContent = matches?.count > rows.length
        ? rows.length + " / " + matches.count : countLabel(rows.length, " 条结果");
      $("#quickVerb").textContent = tr(files ? "预览" : actions ? "执行" : "查看");
      const index = selected
        ? rows.findIndex(
            (r) =>
              (history && r === selected) ||
              (files && r.path === selected.path) ||
              samePane(r.target, selected.target) ||
              (actions &&
                r.title === selected.title &&
                r.detail === selected.detail),
          )
        : -1;
      // Reset the old list before inserting new options. Scrolling the first
      // option into view used to force layout of every result on each input.
      if (index < 0) results.scrollTop = 0;
      results.replaceChildren(fragment);
      // An asynchronous refresh must never redirect Enter to a different row.
      const missing = retain && (lostSelection || (selected && index < 0));
      select(missing ? null : Math.max(0, index), false);
    }
    updateQuick = () => {
      if (dialog.open) render(true);
    };
    showQuick = (prefix = "") => {
      if (!form.hidden || $("main").hidden) return;
      fileFinder.close();
      input.value = prefix;
      if (!dialog.open) dialog.showModal();
      focusQuery();
    };
    function localize() {
      renderShortcuts();
      const keyHint = hint("switcher");
      trigger.title = [tr("快速切换"), keyHint].filter(Boolean).join(" · ");
      for (const panel of panels) {
        const badge = panel.root.querySelector('[data-part="choose"] kbd');
        if (badge) badge.textContent = keyHint;
      }
      trigger.setAttribute("aria-label", trigger.title);
      $("#quickBar").title = trigger.title;
      $("#quickBar").setAttribute("aria-label", trigger.title);
      trigger.querySelector("kbd").textContent = keyHint;
      updateQuick();
    }
    initShortcuts(localize);
    localize();
    window.addEventListener("portico-language", localize);
    // Keep the previous editor or terminal as the dialog's return focus.
    for (const button of [trigger, $("#quickBar")])
      button.onmousedown = e => { if (e.button === 0) e.preventDefault(); };
    $("#quickBar").onclick = () => showQuick();
    trigger.onclick = () => showQuick($("#search").value);
    $("#search").onkeydown = (e) => {
      if (e.key === "Enter" && localKey(e)) {
        e.preventDefault();
        if (!e.repeat) trigger.click();
      }
    };
    openInPane.onclick = () => accept(true);
    dialog.querySelector(".closeTool").onclick = () => dialog.close();
    dialog.onclick = (e) => {
      if (e.target !== dialog) return;
      const r = dialog.getBoundingClientRect();
      if (
        e.clientX < r.left ||
        e.clientX > r.right ||
        e.clientY < r.top ||
        e.clientY > r.bottom
      )
        dialog.close();
    };
    dialog.onclose = () => {
      if (dialog.open) return;
      fileFinder.close();
      prompts = null;
      rows = [];
      results.replaceChildren();
      input.value = "";
    };
    for (const el of modes.querySelectorAll("button"))
      el.onclick = () => choose(el.dataset.mode);
    input.oninput = () => render();
    input.onkeydown = (e) => {
      if (!localKey(e) && !localKey(e, "Shift")) return;
      if (e.key === "ArrowDown" && !e.shiftKey) select(selection + 1);
      else if (e.key === "ArrowUp" && !e.shiftKey) select(selection < 0 ? -1 : selection - 1);
      else if (e.key === "Enter" && (!e.shiftKey || rows[selection]?.path)) {
        if (!e.repeat) accept(e.shiftKey);
      } else return;
      e.preventDefault();
    };

    // A held key can outlive a focus change. Consume its repeats until release,
    // even if a new pane, dialog or terminal now receives keyboard events.
    const held = new Set<string>();
    window.addEventListener("keyup", e => held.delete(e.code), true);
    window.addEventListener("blur", () => held.clear());
    window.addEventListener("keydown", e => {
      if (e.defaultPrevented || e.isComposing || e.keyCode === 229) return;
      if (e.repeat && held.has(e.code)) {
        e.preventDefault();
        e.stopPropagation();
        return;
      }
      if (!e.repeat) held.delete(e.code);
      const action = shortcut(e);
      if (!action || !form.hidden || $("main").hidden ||
          document.querySelector("dialog[open]:not(.terminalDraft),:popover-open") ||
          !$("#contextActions").hidden) return;
      const target = e.target instanceof Element ? e.target : null;
      const local = target?.closest(".cm-editor, input, select, textarea:not(.terminalInput), [contenteditable]:not(.terminalSurface)");
      if (local && !(action === "composer" && target.closest(".terminalDraft")) &&
          !(action === "find" && target.closest(".terminalFind"))) return;
      // A binding belongs to the workspace even when its target is temporarily
      // unavailable. Never leak it to a running program as a fallback.
      held.add(e.code);
      e.preventDefault();
      e.stopPropagation();
      if (e.repeat) return;
      const command = workspaceCommands(action)[action];
      if (command.run) command.run();
      else undoNotice(tr("当前无法执行此操作"), null, 2200);
    }, true);
  })();
}

export { updateQuick, showQuick };
