import { createTaskState } from "../agents/tasks.ts";
import { revisionFeed } from "../transport/revisions.ts";
import { login } from "./auth.js";
import { syncReviewTarget } from "./changes.js";
import { updateQuick } from "./commands.js";
import { $ } from "./dom.js";
import { gatewayMessage, setMessage, tr } from "./i18n.js";
import { paintActivity } from "./overview.js";
import { ade } from "./tasks.js";

let taskStore;

export function initTaskStore() {
  const state = createTaskState();
  let pending,
    lifetime,
    loading,
    reread;
  const warning = $("#taskWarning");

  function publish() {
    ade.refresh();
    window.dispatchEvent(new Event("ade-tasks-changed"));
    syncReviewTarget?.();
    updateQuick?.();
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
      if (current.signal.aborted || snapshot.revision < state.revision) return;
      warning.hidden = feed.connected;
      const changed = state.apply(snapshot);
      if (!changed) return;
      for (const host of changed) paintActivity?.(host);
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
          gatewayMessage(key) ?? tr("请检查任务内容和目录"),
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
    if (state.accept(record)) publish();
    return state.get(record.id);
  }

  const feed = revisionFeed("tasks", (revision) => {
    if (revision > state.revision) load();
    else warning.hidden = true;
  }, () => {
    setMessage(warning, "任务同步中断，正在重试");
    warning.hidden = false;
    if (state.revision < 0) load();
  });

  function watch() {
    if (lifetime) return;
    lifetime = new AbortController();
    feed.start();
  }

  function stop() {
    lifetime?.abort();
    lifetime = loading = null;
    feed.stop();
    clearTimeout(pending);
    state.clear();
  }

  taskStore = {
    watch,
    stop,
    save,
    recover,
    reference,
    check,
    load,
    checkout: state.checkout,
    checkFor: state.checkFor,
    checks: state.checks,
    all: state.all,
    get: state.get,
    find: state.find,
  };
}

export { taskStore };
