// Measure on the attached control connection, independently of terminal writes.
function paneFeedback(term, ws, badge) {
  const cursor = term.bindPaint?.();
  let started = false,
    visible = false,
    seq = 0,
    next = 0,
    sent,
    timer,
    expiry;
  function stop() {
    clearTimeout(timer);
    clearTimeout(expiry);
    sent = undefined;
    badge.textContent = "—";
  }
  function sample() {
    if (ws.readyState !== 1) return;
    sent = performance.now();
    next = sent + 6500;
    ws.send(JSON.stringify({ type: "ping", seq: ++seq }));
    expiry = setTimeout(() => {
      sent = undefined;
      badge.textContent = "—";
    }, 6000);
    timer = setTimeout(sample, 12000);
  }
  function configure() {
    badge.hidden = !started || prefs.latencyMode !== "show";
    badge.title = tr(
      "经服务端到目标 Rex 的控制连接往返时间，不含按键回显和绘制时间",
    );
    if (badge.hidden || !visible || document.hidden) {
      stop();
      timer = null;
    } else if (!timer)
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
    start() {
      started = true;
      // Let the initial snapshot and focus/resize work settle first.
      next = performance.now() + 600;
      configure();
    },
    input: cursor?.input ?? (() => {}),
    pong(id) {
      if (id !== seq || sent === undefined) return;
      const ms = Math.round(performance.now() - sent);
      badge.textContent = ms ? ms + " ms" : "<1 ms";
      sent = undefined;
      clearTimeout(expiry);
    },
    dispose() {
      started = false;
      observer.disconnect();
      document.removeEventListener("visibilitychange", configure);
      configure();
      cursor?.dispose();
    },
  };
}
