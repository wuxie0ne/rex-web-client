const wasm = WebAssembly.compileStreaming(fetch("/ghostty.wasm"));
const form = $("#login");
let suspended;
function login() {
  if (!form.hidden) return;
  if (!$("main").hidden && !window.rexSigningOut)
    suspended = [...panels].map((p) => [p, p.target]);
  form.querySelector("input").value = "";
  form.querySelector("p").textContent = "";
  passwordSettings.open = false;
  passwordForm.reset();
  layoutReady = false;
  transfers.reset();
  clearParked();
  window.stopActivity?.();
  for (const p of panels) p.reset();
  $("main").hidden = true;
  form.hidden = false;
}
const logout = $("#logout");
logout.onclick = async () => {
  if (
    window.hasFileWork?.() &&
    !confirm(tr("退出将放弃未保存的修改或中断文件传输，继续吗？"))
  )
    return;
  logout.disabled = true;
  try {
    const res = await fetch("/api/logout", { method: "POST" });
    if (!res.ok && res.status !== 401) throw Error();
    window.rexSigningOut = true;
    login();
    localStorage.rexLogout = String(Date.now());
    location.reload();
  } catch {
    logout.disabled = false;
    setMessage(logout, "退出失败，请重试");
  }
};
window.addEventListener("storage", (e) => {
  if (e.key === "rexLogout" && form.hidden) login();
});
form.onsubmit = async (e) => {
  e.preventDefault();
  const submit = form.querySelector("button"),
    message = form.querySelector("p");
  if (submit.disabled) return;
  submit.disabled = true;
  try {
    const res = await fetch("/api/login", {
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
  if (!suspended) return location.reload();
  const previous = suspended;
  suspended = null;
  form.hidden = true;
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
  saveLayout();
  window.syncFiles?.();
  await window.revalidateDrafts?.();
};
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
async function list(host, rows) {
  const box = $("#" + host);
  if (!box || !machine(host)?.available) return;
  const h = document.createElement("h3");
  h.textContent = machine(host).label;
  // Keep the old rows in place until the refreshed list is ready.
  if (box.firstElementChild) box.firstElementChild.replaceWith(h);
  else box.append(h);
  const tag = element("span", "", h);
  setMessage(tag, "连接中");
  const more = element("button", "", h);
  more.dataset.msgTitle = "新建会话";
  more.title = tr("新建会话");
  icon(more, "plus");
  more.onclick = () => createSession(host);
  contextActions(h, () => [
    [tr("新建会话"), "plus", () => createSession(host)],
    [tr("刷新会话"), "refresh", () => list(host)],
  ]);
  const symbol = element("i", "", h);
  hostBadge(symbol, machine(host));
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
    box.replaceChildren(h);
    if (!rows.length) setMessage(element("p", "", box), "暂无会话");
    for (const s of rows) {
      if (!s.items.length) {
        const row = element("div", "", box);
        row.className = "ended";
        const end = element(
          "button",
          (s.label || s.session_id) + tr(" · 已结束"),
          row,
        );
        end.dataset.label = s.label || s.session_id;
        sessionMenu(row, end, host, s);
        continue;
      }
      for (const b of s.items) {
        const row = element("div", "", box);
        row.className = "paneRow";
        row.dataset.block = b.block_id;
        const target = {
          host,
          session_id: s.session_id,
          block_id: b.block_id,
          label: s.label || s.session_id,
        };
        const btn = element("button", "", row);
        const glyph = element("i", "", btn);
        glyph.className = "tile";
        hostBadge(glyph, machine(host));
        btn.dataset.label = target.label;
        btn.dataset.window = s.items.length > 1 ? b.window : "";
        element("b", target.label, btn);
        element(
          "small",
          (s.items.length > 1 ? b.window + " / " : "") + (b.label || "Shell"),
          btn,
        );
        btn.dataset.detail = btn.querySelector("small").textContent;
        element("span", "", btn).className = "activity";
        btn.dataset.session = s.session_id;
        row.dataset.id = host + b.block_id;
        btn.title = tr("打开并启用此窗格的输入");
        const menu = element("button", "", row);
        menu.dataset.msgTitle = "管理会话";
        menu.title = tr("管理会话");
        menu.className = "more";
        icon(menu, "more");

        function select(writable) {
          if (matchMedia("(max-width:760px)").matches) toggleSidebar(false);
          openPane(target, writable);
        }
        btn.onclick = () => select(true);
        sessionMenu(
          row,
          menu,
          host,
          s,
          () => [
            [tr("打开终端"), "terminal", btn.onclick],
            [tr("只读打开"), "eye", () => select(false)],
            null,
          ],
          target,
        );
      }
    }
    highlight();
    filterSessions();
    window.paintActivity?.(host);
  } catch {
    if (h.isConnected) box.replaceChildren(h);
    delete tag.dataset.msgTitle;
    tag.removeAttribute("title");
    setMessage(tag, "● 离线");
    tag.className = "off";
  }
}
function highlight() {
  window.updateNewSession?.();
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
function routeName(t) {
  return [workName(t), t.label, machine(t.host)?.label || displayHost(t.host)]
    .filter(Boolean)
    .join("  ·  ");
}
let recent = JSON.parse(sessionStorage.recent || "[]");
function drawRecent() {
  const bar = $("#recent");
  recent = recent.filter((t) => machine(t.host)?.available);
  sessionStorage.recent = JSON.stringify(recent);
  bar.replaceChildren();
  bar.hidden = recent.length < 2;
  for (const t of recent) {
    const btn = element(
      "button",
      displayHost(t.host) +
        " / " +
        (workName(t)
          ? workName(t) + " · " + t.label
          : t.label + " · " + t.block_id.slice(-4)),
      bar,
    );
    btn.title = tr("只读接回 ") + routeName(t);
    btn.classList.toggle(
      "active",
      current?.host === t.host && current.block_id === t.block_id,
    );
    btn.onclick = () => openPane(t);
  }
}
$("#refresh").onclick = refresh;
contextActions($("aside"), () => [
  [tr("新建会话"), "plus", () => createSession()],
  [tr("刷新会话"), "refresh", refresh],
  null,
  [tr("项目文件"), "folder", () => $("#filesButton").click()],
  [tr("设置"), "settings", () => $("#machineOpen").click()],
]);
function makePane(root) {
  const $ = (selector) =>
    root.querySelector('[data-part="' + selector.slice(1) + '"]');
  let term,
    feedback,
    socket,
    timer,
    current,
    generation = 0,
    fit,
    fitTimer,
    lastFit = "",
    noticeTimer;
  const statusLine = $("#status");
  function status(key, suffix = "") {
    statusLine.dataset.key = key;
    statusLine.dataset.suffix = suffix;
    statusLine.textContent = tr(key) + suffix;
  }
  let gpu, renderMode, graphics, historyTools;
  function useDOM() {
    gpu?.dispose();
    gpu = null;
    root.dataset.renderer = "dom";
  }
  function setRenderer() {
    if (renderMode === prefs.renderer) return;
    renderMode = prefs.renderer;
    useDOM();
    if (renderMode === "dom" || (renderMode === "auto" && !hardwareWebGL()))
      return;
    try {
      const addon = new WebglAddon.WebglAddon();
      addon.onContextLoss(() => {
        if (gpu === addon) useDOM();
      });
      term.loadAddon(addon);
      gpu = addon;
      root.dataset.renderer = "webgl";
    } catch {
      /* WebGL is optional. xterm keeps its DOM renderer. */
    }
  }
  function resize(force = false) {
    if (
      !term ||
      !fit ||
      term.options.disableStdin ||
      socket?.readyState !== 1 ||
      page !== "panes" ||
      !root.clientWidth ||
      !$("#screen").clientHeight
    )
      return;
    if (!force && (small.matches || !prefs.autoFit)) return;
    const dims = fit.proposeDimensions();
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
    socket.send(JSON.stringify({ type: "fit", cols, rows }));
  }
  function queueFit() {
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
    open: connect,
    reusable() {
      const access = $("#access");
      return (
        !!current &&
        !!term &&
        socket?.readyState === 1 &&
        !access.hidden &&
        !access.disabled &&
        !panel.busy()
      );
    },
    permission(writable) {
      if (writable === term.options.disableStdin) $("#access").click();
    },
    focus() {
      if (!term?.options.disableStdin) term?.focus();
      queueFit();
    },
    style() {
      feedback?.configure();
      if (term) {
        term.options = appearance();
        setRenderer();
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
      if (current) {
        hostBadge(root.querySelector(".paneGlyph"), machine(current.host));
        $("#route").textContent = routeName(current);
        $("#route").title = [
          window.workInfo?.(current)?.cwd,
          current.label,
          tr("点击改名"),
        ]
          .filter(Boolean)
          .join(" · ");
      }
    },
    reset(message = "") {
      panel.transfer.bind(null);
      generation++;
      clearTimeout(timer);
      clearTimeout(fitTimer);
      clearTimeout(noticeTimer);
      socket?.close();
      graphics?.dispose();
      term?.dispose();
      term = current = socket = fit = null;
      saveLayout();
      resetControls();
      $("#screen").replaceChildren();
      $("#welcome").hidden = false;
      $("#hint").hidden = $("#access").hidden = $("#retry").hidden = true;
      endRename();
      program.textContent = "";
      hostBadge(root.querySelector(".paneGlyph"), null);
      $("#route").textContent = tr("终端");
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
  panel.notice = showNotice;
  panel.transfer = paneTransfers(panel);
  panels.add(panel);
  root.addEventListener("pointerdown", () => focusPane(panel), true);
  root.addEventListener("focusin", () => {
    if (active !== panel) focusPane(panel);
  });
  const route = $("#route"),
    rename = $("#rename"),
    program = $("#programTitle");
  function endRename() {
    rename.hidden = true;
    route.hidden = false;
    program.hidden = false;
  }
  route.onclick = () => {
    if (!current || rename.disabled) return;
    const target = current;
    rename.value = target.label;
    route.hidden = program.hidden = true;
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
  $("#retry").onclick = () => connect(current);
  $("#sidebar").onclick = () =>
    toggleSidebar(document.querySelector("aside").hidden);
  $("#start").onclick = () => createSession();
  $("#choose").onclick = () => {
    toggleSidebar(true);
    document.querySelector("#search").focus();
  };
  $("#splitX").onclick = () => splitPane(panel, "horizontal");
  $("#splitY").onclick = () => splitPane(panel, "vertical");
  $("#zoom").onclick = () => {
    document.querySelector("#panes").classList.toggle("zoomed");
    if (panels.size === 1 && !small.matches)
      toggleSidebar(document.querySelector("aside").hidden);
  };
  $("#closePane").onclick = () => closePane(panel);
  $("#fit").onclick = () => resize(true);
  contextActions(root, (e) => {
    const screen = $("#screen").contains(e.target);
    const terminal = term;
    if (!current && !terminal)
      return [
        [tr("新建会话"), "plus", $("#start").onclick],
        [tr("查找会话"), "search", $("#choose").onclick],
      ];
    const tracking = terminal?.modes.mouseTrackingMode;
    if (
      screen &&
      tracking &&
      tracking !== "none" &&
      !terminal.options.disableStdin &&
      !e.altKey
    )
      return [];
    const writable =
      terminal && !terminal.options.disableStdin && !$("#keys").hidden;
    const paste = $("#paste").onclick;
    const selection = terminal?.getSelection();
    return [
      screen &&
        terminal && [
          tr("复制"),
          "copy",
          selection && (() => terminal === term && $("#copy").click()),
        ],
      screen &&
        terminal && [
          tr("粘贴"),
          "document",
          writable &&
            (() => {
              if (terminal === term && !terminal.options.disableStdin) {
                term.focus();
                paste();
              }
            }),
        ],
      historyTools && [tr("搜索终端"), "search", historyTools.open],
      screen &&
        terminal && [
          tr("全选"),
          "rows",
          () => terminal === term && terminal.selectAll(),
        ],
      null,
      current && [tr("重命名"), "pencil", () => route.click()],
      writable && [tr("适应窗口"), "fit", () => resize(true)],
      writable && [
        tr("关闭输入"),
        "eye",
        () => {
          if (terminal === term && !terminal.options.disableStdin)
            $("#access").click();
        },
      ],
      !$("#retry").hidden && [
        tr("重新连接"),
        "refresh",
        () => $("#retry").click(),
      ],
      null,
      !small.matches && [
        tr("左右分屏"),
        "split",
        panels.size < 4 && $("#splitX").onclick,
      ],
      !small.matches && [
        tr("上下分屏"),
        "rows",
        panels.size < 4 && $("#splitY").onclick,
      ],
      current && [tr("关闭视图"), "x", $("#closePane").onclick],
    ];
  });
  function inputGuard(locked) {
    root.classList.toggle("inputLocked", locked);
    $("#inputGuard").hidden = !locked;
    if (locked) {
      const terminal = term;
      requestAnimationFrame(() => {
        if (terminal !== term || !root.classList.contains("inputLocked"))
          return;
        const viewport = $("#viewport");
        const grid = term.element?.querySelector(".xterm-screen");
        if (!grid || !viewport.clientHeight) return;
        const bottom =
          grid.getBoundingClientRect().top +
          (grid.clientHeight * (term.buffer.active.cursorY + 1)) / term.rows;
        const delta = bottom - viewport.getBoundingClientRect().bottom;
        if (delta > 0) viewport.scrollTop += Math.ceil(delta) + 4;
      });
    } else {
      root.classList.remove("inputAttempt");
      if ($("#pasteStatus").dataset.tone === "lock") {
        clearTimeout(noticeTimer);
        $("#pasteStatus").textContent = "";
      }
    }
  }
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
    showNotice(tr("当前只读，请先点击「开启输入」"), "lock", 2400);
  }
  const guardEvents = ["keydown", "beforeinput", "paste"];
  for (const type of guardEvents)
    document.addEventListener(type, warnLocked, true);
  function resetControls() {
    inputGuard(false);
    historyTools?.dispose();
    historyTools = null;
    feedback?.dispose();
    feedback = null;
    $("#fit").hidden = $("#keys").hidden = $("#copy").hidden = true;
    $("#ime").value = "";
    $("#keybar").replaceChildren();
  }
  function connect(target, enableInput = false) {
    $("#welcome").hidden = true;
    $("#hint").hidden = true;
    $("#hint").className = "";
    lastFit = "";
    clearTimeout(fitTimer);
    clearTimeout(noticeTimer);
    resetControls();
    const start = performance.now(),
      id = ++generation;
    clearTimeout(timer);
    socket?.close();
    graphics?.dispose();
    term?.dispose();
    term = null;
    $("#screen").replaceChildren();
    $("#viewport").scrollTo(0, 0);
    endRename();
    program.textContent = "";
    current = target;
    panel.transfer.bind(current);
    if (active === panel) window.followFiles?.();
    saveLayout();
    if (active === panel) sessionStorage.pane = JSON.stringify(target);
    highlight();
    const { host, session_id, block_id, label } = target;
    panel.title();
    $("#retry").hidden = false;
    $("#access").hidden = true;
    $("#pasteStatus").textContent = "";
    status("同步中");
    const url = new URL("/api/" + host + "/terminal", location.href);
    url.protocol = location.protocol === "https:" ? "wss:" : "ws:";
    url.search = new URLSearchParams({ session_id, block_id });
    const ws = (socket = new WebSocket(url));
    ws.binaryType = "arraybuffer";
    let resizable = false,
      pasting = false;
    let ready = false,
      failed = false,
      ended = false,
      chain = Promise.resolve();
    panel.busy = () => panel.transfer.busy || pasting || !$("#rename").hidden;
    function send(msg) {
      if (id === generation && ready && ws.readyState === 1) {
        ws.send(JSON.stringify(msg));
        if (msg.type === "input") feedback?.input();
        if (msg.type === "input" && /[\r\n]/.test(msg.data))
          window.scheduleWorkUpdate?.(host);
      }
    }
    const note = (msg, tone = "info", duration = 3500) => {
      if (id === generation) showNotice(msg, tone, duration);
    };
    let epoch = 0;
    async function copyText(text) {
      if (!text) return note(tr("先在终端选择文本"));
      try {
        await navigator.clipboard.writeText(text);
        note(tr("已复制"), "check", 1400);
      } catch {
        note(tr("浏览器不允许写剪贴板"), "error");
      }
    }
    function setupCopy(t) {
      // Let the browser copy an xterm selection instead of sending ETX to
      // the program. Without a selection Ctrl+C keeps its terminal meaning.
      t.attachCustomKeyEventHandler((e) => {
        if (!(e.ctrlKey || e.metaKey) || e.altKey) return true;
        const key = e.key.toLowerCase();
        if (key === "v") return false;
        if (key !== "c" || !t.hasSelection()) return true;
        if (e.type === "keydown") {
          e.preventDefault();
          if (!e.repeat) copyText(t.getSelection());
        }
        return false;
      });

      // Pi sends OSC 52 on mouse release. Grant one write only after a real
      // drag in this live, writable pane. Never answer clipboard queries.
      if (!t.parser?.registerOscHandler) return;
      let start, grant;
      const paneActive = () =>
        ready &&
        id === generation &&
        active === panel &&
        page === "panes" &&
        ws.readyState === 1 &&
        document.hasFocus() &&
        document.visibilityState === "visible";
      t.element.addEventListener(
        "pointerdown",
        (e) => {
          grant = start = null;
          if (
            e.isTrusted &&
            e.button === 0 &&
            e.isPrimary &&
            !e.shiftKey &&
            paneActive() &&
            t.modes.mouseTrackingMode !== "none"
          )
            start = { x: e.clientX, y: e.clientY, pointer: e.pointerId, epoch };
        },
        true,
      );
      t.element.addEventListener(
        "pointerup",
        (e) => {
          const down = start;
          start = null;
          if (
            down &&
            e.isTrusted &&
            e.pointerId === down.pointer &&
            down.epoch === epoch &&
            paneActive() &&
            Math.hypot(e.clientX - down.x, e.clientY - down.y) >= 4
          )
            grant = { epoch, expires: performance.now() + 2000 };
        },
        true,
      );
      t.element.addEventListener("pointercancel", () => {
        start = grant = null;
      });
      t.parser.registerOscHandler(52, (data) => {
        if (
          !grant ||
          !paneActive() ||
          grant.epoch !== epoch ||
          performance.now() > grant.expires
        )
          return true;
        grant = null;
        if (
          data.length > 1_400_000 ||
          !/^(?:c)?;[A-Za-z0-9+/]+={0,2}$/.test(data)
        )
          return true;
        try {
          const bytes = Uint8Array.from(
            atob(data.slice(data.indexOf(";") + 1)),
            (c) => c.charCodeAt(0),
          );
          const text = new TextDecoder("utf-8", { fatal: true }).decode(bytes);
          if (text && !text.includes("\0")) copyText(text);
        } catch {
          /* Reject malformed base64 or UTF-8. */
        }
        return true;
      });
    }

    async function pasteImage(image) {
      if (!ready || id !== generation || pasting) return;
      if (!machine(host)?.files) return note(tr("此机器暂未开放截图粘贴"));
      if (image.size > 12 * 1024 * 1024) {
        note(tr("图片超过 12 MiB"), "error");
        return;
      }
      const grant = epoch;
      pasting = true;
      note(tr("正在粘贴…"));
      try {
        const bytes = await image.arrayBuffer();
        if (
          ready &&
          grant === epoch &&
          id === generation &&
          ws.readyState === 1
        )
          ws.send(bytes);
      } catch {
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
          const items = await navigator.clipboard.read();
          for (const item of items) {
            const type = item.types.includes("image/png")
              ? "image/png"
              : "text/plain";
            if (!item.types.includes(type)) continue;
            const blob = await item.getType(type);
            if (grant !== epoch || !ready || id !== generation) return;
            if (type === "image/png") return pasteImage(blob);
            const text = await blob.text();
            if (grant !== epoch || !ready || id !== generation) return;
            if (text.length > 8192)
              return note(tr("剪贴板超过 8192 字符，请分段粘贴"), "error");
            if (
              /[\r\n]/.test(text) &&
              !confirm(tr("多行文本可能执行命令，确认粘贴？"))
            )
              return;
            term.paste(text);
            return;
          }
        } catch {
          note(tr("无法读取剪贴板，请使用系统粘贴"), "error");
        }
      };
    }
    function finishPane() {
      if (parked.has(panel)) {
        dropParked(panel);
        list(host);
        return;
      }
      ended = true;
      ready = false;
      resetControls();
      $("#access").hidden = $("#retry").hidden = true;
      if (term) term.options.disableStdin = true;
      status("进程已退出");
      $("#pasteStatus").textContent = "";
      $("#hint").className = "ended";
      setMessage($("#hint"), "进程已退出，请选择其他窗格");
      $("#hint").hidden = false;
      recent = recent.filter((t) => t.host !== host || t.block_id !== block_id);
      drawRecent();
      if (active === panel) sessionStorage.removeItem("pane");
      current = null;
      hostBadge(root.querySelector(".paneGlyph"), null);
      panel.transfer.bind(null);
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
    async function handle(data) {
      if (id !== generation || failed || ended) return;
      if (typeof data !== "string") {
        let bytes = new Uint8Array(data, 1);
        const snapshot = new Uint8Array(data)[0] === 83 ? bytes : null;
        if (snapshot) bytes = restore(await wasm, bytes, titleChanged);
        if (id === generation) {
          if (graphics) bytes = graphics.convert(bytes);
          if (bytes.length)
            await new Promise((resolve) => term.write(bytes, resolve));
          if (id === generation && snapshot) graphics?.restoreImages(snapshot);
          if (id !== generation) return;
          if (!$("#hint").hidden && !isBlank()) $("#hint").hidden = true;
        }
        return;
      }
      const m = JSON.parse(data);
      if (m.type === "resize") {
        if (term) {
          term.resize(m.cols, m.rows);
          $("#route").title =
            tr("点击改名 · ") +
            displayHost(target.host) +
            " / " +
            target.block_id +
            " · " +
            m.cols +
            " × " +
            m.rows;
        } else {
          term = new Terminal({
            cols: m.cols,
            rows: m.rows,
            disableStdin: true,
            ...appearance(),
            cursorBlink: true,
            macOptionClickForcesSelection: true,
            cursorStyle: "block",
          });
          fit = new FitAddon.FitAddon();
          term.loadAddon(fit);
          term.open($("#screen"));
          feedback = paneFeedback(term, ws, $("#latency"), () => {
            if (id === generation && renderMode === "auto" && gpu) useDOM();
          });
          term.onTitleChange?.(titleChanged);
          graphics =
            term.parser?.registerOscHandler && window.terminalImages
              ? terminalImages(term)
              : null;
          gpu = renderMode = null;
          setRenderer();
          setupCopy(term);
          historyTools = terminalHistory(term, root);
          term.element.addEventListener(
            "paste",
            async (e) => {
              const image = Array.from(e.clipboardData.files).find(
                (f) => f.type === "image/png",
              );
              // xterm reads text/plain itself. Prevent a second native insert
              // and layout of the entire paste in the hidden IME textarea.
              if (!image) {
                if (e.clipboardData.types.includes("text/plain"))
                  e.preventDefault();
                return;
              }
              e.preventDefault();
              e.stopImmediatePropagation();
              await pasteImage(image);
            },
            true,
          );
          // Rex owns the PTY. Feeding the renderer’s device replies back to
          // it can execute Vim commands (e.g. the "y" ending a mode report).
          // xterm 6 fires onUserInput immediately before the matching onData
          // for keys, IME, paste and mouse. Focus reports are separate.
          let userInput = false;
          term._core.coreService.onUserInput(() => {
            userInput = true;
          });
          term.onData((data) => {
            const forward = userInput || data === "\x1b[I" || data === "\x1b[O";
            userInput = false;
            if (!forward) return;
            for (let i = 0; i < data.length; ) {
              let end = Math.min(data.length, i + 8192);
              if (end < data.length && /[\uD800-\uDBFF]/.test(data[end - 1]))
                end--;
              send({ type: "input", data: data.slice(i, end) });
              i = end;
            }
          });
        }
      } else if (m.type === "ready" && ws.readyState === 1) {
        feedback?.start();
        if (!recent.some((t) => t.host === host && t.block_id === block_id)) {
          recent = [target, ...recent].slice(0, 6);
        }
        drawRecent();
        const access = $("#access");
        $("#copy").hidden = false;
        $("#copy").onclick = () => copyText(term.getSelection());
        access.hidden = false;
        access.disabled = false;
        setMessage(access, "开启输入");
        access.onclick = () => {
          if (id !== generation || ws.readyState !== 1) return;
          access.disabled = true;
          ws.send(
            JSON.stringify({
              type: "access",
              enabled: !ready,
              target: { host, session_id, block_id },
            }),
          );
          if (ready) {
            ready = false;
            pasting = false;
            term.options.disableStdin = true;
          }
        };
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
        inputGuard(!enableInput);
        if (enableInput) {
          enableInput = false;
          access.click();
        }
        status("只读 · ", statusLine.dataset.ms + " ms");
      } else if (m.type === "access") {
        epoch++;
        ready = m.writable;
        inputGuard(!ready);
        $("#fit").hidden = $("#keys").hidden = !ready;
        if (ready) setupInput();
        else $("#ime").value = "";
        term.options.disableStdin = !ready;
        $("#access").disabled = false;
        setMessage($("#access"), ready ? "关闭输入" : "开启输入");
        lastFit = "";
        if (ready) queueFit();
        status(ready ? "可输入" : "只读");
        if (active === panel && page === "panes" && (ready || !small.matches))
          term.focus();
      } else if (m.type === "occupied") {
        note(tr("其他客户端正在管理尺寸，未调整"));
      } else if (m.type === "staged") {
        if (ready && pasting) {
          if (
            m.app !== "codex" &&
            !confirm(
              tr("将临时图片路径粘贴到 ") +
                displayHost(host) +
                " / " +
                label +
                " / " +
                block_id.slice(-6) +
                tr(" 的 ") +
                m.app +
                tr("？不会自动发送。"),
            )
          ) {
            send({ type: "cancelPaste" });
            pasting = false;
            note(tr("已取消"), "info", 1600);
            return;
          }
          send({ type: "paste" });
        }
      } else if (m.type === "pasted" || m.type === "imageError") {
        pasting = false;
        note(
          m.type === "pasted"
            ? m.app === "pi"
              ? tr("请让 Pi 读取图片路径，手动发送")
              : tr("请核对 ") + m.app + tr(" 附件后手动发送")
            : tr("粘贴失败，请确认前台为 Codex、Pi 或 agy"),
          m.type === "pasted" ? "check" : "error",
        );
      } else if (m.type === "exit") finishPane();
    }
    // Merge adjacent terminal deltas only while the parser is busy. Never
    // batch across a snapshot, resize, permission change or exit message.
    let batch = null,
      pendingBytes = 0,
      overloaded = false;
    ws.onmessage = ({ data }) => {
      if (id !== generation || ended || failed || overloaded) return;
      if (typeof data === "string" && data.includes('"pong"')) {
        const msg = JSON.parse(data);
        if (msg.type === "pong") {
          feedback?.pong(msg.seq);
          return;
        }
      }
      let job;
      if (typeof data !== "string" && new Uint8Array(data)[0] === 68) {
        const view = new Uint8Array(data, 1);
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
          resetControls();
          status("无法解码终端");
          ws.close();
        });
    };
    ws.onclose = async () => {
      if (id === generation && parked.has(panel)) return dropParked(panel);
      await chain;
      if (id !== generation || failed || ended) return;
      ready = false;
      resetControls();
      $("#access").hidden = true;
      if (term) term.options.disableStdin = true;
      $("#hint").hidden = true;
      $("#pasteStatus").textContent = "";
      status("已断开 · 等待重连");
      if (!machine(host)?.fixed) {
        try {
          await syncFleet();
        } catch {}
        if (id !== generation) return;
      }
      list(host);
      timer = setTimeout(() => {
        if (id === generation) {
          list(host);
          connect(target);
        }
      }, 2000);
    };
  }

  return panel;
}
focusPane(makePane(template));
window.addEventListener("DOMContentLoaded", async () => {
  if ((await fetch("/api/auth")).status === 401) return login();
  $("main").hidden = false;
  await Promise.all([
    refresh(false),
    document.fonts.load('bold 15px "JetBrains Mono"').catch(() => {}),
    document.fonts.load('15px "JetBrains Mono"').catch(() => {}),
  ]);
  const saved = JSON.parse(sessionStorage.pane || "null");
  if (!form.hidden) return;
  const restored = restoreLayout();
  layoutReady = true;
  if (restored) {
    saveLayout();
    if (!small.matches) toggleSidebar(localStorage.showSessions !== "false");
    return;
  }
  if (saved && machine(saved.host)?.available) openPane(saved);
  else if (small.matches) toggleSidebar(true);
  else navigate("panes");
  if (!small.matches)
    toggleSidebar(!saved || localStorage.showSessions !== "false");
});

window.addEventListener("rex-language", () => {
  clearParked();
  if (!form.hidden) {
    updateNewSession();
    for (const p of panels) p.localize();
    for (const el of document.querySelectorAll(".ended button[data-label]"))
      el.textContent = el.dataset.label + tr(" · 已结束");
    for (const host of fleet.hosts) paintActivity(host.id);
  }
});
