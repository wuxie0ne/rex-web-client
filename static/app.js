const form = $("#login");
let suspended, resumeWithBrowser;
function login(keepDrafts = true) {
  if (!form.hidden) return;
  window.idleLock?.stop();
  resumeWithBrowser = keepDrafts && !window.rexSigningOut;
  $("#idleMessage").hidden = true;
  if (!$("main").hidden && !window.rexSigningOut)
    suspended = [...panels].map((p) => [p, p.target]);
  form.querySelector("input").value = "";
  form.querySelector("p").textContent = "";
  passwordSettings.open = false;
  passwordForm.reset();
  tabPreview.hide();
  layoutReady = false;
  layoutSync.stop();
  window.ade?.stop();
  window.agents?.stop?.();
  window.stopReview?.();
  rexActions.stop();
  resumeInput = new WeakMap();
  transfers.reset();
  clearParked();
  window.stopActivity?.();
  deniedHosts.clear();
  window.clearUndo?.();
  $("#contextActions").hidden = true;
  for (const popup of document.querySelectorAll(":popover-open"))
    popup.hidePopover();
  for (const dialog of document.querySelectorAll("dialog[open]"))
    dialog.close();
  for (const p of panels) p.reset();
  terminalInput.reset();
  observeOnly.clear();
  window.resources?.clear();
  focusedTarget = previousTarget = null;
  paneHistory.clear();
  if (!keepDrafts || window.rexSigningOut) forgetTerminalDrafts(() => true);
  $("main").hidden = true;
  form.hidden = false;
}
const logout = $("#logout");
logout.onclick = async () => {
  if (
    window.hasFileWork?.() &&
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
    window.rexSigningOut = true;
    login();
    // The next document owns sign-in. Don't accept credentials here while
    // reload is still waiting on the network.
    form.querySelector("input").disabled = true;
    form.querySelector("button").disabled = true;
    localStorage.rexLogout = String(Date.now());
    location.reload();
  } catch {
    logout.disabled = false;
    setMessage(logout, "退出失败，请重试");
  }
};
window.addEventListener("storage", (e) => {
  if (e.key !== "rexLogout") return;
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
      headers: { "X-Rex-Lock-Minutes": window.idleLock?.minutes() ?? 60 },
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
  const tag = res.headers.get("X-Rex-Login");
  if (tag) localStorage.rexSignedIn = tag;
  if (!suspended) return location.reload();
  await resumeLogin(res);
};

// A sibling tab can reauthenticate this browser. Verify the new cookie
// with the service before revealing suspended terminals or drafts.
window.addEventListener("storage", async (e) => {
  if (
    e.key !== "rexSignedIn" ||
    form.hidden ||
    !suspended ||
    !resumeWithBrowser
  )
    return;
  try {
    const res = await fetch("/api/auth");
    if (
      res.ok &&
      res.headers.get("X-Rex-Login") === e.newValue &&
      !form.hidden &&
      resumeWithBrowser &&
      suspended
    )
      await resumeLogin(res);
  } catch {
    // Leave the local sign-in form available if the service is unreachable.
  }
});

async function resumeLogin(res) {
  const previous = suspended;
  suspended = null;
  form.hidden = true;
  window.idleLock?.start(res);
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
    if (target && machine(target.host)?.available) panel.open(target, false);
  layoutReady = true;
  layoutSync.watch();
  window.ade.watch();
  saveLayout();
  window.syncFiles?.();
  await window.revalidateDrafts?.();
}
const passwordSettings = $("#passwordSettings"),
  passwordForm = $("#passwordForm"),
  passwordSubmit = passwordForm.querySelector("button"),
  passwordResult = passwordForm.querySelector("output"),
  currentPassword = $("#currentPassword");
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
function element(name, text, parent) {
  const n = document.createElement(name);
  n.textContent = text;
  parent.append(n);
  return n;
}
function createSessionRow(box, host, session, block) {
  const row = element("div", "", box);
  const btn = element("button", "", row);
  if (!block) {
    row.className = "ended";
    sessionMenu(row, btn, host, session);
    return row;
  }
  const target = {
    host,
    session_id: session.session_id,
    block_id: block.block_id,
    label: session.label || session.session_id,
  };
  row.className = "paneRow";
  row.dataset.block = block.block_id;
  row.dataset.id = host + block.block_id;
  btn.dataset.session = session.session_id;
  element("i", "", btn).className = "tile";
  element("b", "", btn);
  element("small", "", btn);
  element("span", "", btn).className = "activity";
  const menu = element("button", "", row);
  menu.dataset.msgTitle = "管理会话";
  menu.title = tr("管理会话");
  menu.className = "more";
  icon(menu, "more");
  btn.onclick = () => {
    if (!window.ade?.openResult(target)) chooseSession(target);
  };
  sessionMenu(row, menu, host, session, target);
  return row;
}

// A background title can change between pointerdown and pointerup. Keep
// the original button attached so the browser still delivers the click.
function syncSessionRows(box, host, sessions) {
  const existing = new Map();
  for (const row of box.querySelectorAll(".paneRow,.ended")) {
    existing.set(JSON.stringify([row.dataset.sessionId, row.dataset.block]), row);
  }
  box.querySelector(":scope > p")?.remove();
  if (!sessions.length) setMessage(element("p", "", box), "暂无会话");
  const ordered = [];
  for (const session of sessions) {
    const multiple = session.items.length > 1;
    for (const block of session.items.length ? session.items : [null]) {
      const key = JSON.stringify([session.session_id, block?.block_id]);
      const row = existing.get(key) || createSessionRow(box, host, session, block);
      existing.delete(key);
      ordered.push(row);
      row.applyLabel(session.label);
      const btn = row.querySelector("button");
      btn.draggable = !small.matches;
      if (!block) continue;
      hostBadge(btn.querySelector(".tile"), machine(host));
      btn.dataset.window = multiple ? block.window : "";
      btn.dataset.detail =
        (multiple ? block.window + " / " : "") + (block.label || "Shell");
    }
  }
  for (const row of existing.values()) row.remove();
  // Remove stale rows first so their surviving siblings stay in place.
  ordered.forEach((row, index) => {
    const next = box.children[index + 1];
    if (next !== row) box.insertBefore(row, next);
  });
}

async function list(host, rows) {
  const box = hostSection(host);
  if (!box || !machine(host)?.available) return;
  const h = document.createElement("h3");
  h.textContent = machine(host).label;
  // Keep the old rows in place until the refreshed list is ready.
  if (box.firstElementChild) box.firstElementChild.replaceWith(h);
  else box.append(h);
  const tag = element("span", "", h);
  setMessage(tag, "连接中");
  const more = element("button", "", h);
  const symbol = element("i", "", h);
  hostBadge(symbol, machine(host));
  if (deniedHosts.has(host)) {
    box.replaceChildren(h);
    setMessage(tag, "凭证被拒");
    tag.className = "off";
    more.dataset.msgTitle = "机器管理";
    more.title = tr("机器管理");
    icon(more, "settings");
    more.onclick = () => openMachines(host);
    return;
  }
  more.dataset.msgTitle = "新建会话";
  more.title = tr("新建会话");
  icon(more, "plus");
  more.onclick = () => createSession(host);
  contextActions(h, () => [
    [tr("新建会话"), "plus", () => createSession(host)],
    [tr("刷新会话"), "refresh", () => list(host)],
  ]);
  try {
    if (rows === null) return;
    if (!rows) {
      const res = await fetch("/api/" + host + "/sessions");
      if (res.status === 401) return login();
      if (!res.ok) throw Error();
      rows = await res.json();
      if (!h.isConnected) return;
      h.firstChild.textContent = JSON.parse(res.headers.get("X-Host-Label"));
    }
    tag.dataset.msgTitle = "在线";
    tag.title = tr("在线");
    setMessage(tag, "在线");
    tag.className = "online";
    syncSessionRows(box, host, rows);
    highlight();
    window.paintActivity?.(host);
    window.syncFileSource?.(host);
  } catch {
    if (h.isConnected) box.replaceChildren(h);
    window.updateNewSession?.();
    delete tag.dataset.msgTitle;
    tag.removeAttribute("title");
    setMessage(tag, "● 离线");
    tag.className = "off";
  }
}
// Keep resource visits out of persisted session history. Backtracking can
// use them while the view is still open but should never reopen a file.
let focusedTarget, previousTarget;
function highlight() {
  if (current && panels.has(active) && !samePane(current, focusedTarget)) {
    previousTarget = focusedTarget;
    focusedTarget = current;
  }
  window.agents?.highlight?.();
  window.syncInspectorActions?.();
  window.updateNewSession?.();
  window.ade?.context();
  for (const el of document.querySelectorAll(".paneRow"))
    el.classList.toggle(
      "active",
      !!current && el.dataset.id === current.host + current.block_id,
    );
}
async function refresh(manual = true) {
  try {
    await syncFleet(true);
    if (manual) window.restartActivity?.();
  } catch {
    $("#hosts").textContent = tr("未能读取机器，请刷新");
  }
}
function workName(t) {
  const item = window.workInfo?.(t);
  return item?.work || "";
}
function terminalName(name, info) {
  return info?.blockTag ? name + " " + info.blockTag : name;
}
function paneLabel(t, info) {
  if (isAgent(t)) return info?.conversation || t.label;
  return terminalName(t.label, info);
}
function routeName(t) {
  const info = window.workInfo?.(t);
  const heading = info?.conversation || workName(t);
  const label = paneLabel(t, info);
  return [
    label,
    heading !== label && heading !== t.label && heading,
    displayHost(t.host),
  ]
    .filter(Boolean)
    .join("  ·  ");
}
const savedRecent = storedJSON(sessionStorage.recent);
let recent = Array.isArray(savedRecent)
  ? savedRecent.filter(validTarget).slice(0, 6)
  : [];
function rememberPane(target) {
  recent = [target, ...recent.filter((t) => !samePane(target, t))].slice(0, 6);
  drawRecent();
}
function drawRecent() {
  const bar = $("#recent");
  recent = recent.filter((t) => machine(t.host)?.available);
  const saved = JSON.stringify(recent);
  if (sessionStorage.recent !== saved) sessionStorage.recent = saved;
  const closed = recent
    .filter((t) => window.workInfo?.(t) && !tabForTarget(t, workspaceOf(t)))
    .slice(0, 3);
  bar.hidden = !closed.length;
  // Activity refreshes can arrive mid-click, even for closed views.
  const buttons = [...bar.children];
  for (const button of buttons)
    if (!closed.some((t) => samePane(t, button.target))) button.remove();
  closed.forEach((target, index) => {
    let button = buttons.find((btn) => samePane(target, btn.target));
    if (!button) {
      button = element("button", "", bar);
      button.onclick = () => visitPane(button.target);
    }
    button.target = target;
    const name = routeName(target);
    if (button.textContent !== name) button.textContent = name;
    button.title = tr("重新打开关闭的视图") + " · " + name;
    if (bar.children[index] !== button)
      bar.insertBefore(button, bar.children[index]);
  });
}
$("#refresh").onclick = refresh;
contextActions($("aside"), () => [
  [tr("新建会话"), "plus", () => createSession()],
  [tr("刷新会话"), "refresh", refresh],
  null,
  [tr("项目文件"), "folder", () => $("#filesButton").click()],
  [tr("设置"), "settings", () => $("#machineOpen").click()],
]);
const commandModifier = appleClipboard ? "⌘⇧" : "Ctrl+Shift+";
const unlockShortcut = commandModifier + "Enter";
function makePane(root) {
  const $ = (selector) =>
    root.querySelector('[data-part="' + selector.slice(1) + '"]');
  let term,
    disposeView,
    feedback,
    socket,
    cancelRetry,
    current,
    generation = 0,
    connection,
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
    window.nextWaitingPane?.(1);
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
  function showAccess(writable, pending = false) {
    const access = $("#access"), unlock = $("#unlock");
    const action = pending
      ? writable ? "正在关闭输入…" : "正在开启输入…"
      : writable ? "关闭输入" : "开启输入";
    access.dataset.writable = String(writable);
    access.setAttribute("aria-busy", String(pending));
    unlock.disabled = pending;
    setMessage(unlock, pending ? action : "开启输入");
    setMessage(access, action);
    access.title = tr(writable ? "可输入" : "只读") + " · " + tr(action);
    if (!writable) {
      if (!pending) access.title += " · " + unlockShortcut;
      $("#unlock").title = access.title;
    }
    icon(access, writable ? "unlock" : "lock");
    access.setAttribute("aria-label", tr(action));
  }
  let graphics, historyTools, retained;
  function clearScreen() {
    (graphics || retained?.graphics)?.dispose();
    (term || retained?.term)?.dispose();
    term = graphics = retained = null;
    delete root.dataset.engine;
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
    socket.send(JSON.stringify({ type: take ? "take" : "fit", cols, rows }));
  }
  function syncTheme() {
    if (
      term &&
      !term.options.disableStdin &&
      socket?.readyState === 1 &&
      supportsTerminal(current.host, "set_theme")
    )
      socket.send(
        JSON.stringify({
          type: "theme",
          scheme: prefs.syncTheme
            ? document.documentElement.dataset.theme
            : null,
        }),
      );
  }
  function queueFit() {
    if (small.matches) historyTools?.revealCursor();
    clearTimeout(fitTimer);
    fitTimer = setTimeout(() => resize(), 100);
  }
  const observer = new ResizeObserver(queueFit);
  observer.observe($("#screen"));
  const panel = {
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
    open: connect,
    setSizeControl(action) {
      if (!term || socket?.readyState !== 1 ||
          (term.options.disableStdin && !(action === "release" && panel.owner === "self"))) return;
      if (action === "release") {
        released = true;
        socket.send(JSON.stringify({ type: "release" }));
      } else {
        syncTheme();
        resize(true, action === "take");
      }
    },
    reusable({ allowPending = false } = {}) {
      if (disposeView) return true;
      const access = $("#access");
      return (
        !!current &&
        !!term &&
        socket?.readyState === 1 &&
        !access.hidden &&
        (!access.disabled || (allowPending && panel.pendingWrite)) &&
        !panel.busy()
      );
    },
    reply() {
      if (disposeView) return panel.focus();
      if (panel.reusable() && !term.options.disableStdin) draft.show();
      else openDraftOnUnlock = true;
    },
    enableInput() {
      if (!term || !current) return;
      observeOnly.delete(current);
      terminalInput.set(true);
      panel.syncInput?.();
      panel.focus();
    },
    permission(writable) {
      if (!term || writable === undefined) return;
      if (writable) observeOnly.delete(current);
      else observeOnly.add(current);
      panel.syncInput?.();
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
          document.activeElement.blur();
      }
      queueFit();
    },
    style() {
      feedback?.configure();
      if (term) {
        term.applyAppearance(appearance(), root);
        syncTheme();
        lastFit = "";
        queueFit();
      }
    },
    localize() {
      feedback?.configure();
      if (statusLine.dataset.key)
        status(statusLine.dataset.key, statusLine.dataset.suffix);
      const access = $("#access");
      if (!access.hidden)
        showAccess(access.dataset.writable === "true", access.getAttribute("aria-busy") === "true");
      panel.title();
    },
    title() {
      const info = current && window.workInfo?.(current);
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
          const count = window.waitingPanes?.().length || 0;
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
      panel.title();
      saveLayout();
      $("#welcome").hidden = false;
      $("#hint").hidden = $("#access").hidden = true;
      endRename();
      program.title = program.textContent = "";
      hostBadge(root.querySelector(".paneGlyph"), null);
      route.textContent = tr("终端");
      route.removeAttribute("title");
      hostName.textContent = "";
      status(message);
      $("#pasteStatus").textContent = "";
      if (active === panel) {
        if (layoutReady) sessionStorage.removeItem("pane");
        highlight();
      }
    },
    dispose() {
      panel.reset();
      for (const type of guardEvents)
        document.removeEventListener(type, warnLocked, true);
      observer.disconnect();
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
  panel.notice = showNotice;
  const ports = $("#panePorts");
  ports.onclick = () => showPortsPopover(panel, ports);
  panel.showPorts = (count) => {
    if (count == null) return;
    ports.hidden = !count;
    ports.dataset.count = count;
    ports.title = tr("监听端口") + " · " + count;
    ports.setAttribute("aria-label", ports.title);
  };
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
      const action = rexActions.command(panel);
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
          selection ? (appleClipboard ? "⌘C" : "Ctrl+C") : selectionHint(terminal),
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
          tr(window.ade?.find(target) ? "任务详情" : "关联到新任务"),
          "tasks",
          () => valid() && window.ade.forPane(target),
        ],
        reference && [tr(reference.label), "paperclip", reference.run],
        action && [tr("Rex 动作…"), "bolt", action],
        ...directoryCommands(panel).map(([label, glyph, run]) => [tr(label), glyph, run]),
        isHostTerminal(target) && [
          tr("在当前目录新建 Agent"), "chip",
          () => valid() && window.agents.create(target.host, workInfo(target)?.cwd),
        ],
        terminal && [tr("终端详情"), "info", () => showTerminalDetails(panel)],
        writable && [tr("适应窗口"), "fit", () => panel.setSizeControl("fit")],
        screen &&
          writable && [
            tr("锁定本页终端输入"),
            "lock",
            () => {
              if (terminal === term && !terminal.options.disableStdin)
                $("#access").click();
            },
          ],
        isTerminal(target) && [tr("重新连接"), "refresh", () => valid() && connect(target)],
        null,
        !small.matches &&
          writable &&
          supportsTerminal(target.host, "list_dir") && [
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
  function inputGuard(locked) {
    root.classList.toggle("inputLocked", locked);
    $("#inputGuard").hidden = !locked;
    if (locked || small.matches) historyTools?.revealCursor();
    renderQuickChips();
    if (!locked) {
      root.classList.remove("inputAttempt");
      if ($("#pasteStatus").dataset.tone === "lock") {
        clearTimeout(noticeTimer);
        $("#pasteStatus").textContent = "";
      }
    }
  }
  let openDraftOnUnlock = false;

  const lockedReply = root.querySelector(".lockedReply");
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
  if (lockedReply)
    lockedReply.onclick = () => {
      if (!root.classList.contains("inputLocked")) return;
      openDraftOnUnlock = true;
      $("#access").click();
    };
  $("#unlock").onclick = () => {
    if (root.classList.contains("inputLocked")) $("#access").click();
  };
  function showNotice(text, tone, duration) {
    clearTimeout(noticeTimer);
    const line = $("#pasteStatus");
    root.classList.toggle("inputAttempt", tone === "lock");
    renderNotice(line, text, tone);
    noticeTimer = setTimeout(() => {
      line.replaceChildren();
      root.classList.remove("inputAttempt");
    }, duration);
  }
  function warnLocked(e) {
    if (
      !root.classList.contains("inputLocked") ||
      active !== panel ||
      page !== "panes"
    )
      return;
    if (e.target !== document.body && !$("#screen").contains(e.target)) return;
    if (
      e.type === "keydown" &&
      (e.altKey ||
        e.ctrlKey ||
        e.metaKey ||
        (e.key.length !== 1 &&
          !["Enter", "Backspace", "Delete", "Process"].includes(e.key)))
    )
      return;
    e.preventDefault();
    e.stopPropagation();
    if (e.repeat) return;
    showNotice(
      small.matches
        ? tr("当前只读，请先点击「开启输入」")
        : tr("当前只读，按 {key} 开启输入").replace("{key}", unlockShortcut),
      "lock",
      2400,
    );
  }
  const guardEvents = ["keydown", "beforeinput", "paste"];
  for (const type of guardEvents)
    document.addEventListener(type, warnLocked, true);
  function resetControls(keepDraft = false) {
    panel.pendingWrite = false;
    panel.syncInput = panel.cancelInput = panel.setParked = null;
    openDraftOnUnlock = false;
    showKeys(false);
    ports.hidden = true;
    if (quickChips) quickChips.hidden = true;
    window.closeTerminalDetails?.(panel);
    if (keepDraft) draft.enable(false);
    else draft.reset();
    inputGuard(false);
    historyTools?.dispose();
    historyTools = null;
    feedback?.dispose();
    feedback = null;
    $("#keys").hidden = $("#copy").hidden = true;
    $("#ime").value = "";
    $("#keybar").replaceChildren();
  }
  function connect(target, enableInput = false, { attempt = 0, resume } = {}) {
    disposeView?.();
    disposeView = null;
    if (!enableInput) {
      observeOnly.add(target);
      resumeInput.delete(target);
    } else observeOnly.delete(target);
    const same = samePane(target, current);
    if (!same) {
      connection = crypto.randomUUID();
      sentInput = false;
    }
    panel.owner = null;
    panel.hostInstance = null;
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
    if (active === panel && isTerminal(target)) window.followFiles?.();
    saveLayout();
    if (active === panel) saveActiveTarget(target);
    highlight();
    const { host, session_id, block_id, label } = target;
    panel.title();
    $("#access").hidden = true;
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
        resumeInput.delete(target);
        panel.transfer.bind(null);
        status("凭证被拒");
        recovery.show("credentials", () => openMachines(host));
        panel.title();
        return;
      }
      status("");
      const provider = isAgent(target) ? window.agents :
        machine(target.host)?.files && window.resources;
      disposeView = provider?.mount?.(panel, target);
      if (!disposeView) status("机器已停用或移除");
      else if (isAgent(target) && active === panel) rememberPane(target);
      return;
    }
    status("同步中");
    const preview = takeParkedFrame(target);
    if (preview) {
      $("#screen").append(preview);
      recovery.show("syncing");
    }
    const url = new URL("/api/" + host + "/terminal", location.href);
    url.protocol = location.protocol === "https:" ? "wss:" : "ws:";
    url.search = new URLSearchParams({ session_id, block_id, connection });
    // The connection can carry input independently of the local UI lock.
    // Old gateways ignore the option and still require an access exchange.
    url.searchParams.set("local_input", "1");
    const ws = (socket = new WebSocket(url));
    panel.pendingWrite = true;
    ws.binaryType = "arraybuffer";
    // Overlap the shared download with the handshake and remote attach.
    // Mount owns error handling and can retry a failed speculative fetch.
    prepareTerminalWasm().catch(() => {});
    if (isHostTerminal(target) || prefs.engine === "ghostty")
      loadTerminalEngine("ghostty").catch(() => {});
    let resizable = false,
      pasting = false,
      imageSent = false,
      grantEpoch = 0;
    let ready = false,
      failed = false,
      ended = false,
      chain = Promise.resolve();
    feedback = paneFeedback(ws, $("#latency"), draft, () => {
      if (id !== generation || ended || failed) return;
      observeOnly.add(target);
      resumeInput.delete(target);
      if (parked.has(panel)) return dropParked(panel);
      // Retire this generation immediately. Waiting for a close handshake
      // on a silent connection could leave the pane accepting keystrokes.
      connect(target, false, { attempt: attempt + 1 });
    });
    let attached = false, localInput = false, granted = false, pending = false;
    let keysBuilt = false;
    panel.cancelInput = () => {
      epoch++;
      draft.cancelSend();
      if (pasting && imageSent && ws.readyState === 1)
        ws.send(JSON.stringify({ type: "cancelPaste" }));
      pasting = imageSent = false;
    };
    panel.setParked = (hidden) => {
      if (!attached || id !== generation || ws.readyState !== 1) return;
      if (localInput && isHostTerminal(target))
        ws.send(JSON.stringify({ type: "visibility", visible: !hidden }));
      else if (hidden && granted && !isHostTerminal(target))
        ws.send(JSON.stringify({ type: "release" }));
      // On return, permission() first applies any explicit read-only request.
      if (hidden) panel.syncInput();
    };
    panel.busy = () => panel.transfer.busy || pasting || !$("#rename").hidden;
    function send(msg) {
      if (id !== generation || ws.readyState !== 1 || parked.has(panel)) return;
      if (msg.type === "automatic" && localInput && attached && isHostTerminal(target)) {
        ws.send(JSON.stringify(msg));
        return;
      }
      if (ready && terminalInput.enabled && active === panel && page === "panes") {
        ws.send(JSON.stringify(msg));
        // Keep just a flag through failed dials, never the text. A focus
        // report or an image staged without a paste isn't a user edit.
        if (msg.type === "paste") sentInput = true;
        if (msg.type === "input") {
          const edit = msg.data !== "\x1b[I" && msg.data !== "\x1b[O";
          if (edit) sentInput = true;
          feedback?.input(edit);
        }
        if (msg.type === "input" && /[\r\n]/.test(msg.data))
          window.scheduleWorkUpdate?.(host);
      }
    }
    const note = (msg, tone = "info", duration = 3500) => {
      if (id === generation) showNotice(msg, tone, duration);
    };
    function recovered() {
      if (sentInput) note(tr("已恢复为只读，请核对断线前的输入"), "info", 6000);
      else note(tr("输出已恢复，当前只读"));
      sentInput = false;
    }
    let epoch = 0;
    async function copyText(text) {
      if (!text) return note(selectionHint(term));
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
        ws.send(bytes);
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
      if (parked.has(panel)) {
        dropParked(panel);
        list(host);
        return;
      }
      ended = true;
      ready = false;
      const hostTerminal = isHostTerminal(target);
      resetControls(hostTerminal);
      $("#access").hidden = true;
      if (term) term.options.disableStdin = true;
      panel.owner = null;
      panel.transfer.bind(null);
      $("#pasteStatus").textContent = "";
      if (hostTerminal && missing) {
        // Missing on this host does not identify a process exit. Preserve
        // the address, frame and draft until the user closes this view.
        resumeInput.delete(target);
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
      if (hostTerminal) {
        resumeInput.delete(target);
        if (draft.hasDraft()) recovery.show("exited");
        panel.title();
        $("#hint").hidden = !!term;
        ws.close();
        return;
      }
      recent = recent.filter((t) => t.host !== host || t.block_id !== block_id);
      drawRecent();
      if (active === panel) sessionStorage.removeItem("pane");
      current = null;
      panel.title();
      hostBadge(root.querySelector(".paneGlyph"), null);
      saveLayout();
      highlight();
      list(host);
      if (!small.matches && document.querySelector("aside").hidden)
        toggleSidebar(true);
      ws.close();
    }
    function titleChanged(value) {
      if (id !== generation || ended) return;
      program.textContent = value
        .replace(/[\x00-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]/g, "")
        .trim()
        .slice(0, 160);
      program.title = program.textContent;
      updateProgramTitle(window.workInfo?.(current));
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
    const engine = isHostTerminal(target) ? "ghostty" : prefs.engine;
    let size;
    async function openSnapshot(snapshot) {
      if (retained) clearScreen();
      const mounted = await mountTerminal(
        engine,
        $("#screen"),
        {
          ...size,
          ...appearance(),
          snapshot,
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
      root.dataset.engine = term.engine;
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
      feedback.bind(term);
      graphics = terminalImages(term);
      bindTerminalKeys(term, copyText, paneActive);
      historyTools = terminalHistory(term, root);
      bindTerminalPaste(term, pasteText, pasteImage);
      bindTerminalInput(term, send, () => epoch);
      window.bindTerminalLinks?.(term, () => current, () => $("#screen"));
      if (term.initialOutput) {
        const bytes = term.initialOutput;
        delete term.initialOutput;
        await graphics.write(bytes);
      }
      if (id === generation && snapshot) graphics.restoreImages(snapshot);
    }
    // Remote capability and local intent have different lifetimes. An old
    // reply may finish a handshake, but can never override the current lock.
    panel.syncInput = (initial = false) => {
      if (!attached || id !== generation || ended || failed || ws.readyState !== 1) return;
      const allowed = terminalInput.enabled && !observeOnly.has(target) && !parked.has(panel);
      if (!localInput && !pending && granted !== allowed) {
        pending = true;
        ws.send(JSON.stringify({
          type: "access", enabled: allowed, epoch: grantEpoch,
          target: { host, session_id, block_id },
        }));
      }
      const next = allowed && granted && !pending;
      panel.pendingWrite = pending;
      $("#access").disabled = pending;
      showAccess(next, pending);
      if (!initial && next === ready) return;
      if (!next) panel.cancelInput();
      ready = next;

      term.options.disableStdin = !ready;
      inputGuard(!ready);
      $("#keys").hidden = !ready;
      draft.enable(ready);
      if (ready && !keysBuilt) {
        setupInput();
        keysBuilt = true;
      } else if (!ready) {
        showKeys(false);
        $("#ime").value = "";
      }
      if (active === panel) window.updateReviewPermission?.();
      // Toggling the local lock must not change grid ownership or theme.
      if (initial && ready) {
        syncTheme();
        if (isHostTerminal(target) && !small.matches) {
          requestAnimationFrame(() => {
            if (id === generation && ready && !parked.has(panel)) resize();
          });
        } else queueFit();
      }
      window.refreshTerminalSize?.(panel);
      status(ready ? "可输入" : "只读");
      renderQuickChips();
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
        if (kind === 83) await openSnapshot(bytes);
        else {
          if (kind === 86) await openSnapshot();
          if (id === generation) await graphics.write(bytes);
        }
        if (id !== generation) return;
        if (!$("#hint").hidden && !isBlank()) $("#hint").hidden = true;
        return;
      }
      const m = JSON.parse(data);
      if (m.type === "resize") {
        size = { cols: m.cols, rows: m.rows };
        if (term) {
          term.resize(m.cols, m.rows);
          window.refreshTerminalSize?.(panel);
        }
      } else if (m.type === "ready" && ws.readyState === 1) {
        recovery.clear();
        const count = workInfo(target)?.signal?.ports;
        panel.showPorts(count);
        if (supportsTerminal(host, "ports"))
          ws.send(JSON.stringify({ type: "ports" }));
        panel.owner = m.owner;
        if (panel === active) window.syncTerminalDetails?.();
        panel.hostInstance =
          typeof m.host_instance === "string" && m.host_instance.length === 36
            ? m.host_instance
            : null;
        attempt = 0;
        feedback?.start();
        if (active === panel) rememberPane(target);
        const access = $("#access");
        term.onSelectionChange(() => {
          if (id === generation && !ended)
            $("#copy").hidden = !term.hasSelection();
        });
        $("#copy").onclick = () => copyText(term.getSelection());
        access.hidden = false;
        access.disabled = false;
        showAccess(false);
        access.onclick = () => {
          if (id !== generation || access.disabled) return;
          if (ready) terminalInput.set(false);
          else panel.enableInput();
        };
        attached = true;
        localInput = m.local_input === true && m.writable === true;
        granted = m.writable === true;
        if (resume && (!panel.hostInstance || resume.instance !== panel.hostInstance)) {
          observeOnly.add(target);
          resumeInput.delete(target);
          note(tr("无法确认原主机连接，请手动开启输入"), "lock", 6000);
        }
        resizable = m.resizable;
        if (isBlank()) {
          $("#hint").className = resizable ? "echo" : "";
          setMessage(
            $("#hint"),
            resizable
              ? "输入文字试试 · 这里只回显，不执行命令"
              : "已连接，等待终端输出",
          );
          $("#hint").hidden = false;
        }
        statusLine.dataset.ms = String(Math.round(performance.now() - start));
        panel.syncInput(true);
        if (sentInput && !ready) recovered();
        else if (engine !== term.engine)
          note(tr("Ghostty 初始化失败，已改用 xterm.js"), "error", 6000);
      } else if (m.type === "access") {
        if (!pending || !attached) return;
        pending = false;
        granted = m.writable === true;
        if (m.reason) observeOnly.add(target);
        panel.syncInput(true);
      } else if (m.type === "ports") {
        panel.showPorts(m.count);
      } else if (m.type === "themeUnavailable") {
        note(tr("此终端无法同步主题"));
      } else if (m.type === "owner") {
        panel.owner = m.value;
        window.refreshTerminalSize?.(panel);
      } else if (m.type === "interrupted" || m.type === "resumed") {
        resumeInput.delete(target);
        observeOnly.add(target);
        attached = granted = pending = false;
        ready = pasting = false;
        panel.pendingWrite = false;
        epoch++;
        term.options.disableStdin = true;
        inputGuard(true);
        draft.enable(false);
        $("#keys").hidden = true;
        $("#ime").value = "";
        $("#access").disabled = m.type === "interrupted";
        showAccess(false);
        status(m.type === "interrupted" ? "正在恢复输出" : "只读");
        if (m.type === "resumed") {
          grantEpoch = m.epoch;
          attached = true;
          // Rex requires an ordered barrier after data-leg recovery. The
          // local observation guard remains until the user confirms.
          if (localInput) {
            pending = true;
            ws.send(JSON.stringify({
              type: "access", enabled: true, epoch: grantEpoch,
              target: { host, session_id, block_id },
            }));
          }
          panel.owner = m.owner;
          recovered();
        }
        window.refreshTerminalSize?.(panel);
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
      pendingBytes = 0,
      overloaded = false;
    ws.onmessage = ({ data }) => {
      if (id !== generation || ended || failed || overloaded) return;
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
        // Retire the entire hidden viewer instead of skipping bytes in
        // a live VT parser. Give logs more room than full-screen redraws.
        if (parked.has(panel) && panel.parkedBytes) {
          const screen = term.buffer.active.type;
          const limit = screen === "alternate" ? 128 * 1024 : 512 * 1024;
          panel.parkedBytes[screen] += view.length;
          if (panel.parkedBytes[screen] >= limit && panel.reusable()) {
            rememberParkedFrame(panel);
            return dropParked(panel);
          }
        }
        pendingBytes += view.length;
        if (pendingBytes > 16 * 1024 * 1024) {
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
            await new Promise((resolve) => {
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
          pendingBytes -= job.length;
        })
        .catch(() => {
          if (id !== generation) return;
          failed = true;
          ready = false;
          resetControls(true);
          recovery.clear();
          status("无法解码终端");
          ws.close();
        });
    };
    ws.onclose = async (event) => {
      if (id === generation) {
        observeOnly.add(target);
        resumeInput.delete(target);
      }
      if (id === generation && parked.has(panel)) return dropParked(panel);
      await chain;
      if (id !== generation || failed || ended) return;
      if (event?.code === 4403 && isHostTerminal(target)) {
        setHostDenied(host, true);
        return;
      }
      ready = false;
      resetControls(true);
      $("#access").hidden = true;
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
          connect(target, false, { attempt: attempt + 1 });
      }
      if (isHostTerminal(target)) recovery.show("reconnecting", retry);
      cancelRetry = scheduleReconnect(attempt, retry);
    };
  }

  if (small.matches && window.hostBadge) panel.title();
  return panel;
}
focusPane(makePane(template));
window.addEventListener("DOMContentLoaded", async () => {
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
  window.idleLock?.start(auth);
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
  window.ade.watch();
  layoutReady = true;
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
});

window.addEventListener("rex-language", () => {
  if (!form.hidden) return;
  updateNewSession();
  for (const p of parked.keys()) {
    localizeTemplate(p.root);
    p.localize();
  }
  for (const p of panels) p.localize();
  for (const el of document.querySelectorAll(".ended button[data-label]"))
    el.textContent = el.dataset.label + tr(" · 已结束");
  for (const host of fleet.hosts) paintActivity(host.id);
});
