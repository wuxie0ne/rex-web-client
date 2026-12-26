import { paneKey, samePane, type Target } from "../workspace/target.ts";

interface Launch {
  host: string;
  state: string;
  cwd: string;
  base?: string;
  target?: Target;
}

interface Task {
  id: string;
  version: number;
  archived?: boolean;
  targets: Target[];
  launches?: Launch[];
}

interface Check {
  task_id: string;
  order: number;
  state: string;
  source: Target;
  name: string;
  cwd: string;
  acknowledged?: boolean;
  review?: { source: string; base: string; head: string };
  target?: Target;
  closed?: boolean;
}

interface TaskSnapshot {
  revision: number;
  tasks: Record<string, Task>;
  checks?: Record<string, Check>;
}

// Notifications may beat the corresponding POST, including both steps of
// a launch. Snapshot revision orders reads, task version orders each write.
export function createTaskState() {
  let revision = -1;
  const tasks = new Map<string, Task>();
  const owners = new Map<string, Task>();
  const checks = new Map<string, Check[]>();
  const byPane = new Map<string, Check>();

  function merge(record: Task) {
    if ((tasks.get(record.id)?.version ?? 0) >= record.version) return false;
    tasks.set(record.id, record);
    return true;
  }

  function indexOwners() {
    owners.clear();
    for (const task of tasks.values())
      if (!task.archived)
        for (const target of task.targets) owners.set(paneKey(target), task);
  }

  function apply(snapshot: TaskSnapshot) {
    if (snapshot.revision <= revision) return;
    revision = snapshot.revision;
    for (const record of Object.values(snapshot.tasks)) merge(record);
    indexOwners();
    const changed = new Set<string>();
    const previous = new Map(byPane);
    checks.clear();
    byPane.clear();
    for (const run of Object.values(snapshot.checks ?? {}).sort((a, b) => b.order - a.order)) {
      const group = checks.get(run.task_id) ?? [];
      group.push(run);
      checks.set(run.task_id, group);
      if (!run.target || run.closed) continue;
      const key = paneKey(run.target);
      byPane.set(key, run);
      if (previous.get(key)?.state !== run.state) changed.add(run.target.host);
      previous.delete(key);
    }
    for (const run of previous.values()) if (run.target) changed.add(run.target.host);
    return changed;
  }

  function checkout(target: Target, path?: string) {
    const task = target && owners.get(paneKey(target));
    if (!task) return;
    const starts = (task.launches ?? []).filter((item) =>
      item.base && item.host === target.host && item.state === "ready" &&
      (!path || item.cwd === path));
    const own = starts.find((item) => samePane(item.target, target));
    if (own || !path) return own;
    // Share a writer's baseline only for a unique checkout still owned by
    // this task on this machine.
    const [writer] = starts;
    if (starts.length === 1 && writer?.target && owners.get(paneKey(writer.target)) === task)
      return writer;
  }

  return {
    get revision() { return revision; },
    apply,
    accept(record: Task) {
      if (!merge(record)) return false;
      indexOwners();
      return true;
    },
    clear() {
      revision = -1;
      tasks.clear();
      owners.clear();
      checks.clear();
      byPane.clear();
    },
    checkout,
    checkFor: (target: Target) => target && byPane.get(paneKey(target)),
    checks: (id: string) => checks.get(id) ?? [],
    all: () => [...tasks.values()],
    get: (id: string) => tasks.get(id),
    find: (target: Target) => target && owners.get(paneKey(target)),
  };
}

export const checkWaiting = (run: Check) => ["starting", "running"].includes(run.state);
export const checkNeedsAttention = (run: Check) =>
  !run.acknowledged && ["failed", "skipped", "unknown"].includes(run.state);

// Runs arrive newest first. Pinned reviews of distinct ranges must never
// suppress one another's failures even when they share a name and folder.
export function summarizeChecks(all: Check[]) {
  const latest: Check[] = [];
  const older: Check[] = [];
  const seen = new Set<string>();
  for (const run of all) {
    const scope = [run.source.host, run.cwd, run.name];
    const r = run.review;
    if (r) scope.push(run.source.block_id, r.source, r.base, r.head);
    const key = JSON.stringify(scope);
    (seen.has(key) ? older : latest).push(run);
    seen.add(key);
  }
  const alerts = latest.filter(checkNeedsAttention);
  return { all, latest, older, alerts, alert: alerts[0], running: latest.some(checkWaiting) };
}
