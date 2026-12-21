(() => {
  const dialog = $("#terminalDetails"),
    facts = $("#terminalFacts"),
    ports = $("#terminalPorts"),
    message = $("#detailsMessage");
  let shown, request;
  function report(pane, text, tone = "info") {
    if (dialog.open && shown?.pane === pane) renderNotice(message, text, tone);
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
  async function copy(pane, value) {
    if (!value) return report(pane, tr("没有可复制的内容"));
    try {
      await navigator.clipboard.writeText(value);
      report(pane, tr("已复制"), "check");
    } catch {
      report(pane, tr("无法写入剪贴板，请检查浏览器权限"), "error");
    }
  }
  window.captureTerminal = async (pane, mode) => {
    if (!pane.target || !pane.term || pane.exporting) return;
    if (mode === "screen") return copy(pane, screenText(pane.term));
    const { generation, target } = pane,
      format = mode === "copy" ? "text" : mode;
    const task = (pane.exporting = new AbortController());
    const current = () =>
      !task.signal.aborted &&
      generation === pane.generation &&
      target === pane.target &&
      pane === active &&
      form.hidden;
    report(pane, tr("读取中…"));
    try {
      const response = await fetch(
        terminalURL(target, "terminal/capture", { format }),
        { signal: task.signal },
      );
      if (response.status === 401) return login();
      if (!response.ok)
        throw Error(tr(response.status === 413 ? "输出超过限制" : "导出失败"));
      const data = await response.blob();
      if (!current()) return;
      if (mode === "copy") {
        const value = await data.text();
        if (current()) await copy(pane, value);
      } else {
        const link = document.createElement("a");
        link.download =
          (target.label || "terminal").replace(/[\\/:\x00-\x1f*?"<>|]/g, "_") +
          "." +
          (mode === "text" ? "txt" : mode);
        link.href = URL.createObjectURL(data);
        link.click();
        setTimeout(() => URL.revokeObjectURL(link.href), 30000);
        report(pane, tr("已交给浏览器"), "check");
      }
    } catch (e) {
      if (current()) report(pane, e.message || tr("导出失败"), "error");
    } finally {
      if (pane.exporting === task) pane.exporting = null;
    }
  };
  function drawFacts(pane, info) {
    const item = workInfo(pane.target);
    const restoreFocus = facts.contains(document.activeElement);
    facts.replaceChildren();
    function field(key, value) {
      const row = element("div", "", facts);
      element("span", tr(key), row);
      element("bdi", value, row);
      return row;
    }
    field("会话名称", pane.target.label);
    if (item?.cwd) field("工作目录", item.cwd);
    if (item?.program)
      field(
        "前台程序",
        item.program + (info?.resumable ? "  ·  " + tr("可恢复") : ""),
      );
    const size = field("终端尺寸", pane.term.cols + " × " + pane.term.rows);
    if (pane.owner) {
      const description = tr(
        { self: "本窗格控制", other: "其他客户端控制", free: "无人控制" }[
          pane.owner
        ],
      );
      element("span", description, size);
    }
    if (!pane.term.options.disableStdin) {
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
      btn.onclick = () => pane.setSizeControl(role);
      if (restoreFocus) btn.focus({ preventScroll: true });
    }
  }
  window.refreshTerminalSize = (pane) => {
    if (dialog.open && pane === shown?.pane && pane.term)
      drawFacts(pane, shown.info);
  };
  function drawPorts(pane, info) {
    ports.replaceChildren();
    $("#portHint").hidden = !info.ports?.length;
    if (!info.ports)
      return element("p", tr("需要支持此功能的 Rex 版本"), ports);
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
      // say nothing about reachability from the browser (including SSH tunnels).
      if (
        machine(pane.target.host)?.fixed &&
        ip === location.hostname &&
        !/^(127\.|0\.0\.0\.0$|\[::1?\]$)/.test(ip)
      ) {
        const open = element("button", "", row);
        open.title = tr("在浏览器中打开");
        icon(open, "external");
        open.setAttribute("aria-label", open.title + " " + value);
        open.onclick = () =>
          window.open("http://" + value, "_blank", "noopener,noreferrer");
      }
      const btn = element("button", "", row);
      btn.title = tr("复制地址");
      icon(btn, "copy");
      btn.setAttribute("aria-label", btn.title + " " + value);
      btn.onclick = () => copy(pane, value);
    }
  }
  async function refresh(background = false) {
    if (!shown || !dialog.open) return;
    const { pane, target } = shown;
    request?.abort();
    request = new AbortController();
    const { signal } = request;
    if (!background) ports.textContent = tr("加载中…");
    try {
      const res = await fetch(terminalURL(target, "terminal/info"), { signal });
      if (res.status === 401) return login();
      if (!res.ok) throw Error();
      const data = await res.json();
      if (signal.aborted || !dialog.open || pane.target !== target) return;
      shown.info = data;
      pane.showPorts(data.ports?.length);
      drawFacts(pane, data);
      drawPorts(pane, data);
    } catch {
      if (!signal.aborted) ports.textContent = tr("读取失败，请重试");
    }
  }
  window.refreshTerminalDetails = (target) => {
    if (dialog.open && samePane(shown?.target, target)) refresh(true);
  };
  window.showTerminalDetails = (pane, capture = false) => {
    if (!pane.term || !pane.target || pane !== active) return;
    const target = pane.target;
    shown = { pane, target };
    message.replaceChildren();
    hostBadge(dialog.querySelector("header i"), machine(target.host));
    dialog.querySelector("header small").textContent = displayHost(target.host);
    $("#portHint").hidden = true;
    for (const button of dialog.querySelectorAll(
      "[data-capture]:not([data-capture=screen])",
    ))
      button.hidden = !supportsTerminal(target.host, "format");
    drawFacts(pane);
    dialog.showModal();
    refresh();
    if (capture) $("#captureActions [data-capture=text]").focus();
  };
  for (const btn of dialog.querySelectorAll("[data-capture]"))
    btn.onclick = () => captureTerminal(shown.pane, btn.dataset.capture);
  $("#detailsRefresh").onclick = () => refresh();
  dialog.querySelector(".closeTool").onclick = () => dialog.close();
  dialog.onclose = () => {
    if (dialog.open) return;
    request?.abort();
    shown?.pane.exporting?.abort();
    shown = null;
    facts.replaceChildren();
    ports.replaceChildren();
  };
  window.closeTerminalDetails = (pane) => {
    if (shown?.pane === pane) dialog.close();
    pane.exporting?.abort();
    pane.exporting = null;
  };
})();
