// The browser can leave a disconnected WebSocket OPEN after network loss.
// Use the same probes for visible panes even when latency is hidden.
function paneFeedback(ws, badge, draft, stalled) {
  const interval = 12000;
  const pane = badge.closest("article");
  let slow = 0, pulse;
  function showLink() {
    const show = slow === 2 && !badge.hidden;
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
    next = 0,
    unanswered = 0,
    interactive = false,
    probe,
    sent,
    timer,
    expiry;
  function resetSilence() {
    unanswered = 0;
    interactive = false;
    clearTimeout(probe);
    probe = null;
  }
  function stop() {
    slow = 0;
    showLink();
    clearTimeout(pulse);
    clearPulse();
    clearTimeout(timer);
    clearTimeout(expiry);
    timer = null;
    resetSilence();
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
    const delay = interactive ? 4000 : interval;
    next = now + delay;
    timer = setTimeout(sample, delay);
    // Count silence during attachment too, but the host accepts no pings
    // until the initial screen and input modes have been restored.
    if (!started) return;
    clearTimeout(expiry);
    sent = now;
    ws.send(JSON.stringify({ type: "ping", seq: ++seq }));
    expiry = setTimeout(() => {
      sent = undefined;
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
      timer = setTimeout(sample, Math.max(0, next - performance.now()));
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
      // Let the initial snapshot and focus/resize work settle first.
      next = performance.now() + 600;
      configure();
    },
    input(userEdit) {
      cursor?.input();
      // Local send feedback only. Neither PTY output nor pong acknowledges
      // a particular key. Never delay, repeat or simulate terminal input.
      if (userEdit && slow === 2 && !badge.hidden && !pulse) {
        pane.classList.add("inputSent");
        pulse = setTimeout(clearPulse, 260);
      }
      // A silent TUI may simply have echo disabled. Probe the connection
      // after a quiet second, without sending a ping for every key.
      if (!userEdit || !timer || probe || interactive) return;
      probe = setTimeout(() => {
        probe = null;
        if (ws.bufferedAmount) return;
        clearTimeout(timer);
        interactive = true;
        unanswered = 0;
        sample();
      }, 1000);
    },
    received() {
      // Output can outrun the renderer or delay a pong behind a large paste.
      resetSilence();
    },
    pong(id) {
      if (id !== seq || sent === undefined) return;
      const ms = Math.round(performance.now() - sent);
      // Require two slow samples. Hysteresis avoids toggling the hint
      // whenever a link hovers around the threshold.
      if (ms >= 120) slow = Math.min(2, slow + 1);
      else if (ms < 90) slow = 0;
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
