import { mapLayout } from "../workspace/layout.ts";
import { isAgent, samePane } from "../workspace/target.ts";
import { agentStore } from "./agents-store.ts";
import { $ } from "./dom.ts";
import { addToDraft, requireDraft } from "./draft-target.ts";
import { tr } from "./i18n.ts";
import { displayHost } from "./machines.ts";
import { workInfo } from "./overview.ts";
import { undoNotice } from "./sessions.ts";
import {
  appendWorkspaceTab,
  layoutReady,
  removeTab,
  selectTab,
  tabForTarget,
  useWorkspace,
  workspaceOf,
} from "./tabs.ts";
import { taskChecks } from "./task-checks.ts";
import { taskForm } from "./task-form.ts";
import { taskStore } from "./task-store.ts";
import {
  active,
  askConfirm,
  contextActions,
  currentTarget,
  small,
  unzoom,
  visitPane,
} from "./workspace.ts";
import { workspaceLabel } from "./workspaces.ts";

let taskPanes;

export function initTaskPanes() {
  // Task membership lives above the shared tab layout. Switching terminals
  // follows an existing workspace. Only an explicit arrangement moves views.
  const button = $("#contextTargets");
  const latest = (task) => taskStore.get(task.id)?.version === task.version;

  function destination(target) {
    const info = workInfo(target);
    return info && { ...target, label: info.session };
  }

  function groupOf(task) {
    if (small.matches || task.targets.length < 2 || task.targets.length > 4)
      return;
    const group = workspaceOf(task.targets[0]);
    if (task.targets.every((t) => group === workspaceOf(t) && workInfo(t)))
      return group;
  }

  function place(task, group) {
    const targets = task.targets.map(destination);
    // Layout labels can change independently of the shared task record.
    const leaves = targets.map((target) => ({ target }));
    const pair = (direction, a, b) =>
      b ? { direction, ratio: 1, children: [a, b] } : a;
    const at = Math.floor(leaves.length / 2);
    const column = ([first, second]) => pair("vertical", first, second);
    const layout = pair(
      "horizontal",
      column(leaves.slice(0, at)),
      column(leaves.slice(at)),
    );
    const tab = { name: [...task.title].slice(0, 80).join(""), layout };
    useWorkspace(group);
    for (const old of [...group.tabs]) {
      const remaining = mapLayout(old.layout, (leaf) =>
        targets.some((t) => samePane(t, leaf.target)) ? null : leaf,
      );
      if (remaining) old.layout = remaining;
      else removeTab(old, group);
    }
    appendWorkspaceTab(group, tab);
    selectTab(tab, { focus: leaves[0] });
  }

  async function together(task, anchor) {
    const group = groupOf(task);
    if (!group || !latest(task) || !layoutReady) return;
    const assigned = () => task.targets.map((t) => tabForTarget(t, group));
    const before = assigned();
    if (before[0] && before.every((tab) => tab === before[0])) {
      visitPane(destination(task.targets[0]));
      unzoom();
      return;
    }
    if (
      before.some(Boolean) &&
      !(await askConfirm(anchor, {
        title: tr("并排打开") + " · " + workspaceLabel(group),
        detail:
          tr(
            "将所选窗格移到同一标签页，保留其他窗格和进程。布局会同步到其他设备。",
          ) +
          " " +
          task.targets
            .map((t) => displayHost(t.host) + " / " + workInfo(t).session)
            .join(" · "),
        accept: tr("并排打开"),
      }))
    )
      return;
    if (
      !layoutReady ||
      group !== groupOf(task) ||
      !latest(task) ||
      !anchor.isConnected ||
      !assigned().every((tab, i) => tab === before[i])
    ) {
      undoNotice(tr("布局已更改，请重新选择"), null, 3000);
      return;
    }
    place(task, group);
  }

  function report(task, target) {
    if (
      !latest(task) ||
      !samePane(currentTarget(), target) ||
      taskStore.find(target)?.id !== task.id
    )
      return;
    if (!requireDraft(active)) return;
    const runs = taskChecks.summary(task).latest;
    if (runs.length) addToDraft(active, taskChecks.digest(task, runs));
  }

  contextActions(
    button,
    () => {
      const source = currentTarget(),
        task = taskStore.find(source);
      if (!task) return [];
      const entries = task.targets.map((t, i) => {
        const info = workInfo(t);
        const title =
          displayHost(t.host) +
          " / " +
          (info?.session || t.label);
        const hint = [
          !i && tr(isAgent(t) ? "主 Agent" : "主终端"),
          info?.progressLabel,
          info?.cwd,
          !info && tr("暂时不可用"),
        ]
          .filter(Boolean)
          .join(" · ");
        return [
          title,
          samePane(t, source) ? "check" : isAgent(t) ? "chip" : "terminal",
          info
            ? () => {
                const next = destination(t);
                if (next && latest(task) && samePane(currentTarget(), source))
                  visitPane(next);
              }
            : null,
          false,
          hint,
        ];
      });
      return [
        ...entries,
        null,
        groupOf(task) && [
          tr("并排打开"),
          "split",
          () => together(task, button),
        ],
        task.targets.length < 32 && [
          tr(agentStore.hosts.size || task.targets.some(isAgent) ? "添加窗格" : "添加终端"),
          "plus",
          () => {
            if (latest(task) && samePane(currentTarget(), source))
              taskForm.open(task, source, true);
          },
        ],
        [
          tr("运行验证"),
          "plus",
          () => {
            if (latest(task) && samePane(currentTarget(), source))
              taskChecks.open(task, source);
          },
        ],
        taskStore.checks(task.id).length > 0 && [
          tr("将验证结果加入草稿"),
          "pencil",
          () => report(task, source),
        ],
      ];
    },
    button,
  );

  function update(task) {
    button.querySelector("b").textContent = task.targets.length;
  }
  taskPanes = { update, together, groupOf };
}

export { taskPanes };
