// The browser can leave a disconnected WebSocket OPEN after network loss.
// Use the same probes for visible panes even when latency is hidden.
function paneFeedback(ws, badge, stalled) {
  const interval = 12000;
  let cursor,
    started = false,
    visible = false,
    disposed = false,
    seq = 0,
    next = 0,
    unanswered = 0,
    sent,
    timer,
    expiry;
  function stop() {
    clearTimeout(timer);
    clearTimeout(expiry);
    timer = null;
    unanswered = 0;
    sent = undefined;
    badge.textContent = "—";
  }
  function sample() {
    if (ws.readyState > 1 || document.hidden || !visible) return stop();
    const now = performance.now();
    // A suspended event loop can run timers before queued socket events.
    // Give it a fresh set of probes after a late wake-up.
    if (now > next + 6000) unanswered = 0;
    if (unanswered === 3) return stalled();
    unanswered++;
    next = now + interval;
    timer = setTimeout(sample, interval);
    // Count silence during attachment too, but the host accepts no pings
    // until the initial screen and input modes have been restored.
    if (!started) return;
    sent = now;
    ws.send(JSON.stringify({ type: "ping", seq: ++seq }));
    expiry = setTimeout(() => {
      sent = undefined;
      badge.textContent = "—";
    }, 6000);
  }
  function configure() {
    if (disposed) return;
    badge.hidden = !started || prefs.latencyMode !== "show";
    badge.title = tr(
      "经 Web 网关到目标主机的往返时间，不含按键回显和绘制时间",
    );
    if (!visible || document.hidden) stop();
    else if (!timer)
      timer = setTimeout(sample, Math.max(0, next - performance.now()));
  }
  const observer = new IntersectionObserver((entries) => {
    visible = entries.at(-1).isIntersecting;
    configure();
  });
  observer.observe(badge.closest("article"));
  document.addEventListener("visibilitychange", configure);
  return {
    configure,
    bind(term) {
      cursor = term.bindPaint?.();
    },
    start() {
      stop();
      started = true;
      // Let the initial snapshot and focus/resize work settle first.
      next = performance.now() + 600;
      configure();
    },
    input() {
      cursor?.input();
    },
    received() {
      // Output can outrun the renderer or delay a pong behind a large paste.
      unanswered = 0;
    },
    pong(id) {
      if (id !== seq || sent === undefined) return;
      const ms = Math.round(performance.now() - sent);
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
