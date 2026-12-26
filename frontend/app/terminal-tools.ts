import { isTerminal } from "../workspace/target.ts";
import { form } from "./auth.ts";
import { $, element, renderNotice } from "./dom.ts";
import { openInspector } from "./files.ts";
import { gitStatus } from "./git-status.ts";
import { setMessage, tr } from "./i18n.ts";
import { displayHost, hostBadge, machine } from "./machines.ts";
import { workInfo } from "./overview.ts";
import { terminalSnapshot } from "./sessions.ts";
import { active, small } from "./workspace.ts";

declare global {
  interface Window {
    scheduler?: { yield?: () => Promise<void> };
  }
}

let captureTerminal;
let refreshTerminalSize;
let syncTerminalDetails;
let showTerminalDetails;
let closeTerminalDetails;

export function downloadCapture(data, target) {
  const link = document.createElement("a");
  link.download =
    (target.label || "terminal").replace(/[\\/:\x00-\x1f*?"<>|]/g, "_") +
    ".txt";
  link.href = URL.createObjectURL(data);
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 30000);
}

export function initTerminalTools() {
  (() => {
    const dialog = $("#terminalDetails"),
      detailsPane = $("#detailsPane"),
      detailsContent = $("#detailsContent"),
      empty = $("#detailsEmpty"),
      facts = $("#terminalFacts"),
      message = $("#detailsMessage");
    const diagnostics = document.createElement("details");
    diagnostics.id = "terminalNetwork";
    facts.after(diagnostics);
    setMessage(element("summary", "", diagnostics), "网络诊断");
    const metrics = element("dl", "", diagnostics);
    function metric(label) {
      setMessage(element("dt", "", metrics), label);
      return element("dd", "", metrics);
    }
    const rtt = metric("往返时间");
    const received = metric("接收流量");
    const sent = metric("发送流量");
    const queued = metric("待发送");
    const pending = metric("待渲染 / 峰值");
    const reconnects = metric("成功重连");
    const recovery = metric("上次恢复耗时");
    setMessage(element("small", "", diagnostics), "流量为本次连接的未压缩消息大小。重连统计仅限当前窗格和终端。");
    let refresh;
    function bytes(n) {
      if (n < 1024) return n + " B";
      return n < 1024 ** 2 ? (n / 1024).toFixed(1) + " KiB" :
        (n / 1024 ** 2).toFixed(1) + " MiB";
    }
    function updateNetwork() {
      clearTimeout(refresh);
      if (!diagnostics.open || !isDetailsOpen() || !current(shown)) return;
      const { traffic, socket } = shown.pane;
      rtt.textContent = traffic.rtt == null ? "—" : traffic.rtt + " ms";
      received.textContent = bytes(traffic.received);
      sent.textContent = bytes(traffic.sent);
      queued.textContent = bytes(socket?.bufferedAmount ?? 0);
      pending.textContent = bytes(traffic.pending) + " / " + bytes(traffic.peak);
      reconnects.textContent = String(traffic.reconnects);
      recovery.textContent = traffic.lastRecovery == null ? "—" : traffic.lastRecovery + " ms";
      refresh = setTimeout(updateNetwork, 1000);
    }
    diagnostics.ontoggle = updateNetwork;
    let shown;
    function available(pane) {
      return form.hidden && pane === active && pane?.term && isTerminal(pane.target);
    }
    function current(view) {
      return view && view === shown && available(view.pane) &&
        view.target === view.pane.target && view.generation === view.pane.generation;
    }
    function clear() {
      shown?.pane.exporting?.abort();
      shown = null;
      clearTimeout(refresh);
      diagnostics.open = false;
      for (const value of metrics.querySelectorAll("dd")) value.textContent = "";
      facts.replaceChildren();
      message.replaceChildren();
      detailsContent.hidden = true;
      empty.hidden = false;
    }
    function bind(pane) {
      if (current(shown)) return;
      clear();
      shown = { pane, target: pane.target, generation: pane.generation };
    }
    function isDetailsOpen() {
      return (
        dialog.open ||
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
    async function capture(pane, signal, current) {
      const { target, term } = pane;
      const buffer = term.buffer.active;
      if (
        buffer.type === "alternate" ||
        (buffer.baseY && workInfo(target)?.live !== false)
      )
        return loadedOutput(pane, current);
      const response = await terminalSnapshot(target, signal);
      if (!current()) return;
      if (buffer !== term.buffer.active)
        throw Error(tr("输出已变化，请重新导出"));
      const scope = response.headers.get("X-Capture-Scope") === "screen"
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
    captureTerminal = async (pane, mode) => {
      if (!available(pane) || pane.exporting) return;
      if (mode === "screen") return copy(pane, screenText(pane.term));
      const { generation, target, term } = pane;
      const task = (pane.exporting = new AbortController());
      const current = () =>
        !task.signal.aborted &&
        generation === pane.generation &&
        target === pane.target &&
        term === pane.term &&
        available(pane);
      report(pane, tr("读取中…"));
      try {
        const result = await capture(pane, task.signal, current);
        if (!result || !current()) return;
        const { data, scope } = result;
        const suffix = scope ? " · " + scope : "";
        if (mode === "copy") {
          const value = await data.text();
          if (current()) await copy(pane, value, suffix);
        } else {
          downloadCapture(data, target);
          report(pane, tr("已交给浏览器") + suffix, "check");
        }
      } catch (e) {
        if (current()) report(pane, e.status === 413 ? tr("输出超过限制") : e.message || tr("导出失败"), "error");
      } finally {
        if (pane.exporting === task) pane.exporting = null;
      }
    };
    function drawFacts(pane) {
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
      const git = gitStatus.summary([{ host: pane.target.host, cwd: item?.cwd }]);
      if (git)
        field(
          "Git 分支",
          git.branch + (git.count ? " · " + git.count : ""),
        );
      if (item?.program) field("前台程序", item.program);
      field("终端引擎", "Ghostty");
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
    refreshTerminalSize = (pane) => {
      if (isDetailsOpen() && current(shown) && pane === shown.pane)
        drawFacts(pane);
    };
    function present(pane, container) {
      bind(pane);
      const target = pane.target;
      if (detailsContent.parentElement !== container) container.append(detailsContent);
      detailsContent.hidden = false;
      empty.hidden = true;
      message.replaceChildren();
      hostBadge(dialog.querySelector("header i"), machine(target.host));
      dialog.querySelector("header small").textContent = displayHost(target.host);
      drawFacts(pane);
      if (container === dialog) dialog.showModal();
    }
    syncTerminalDetails = () => {
      if (dialog.open) return;
      if (detailsPane.hidden || $("#filesDialog").hidden || !available(active)) {
        if (shown) clear();
      } else if (!current(shown) || detailsContent.hidden || detailsContent.parentElement !== detailsPane) {
        present(active, detailsPane);
      }
    };
    showTerminalDetails = (pane, capture = false) => {
      if (!available(pane)) return;
      if (!small.matches && openInspector) {
        openInspector("details");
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
        event.stopPropagation();
        captureTerminal(shown.pane, btn.dataset.capture);
      };
    dialog.querySelector(".closeTool").onclick = () => dialog.close();
    dialog.onclose = () => {
      if (!isDetailsOpen()) clear();
    };
    closeTerminalDetails = (pane) => {
      if (shown?.pane === pane) {
        if (dialog.open) dialog.close();
        clear();
      }
      pane.exporting?.abort();
      pane.exporting = null;
    };
  })();
}

export {
  captureTerminal,
  refreshTerminalSize,
  syncTerminalDetails,
  showTerminalDetails,
  closeTerminalDetails,
};
