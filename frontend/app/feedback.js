import { terminalNetwork } from "../terminal/network.ts";
import { tr } from "./i18n.js";
import { prefs } from "./workspace.js";

// The browser can leave a disconnected WebSocket OPEN after network loss.
// Use the same probes for visible panes even when latency is hidden.
export function paneFeedback(host, ws, badge, draft, traffic, stalled) {
  const link = terminalNetwork.watch(host);
  const pane = badge.closest("article");
  let pulse;
  function showLink() {
    const show = link.slow && !badge.hidden;
    if (pane.classList.contains("slowLink") === show) return;
    pane.classList.toggle("slowLink", show);
    draft.update();
  }
  function clearPulse() {
    pane.classList.remove("inputSent");
    pulse = null;
  }
  let cursor,
    started = false,
    visible = false,
    disposed = false,
    seq = 0,
    probe,
    waiting = false,
    sent,
    timer,
    expiry;
  function resetSilence() {
    link.received();
    waiting = false;
  }
  function checkUplink() {
    probe = null;
    const queued = ws.bufferedAmount;
    link.buffered(queued);
    showLink();
    if (queued) {
      // A ping cannot jump ahead of queued bytes. Check again without
      // replacing the normal silence timer, even if output keeps flowing.
      probe = setTimeout(checkUplink, 1000);
    } else if (waiting && !link.interactive) {
      clearTimeout(timer);
      sample(true);
    }
  }
  function stop() {
    link.stop();
    showLink();
    clearTimeout(probe);
    probe = null;
    clearTimeout(pulse);
    clearPulse();
    clearTimeout(timer);
    clearTimeout(expiry);
    timer = null;
    resetSilence();
    sent = undefined;
    traffic.rtt = null;
    badge.textContent = "—";
  }
  function sample(afterInput = false) {
    if (ws.readyState > 1 || document.hidden || !visible) return stop();
    const now = performance.now();
    const delay = link.sample(afterInput);
    if (delay === null) return stalled();
    timer = setTimeout(sample, delay);
    // Count silence during attachment too, but the host accepts no pings
    // until the initial screen and input modes have been restored.
    if (!started) return;
    clearTimeout(expiry);
    sent = now;
    traffic.send(ws, JSON.stringify({ type: "ping", seq: ++seq }));
    expiry = setTimeout(() => {
      sent = undefined;
      showLink();
      traffic.rtt = null;
      badge.textContent = "—";
    }, Math.min(delay, 6000));
  }
  function configure() {
    if (disposed) return;
    badge.hidden = !started || prefs.latencyMode !== "show";
    showLink();
    badge.title = tr(
      "经 Web 网关到目标主机的往返时间，不含按键回显和绘制时间",
    );
    if (!visible || document.hidden) stop();
    else if (!timer)
      timer = setTimeout(sample, link.dueIn);
  }
  const observer = new IntersectionObserver((entries) => {
    visible = entries.at(-1).isIntersecting;
    configure();
  });
  observer.observe(pane);
  document.addEventListener("visibilitychange", configure);
  return {
    configure,
    bind(term) {
      cursor = term.bindPaint?.();
    },
    start() {
      stop();
      started = true;
      link.attached();
      configure();
    },
    input(userEdit) {
      cursor?.input();
      // Local send feedback only. Neither PTY output nor pong acknowledges
      // a particular key. Never delay, repeat or simulate terminal input.
      if (userEdit && link.slow && !badge.hidden && !pulse) {
        pane.classList.add("inputSent");
        pulse = setTimeout(clearPulse, 260);
      }
      // A silent TUI may simply have echo disabled. Probe the connection
      // after a quiet second, without sending a ping for every key.
      if (!userEdit || !timer) return;
      waiting = true;
      probe ??= setTimeout(checkUplink, 1000);
    },
    received() {
      // A new edit after this response gets a full quiet second. Continue
      // checking an already queued paste even while output is arriving.
      if (waiting && !ws.bufferedAmount) {
        clearTimeout(probe);
        probe = null;
        link.buffered(0);
        showLink();
      }
      resetSilence();
    },
    pong(id) {
      if (id !== seq || sent === undefined) return;
      const ms = Math.round(performance.now() - sent);
      traffic.rtt = ms;
      link.pong(ms);
      showLink();
      badge.textContent = ms ? ms + " ms" : "<1 ms";
      sent = undefined;
      clearTimeout(expiry);
    },
    dispose() {
      disposed = true;
      stop();
      badge.hidden = true;
      observer.disconnect();
      document.removeEventListener("visibilitychange", configure);
      cursor?.dispose();
    },
  };
}
