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
    return {
      ...item,
      cwd,
      conversation,
      work: [folder, app].filter(Boolean).join(" · "),
    };
  }
  window.workInfo = (target) => {
    const item = cache.get(target.host)?.get(target.block_id);
    return item?.session_id === target.session_id ? item : null;
  };
  window.paintActivity = (host) => {
    const rows = cache.get(host);
    for (const el of document.querySelectorAll("#" + host + " .paneRow")) {
      const item = rows?.get(el.dataset.block);
      const records = item?.records || [];
      const btn = el.querySelector("button[data-session]");
      const { label, detail } = btn.dataset;
      btn.querySelector("b").textContent =
        item?.conversation || item?.work || label;
      btn.querySelector("small").textContent = item?.work
        ? [item.conversation && item.work, label, btn.dataset.window]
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
      const state =
        ["blocked", "error", "working", "done", "idle"].find((s) =>
          records.some((r) => r.state === s),
        ) || "unknown";
      activity.className = "activity " + state;
      activity.hidden = state === "unknown";
      activity.textContent = activity.hidden ? "" : tr(labels[state]);
      activity.title = [
        tr(labels[state]),
        ...records.map((r) => r.title || r.msg || r.app),
      ]
        .filter(Boolean)
        .join(" · ");
    }
    for (const p of panels) if (p.target?.host === host) p.title();
    filterSessions();
    drawRecent();
  };
  let cycle = 0,
    refreshTimer;
  function heading(parent, host, text) {
    const title = element("h3", text, parent);
    hostBadge(element("i", "", title), machine(host));
  }
  async function update(host, serial, pushed) {
    const box = $("#overview" + host);
    const request = Symbol();
    latest.set(host, request);
    try {
      let data = pushed;
      if (!data) {
        const response = await fetch("/api/" + host + "/overview");
        if (response.status === 401) {
          goBack();
          login();
          return;
        }
        data = await response.json();
      }
      if (
        serial !== cycle ||
        latest.get(host) !== request ||
        !machine(host)?.available
      )
        return;
      cache.set(
        host,
        new Map((data.blocks || []).map((b) => [b.block_id, describe(b)])),
      );
      paintActivity(host);
      if (page !== "overview" || !box) return;
      const content = document.createDocumentFragment();
      heading(content, host, data.label);
      if (data.error) {
        element(
          "p",
          data.error === "revision"
            ? tr("版本不兼容，需要 API 31")
            : tr("暂时不可用"),
          content,
        ).className = "off";
      } else {
        element(
          "p",
          "Rex " +
            data.version +
            " · API " +
            data.revision +
            " · " +
            countLabel(data.blocks.length, " 个窗格"),
          content,
        );
        for (const item of data.blocks) {
          const button = element("button", "", content);
          button.dataset.session = item.session_id;
          button.dataset.block = item.block_id;
          const target = {
            host,
            session_id: item.session_id,
            block_id: item.block_id,
            label: item.session,
          };
          const info = workInfo(target);
          element(
            "b",
            [info?.work, item.session + " / " + item.window]
              .filter(Boolean)
              .join(" · "),
            button,
          );
          if (info?.cwd) element("div", info.cwd, button);
          element(
            "div",
            item.block + " · " + item.block_id.slice(-6) + " ↗",
            button,
          );
          for (const record of item.records.length ? item.records : [{}]) {
            const line = element("div", "", button);
            const state = Object.hasOwn(labels, record.state)
              ? record.state
              : "unknown";
            element("span", tr(labels[state]) || tr("未知"), line).className =
              state;
            line.append(
              " " +
                [
                  record.effective_app || record.app,
                  record.title || record.id,
                  record.kind,
                  record.msg,
                ]
                  .filter(Boolean)
                  .join(" · "),
            );
            if (Number.isInteger(record.progress)) {
              const progress = element("progress", "", line);
              progress.max = 100;
              progress.value = record.progress;
              line.append(" " + record.progress + "%");
            }
            if (record.updated_at)
              element(
                "time",
                new Date(record.updated_at).toLocaleTimeString(
                  document.documentElement.lang,
                ),
                line,
              );
          }
          button.onclick = () => {
            navigate("panes");
            window.revealTerminal?.();
            if (
              current?.host !== host ||
              current?.block_id !== target.block_id ||
              current?.session_id !== target.session_id ||
              socket?.readyState !== 1
            )
              openPane(target);
            if (matchMedia("(max-width:760px)").matches) toggleSidebar(false);
          };
        }
      }
      box.replaceChildren(content);
    } catch {
      if (serial !== cycle || latest.get(host) !== request) return;
      cache.delete(host);
      paintActivity(host);
      if (page === "overview" && box) {
        box.replaceChildren();
        heading(box, host, displayHost(host) + tr(" · 连接失败"));
      }
    }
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
    for (const h of cache.keys()) if (!machine(h)?.available) cache.delete(h);
    if (document.hidden) return;
    for (const host of feeds.keys()) if (!machine(host)?.available) stop(host);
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
    if (page === "overview") {
      const grid = $("#overviewGrid");
      grid.replaceChildren();
      for (const h of activeHosts()) {
        const card = element("div", "", grid);
        card.id = "overview" + h.id;
        heading(card, h.id, h.label + tr(" · 正在读取…"));
      }
    }
    refreshOverview();
  };
  $("#overviewOpen").onclick = () => {
    navigate("overview");
    updateActivity();
  };
  $("#overviewClose").onclick = () => goBack();
  $("#overviewRefresh").onclick = () => refreshOverview(true);
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) {
      for (const host of feeds.keys()) stop(host);
      cycle++;
      clearTimeout(refreshTimer);
    } else poll();
  });
})();
