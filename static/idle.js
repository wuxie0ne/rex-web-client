// Tabs share a login cookie, so they share its activity clock. Only the
// random public login marker and a timestamp cross tabs, never event data.
window.idleLock = (() => {
  const settings = $("#idleForm");
  const result = settings.querySelector("output");
  const save = settings.querySelector("button");
  const minute = 60000;
  let tag, last, timer, reportTimer, shareTimer, inputLocked;
  function preferences() {
    const saved = storedJSON(localStorage.rexIdle);
    const valid = (n) => Number.isInteger(n) && n >= 0 && n <= 480;
    return {
      input: valid(saved?.input) ? saved.input : 15,
      screen: valid(saved?.screen) ? saved.screen : 60,
    };
  }
  let limits = preferences();
  function display() {
    $("#idleInput").value = limits.input;
    $("#idleScreen").value = limits.screen;
    result.textContent = "";
    delete result.dataset.msg;
  }
  display();

  function stop() {
    tag = null;
    clearTimeout(timer);
    clearTimeout(reportTimer);
    clearTimeout(shareTimer);
    shareTimer = reportTimer = null;
    save.disabled = false;
  }

  async function report(extra = {}) {
    const generation = tag;
    try {
      const res = await fetch("/api/idle", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          login: generation,
          age: Math.max(0, Date.now() - last),
          ...extra,
        }),
        keepalive: true,
      });
      if (generation !== tag) return false;
      if (res.status === 401 || res.status === 409) login();
      return res.ok;
    } catch {
      return false;
    }
  }

  function lock() {
    const generation = tag;
    const notify = localStorage.rexLocked !== tag;
    if (notify) report({ lock: true });
    login();
    $("#idleMessage").hidden = false;
    if (notify) localStorage.rexLocked = generation;
    form.querySelector("input").focus();
  }

  function check() {
    if (!tag) return;
    clearTimeout(timer);
    timer = null;
    const shared = storedJSON(localStorage.rexActivity);
    if (shared?.tag === tag && shared.at > last && shared.at <= Date.now()) {
      last = shared.at;
      inputLocked = false;
    }
    const age = Date.now() - last;
    if (
      localStorage.rexLocked === tag ||
      (limits.screen && age >= limits.screen * minute)
    ) {
      lock();
      return;
    }
    if (!inputLocked && limits.input && age >= limits.input * minute) {
      inputLocked = true;
      resumeInput = new WeakMap();
      for (const pane of panels) pane.lockInput?.();
      for (const pane of parked.keys()) pane.lockInput?.();
    }
    const next = Math.min(
      !inputLocked && limits.input ? limits.input : Infinity,
      limits.screen || Infinity,
    );
    if (Number.isFinite(next)) timer = setTimeout(check, next * minute - age);
  }

  function start(res) {
    stop();
    limits = preferences();
    tag = res.headers.get("X-Rex-Login");
    $("#securitySettings").hidden = !tag;
    if (!tag) return;
    last = Date.now() - Number(res.headers.get("X-Rex-Idle-Ms"));
    limits.screen = Number(res.headers.get("X-Rex-Lock-Minutes"));
    inputLocked = false;
    display();
    check();
  }

  function share() {
    clearTimeout(shareTimer);
    shareTimer = null;
    localStorage.rexActivity = JSON.stringify({ tag, at: last });
  }

  function activity(e) {
    if (
      !tag ||
      (!limits.input && !limits.screen) ||
      !e.isTrusted ||
      (e.type === "keydown" && e.repeat) ||
      (e.type === "pointermove" && !e.movementX && !e.movementY)
    )
      return;
    const now = Date.now();
    // Timers can be suspended while a laptop sleeps. Check the previous
    // deadline before the first returning keystroke can reach xterm.
    const returning = now - last >= minute;
    if (returning) {
      check();
      if (!tag) {
        if (e.cancelable && e.type !== "wheel" && e.type !== "touchmove")
          e.preventDefault();
        e.stopImmediatePropagation();
        return;
      }
    }
    const gap = now - last;
    last = now;
    inputLocked = false;
    // Report immediately after a pause, including just before expiry.
    // During a burst, coalesce events and include the last event's age.
    if (gap >= 5000) {
      clearTimeout(reportTimer);
      reportTimer = null;
      share();
      if (limits.screen) report();
    } else {
      if (!shareTimer) shareTimer = setTimeout(share, 500);
      if (limits.screen && !reportTimer) {
        reportTimer = setTimeout(() => {
          reportTimer = null;
          report();
        }, 5000);
      }
    }
    if (returning || (!timer && (limits.input || limits.screen))) check();
  }

  settings.onsubmit = async (e) => {
    e.preventDefault();
    if (!tag || save.disabled) return;
    const input = $("#idleInput").valueAsNumber;
    const screen = $("#idleScreen").valueAsNumber;
    save.disabled = true;
    const generation = tag;
    last = Date.now();
    inputLocked = false;
    const ok = await report({ minutes: screen });
    if (generation !== tag) return;
    save.disabled = false;
    if (!ok) return setMessage(result, "保存失败，请重试");
    limits = { input, screen };
    share();
    localStorage.rexIdle = JSON.stringify(limits);
    setMessage(result, "配置已保存");
    check();
  };

  window.addEventListener("storage", (e) => {
    if (e.key === "rexIdle") {
      limits = preferences();
      display();
    }
    if (["rexIdle", "rexActivity", "rexLocked"].includes(e.key)) check();
  });
  for (const type of [
    "keydown",
    "pointerdown",
    "pointermove",
    "wheel",
    "beforeinput",
    "paste",
    "touchmove",
  ])
    window.addEventListener(type, activity, {
      capture: true,
      passive: type === "wheel" || type === "touchmove",
    });
  document.addEventListener("visibilitychange", check);
  for (const type of ["pageshow", "focus"])
    window.addEventListener(type, check);
  return { start, stop, minutes: () => preferences().screen };
})();
