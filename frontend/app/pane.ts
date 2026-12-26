import { TerminalTraffic } from "../terminal/network.ts";
import { scheduleReconnect } from "../transport/reconnect.ts";
import { isAgent, isHostTerminal, isResource, isTerminal, samePane } from "../workspace/target.ts";
import { agents } from "./agents.ts";
import { arrangeView, detachPane, paneSource } from "./arrange.ts";
import { updateReviewPermission } from "./changes.ts";
import { showQuick } from "./commands.ts";
import { element, renderNotice } from "./dom.ts";
import { loadTerminalEngine, mountTerminal, prepareTerminalWasm } from "./engines.ts";
import { paneFeedback } from "./feedback.ts";
import { followFiles } from "./files.ts";
import { terminalHistory } from "./history.ts";
import { setMessage, tr } from "./i18n.ts";
import { terminalImages } from "./images.ts";
import { bindTerminalLinks } from "./links.ts";
import {
  deniedHosts,
  displayHost,
  hostBadge,
  machine,
  openMachines,
  refreshDisconnectedFleet,
  setHostDenied,
} from "./machines.ts";
import { scheduleWorkUpdate, waitingPanes, workInfo } from "./overview.ts";
import { resumeDraft, terminalInput } from "./page-input.ts";
import { paneStart } from "./pane-start.ts";
import { pickPaths } from "./paths.ts";
import { resources } from "./resources.ts";
import { highlight, list, paneLabel, rememberPane, routeName } from "./session-list.ts";
import { changeSession, createHere, endTerminal } from "./sessions.ts";
import { layoutReady, renderTabs, saveLayout, terminalTabs } from "./tabs.ts";
import { taskReferences } from "./task-references.ts";
import { ade } from "./tasks.ts";
import { terminalCache } from "./terminal-cache.ts";
import { bindTerminalInput, bindTerminalKeys, bindTerminalPaste } from "./terminal-input.ts";
import {
  captureTerminal,
  closeTerminalDetails,
  refreshTerminalSize,
  showTerminalDetails,
  syncTerminalDetails,
} from "./terminal-tools.ts";
import { mac as appleClipboard } from "./shortcuts.ts";
import { terminalDraft, terminalRecovery } from "./terminal.ts";
import { paneTransfers } from "./transfers.ts";
import { nextWaitingPane } from "./triage.ts";
import { directoryCommands } from "./views.ts";
import {
  active,
  appearance,
  askConfirm,
  canAutoFocusTerminal,
  closePane,
  contextActions,
  focusPane,
  loadTerminalIcons,
  page,
  panels,
  prefs,
  small,
  splitPane,
  toggleSidebar,
} from "./workspace.ts";

export function makePane(root) {
  const $ = (selector) =>
    root.querySelector('[data-part="' + selector.slice(1) + '"]');
  let term,
    disposeView,
    feedback,
    socket,
    attached = false,
    cancelRetry,
    current,
    generation = 0,
    sentInput = false,
    released = false,
    fitTimer,
    lastFit = "",
    noticeTimer;
  const phoneBack = root.querySelector(".phoneBack");
  const phoneBadge = phoneBack.querySelector("i");
  const extraKeys = root.querySelector(".extraKeys");
  phoneBack.onclick = () => toggleSidebar(true);
  root.querySelector(".phoneOverview").onclick = () =>
    document.getElementById("overviewOpen").click();
  root.querySelector(".phoneNextWaiting").onclick = () =>
    nextWaitingPane?.(1);
  function showKeys(show) {
    extraKeys.hidden = !show;
    $("#toggleKeys").setAttribute("aria-expanded", show);
  }
  $("#toggleKeys").onclick = () => showKeys(extraKeys.hidden);
  const statusLine = $("#status");
  function status(key, suffix = "") {
    statusLine.dataset.key = key;
    statusLine.dataset.suffix = suffix;
    statusLine.textContent = tr(key) + suffix;
  }
  let graphics, historyTools, retained;
  function clearScreen() {
    (graphics || retained?.graphics)?.dispose();
    (term || retained?.term)?.dispose();
    term = graphics = retained = null;
    delete root.dataset.renderer;
    $("#screen").replaceChildren();
    $("#viewport").scrollTo(0, 0);
  }
  function resize(force = false, take = false) {
    if (
      !term ||
      term.options.disableStdin ||
      socket?.readyState !== 1 ||
      page !== "panes" ||
      !root.clientWidth ||
      !$("#screen").clientHeight
    )
      return;
    if (!force && (small.matches || !prefs.autoFit || released)) return;
    const dims = term.proposeDimensions();
    if (!dims || !Number.isFinite(dims.rows) || !Number.isFinite(dims.cols))
      return;
    const cols = Math.min(600, Math.max(10, dims.cols)),
      rows = Math.min(240, Math.max(3, dims.rows));
    const key = cols + "x" + rows;
    if (
      !force &&
      (key === lastFit || (cols === term.cols && rows === term.rows))
    )
      return;
    lastFit = key;
    released = false;
    panel.traffic.send(socket, JSON.stringify({ type: take ? "take" : "fit", cols, rows }));
  }
  function queueFit() {
    if (small.matches) historyTools?.revealCursor();
    clearTimeout(fitTimer);
    fitTimer = setTimeout(() => resize(), 100);
  }
  const observer = new ResizeObserver(queueFit);
  observer.observe($("#screen"));
  const panel = {
    leaf: null as import("../workspace/layout.ts").Leaf,
    traffic: null as TerminalTraffic,
    draft: null as ReturnType<typeof terminalDraft>,
    transfer: null as ReturnType<typeof paneTransfers>,
    owner: null as string,
    notice: showNotice,
    busy: () => false,
    syncInput: null as (initial?: boolean) => void,
    cancelInput: null as () => void,
    hostAccessChanged: null as () => void,
    setParked: null as (hidden: boolean) => void,
    root,
    get target() {
      return current;
    },
    get term() {
      return term;
    },
    get generation() {
      return generation;
    },
    get socket() {
      return socket;
    },
    get missing() {
      return recovery.missing;
    },
    get attaching() {
      return !!socket && !attached;
    },
    open: connect,
    setSizeControl(action) {
      if (!term || socket?.readyState !== 1 ||
          (term.options.disableStdin && !(action === "release" && panel.owner === "self"))) return;
      if (action === "release") {
        released = true;
        panel.traffic.send(socket, JSON.stringify({ type: "release" }));
      } else {
        resize(true, action === "take");
      }
    },
    reusable() {
      if (disposeView) return true;
      return (
        !!current &&
        !!term &&
        socket?.readyState === 1 &&
        attached &&
        !panel.busy()
      );
    },
    reply() {
      if (disposeView) return panel.focus();
      if (panel.reusable() && !term.options.disableStdin) draft.show();
      else openDraftOnUnlock = true;
    },
    focus({ terminal = false } = {}) {
      if (!small.matches) {
        if (disposeView) {
          const selector = isAgent(current) ? ".agentInput" : ".resourceArea";
          root.querySelector(selector)?.focus({ preventScroll: true });
        } else if (term && !term.options.disableStdin) {
          if (terminal || !draft.restoreFocus()) term.focus();
        } else if (!current) {
          paneStart.focus(panel);
        }
        // A loading view or read-only pane may have no working input. Do
        // not leave keystrokes addressed to a previously focused split.
        if (!root.contains(document.activeElement) &&
            document.activeElement?.closest("#terminalPanel article"))
          (document.activeElement as HTMLElement).blur();
      }
      queueFit();
    },
    style() {
      feedback?.configure();
      if (term) {
        term.applyAppearance(appearance(), root);
        lastFit = "";
        queueFit();
      }
    },
    localize() {
      feedback?.configure();
      if (statusLine.dataset.key)
        status(statusLine.dataset.key, statusLine.dataset.suffix);
      panel.title();
    },
    title() {
      const info = current && workInfo?.(current);
      const name = current ? paneLabel(current, info) : tr("终端");
      root.dataset.state = info?.state || "";
      const owned = isHostTerminal(current) && !panel.missing;
      $("#hidePane").hidden = !owned;
      const close = $("#closePane");
      close.dataset.msgTitle = owned ? "结束终端" : panel.missing || isResource(current)
        ? "关闭视图" : "关闭视图，保留会话";
      close.title = tr(close.dataset.msgTitle);
      close.setAttribute("aria-label", close.title);
      if (small.matches) {
        renderQuickChips();
        const nextBtn = root.querySelector(".phoneNextWaiting");
        if (nextBtn) {
          const count = waitingPanes?.().length || 0;
          nextBtn.hidden = !count;
          if (count) {
            nextBtn.dataset.tasks = count;
            nextBtn.title = tr("下一个待处理") + " · " + count;
            nextBtn.setAttribute("aria-label", nextBtn.title);
          } else delete nextBtn.dataset.tasks;
        }
        const host = current ? displayHost(current.host) : tr("返回会话列表");
        const progress = info?.progressLabel || "";
        hostBadge(phoneBadge, current && machine(current.host));
        if ($("#phoneName").textContent !== name)
          $("#phoneName").textContent = name;
        if ($("#phoneHost").textContent !== host)
          $("#phoneHost").textContent = host;
        if ($("#phoneState").textContent !== progress)
          $("#phoneState").textContent = progress;
        phoneBack.dataset.state = info?.state || "";
        phoneBack.setAttribute(
          "aria-label",
          [tr("返回会话列表"), name, current && host, progress]
            .filter(Boolean)
            .join(" · "),
        );
      }
      const editable = isTerminal(current) && !panel.missing;
      if (editable) {
        route.setAttribute("role", "button");
        route.tabIndex = 0;
        route.setAttribute("aria-label", tr("点击改名") + " · " + name);
      } else {
        route.removeAttribute("role");
        route.removeAttribute("tabindex");
        route.removeAttribute("aria-label");
      }
      if (current) {
        hostBadge(root.querySelector(".paneGlyph"), machine(current.host));
        const detail = isTerminal(current) && (info?.work || info?.conversation);
        const context = detail && detail !== name ? detail : "";
        // In a split, keep the actual name ahead of a shared directory.
        // A single tab that already shows the name can omit it in CSS.
        if (route.firstElementChild?.textContent !== name ||
            (route.children[1]?.textContent || "") !== context) {
          route.replaceChildren();
          element("bdi", name, route);
          if (context) element("small", context, route);
        }
        updateProgramTitle(info);
        const host = displayHost(current.host);
        if (hostName.textContent !== host) hostName.textContent = host;
        route.title = [
          routeName(current),
          info?.cwd,
          editable && tr("点击改名"),
          tr("拖动以移动窗格"),
        ]
          .filter(Boolean)
          .join("\n");
      }
    },
    reset(message = "") {
      releaseView();
      panel.title();
      saveLayout();
      $("#welcome").hidden = false;
      $("#hint").hidden = true;
      endRename();
      program.title = program.textContent = "";
      hostBadge(root.querySelector(".paneGlyph"), null);
      route.textContent = tr("终端");
      route.removeAttribute("title");
      hostName.textContent = "";
      status(message);
      $("#pasteStatus").textContent = "";
      if (active === panel) highlight();
    },
    dispose() {
      observer.disconnect();
      releaseView();
    },
  };
  const draft = (panel.draft = terminalDraft(panel, () =>
    active === panel &&
    page === "panes" &&
    socket?.readyState === 1 &&
    term &&
    !term.options.disableStdin
      ? term
      : null,
  ));
  const recovery = terminalRecovery(panel);
  panel.transfer = paneTransfers(panel);
  panels.add(panel);
  root.addEventListener(
    "pointerdown",
    () => {
      if (active !== panel) focusPane(panel);
    },
    true,
  );
  root.addEventListener("focusin", () => {
    if (active !== panel) focusPane(panel);
  });
  root.addEventListener("click", (e) => {
    // The canvas margins target the TUI like Ghostty's canvas itself.
    // Clicking the title bar resumes the last input in this pane.
    const terminal = e.target.matches("[data-part=screen], [data-part=viewport]");
    if (
      (term && terminal) ||
      (e.target.closest("article > nav") &&
        !e.target.closest("button, input, [role=button], [popover]"))
    )
      panel.focus({ terminal });
  });
  const route = $("#route"),
    rename = $("#rename"),
    heading = root.querySelector(".paneTitle"),
    hostName = root.querySelector(".paneHost"),
    program = $("#programTitle");
  function updateProgramTitle(info) {
    // Activity and OSC titles can arrive in either order.
    program.hidden = [info?.cwd, info?.work, current?.label].includes(program.textContent);
  }
  function endRename() {
    rename.hidden = true;
    heading.hidden = false;
  }
  route.onclick = () => {
    if (!isTerminal(current) || panel.missing || rename.disabled) return;
    const target = current;
    rename.value = target.label;
    heading.hidden = true;
    rename.hidden = false;
    rename.focus();
    rename.select();
    rename.onblur = endRename;
    rename.onkeydown = async (e) => {
      if (e.isComposing) return;
      if (e.key === "Escape") {
        endRename();
        panel.focus();
        return;
      }
      if (e.key !== "Enter" || rename.disabled) return;
      const label = rename.value.trim();
      if (!label) return;
      if (label === target.label) {
        endRename();
        panel.focus();
        return;
      }
      rename.disabled = true;
      try {
        await changeSession(target.host, target, label);
        if (
          current === target &&
          active === panel &&
          page === "panes" &&
          document.activeElement === document.body
        )
          panel.focus();
      } catch (err) {
        if (current === target) status(err.message);
      } finally {
        rename.disabled = false;
        endRename();
      }
    };
  };
  route.onkeydown = (e) => {
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      route.click();
    }
  };
  paneStart.bind(panel);
  root.querySelector(".paneGlyph").onclick = () => showQuick(">");
  $("#hidePane").onclick = () => closePane(panel);
  $("#closePane").onclick = () =>
    isHostTerminal(current) && !panel.missing ? endTerminal(current, $("#closePane")) : closePane(panel);
  contextActions(
    root,
    (e) => {
      if (e?.target?.closest?.(".agentChat, .resourceBody")) return;
      const screen = e && $("#screen").contains(e.target);
      const terminal = term;
      if (!current && !terminal)
        return [
          [tr("新建会话"), "plus", $("#start").onclick],
          !$("#choose").hidden && [tr("查找会话"), "search", $("#choose").onclick],
          [tr("关闭视图"), "x", $("#closePane").onclick],
        ];
      const tracking = terminal?.modes.mouseTrackingMode;
      if (
        screen &&
        tracking &&
        tracking !== "none" &&
        !terminal.options.disableStdin &&
        !terminal.hasSelection() &&
        !e.altKey
      )
        return [];
      const writable =
        terminal && !terminal.options.disableStdin && !$("#keys").hidden;
      const paste = $("#paste").onclick;
      const selection = terminal?.getSelection();
      const clipboard = terminal && (screen || !small.matches);
      const target = current;
      const valid = () => target && current === target;
      const reference = taskReferences.command(panel);
      const canMove =
        target &&
        !small.matches &&
        (panels.size > 1 || terminalTabs.length > 1);
      return [
        clipboard && [
          tr("复制"),
          "copy",
          selection && (() => terminal === term && $("#copy").click()),
          false,
          selection ? (appleClipboard ? "⌘C" : "Ctrl+C") : tr("按住 Shift 拖选"),
        ],
        clipboard && [
          tr("粘贴"),
          "document",
          writable &&
            (() => {
              if (terminal === term && !terminal.options.disableStdin) {
                term.focus();
                paste();
              }
            }),
          false,
          appleClipboard ? "⌘V" : "Ctrl+Shift+V",
        ],
        clipboard && [
          tr("复制当前屏幕"),
          "copy",
          () => terminal === term && captureTerminal(panel, "screen"),
        ],
        clipboard && [
          tr("全选"),
          "rows",
          () => terminal === term && terminal.selectAll(),
        ],
        historyTools && [tr("搜索终端"), "search", historyTools.open],
        target && !isResource(target) && [
          tr(ade?.find(target) ? "任务详情" : "关联到新任务"),
          "tasks",
          () => valid() && ade.forPane(target),
        ],
        reference && [tr(reference.label), "paperclip", reference.run],
        ...directoryCommands(panel).map(([label, glyph, run]) => [tr(label), glyph, run]),
        isHostTerminal(target) && [
          tr("在当前目录新建 Agent"), "chip",
          () => valid() && agents.create(target.host, workInfo(target)?.cwd),
        ],
        terminal && [tr("终端详情"), "info", () => showTerminalDetails(panel)],
        writable && [tr("适应窗口"), "fit", () => panel.setSizeControl("fit")],
        isTerminal(target) && [tr("重新连接"), "refresh", () => valid() && connect(target)],
        null,
        !small.matches &&
          writable && [
            tr("插入远程路径"),
            "folder",
            () => pickPaths(panel),
          ],
        !screen &&
          !small.matches &&
          isTerminal(target) && [
            tr("上传到当前目录"),
            "upload",
            () => valid() && panel.transfer.upload(),
          ],
        !screen &&
          !small.matches &&
          isTerminal(target) && [
            tr("从当前目录下载"),
            "download",
            () => valid() && panel.transfer.download(),
          ],
        !small.matches &&
          target && [
            tr("在当前目录新建终端"),
            "folderTerm",
            () => valid() && createHere(target),
          ],
        null,
        !small.matches &&
          isTerminal(target) && [tr("重命名"), "pencil", () => route.click()],
        (screen || small.matches) && [
          tr("命令面板"),
          "command",
          () => showQuick(">"),
        ],
        screen &&
          !small.matches && [
            tr("左右分屏"),
            "split",
            panels.size < 4 && (() => splitPane(panel, "horizontal")),
          ],
        screen &&
          !small.matches && [
            tr("上下分屏"),
            "rows",
            panels.size < 4 && (() => splitPane(panel, "vertical")),
          ],
        canMove && [
          tr("移动窗格…"),
          "split",
          () => valid() && arrangeView(paneSource(panel)),
        ],
        canMove &&
          panels.size > 1 && [
            tr("移至新标签页"),
            "external",
            () => valid() && detachPane(panel),
          ],
        isHostTerminal(target) && !panel.missing && [tr("隐藏，保持后台运行"), "minus",
          () => valid() && closePane(panel)],
        isHostTerminal(target) && !panel.missing
          ? [tr("结束终端…"), "x", () => valid() && !panel.missing && endTerminal(target, $("#paneMenu")), true]
          : [tr("关闭视图"), "x", () => valid() && closePane(panel)],
      ];
    },
    $("#paneMenu"),
  );
  function syncInputTools(ready, locked) {
    $("#keys").hidden = !ready && !locked;
    $("#toggleKeys").hidden = !ready;
    root.querySelector(".lockedSearch").hidden = !locked;
    if (small.matches) historyTools?.revealCursor();
    renderQuickChips();
    const notice = $("#pasteStatus");
    if (!locked && notice.dataset.tone === "lock") {
      clearTimeout(noticeTimer);
      notice.replaceChildren();
    }
  }
  let openDraftOnUnlock = false;

  const quickChips = root.querySelector(".quickChips");
  function renderQuickChips() {
    if (!quickChips) return;
    const show =
      small.matches &&
      term &&
      !term.options.disableStdin &&
      current &&
      workInfo(current)?.state === "blocked";
    quickChips.hidden = !show;
    if (!show || quickChips.childElementCount) return;
    const chips = [
      ["↵", "\r"],
      ["y", "y"],
      ["n", "n"],
      ["1", "1"],
      ["2", "2"],
      ["Esc", "\x1b"],
      ["Ctrl+C", "\x03"],
    ];
    for (const [label, seq] of chips) {
      const btn = element("button", label, quickChips);
      btn.type = "button";
      btn.onpointerdown = (e) => e.preventDefault();
      btn.onclick = () => {
        if (active !== panel || quickChips.hidden || socket?.readyState !== 1 ||
            !term || term.options.disableStdin) return;
        term.input(seq);
        // Guard double taps on the same choice. Keep Return after a letter,
        // repeated interrupts and physical keyboard input independent.
        if (seq !== "\x03" && seq !== "\x1b") {
          btn.disabled = true;
          setTimeout(() => (btn.disabled = false), 320);
        }
      };
    }
  }
  function showNotice(text, tone, duration) {
    clearTimeout(noticeTimer);
    const line = $("#pasteStatus");
    renderNotice(line, text, tone);
    noticeTimer = setTimeout(() => {
      line.replaceChildren();
    }, duration);
  }
  function releaseView() {
    disposeView?.();
    disposeView = null;
    panel.transfer.bind(null);
    generation++;
    cancelRetry?.();
    cancelRetry = null;
    clearTimeout(fitTimer);
    clearTimeout(noticeTimer);
    socket?.close();
    resetControls();
    recovery.clear();
    clearScreen();
    current = socket = null;
  }
  function resetControls(keepDraft = false) {
    attached = false;
    panel.syncInput = panel.cancelInput = panel.setParked = null;
    openDraftOnUnlock = false;
    showKeys(false);
    if (quickChips) quickChips.hidden = true;
    closeTerminalDetails?.(panel);
    if (keepDraft) draft.enable(false);
    else draft.reset();
    historyTools?.dispose();
    historyTools = null;
    feedback?.dispose();
    feedback = null;
    $("#keys").hidden = $("#copy").hidden = true;
    $("#ime").value = "";
    $("#keybar").replaceChildren();
  }
  function connect(target, { attempt = 0 } = {}) {
    disposeView?.();
    disposeView = null;
    const same = samePane(target, current);
    if (!same) {
      panel.traffic = null;
      sentInput = false;
    }
    panel.owner = null;
    released = false;
    $("#welcome").hidden = true;
    $("#hint").hidden = true;
    $("#hint").className = "";
    lastFit = "";
    clearTimeout(fitTimer);
    clearTimeout(noticeTimer);
    resetControls(same);
    const start = performance.now(),
      id = ++generation;
    cancelRetry?.();
    cancelRetry = null;
    socket?.close();
    socket = null;
    if (same && isHostTerminal(target)) {
      // Leave the last screen readable until a replacement actually arrives.
      // Keep its renderer out of the new connection's input and resize paths.
      if (term) {
        term.options.disableStdin = true;
        retained = { term, graphics };
        term = graphics = null;
      }
      recovery.show("reconnecting");
    } else {
      recovery.clear();
      clearScreen();
    }
    endRename();
    program.title = program.textContent = "";
    current = target;
    if (isTerminal(target)) draft.restore();
    panel.transfer.bind(isTerminal(target) ? target : null);
    if (active === panel && isTerminal(target)) followFiles?.();
    saveLayout();
    highlight();
    const { host, session_id, block_id, label } = target;
    panel.title();
    $("#pasteStatus").textContent = "";
    panel.hostAccessChanged = null;
    if (isHostTerminal(target)) {
      panel.hostAccessChanged = () => {
        if (id === generation) connect(target);
      };
    }
    const denied = isHostTerminal(target) && deniedHosts.has(host);
    if (!isTerminal(target) || denied) {
      panel.busy = () => false;
      if (denied) {
        resumeDraft.delete(target);
        panel.transfer.bind(null);
        status("凭证被拒");
        recovery.show("credentials", () => openMachines(host));
        panel.title();
        return;
      }
      status("");
      const provider = isAgent(target) ? agents :
        machine(target.host)?.files && resources;
      disposeView = provider?.mount?.(panel, target);
      if (!disposeView) status("机器已停用或移除");
      else if (isAgent(target) && active === panel) rememberPane(target);
      return;
    }
    status("同步中");
    const preview = terminalCache.takeFrame(target);
    if (preview) {
      $("#screen").append(preview);
      recovery.show("syncing");
    }
    const url = new URL("/api/" + host + "/terminal", location.href);
    url.protocol = location.protocol === "https:" ? "wss:" : "ws:";
    url.search = new URLSearchParams({ session_id, block_id }).toString();
    const traffic = (panel.traffic = new TerminalTraffic(panel.traffic));
    const ws = (socket = new WebSocket(url));
    ws.binaryType = "arraybuffer";
    // Overlap the shared download with the handshake and remote attach.
    // Mount owns error handling and can retry a failed speculative fetch.
    prepareTerminalWasm().catch(() => {});
    loadTerminalEngine().catch(() => {});
    let pasting = false,
      imageSent = false;
    let ready = false,
      failed = false,
      ended = false,
      chain = Promise.resolve();
    feedback = paneFeedback(host, ws, $("#latency"), draft, traffic, () => {
      if (id !== generation || ended || failed) return;
      resumeDraft.delete(target);
      if (terminalCache.drop(panel)) return;
      traffic.interrupted(performance.now());
      // Retire this generation immediately. Waiting for a close handshake
      // on a silent connection could leave the pane accepting keystrokes.
      connect(target, { attempt: attempt + 1 });
    });
    let keysBuilt = false;
    panel.cancelInput = () => {
      epoch++;
      draft.cancelSend();
      if (pasting && imageSent && ws.readyState === 1)
        traffic.send(ws, JSON.stringify({ type: "cancelPaste" }));
      pasting = imageSent = false;
    };
    panel.setParked = (hidden) => {
      if (!attached || id !== generation || ws.readyState !== 1) return;
      traffic.send(ws, JSON.stringify({type: "visibility", visible: !hidden}));
      panel.syncInput();
    };
    panel.busy = () => panel.transfer.busy || pasting || !$("#rename").hidden;
    function send(msg) {
      if (id !== generation || ws.readyState !== 1 || terminalCache.has(panel)) return;
      if (msg.type === "automatic" && attached) {
        traffic.send(ws, JSON.stringify(msg));
        return;
      }
      if (ready && terminalInput.enabled && active === panel && page === "panes") {
        traffic.send(ws, JSON.stringify(msg));
        // Keep just a flag through failed dials, never the text. A focus
        // report or an image staged without a paste isn't a user edit.
        if (msg.type === "paste") sentInput = true;
        if (msg.type === "input") {
          const edit = msg.data !== "\x1b[I" && msg.data !== "\x1b[O";
          if (edit) sentInput = true;
          feedback?.input(edit);
        }
        if (msg.type === "input" && /[\r\n]/.test(msg.data))
          scheduleWorkUpdate?.(host);
      }
    }
    const note = (msg, tone = "info", duration = 3500) => {
      if (id === generation) showNotice(msg, tone, duration);
    };
    function recovered() {
      if (sentInput) note(tr("连接已恢复，请核对断线前的输入"), "info", 6000);
      else note(tr("输出已恢复"));
      sentInput = false;
    }
    let epoch = 0;
    async function copyText(text) {
      if (!text) return note(tr("按住 Shift 拖选"));
      try {
        await navigator.clipboard.writeText(text);
        note(tr("已复制"), "check", 1400);
      } catch {
        note(tr("浏览器不允许写剪贴板"), "error");
      }
    }
    const paneActive = () =>
      ready &&
      id === generation &&
      active === panel &&
      page === "panes" &&
      ws.readyState === 1 &&
      document.hasFocus() &&
      !document.hidden;
    async function pasteText(text) {
      if (!text || !paneActive()) return;
      if (!term.modes.bracketedPasteMode && /[\r\n]/.test(text)) {
        const grant = epoch;
        const ok = await askConfirm(root.querySelector("nav") || root, {
          title: tr("确认多行粘贴"),
          detail: tr("多行文本可能执行命令，确认粘贴？"),
          accept: tr("粘贴"),
        });
        if (!ok || grant !== epoch || !paneActive()) return;
      }
      if (paneActive()) term.paste(text);
    }
    async function pasteImage(image) {
      if (!paneActive() || pasting) return;
      if (image.size > 12 * 1024 * 1024) {
        note(tr("图片超过 12 MiB"), "error");
        return;
      }
      const grant = epoch;
      pasting = true;
      note(tr("正在粘贴…"));
      try {
        const bytes = await image.arrayBuffer();
        if (grant !== epoch) return;
        if (!paneActive()) {
          pasting = false;
          return;
        }
        traffic.send(ws, bytes);
        imageSent = true;
      } catch {
        if (grant !== epoch) return;
        pasting = false;
        note(tr("无法读取剪贴板图片"), "error");
      }
    }
    function setupInput() {
      const ime = $("#ime");
      const bar = $("#keybar");
      bar.replaceChildren();
      const keys = {
        Esc: "\x1b",
        Tab: "\t",
        "↑": "A",
        "↓": "B",
        "←": "D",
        "→": "C",
        "↵": "\r",
        [tr("退格")]: "\x7f",
        "Shift+Tab": "\x1b[Z",
        "Ctrl+C": "\x03",
        "Ctrl+D": "\x04",
        "Ctrl+Z": "\x1a",
        "Ctrl+A": "\x01",
        "Ctrl+E": "\x05",
        "Ctrl+L": "\x0c",
        "Ctrl+R": "\x12",
        "Ctrl+W": "\x17",
        "Ctrl+T": "\x14",
        "Ctrl+N": "\x0e",
        "Ctrl+V": "\x16",
        "Ctrl+S": "\x13",
        "Ctrl+U": "\x15",
        "Ctrl+K": "\x0b",
        PgUp: "\x1b[5~",
        PgDn: "\x1b[6~",
      };
      for (const [label, key] of Object.entries(keys)) {
        const btn = element("button", label, bar);
        if (key === "\x7f") btn.dataset.msg = "退格";
        if (key === "\x03") setMessage(btn, "Ctrl+C · 中断");
        if (key === "\x16") setMessage(btn, "Ctrl+V · 发送按键");
        btn.onpointerdown = (e) => e.preventDefault();
        btn.onclick = () =>
          send({
            type: "input",
            data: /^[ABCD]$/.test(key)
              ? (term.modes.applicationCursorKeysMode ? "\x1bO" : "\x1b[") + key
              : key,
          });
      }
      const find = element("button", tr("搜索终端"), bar);
      find.dataset.msg = "搜索终端";
      find.onclick = historyTools.open;
      $("#insert").onclick = () => {
        if (!ready || id !== generation || !ime.value) return;
        term.paste(ime.value);
        ime.value = "";
        ime.focus();
      };
      $("#paste").onclick = async () => {
        const grant = epoch;
        try {
          if (!navigator.clipboard.read) {
            const text = await navigator.clipboard.readText();
            if (grant === epoch) pasteText(text);
            return;
          }
          for (const item of await navigator.clipboard.read()) {
            const type = item.types.includes("image/png")
              ? "image/png"
              : "text/plain";
            if (!item.types.includes(type)) continue;
            const blob = await item.getType(type);
            if (grant !== epoch || !paneActive()) return;
            if (type === "image/png") return pasteImage(blob);
            const text = await blob.text();
            if (grant === epoch) pasteText(text);
            return;
          }
        } catch {
          note(tr("无法读取剪贴板，请使用系统粘贴"), "error");
        }
      };
    }
    function finishPane(code, missing = false) {
      panel.hostAccessChanged = null;
      if (terminalCache.drop(panel)) {
        list(host);
        return;
      }
      ended = true;
      ready = false;
      resetControls(true);
      if (term) term.options.disableStdin = true;
      panel.owner = null;
      panel.transfer.bind(null);
      $("#pasteStatus").textContent = "";
      if (missing) {
        // Missing on this host does not identify a process exit. Preserve
        // the address, frame and draft until the user closes this view.
        resumeDraft.delete(target);
        status("此主机找不到原终端");
        recovery.show("missing", () => connect(target));
        panel.title();
        renderTabs();
        ws.close();
        return;
      }
      recovery.clear();
      status(
        "进程已退出",
        Number.isInteger(code) ? " · " + tr("退出码 ") + code : "",
      );
      $("#hint").className = "ended";
      setMessage($("#hint"), "进程已退出，请选择其他窗格");
      $("#hint").hidden = false;
      // A completed hc check still has a readable capture. Keep its identity
      // until removed. A kill event may arrive before the destroy HTTP reply.
      resumeDraft.delete(target);
      if (draft.hasDraft()) recovery.show("exited");
      panel.title();
      $("#hint").hidden = !!term;
      ws.close();
    }
    function titleChanged(value) {
      if (id !== generation || ended) return;
      program.textContent = value
        .replace(/[\x00-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]/g, "")
        .trim()
        .slice(0, 160);
      program.title = program.textContent;
      updateProgramTitle(workInfo?.(current));
    }
    function isBlank() {
      const buffer = term.buffer.active;
      for (let i = 0; i < term.rows; i++) {
        if (
          buffer
            .getLine(buffer.baseY + i)
            ?.translateToString(true)
            .trim()
        )
          return false;
      }
      return true;
    }
    let size;
    async function openTerminal() {
      if (retained) clearScreen();
      const mounted = await mountTerminal(
        $("#screen"),
        {
          ...size,
          ...appearance(),
          automaticReply: (data) => send({ type: "automatic", data }),
          disableStdin: true,
          cursorBlink: true,
          cursorStyle: "block",
        },
        () => id === generation && !ended,
      );
      if (!mounted || id !== generation) {
        mounted?.dispose();
        return;
      }
      term = mounted;
      // The optional icon font is larger than the compressed engine.
      // Start it only once a current pane has mounted successfully.
      loadTerminalIcons();
      for (const el of [term.element, term.textarea]) {
        if (!el.hasAttribute("aria-label")) continue;
        el.dataset.msgAriaLabel = "终端输入";
        el.setAttribute("aria-label", tr("终端输入"));
      }
      term.onFontMetricsChange?.(queueFit);
      // Icon fonts or preferences can change while the engine loads.
      term.applyAppearance(appearance(), root);
      if (term.initialTitle) titleChanged(term.initialTitle);
      term.onTitleChange(titleChanged);
      graphics = terminalImages(term);
      bindTerminalKeys(term, copyText, paneActive);
      historyTools = terminalHistory(term, root);
      bindTerminalPaste(term, pasteText, pasteImage);
      bindTerminalInput(term, send, () => epoch);
      bindTerminalLinks?.(term, () => current, () => $("#screen"));
    }
    panel.syncInput = (initial = false) => {
      if (!attached || id !== generation || ended || failed || ws.readyState !== 1) return;
      const next = terminalInput.enabled && !terminalCache.has(panel);
      const changed = initial || next !== ready;
      if (changed) {
        if (!next) panel.cancelInput();
        ready = next;
        term.options.disableStdin = !ready;
      }
      // The page lock can change while this stream is waiting or parked.
      syncInputTools(ready, !terminalInput.enabled);
      if (!changed) return;
      draft.enable(ready);
      if (ready && !keysBuilt) {
        setupInput();
        keysBuilt = true;
      } else if (!ready) {
        showKeys(false);
        $("#ime").value = "";
      }
      if (active === panel) updateReviewPermission?.();
      // Toggling the local lock must not change grid ownership.
      if (initial && ready) {
        if (!small.matches) {
          requestAnimationFrame(() => {
            if (id === generation && ready && !terminalCache.has(panel)) resize();
          });
        } else queueFit();
      }
      refreshTerminalSize?.(panel);
      status(ready ? "可输入" : "");
      if (ready && openDraftOnUnlock && active === panel && page === "panes") {
        openDraftOnUnlock = false;
        draft.show();
      } else {
        openDraftOnUnlock = false;
        if (ready && active === panel && canAutoFocusTerminal() && !draft.restoreFocus())
          term.focus();
      }
    };
    async function handle(data) {
      if (id !== generation || failed || ended) return;
      if (typeof data !== "string") {
        const bytes = new Uint8Array(data, 1);
        const kind = new Uint8Array(data)[0];
        // ADE sends a complete VT redraw (V) followed by raw deltas (D).
        if (kind === 86) await openTerminal();
        else if (kind !== 68) throw Error("Unexpected terminal frame");
        if (id === generation) await graphics.write(bytes);
        if (id !== generation) return;
        if (!$("#hint").hidden && !isBlank()) $("#hint").hidden = true;
        return;
      }
      const m = JSON.parse(data);
      if (m.type === "resize") {
        size = { cols: m.cols, rows: m.rows };
        if (term) {
          term.resize(m.cols, m.rows);
          refreshTerminalSize?.(panel);
        }
      } else if (m.type === "ready" && ws.readyState === 1) {
        recovery.clear();
        panel.owner = m.owner;
        if (panel === active) syncTerminalDetails?.();
        attempt = 0;
        traffic.attached(performance.now());
        feedback?.start();
        if (active === panel) rememberPane(target);
        term.onSelectionChange(() => {
          if (id === generation && !ended)
            $("#copy").hidden = !term.hasSelection();
        });
        $("#copy").onclick = () => copyText(term.getSelection());
        attached = true;
        if (isBlank()) {
          $("#hint").className = "";
          setMessage($("#hint"), "已连接，等待终端输出");
          $("#hint").hidden = false;
        }
        statusLine.dataset.ms = String(Math.round(performance.now() - start));
        panel.syncInput(true);
        if (sentInput) recovered();
      } else if (m.type === "owner") {
        panel.owner = m.value;
        refreshTerminalSize?.(panel);
      } else if (m.type === "occupied") {
        note(tr("其他客户端正在管理尺寸，未调整"));
      } else if (m.type === "staged") {
        if (ready && pasting && imageSent) {
          if (!paneActive()) {
            send({ type: "cancelPaste" });
            pasting = false;
            note(tr("已取消"), "info", 1600);
            return;
          }
          if (m.app !== "codex") {
            const grant = epoch;
            const ok = await askConfirm(root.querySelector("nav") || root, {
              title: tr("确认粘贴图片"),
              detail:
                tr("将临时图片路径粘贴到 ") +
                displayHost(host) +
                " / " +
                label +
                " / " +
                block_id.slice(-6) +
                tr(" 的 ") +
                m.app +
                tr("？不会自动发送。"),
              accept: tr("粘贴"),
            });
            if (id !== generation || !ready || !pasting || grant !== epoch)
              return;
            if (!ok || !paneActive()) {
              send({ type: "cancelPaste" });
              pasting = false;
              note(tr("已取消"), "info", 1600);
              return;
            }
          }
          send({ type: "paste" });
        }
      } else if (m.type === "pasted" || m.type === "imageError") {
        pasting = imageSent = false;
        note(
          m.type === "pasted"
            ? m.app === "pi"
              ? tr("请让 Pi 读取图片路径，手动发送")
              : tr("请核对 ") + m.app + tr(" 附件后手动发送")
            : m.reason === "upload"
              ? tr("截图上传失败，请检查图片格式、目录权限和可用空间")
              : tr("粘贴失败，请确认前台为 Codex、Pi 或 agy"),
          m.type === "pasted" ? "check" : "error",
        );
      } else if (m.type === "exit") finishPane(m.code, m.missing);
    }
    // Merge adjacent deltas while parsing or awaiting a split redraw. Never
    // batch across a snapshot, resize, permission change or exit message.
    let batch = null,
      finishBatch,
      overloaded = false;
    ws.onmessage = ({ data }) => {
      if (id !== generation || ended || failed || overloaded) return;
      traffic.receive(data);
      feedback.received();
      if (typeof data === "string" && data.includes('"pong"')) {
        const msg = JSON.parse(data);
        if (msg.type === "pong") {
          feedback?.pong(msg.seq);
          return;
        }
      }
      finishBatch?.();
      let job;
      if (typeof data !== "string" && new Uint8Array(data)[0] === 68) {
        const view = new Uint8Array(data, 1);
        if (terminalCache.retireOnOutput(panel, view.length)) return;
        if (traffic.enqueue(view.length)) {
          overloaded = true;
          note(tr("输出积压，重新同步画面"));
          ws.close();
          return;
        }
        if (batch && batch.length + view.length <= 131072) {
          batch.parts.push(view);
          batch.length += view.length;
          return;
        }
        job = batch = { parts: [view], length: view.length };
      } else batch = null;
      chain = chain
        .then(async () => {
          if (id !== generation || ended || failed || overloaded) return;
          if (!job) return handle(data);
          if (job === batch && term?.coalesceOutput?.(job.parts.at(-1))) {
            await new Promise<void>((resolve) => {
              const timer = setTimeout(() => finishBatch(), 40);
              finishBatch = () => {
                finishBatch = null;
                clearTimeout(timer);
                resolve();
              };
            });
          }
          if (job === batch) batch = null;
          if (job.parts.length > 1) {
            const buf = new Uint8Array(1 + job.length);
            buf[0] = 68;
            let offset = 1;
            for (const part of job.parts) {
              buf.set(part, offset);
              offset += part.length;
            }
            data = buf.buffer;
          }
          await handle(data);
          traffic.pending -= job.length;
        })
        .catch(() => {
          if (id !== generation) return;
          failed = true;
          ready = false;
          panel.cancelInput?.();
          resetControls(true);
          if (term) term.options.disableStdin = true;
          $("#hint").hidden = true;
          status(term ? "无法解码终端" : "无法启动终端");
          // A local load or decode error requires an explicit retry. Never
          // keep the socket writable or replay a send on the next mount.
          recovery.show(term ? "decode" : "load", () => connect(target));
          ws.close();
        });
    };
    ws.onclose = async (event) => {
      if (id === generation) {
        resumeDraft.delete(target);
      }
      if (id === generation && terminalCache.drop(panel)) return;
      await chain;
      if (id !== generation || failed || ended) return;
      if (event?.code === 4403) {
        setHostDenied(host, true);
        return;
      }
      traffic.interrupted(performance.now());
      // Renewing a host credential closes its sockets. Preserve the focused
      // editor on reconnect, without resuming a send or moving focus to it.
      if (active === panel && draft.editingDraft()) resumeDraft.add(target);
      ready = false;
      resetControls(true);
      panel.owner = null;
      if (term) term.options.disableStdin = true;
      $("#hint").hidden = true;
      $("#pasteStatus").textContent = "";
      status("已断开 · 等待重连");
      // The host event feed owns tree refresh and HTTP fallback. Do not
      // queue another session.list for every disconnected pane.
      if (!machine(host)?.fixed) refreshDisconnectedFleet();
      function retry() {
        if (id === generation && machine(host)?.available)
          connect(target, { attempt: attempt + 1 });
      }
      recovery.show("reconnecting", retry);
      cancelRetry = scheduleReconnect(attempt, retry);
    };
  }

  if (small.matches && layoutReady) panel.title();
  return panel;
}
