(() => {
  const labels = {
    unknown: "未知",
    idle: "空闲",
    working: "进行中",
    blocked: "待处理",
    done: "完成",
    error: "错误",
  };
  const cache = new Map();
  function describe(item) {
    const clean = (value) =>
      String(value || "")
        .replace(/[\x00-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]/g, "")
        .trim();
    const cwd = clean(item.cwd);
    const folder = cwd.split("/").filter(Boolean).at(-1) || cwd;
    const name = clean(item.program);
    const app = /^(ba|da|z|fi|k)?sh$/.test(name) && folder ? "" : name;
    const title = clean(item.harness_title);
    const suffix = " | " + folder;
    const conversation =
      folder && title.endsWith(suffix) ? title.slice(0, -suffix.length) : title;
    const bar = item.signal?.progress;
    const extra = bar
      ? [
          {
            state: bar.state === "error" ? "error" : "working",
            progress: bar.progress,
            title: bar.state === "pause" ? tr("已暂停") : "",
            id: "",
            source: "terminal",
          },
        ]
      : [];
    const records = [...(item.records || []), ...extra]
      .map((r) => ({
        ...r,
        state: Object.hasOwn(labels, r.state) ? r.state : "unknown",
      }))
      .sort(
        (a, b) => priorities.indexOf(a.state) - priorities.indexOf(b.state),
      );
    return {
      ...item,
      block: clean(item.block),
      records,
      state: records[0]?.state || "unknown",
      get status() {
        return records.length ? recordLabel(records[0]) : "";
      },
      get progressLabel() {
        const progress = records[0]?.progress;
        return [this.status, Number.isInteger(progress) && progress + "%"]
          .filter(Boolean)
          .join(" ");
      },
      cwd,
      conversation,
      work: [folder, app].filter(Boolean).join(" · "),
    };
  }
  window.workInfo = (target) => {
    const item = cache.get(target.host)?.get(target.block_id);
    return item?.session_id === target.session_id ? item : null;
  };
  window.supportsTerminal = (host, method) =>
    meta.get(host)?.capabilities?.includes(method) ?? true;
  window.paintActivity = (host) => {
    const rows = cache.get(host);
    for (const el of document.querySelectorAll("#" + host + " .paneRow")) {
      const item = rows?.get(el.dataset.block);
      const records = item?.records || [];
      const btn = el.querySelector("button[data-session]");
      const { label, detail } = btn.dataset;
      btn.querySelector("b").textContent = terminalName(
        item?.conversation || item?.work || label,
        item,
      );
      btn.querySelector("small").textContent = item?.work
        ? [
            item.conversation && item.work,
            label === item.work ? item.cwd : label,
            btn.dataset.window,
          ]
            .filter(Boolean)
            .join(" / ")
        : detail;
      btn.dataset.cwd = item?.cwd || "";
      btn.title = [
        item?.conversation,
        item?.cwd,
        item?.program,
        label,
        detail,
        tr("打开并启用此窗格的输入"),
      ]
        .filter(Boolean)
        .join(" · ");
      const activity = el.querySelector(".activity");
      const state = item?.state || "unknown";
      const progress = records[0]?.progress;
      activity.className = "activity " + state;
      activity.hidden = state === "unknown";
      activity.textContent = activity.hidden
        ? ""
        : state === "working" && Number.isInteger(progress)
          ? progress + "%"
          : tr(labels[state]);
      activity.title = [
        item?.status,
        ...records.map((r) => r.title || r.msg || r.app),
      ]
        .filter(Boolean)
        .join(" · ");
      const value =
        state === "working" && Number.isInteger(progress) ? progress : null;
      el.classList.toggle("progress", value != null);
      if (value == null) el.style.removeProperty("--progress");
      else el.style.setProperty("--progress", value + "%");
    }
    for (const p of panels)
      if (p.target?.host === host) {
        p.title();
        p.showPorts?.(workInfo(p.target)?.signal?.ports);
      }
    filterSessions();
    renderTabs();
  };
  let cycle = 0,
    refreshTimer;
  const meta = new Map();
  let filter = "all";
  const filters = new Map();
  const priorities = ["blocked", "error", "working", "done", "idle", "unknown"];
  const kinds = {
    permission: "等待授权",
    question: "等待回答",
    auth: "等待认证",
  };
  function recordLabel(record) {
    const kind = record?.kind;
    if (record?.state === "blocked" && Object.hasOwn(kinds, kind))
      return tr(kinds[kind]);
    return tr(labels[record?.state] || "未知");
  }
  function targetOf(item) {
    return {
      host: item.host,
      session_id: item.session_id,
      block_id: item.block_id,
      label: item.session,
    };
  }
  function allActivity() {
    return activeHosts().flatMap(({ id }) => [
      ...(cache.get(id)?.values() || []),
    ]);
  }
  window.waitingPanes = () =>
    allActivity()
      .filter((item) => item.state === "blocked")
      .map(targetOf);
  window.nextWaitingPane = () => {
    const pending = waitingPanes();
    const index = pending.findIndex((t) => samePane(t, current));
    if (pending.length) visitPane(pending[(index + 1) % pending.length]);
  };
  const notify = $("#notifyToggle"),
    note = $("#notificationStatus");
  function enabled() {
    return (
      localStorage.rexNotifications === "true" &&
      window.Notification?.permission === "granted"
    );
  }
  function setToggle() {
    notify.setAttribute("aria-pressed", String(enabled()));
  }
  let noticeTimer;
  function feedback(key) {
    clearTimeout(noticeTimer);
    setMessage(note, key);
    note.hidden = false;
    noticeTimer = setTimeout(() => (note.hidden = true), 5000);
  }
  notify.onclick = async () => {
    if (enabled()) {
      localStorage.removeItem("rexNotifications");
      feedback("已关闭后台通知");
    } else {
      if (!window.Notification?.requestPermission || !isSecureContext)
        return feedback("当前浏览器不支持桌面通知。");
      try {
        if ((await Notification.requestPermission()) !== "granted")
          return feedback("请在浏览器的网站设置中允许通知。");
        localStorage.rexNotifications = "true";
        feedback("已开启后台通知。仅在此页面处于后台时提醒。");
      } catch {
        feedback("当前浏览器不支持桌面通知。");
      }
    }
    setToggle();
  };
  function alertPane(item, text) {
    if (!document.hidden || !enabled() || !form.hidden) return;
    try {
      // Keep program messages, conversation titles and paths off the lock screen.
      const notification = new Notification("Rex · " + text, {
        tag: "rex-" + item.host + "-" + item.block_id,
      });
      const target = targetOf(item);
      notification.onclick = () => {
        notification.close();
        window.focus();
        if (form.hidden && workInfo(target)) visitPane(target);
      };
    } catch {
      localStorage.removeItem("rexNotifications");
      setToggle();
      feedback("当前浏览器不支持桌面通知。");
    }
  }
  function transitions(previous, items) {
    if (!previous) return;
    for (const [id, item] of items) {
      const before = previous.get(id);
      if (!before || item.session_id !== before.session_id) continue;
      const changedSignal = (key) =>
        item.signal?.[key] && item.signal[key] !== before.signal?.[key];
      if (changedSignal("details"))
        window.refreshTerminalDetails?.(targetOf(item));
      if (changedSignal("bell") || changedSignal("desktop_notification")) {
        const row = Array.from(
          document.getElementById(item.host)?.querySelectorAll(".paneRow") ||
            [],
        ).find((el) => el.dataset.block === id);
        if (row) {
          row.classList.add("ring");
          clearTimeout(row.ringTimer);
          row.ringTimer = setTimeout(() => row.classList.remove("ring"), 1400);
        }
        if (changedSignal("desktop_notification"))
          alertPane(item, tr("终端通知"));
      }
      if (!document.hidden || !enabled()) continue;
      const states = new Map(before.records.map((r) => [r.id, r.state]));
      const changed = item.records.find(
        (r) =>
          ["blocked", "error", "done"].includes(r.state) &&
          r.state !== states.get(r.id),
      );
      if (changed) alertPane(item, recordLabel(changed));
    }
  }
  function renderRecord(record, parent) {
    const line = element("div", "", parent);
    line.className = "record";
    const state = record.state || "unknown";
    const info = [
      record.effective_app || record.app,
      record.title || record.id,
      record.msg,
    ].filter(Boolean);
    const key = recordLabel(record);
    const text =
      state === "blocked" && key !== tr("待处理")
        ? tr("待处理") + " · " + key
        : key;
    element("span", text, line).className = "state " + state;
    if (info.length) {
      const detail = element("span", info.join(" · "), line);
      detail.title = detail.textContent;
      detail.className = "recordDetail";
    }
    if (Number.isInteger(record.progress)) {
      const meter = element("span", "", line);
      meter.className = "meter";
      const progress = element("progress", "", meter);
      progress.max = 100;
      progress.value = record.progress;
      progress.setAttribute("aria-label", text);
      meter.append(record.progress + "%");
    }
    if (record.updated_at) {
      const time = new Date(record.updated_at);
      if (Number.isFinite(time.getTime())) {
        const el = element(
          "time",
          time.toLocaleTimeString(document.documentElement.lang, {
            hour: "2-digit",
            minute: "2-digit",
          }),
          line,
        );
        el.dateTime = time.toISOString();
        el.title = time.toLocaleString(document.documentElement.lang);
      }
    }
  }
  function renderHost(box, host, items) {
    const data = meta.get(host);
    const content = document.createDocumentFragment();
    const heading = element("h3", "", content);
    hostBadge(element("i", "", heading), machine(host));
    element("b", displayHost(host), heading);
    if (!data) element("span", tr(" · 正在读取…"), heading);
    else if (data.error)
      element(
        "p",
        data.error === "revision"
          ? tr("版本不兼容，需要 API 31")
          : tr("暂时不可用"),
        content,
      ).className = "off";
    else {
      element(
        "small",
        "Rex " + data.version + " · API " + data.revision,
        heading,
      );
      if (!items.length) element("p", tr("暂无会话"), content);
    }
    for (const item of items) {
      const button = element("button", "", content);
      button.dataset.session = item.session_id;
      button.dataset.block = item.block_id;
      const title =
        item.conversation || (!small.matches && item.work) || item.session;
      const caption = element("div", "", button);
      caption.className = "overviewName";
      element("b", terminalName(title, item), caption);
      const details = [
        title !== item.session && item.session,
        item.window,
        item.cwd,
      ].filter(Boolean);
      const subtitle = small.matches
        ? title !== item.session && item.session
        : details.join("  /  ");
      if (subtitle) element("small", subtitle, button);
      button.title = [title, ...details, item.block, item.block_id.slice(-6)]
        .filter(Boolean)
        .join(" · ");
      for (const record of item.records.length ? item.records : [{}])
        renderRecord(record, button);
      button.onclick = () => visitPane(targetOf(item));
    }
    const focused =
      box.contains(document.activeElement) &&
      document.activeElement.dataset.block;
    box.replaceChildren(content);
    if (focused)
      Array.from(box.querySelectorAll("button"))
        .find((b) => b.dataset.block === focused)
        ?.focus({ preventScroll: true });
  }
  function renderView(changed) {
    const items = allActivity();
    const totals = { all: items.length };
    for (const { state } of items) totals[state] = (totals[state] || 0) + 1;
    const count = totals.blocked || 0;
    const open = $("#overviewOpen");
    if (count) open.dataset.tasks = count;
    else delete open.dataset.tasks;
    open.setAttribute(
      "aria-label",
      tr("总览") + (count ? " · " + tr("待处理") + " " + count : ""),
    );
    const title = (count ? "(" + count + ") " : "") + tr("Rex · 工作台");
    if (document.title !== title) document.title = title;
    window.updateQuick?.();
    if (page !== "overview") return;
    setToggle();
    $("#nextWaiting").hidden = !count;
    for (const [key, button] of filters) {
      button.setAttribute("aria-pressed", String(key === filter));
      button.querySelector("b").textContent = totals[key] || 0;
      button.querySelector("span").textContent = tr(
        key === "all" ? "全部" : labels[key],
      );
    }
    const grid = $("#overviewGrid");
    const cards = activeHosts()
      .map(({ id }) => {
        const rows = [...(cache.get(id)?.values() || [])].filter(
          (t) => filter === "all" || t.state === filter,
        );
        rows.sort(
          (a, b) => priorities.indexOf(a.state) - priorities.indexOf(b.state),
        );
        let box = document.getElementById("overview" + id);
        if (!box) {
          box = element("div", "", grid);
          box.id = "overview" + id;
        }
        if (!changed || changed === id || !box.childElementCount)
          renderHost(box, id, rows);
        box.hidden = !rows.length && filter !== "all";
        return {
          box,
          rank: rows.length
            ? priorities.indexOf(rows[0].state)
            : priorities.length,
        };
      })
      .sort((a, b) => a.rank - b.rank);
    cards.forEach(({ box }, i) => {
      if (grid.children[i] !== box)
        grid.insertBefore(box, grid.children[i] || null);
    });
    while (grid.children.length > cards.length) grid.lastChild.remove();
    const empty = !cards.some(({ box }) => !box.hidden);
    grid.hidden = empty;
    $("#activityEmpty").hidden = !empty;
  }
  for (const key of ["all", "blocked", "working", "error", "done"]) {
    const btn = element("button", "", $("#activityFilters"));
    filters.set(key, btn);
    btn.dataset.state = key;
    element("span", "", btn);
    element("b", "", btn);
    btn.onclick = () => {
      filter = key;
      renderView();
    };
  }
  $("#nextWaiting").onclick = nextWaitingPane;
  window.addEventListener("rex-language", () => renderView());
  small.addEventListener("change", () => renderView());
  window.addEventListener("storage", (e) => {
    if (e.key !== "rexNotifications") return;
    setToggle();
    if (!document.hidden || !form.hidden) return;
    if (enabled()) refreshOverview();
    else pause();
  });
  async function update(host, serial, pushed) {
    const request = Symbol();
    latest.set(host, request);
    let data = pushed;
    if (!data) {
      try {
        const response = await fetch("/api/" + host + "/overview");
        if (response.status === 401) return login();
        data = await response.json();
      } catch {
        data = { error: "unavailable" };
      }
    }
    if (
      serial !== cycle ||
      latest.get(host) !== request ||
      !machine(host)?.available
    )
      return;
    // A manual HTTP refresh has no event stream. Retain live progress,
    // notification stamps and optional methods from this host's feed.
    const events = pushed || feeds.get(host)?.data;
    const items = new Map(
      (data.blocks || []).map((b) => [
        b.block_id,
        describe({ ...b, host, signal: events?.signals?.[b.block_id] }),
      ]),
    );
    // Rex lists blocks in layout order. Their names and working directories
    // may coincide, even within a window. Keep the ordinal out of saved IDs.
    const sessions = Map.groupBy(items.values(), (item) => item.session_id);
    for (const blocks of sessions.values()) {
      if (blocks.length < 2) continue;
      blocks.forEach((item, i) => {
        const name = item.block === "shell" ? "" : item.block;
        item.blockTag = ["#" + (i + 1), name].filter(Boolean).join(" ");
      });
    }
    transitions(cache.get(host), items);
    meta.set(host, {
      version: data.version,
      revision: data.revision,
      error: data.error,
      capabilities: events?.capabilities,
    });
    cache.set(host, items);
    paintActivity(host);
    renderView(host);
  }
  const pending = new Map(),
    latest = new Map();
  const feeds = new Map();
  function stop(host) {
    const feed = feeds.get(host);
    if (!feed) return;
    feeds.delete(host);
    clearTimeout(feed.retry);
    clearTimeout(feed.defer);
    feed.ws?.close();
  }

  window.refreshSessionOrder = (host) => {
    if (!feeds.get(host)?.data) list(host);
  };

  function paintTree(host, feed) {
    if (feeds.get(host) !== feed || !feed.data) return;
    const signature = JSON.stringify([machine(host).label, feed.data.tree]);
    const box = document.getElementById(host);
    if (signature === feed.tree && box.querySelector("h3 .online")) return;
    clearTimeout(feed.defer);
    if (
      box.querySelector(".rowRename, .confirmation, .dragging") ||
      !$("#contextActions").hidden
    ) {
      feed.defer = setTimeout(() => paintTree(host, feed), 300);
      return;
    }
    feed.tree = signature;
    list(host, feed.data.tree);
  }

  function watch(host, delay = 1000) {
    const url = new URL("/api/" + host + "/events", location.href);
    url.protocol = location.protocol === "https:" ? "wss:" : "ws:";
    const ws = new WebSocket(url);
    const feed = { ws };
    feeds.set(host, feed);
    ws.onmessage = ({ data }) => {
      if (feeds.get(host) !== feed || !machine(host)?.available) return;
      delay = 1000;
      feed.data = JSON.parse(data);
      paintTree(host, feed);
      update(host, cycle, { ...feed.data, label: displayHost(host) });
    };
    ws.onclose = () => {
      if (feeds.get(host) !== feed) return;
      feed.data = null;
      if (delay === 1000) {
        list(host);
        update(host, cycle);
      }
      feed.retry = setTimeout(() => {
        if (feeds.get(host) === feed && machine(host)?.available)
          watch(host, Math.min(30000, delay * 2));
      }, delay);
    };
  }

  window.scheduleWorkUpdate = (host) => {
    if (feeds.get(host)?.data) return;
    clearTimeout(pending.get(host));
    pending.set(
      host,
      setTimeout(async () => {
        pending.delete(host);
        if (!document.hidden && form.hidden && machine(host)?.available)
          await update(host, cycle);
      }, 850),
    );
  };
  window.restartActivity = () => {
    for (const host of feeds.keys()) stop(host);
    refreshOverview();
  };
  window.stopActivity = () => {
    for (const host of feeds.keys()) stop(host);
    for (const timer of pending.values()) clearTimeout(timer);
    pending.clear();
    cycle++;
    clearTimeout(refreshTimer);
    cache.clear();
    meta.clear();
    filter = "all";
    renderView();
  };
  async function poll() {
    if (document.hidden || !form.hidden) return;
    const previous = cycle;
    if (page !== "machines")
      try {
        await syncFleet();
      } catch {}
    if (previous === cycle) refreshOverview(false, true);
  }
  async function refreshOverview(force = false, polling = false) {
    const serial = ++cycle;
    clearTimeout(refreshTimer);
    for (const h of cache.keys())
      if (!machine(h)?.available) {
        cache.delete(h);
        meta.delete(h);
      }
    for (const host of feeds.keys()) if (!machine(host)?.available) stop(host);
    if (document.hidden && !enabled()) return;
    await Promise.all(
      activeHosts().map(({ id }) => {
        const feed = feeds.get(id);
        if (!feed) watch(id);
        if (force || feed?.retry) {
          if (feed?.retry) list(id);
          return update(id, serial);
        }
        if (feed?.data && !polling) {
          paintTree(id, feed);
          return update(id, serial, { ...feed.data, label: displayHost(id) });
        }
      }),
    );
    if (serial === cycle) refreshTimer = setTimeout(poll, 20000);
  }
  window.updateActivity = () => {
    renderView();
    refreshOverview();
  };
  let returnToTerminal = false;
  $("#overviewOpen").onclick = () => {
    returnToTerminal = small.matches && page === "panes";
    filter = "all";
    navigate("overview");
    updateActivity();
  };
  $("#overviewClose").onclick = () => {
    if (returnToTerminal && active?.target) navigate("panes");
    else goBack();
  };
  $("#overviewRefresh").onclick = () => refreshOverview(true);
  function pause() {
    for (const host of feeds.keys()) stop(host);
    cycle++;
    clearTimeout(refreshTimer);
  }
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) {
      if (!enabled()) pause();
    } else poll();
  });
})();
