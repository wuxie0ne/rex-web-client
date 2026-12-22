// The service orders writes per task. A notification may beat its POST
// response, including both steps of a launch. Never regress a newer record.
const taskStore = (() => {
  const tasks = new Map(),
    owners = new Map();
  let revision = -1,
    socket,
    retry,
    pending,
    lifetime;
  const warning = $("#taskWarning");

  function publish() {
    owners.clear();
    for (const task of tasks.values())
      if (!task.archived)
        for (const target of task.targets) owners.set(paneKey(target), task);
    window.ade.refresh();
    window.syncReviewTarget?.();
    window.updateQuick?.();
  }

  async function load() {
    const current = lifetime;
    if (!current) return;
    clearTimeout(pending);
    try {
      const response = await fetch("/api/tasks", {
        signal: AbortSignal.any([current.signal, AbortSignal.timeout(10000)]),
      });
      if (current.signal.aborted) return;
      if (response.status === 401) return login();
      if (!response.ok) throw Error();
      const snapshot = await response.json();
      if (current.signal.aborted || snapshot.revision < revision) return;
      revision = snapshot.revision;
      for (const record of Object.values(snapshot.tasks)) {
        if ((tasks.get(record.id)?.version || 0) < record.version)
          tasks.set(record.id, record);
      }
      warning.hidden = socket?.readyState === WebSocket.OPEN;
      publish();
    } catch {
      if (!current.signal.aborted) {
        setMessage(warning, "任务同步中断，正在重试");
        warning.hidden = false;
        pending = setTimeout(load, 3000);
      }
    }
  }

  async function save(task, launch) {
    const { id, version, title, goal, stage, archived, targets } = task;
    const current = lifetime;
    let record;
    try {
      const response = await fetch("/api/tasks", {
        method: "POST",
        signal: AbortSignal.any([current.signal, AbortSignal.timeout(95000)]),
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          id,
          version,
          title,
          goal,
          stage,
          archived,
          targets,
          launch,
        }),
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
      throw Error(tr("保存结果未确认，请先检查任务与会话列表"));
    }
    if (current.signal.aborted) return;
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
    lifetime = null;
    retry?.();
    clearTimeout(pending);
    socket?.close();
    socket = null;
    revision = -1;
    tasks.clear();
    owners.clear();
  }

  return {
    watch,
    stop,
    save,
    load,
    all: () => [...tasks.values()],
    get: (id) => tasks.get(id),
    find: (target) => target && owners.get(paneKey(target)),
  };
})();
