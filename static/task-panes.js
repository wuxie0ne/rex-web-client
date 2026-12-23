// Task membership lives above the shared tab layout. Switching terminals
// follows an existing workspace. Only an explicit arrangement moves views.
const taskPanes = (() => {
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
    // Use fresh targets so a new view cannot inherit another tab's stored
    // input intent. mountTab keeps a visible pane's live grant and draft.
    const leaves = targets.map((target) => ({ target }));
    const pair = (direction, a, b) =>
      b ? { direction, ratio: 1, children: [a, b] } : a;
    const at = Math.floor(leaves.length / 2);
    const column = (items) => pair("vertical", ...items);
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
      !samePane(current, target) ||
      taskStore.find(target)?.id !== task.id
    )
      return;
    if (!acceptsDraft(active))
      return active.notice(tr(isAgent(target) ? "此对话暂时无法编辑" : "请先开启当前终端输入后再引用"), "lock", 3000);
    const runs = taskChecks.summary(task).latest;
    const lines = runs.map((run) => {
      const status =
        taskChecks.status(run) +
        (Number.isInteger(run.exit_code) ? " (" + run.exit_code + ")" : "");
      return (
        "- " +
        [run.name, displayHost(run.source.host), run.cwd, status].join(" · ")
      );
    });
    if (lines.length)
      addToDraft(active,
        [tr("验证结果") + " · " + task.title, ...lines].join("\n"),
      );
  }

  contextActions(
    button,
    () => {
      const source = current,
        task = taskStore.find(source);
      if (!task) return [];
      const entries = task.targets.map((t, i) => {
        const info = workInfo(t);
        const title =
          displayHost(t.host) +
          " / " +
          terminalName(info?.session || t.label, info);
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
                if (next && latest(task) && samePane(current, source))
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
          tr(task.targets.some(isAgent) ? "添加窗格" : "添加终端"),
          "plus",
          () => {
            if (latest(task) && samePane(current, source))
              window.taskForm.open(task, source, true);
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
  return { update, together, groupOf };
})();
