// The service orders writes per task. A notification may beat its POST
// response, including both steps of a launch. Never regress a newer record.
const taskStore = (() => {
  const tasks = new Map(),
    owners = new Map(),
    checks = new Map(),
    byPane = new Map();
  let revision = -1,
    socket,
    retry,
    pending,
    lifetime,
    loading,
    reread;
  const warning = $("#taskWarning");

  function publish() {
    owners.clear();
    for (const task of tasks.values())
      if (!task.archived)
        for (const target of task.targets) owners.set(paneKey(target), task);
    window.ade.refresh();
    window.dispatchEvent(new Event("ade-tasks-changed"));
    window.syncReviewTarget?.();
    window.updateQuick?.();
  }

  // A fan-out launch can produce several revisions in one round trip. Keep
  // one read in flight and fetch again if a notification arrived during it.
  function load() {
    const current = lifetime;
    if (!current) return;
    clearTimeout(pending);
    if (loading) {
      reread = true;
      return loading;
    }
    loading = (async () => {
      do {
        reread = false;
        await read(current);
      } while (current === lifetime && reread);
      if (current === lifetime) loading = null;
    })();
    return loading;
  }

  async function read(current) {
    try {
      const response = await fetch("/api/tasks", {
        headers: { "X-ADE-Layout": "commit-ranges" },
        signal: AbortSignal.any([current.signal, AbortSignal.timeout(10000)]),
      });
      if (current.signal.aborted) return;
      if (response.status === 401) return login();
      if (!response.ok) throw Error();
      const snapshot = await response.json();
      if (current.signal.aborted || snapshot.revision < revision) return;
      warning.hidden = socket?.readyState === WebSocket.OPEN;
      if (snapshot.revision === revision) return;
      revision = snapshot.revision;
      for (const record of Object.values(snapshot.tasks)) {
        if ((tasks.get(record.id)?.version || 0) < record.version)
          tasks.set(record.id, record);
      }
      const changed = new Set();
      const previous = new Map(byPane);
      checks.clear();
      byPane.clear();
      for (const run of Object.values(snapshot.checks || {}).sort(
        (a, b) => b.order - a.order,
      )) {
        if (!checks.has(run.task_id)) checks.set(run.task_id, []);
        checks.get(run.task_id).push(run);
        if (!run.target || run.closed) continue;
        const key = paneKey(run.target);
        byPane.set(key, run);
        if (previous.get(key)?.state !== run.state)
          changed.add(run.target.host);
        previous.delete(key);
      }
      for (const run of previous.values()) changed.add(run.target.host);
      for (const host of changed) window.paintActivity?.(host);
      publish();
    } catch {
      if (!current.signal.aborted) {
        setMessage(warning, "任务同步中断，正在重试");
        warning.hidden = false;
        pending = setTimeout(load, 3000);
      }
    }
  }

  async function post(url, body, fallback) {
    const current = lifetime;
    if (!current) return;
    let record;
    try {
      const response = await fetch(url, {
        method: "POST",
        signal: AbortSignal.any([current.signal, AbortSignal.timeout(body.action === "run_review" ? 115000 : 95000)]),
        headers: { "Content-Type": "application/json", "X-ADE-Layout": "commit-ranges" },
        body: JSON.stringify(body),
      });
      if (current.signal.aborted) return;
      if (response.status === 401) return login();
      if (response.status >= 500) throw Error();
      if (!response.ok) {
        const key = await response.text();
        if (response.status === 409) load();
        throw new RangeError(
          tr(Object.hasOwn(messages, key) ? key : "请检查任务内容和目录"),
        );
      }
      record = await response.json();
    } catch (error) {
      if (current.signal.aborted) return;
      if (error instanceof RangeError) throw error;
      load();
      throw Error(tr(fallback));
    }
    if (current.signal.aborted) return;
    return record;
  }

  async function check(id, body) {
    const inspect = ["inspect_review", "inspect_record"].includes(body.action);
    const run = await post(
      "/api/tasks/" + id + "/checks",
      body,
      inspect ? "无法核对工作树，请检查主机连接。" : "验证结果未确认，请先检查运行记录和会话列表",
    );
    if (run && !inspect) await load();
    return run;
  }

  async function save(task, launch) {
    const { id, version, title, goal, stage, archived, targets } = task;
    const record = await post(
      "/api/tasks",
      { id, version, title, goal, stage, archived, targets, launch },
      "保存结果未确认，请先检查任务与会话列表",
    );
    return accept(record);
  }

  async function recover({ id, version }, key) {
    const record = await post(
      "/api/tasks/" + id + "/recover",
      { version, key },
      "关联结果未确认，请检查任务。未启动新对话。",
    );
    return accept(record);
  }

  async function reference({ id, version }, change) {
    const record = await post(
      "/api/tasks/" + id + "/references",
      { version, ...change },
      "资料更新未确认，请先检查任务",
    );
    return accept(record);
  }

  function accept(record) {
    if (!record) return;
    const { id } = record;
    if ((tasks.get(id)?.version || 0) < record.version) {
      tasks.set(id, record);
      publish();
    }
    return tasks.get(id);
  }

  function listen(attempt) {
    const url = new URL("/api/sync/tasks/events", location.href);
    url.protocol = location.protocol === "https:" ? "wss:" : "ws:";
    const ws = (socket = new WebSocket(url));
    ws.onmessage = ({ data }) => {
      if (socket !== ws) return;
      attempt = 0;
      if (Number(data) !== revision) load();
      else warning.hidden = true;
    };
    ws.onclose = () => {
      if (socket !== ws) return;
      setMessage(warning, "任务同步中断，正在重试");
      warning.hidden = false;
      if (revision < 0) load();
      retry = scheduleReconnect(attempt, () => listen(attempt + 1));
    };
  }

  function watch() {
    if (lifetime) return;
    lifetime = new AbortController();
    listen(0);
  }

  function stop() {
    lifetime?.abort();
    lifetime = loading = null;
    retry?.();
    clearTimeout(pending);
    socket?.close();
    socket = null;
    revision = -1;
    tasks.clear();
    owners.clear();
    checks.clear();
    byPane.clear();
  }

  function checkout(target, path) {
    const task = target && owners.get(paneKey(target));
    if (!task) return;
    const starts = (task.launches || []).filter((item) =>
      item.base && item.host === target.host && item.state === "ready" &&
      (!path || item.cwd === path));
    const own = starts.find((item) => samePane(item.target, target));
    if (own || !path) return own;
    // A reviewer can share the writer's checkout. Never infer a baseline
    // from a different task, an unrelated machine or an ambiguous path.
    if (starts.length === 1 && starts[0].target &&
        owners.get(paneKey(starts[0].target)) === task)
      return starts[0];
  }

  return {
    watch,
    stop,
    save,
    recover,
    reference,
    checkout,
    check,
    checkFor: (target) => target && byPane.get(paneKey(target)),
    checks: (id) => checks.get(id) || [],
    load,
    all: () => [...tasks.values()],
    get: (id) => tasks.get(id),
    find: (target) => target && owners.get(paneKey(target)),
  };
})();
