function downloadCapture(data, target, format) {
  const link = document.createElement("a");
  link.download =
    (target.label || "terminal").replace(/[\\/:\x00-\x1f*?"<>|]/g, "_") +
    "." +
    (format === "text" ? "txt" : format);
  link.href = URL.createObjectURL(data);
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 30000);
}
(() => {
  const dialog = $("#terminalDetails"),
    detailsPane = $("#detailsPane"),
    detailsContent = $("#detailsContent"),
    empty = $("#detailsEmpty"),
    facts = $("#terminalFacts"),
    ports = $("#terminalPorts"),
    portsHost = $("#detailsPortsHost"),
    portsPopover = $("#portsPopover"),
    portsPopoverBody = $("#portsPopoverBody"),
    portHint = $("#portHint"),
    message = $("#detailsMessage");
  let shown, request;
  function available(pane) {
    return form.hidden && pane === active && pane?.term && isTerminal(pane.target);
  }
  function current(view) {
    return view && view === shown && available(view.pane) &&
      view.target === view.pane.target && view.generation === view.pane.generation;
  }
  function clear() {
    request?.abort();
    shown?.pane.exporting?.abort();
    shown = null;
    facts.replaceChildren();
    ports.replaceChildren();
    message.replaceChildren();
    detailsContent.hidden = true;
    empty.hidden = false;
  }
  function bind(pane) {
    if (current(shown)) return;
    clear();
    shown = { pane, target: pane.target, generation: pane.generation };
  }
  function mountPorts(intoPopover) {
    if (intoPopover) {
      if (ports.parentElement !== portsPopoverBody)
        portsPopoverBody.append(ports);
    } else if (ports.parentElement !== portsHost) {
      portsHost.append(ports);
    }
  }
  function isDetailsOpen() {
    return (
      dialog.open ||
      portsPopover.matches(":popover-open") ||
      (!detailsPane.hidden && !$("#filesDialog").hidden)
    );
  }
  function report(pane, text, tone = "info") {
    if (isDetailsOpen() && current(shown) && shown.pane === pane) renderNotice(message, text, tone);
    else if (pane === active) pane.notice(text, tone, 3000);
  }
  function screenText(term) {
    const buffer = term.buffer.active;
    let result = "";
    for (let i = 0; i < term.rows; i++) {
      const line = buffer.getLine(buffer.viewportY + i);
      if (i && !line?.isWrapped) result += "\n";
      result += line?.translateToString(true) || "";
    }
    return result.trimEnd();
  }
  // A live ADE host can safely return a screen, but asking hc for TUI
  // history may send wheel input. Use one source, never join two snapshots.
  async function loadedOutput(pane, current) {
    const { term } = pane;
    const { outputRevision, rows } = term;
    const buffer = term.buffer.active;
    const base = buffer.baseY;
    const first = Math.max(0, base - 2000);
    const limit = 4 * 1024 * 1024;
    const parts = [];
    let length = 0, start = performance.now();
    const stale = () => Error(tr("输出已变化，请重新导出"));
    // Keep the user's selection and search intact. Reading every cell
    // through Ghostty can take several frames on a long history.
    for (let i = first; i < base + rows; i++) {
      const line = buffer.getLine(i);
      if (!line) throw stale();
      // Keep real spaces at a wrap boundary but omit empty cells, e.g.
      // the spare column before a wide character wraps to the next row.
      let end = line.length;
      while (end && !line.getCell(end - 1)?.getChars()) end--;
      const text =
        (i > first && !line.isWrapped ? "\n" : "") +
        line.translateToString(false, 0, end);
      length += text.length;
      if (length > limit) throw Error(tr("输出超过限制"));
      parts.push(text);
      if (i + 1 === base + rows || performance.now() - start < 5) continue;
      if (window.scheduler?.yield) await window.scheduler.yield();
      else await new Promise((resolve) => setTimeout(resolve, 0));
      if (!current()) return;
      if (term !== pane.term || term.outputRevision !== outputRevision ||
          term.buffer.active !== buffer || buffer.baseY !== base)
        throw stale();
      start = performance.now();
    }
    const data = new Blob([parts.join("").trimEnd()], {
      type: "text/plain;charset=utf-8",
    });
    if (data.size > limit) throw Error(tr("输出超过限制"));
    const scope = base ? tr("已加载的输出（最多 2000 行历史）") : tr("仅当前屏幕");
    return { data, scope };
  }
  async function capture(pane, format, signal, current) {
    const { target, term } = pane;
    const ade =
      format === "text" && isHostTerminal(target) && term.engine === "ghostty";
    const buffer = ade ? term.buffer.active : null;
    if (
      buffer?.type === "alternate" ||
      (buffer?.baseY && workInfo(target)?.live !== false)
    )
      return loadedOutput(pane, current);
    const response = await fetch(
      terminalURL(target, "terminal/capture", { format }),
      { signal },
    );
    if (response.status === 401) return login();
    if (!current()) return;
    if (buffer && buffer !== term.buffer.active)
      throw Error(tr("输出已变化，请重新导出"));
    if (ade && response.status === 501) return loadedOutput(pane, current);
    if (!response.ok)
      throw Error(tr(response.status === 413 ? "输出超过限制" : "导出失败"));
    const scope = ade && response.headers.get("X-Capture-Scope") === "screen"
      ? tr("仅当前屏幕") : "";
    return { data: await response.blob(), scope };
  }
  async function copy(pane, value, suffix = "") {
    if (!value) return report(pane, tr("没有可复制的内容"));
    try {
      await navigator.clipboard.writeText(value);
      report(pane, tr("已复制") + suffix, "check");
    } catch {
      report(pane, tr("无法写入剪贴板，请检查浏览器权限"), "error");
    }
  }
  window.captureTerminal = async (pane, mode) => {
    if (!available(pane) || pane.exporting) return;
    if (mode === "screen") return copy(pane, screenText(pane.term));
    const { generation, target, term } = pane,
      format = mode === "copy" ? "text" : mode;
    const task = (pane.exporting = new AbortController());
    const current = () =>
      !task.signal.aborted &&
      generation === pane.generation &&
      target === pane.target &&
      term === pane.term &&
      available(pane);
    report(pane, tr("读取中…"));
    try {
      const result = await capture(pane, format, task.signal, current);
      if (!result || !current()) return;
      const { data, scope } = result;
      const suffix = scope ? " · " + scope : "";
      if (mode === "copy") {
        const value = await data.text();
        if (current()) await copy(pane, value, suffix);
      } else {
        downloadCapture(data, target, format);
        report(pane, tr("已交给浏览器") + suffix, "check");
      }
    } catch (e) {
      if (current()) report(pane, e.message || tr("导出失败"), "error");
    } finally {
      if (pane.exporting === task) pane.exporting = null;
    }
  };
  function drawFacts(pane, info) {
    const view = shown;
    const item = workInfo(pane.target);
    const restoreFocus = facts.contains(document.activeElement);
    facts.replaceChildren();
    function field(key, value) {
      const row = element("div", "", facts);
      element("span", tr(key), row);
      element("bdi", value, row);
      return row;
    }
    if (!small.matches) field("主机", displayHost(pane.target.host));
    field("会话名称", pane.target.label);
    if (item?.cwd) field("工作目录", item.cwd);
    const git = window.gitSummary?.(pane.target.host, item?.cwd);
    if (git)
      field(
        "Git 分支",
        git.branch + (git.count ? " · " + git.count : ""),
      );
    if (item?.program)
      field(
        "前台程序",
        item.program + (info?.resumable ? "  ·  " + tr("可恢复") : ""),
      );
    field("终端引擎", pane.term.engine === "ghostty" ? "Ghostty" : "xterm.js");
    const size = field("终端尺寸", pane.term.cols + " × " + pane.term.rows);
    if (pane.owner) {
      const description = tr(
        { self: "本窗格控制", other: "其他客户端控制", free: "无人控制" }[
          pane.owner
        ],
      );
      element("span", description, size);
    }
    if (!pane.term.options.disableStdin || pane.owner === "self") {
      const role =
        pane.owner === "self"
          ? "release"
          : pane.owner === "other"
            ? "take"
            : "fit";
      const label = tr(
        { release: "交还尺寸", take: "接管尺寸", fit: "适应窗口" }[role],
      );
      const btn = element("button", label, size);
      btn.onclick = () => {
        if (current(view) && btn.isConnected) pane.setSizeControl(role);
      };
      if (restoreFocus) btn.focus({ preventScroll: true });
    }
  }
  window.refreshTerminalSize = (pane) => {
    if (isDetailsOpen() && current(shown) && pane === shown.pane)
      drawFacts(pane, shown.info);
  };
  function drawPorts(pane, info) {
    const view = shown;
    ports.replaceChildren();
    portHint.hidden = !info.ports?.length;
    if (!info.ports)
      return element("p", tr(isHostTerminal(pane.target) ? "此主机不支持端口发现" : "需要支持此功能的 Rex 版本"), ports);
    if (info.partial) element("p", tr("部分进程不可见"), ports);
    if (!info.ports.length) element("p", tr("无监听端口"), ports);
    for (const { name, cwd, address, port } of info.ports) {
      const row = element("div", "", ports);
      const ip = address.includes(":") ? "[" + address + "]" : address;
      const value = ip + ":" + port;
      const title = element("div", "", row);
      element("b", value, title);
      element("span", [name, cwd].filter(Boolean).join(" · "), title);
      // A listener belongs to the Rex host. Loopback and wildcard bindings
      // say nothing about reachability from the browser.
      if (
        machine(pane.target.host)?.fixed &&
        ip === location.hostname &&
        !/^(127\.|0\.0\.0\.0$|\[::1?\]$)/.test(ip)
      ) {
        const open = element("button", "", row);
        open.title = tr("在浏览器中打开");
        icon(open, "external");
        open.setAttribute("aria-label", open.title + " " + value);
        open.onclick = () => {
          if (current(view) && open.isConnected)
            window.open("http://" + value, "_blank", "noopener,noreferrer");
        };
      }
      const btn = element("button", "", row);
      btn.title = tr("复制地址");
      icon(btn, "copy");
      btn.setAttribute("aria-label", btn.title + " " + value);
      btn.onclick = () => {
        if (current(view) && btn.isConnected) copy(pane, value);
      };
    }
  }
  async function refresh(background = false) {
    const view = shown;
    if (!current(view) || !isDetailsOpen()) return;
    const { pane, target } = view;
    request?.abort();
    request = new AbortController();
    const { signal } = request;
    if (!background) ports.textContent = tr("加载中…");
    try {
      const res = await fetch(terminalURL(target, "terminal/info"), { signal });
      if (res.status === 401) return login();
      if (!res.ok) throw Error();
      const data = await res.json();
      if (signal.aborted || !isDetailsOpen() || !current(view)) return;
      shown.info = data;
      pane.showPorts(data.ports?.length);
      drawFacts(pane, data);
      drawPorts(pane, data);
    } catch {
      if (!signal.aborted && current(view)) ports.textContent = tr("读取失败，请重试");
    }
  }
  window.refreshTerminalDetails = (target) => {
    if (isDetailsOpen() && samePane(shown?.target, target)) refresh(true);
  };
  window.showPortsPopover = (pane, anchor) => {
    if (!available(pane)) return;
    if (portsPopover.matches(":popover-open")) {
      portsPopover.hidePopover();
      return;
    }
    bind(pane);
    mountPorts(true);
    // The badge disappears when the last port closes. Keep the empty
    // result readable while the source pane is still visible.
    showPopup(portsPopover, anchor, pane.root);
    refresh();
  };
  portsPopover.ontoggle = () => {
    if (!portsPopover.matches(":popover-open")) {
      mountPorts(false);
      if (!isDetailsOpen()) clear();
    }
  };
  $("#portsRefresh").onclick = () => refresh();
  $("#portsOpenDetails").onclick = () => {
    const targetPane = shown?.pane || active;
    if (portsPopover.matches(":popover-open")) portsPopover.hidePopover();
    if (targetPane) showTerminalDetails(targetPane);
  };
  function present(pane, container) {
    bind(pane);
    if (portsPopover.matches(":popover-open")) portsPopover.hidePopover();
    mountPorts(false);
    const target = pane.target;
    if (detailsContent.parentElement !== container) container.append(detailsContent);
    detailsContent.hidden = false;
    empty.hidden = true;
    message.replaceChildren();
    hostBadge(dialog.querySelector("header i"), machine(target.host));
    dialog.querySelector("header small").textContent = displayHost(target.host);
    portHint.hidden = true;
    for (const button of detailsContent.querySelectorAll(
      "[data-capture]:not([data-capture=screen])",
    ))
      button.hidden = !supportsTerminal(target.host, "format") ||
         (isHostTerminal(target) && ["html", "vt"].includes(button.dataset.capture));
    drawFacts(pane);
    if (container === dialog) dialog.showModal();
    refresh();
  }
  window.syncTerminalDetails = () => {
    if (dialog.open) return;
    if (portsPopover.matches(":popover-open") && !current(shown))
      portsPopover.hidePopover();
    if (detailsPane.hidden || $("#filesDialog").hidden) {
      if (shown && !portsPopover.matches(":popover-open")) clear();
    } else if (!available(active)) {
      if (shown) clear();
    } else if (!current(shown) || detailsContent.hidden || detailsContent.parentElement !== detailsPane) {
      present(active, detailsPane);
    }
  };
  window.showTerminalDetails = (pane, capture = false) => {
    if (!available(pane)) return;
    if (!small.matches && window.openInspector) {
      window.openInspector("details");
    } else {
      present(pane, dialog);
    }
    if (capture) $("#captureActions [data-capture=text]").focus();
  };
  for (const btn of $("#detailsContent").querySelectorAll("[data-capture]"))
    btn.onclick = (event) => {
      if (!current(shown) || !isDetailsOpen()) return;
      // Ghostty clears the selection on document clicks outside its canvas.
      // Remove when the details-target check preserves it without this.
      if (isHostTerminal(shown.target)) event.stopPropagation();
      captureTerminal(shown.pane, btn.dataset.capture);
    };
  $("#detailsRefresh").onclick = () => refresh();
  dialog.querySelector(".closeTool").onclick = () => dialog.close();
  dialog.onclose = () => {
    if (!isDetailsOpen()) clear();
  };
  window.closeTerminalDetails = (pane) => {
    if (shown?.pane === pane) {
      if (dialog.open) dialog.close();
      if (portsPopover.matches(":popover-open")) portsPopover.hidePopover();
      clear();
    }
    pane.exporting?.abort();
    pane.exporting = null;
  };
})();
