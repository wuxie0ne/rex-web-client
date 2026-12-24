// Freeze the choices while the dialog is open. A new session, changed
// foreground process or remote task edit must never move a selection.
window.taskForm = (() => {
  Object.assign(messages, {
    "终端程序": "Terminal programs",
    "ACP 对话": "ACP conversations",
    "请选择启动程序": "Choose a program",
    "选择 ACP 配置": "Choose an ACP profile",
    "新建评审工作树": "New reviewer worktree",
    "启动 Agent 后返回评审者选择。不会发送评审问题，也不会向新对话填入任务草稿。":
      "Starting the agent returns you to reviewer selection. No question is sent and the new draft stays empty.",
    "请先在作者工作树提交要评审的变更。":
      "Commit the changes to review in the author’s worktree first.",
    "评审者已关联，请在任务中查看。": "Reviewer linked. Check the task for details.",
    "此任务已关联 32 个窗格。": "This task already has 32 linked panes.",
    "请输入绝对路径": "Enter an absolute path",
    "任务目标会填入草稿，不会自动发送。": "The task goal opens as an unsent draft.",
    "任务目标在设备间同步，草稿只保留在当前页面。":
      "The goal syncs across devices. The draft stays in this tab.",
  });
  const dialog = $("#taskDialog"),
    editor = $("#taskForm"),
    heading = $("#taskHeading"),
    title = $("#taskTitle"),
    goal = $("#taskGoal"),
    mode = $("#taskMode"),
    primary = $("#taskPrimary"),
    others = $("#taskOthers"),
    host = $("#taskHost"),
    program = $("#taskProgram"),
    terminals = $("#taskTerminalPrograms"),
    agents = $("#taskAgentPrograms"),
    command = $("#taskCommand"),
    cwd = $("#taskCwd"),
    isolate = $("#taskIsolate"),
    branch = $("#taskBranch"),
    inspect = $("#taskInspect"),
    effect = $("#taskEffect"),
    error = $("#taskError"),
    submit = $("#taskSave");
  let entry,
    source,
    reviewer,
    programKey,
    choices,
    repo,
    inspection,
    directory,
    saving = false;

  // A profile name can also be a terminal command. Keep the selected
  // transport explicit, even when two hosts expose the same profile name.
  function profiles() {
    const agentHost = agentStore.hosts.get(host.value);
    return agentHost?.online ? agentHost.profiles || [] : [];
  }

  function loadPrograms() {
    if (reviewer?.outcome) return;
    const available = profiles();
    const key = JSON.stringify([
      host.value,
      !!reviewer,
      available,
      document.documentElement.lang,
    ]);
    if (key === programKey) return;
    programKey = key;
    const chosen = program.value;
    program.options[0].text = tr(reviewer ? "选择 ACP 配置" : "请选择启动程序");
    terminals.label = tr("终端程序");
    agents.label = tr("ACP 对话");
    agents.hidden = !available.length;
    agents.replaceChildren(
      ...available.map((name) => new Option("ACP · " + name, "acp:" + name)),
    );
    // Removing the selected option otherwise silently chooses Shell.
    program.value = chosen;
    if (chosen && !program.value) {
      program.value = "";
      error.textContent = tr("未找到所选配置");
    }
  }

  window.addEventListener("ade-agents-changed", () => {
    if (!dialog.open || saving) return;
    loadPrograms();
    update();
  });
  window.addEventListener("ade-tasks-changed", () => {
    if (dialog.open && reviewer && !saving) update();
  });

  function sameView(view) {
    return form.hidden && layoutReady && view.pane === active &&
      view.generation === active?.generation && view.workspace === currentWorkspace &&
      view.page === page;
  }

  function sameAuthor() {
    const { target, connection } = reviewer;
    const live = agentStore.hosts.get(target.host);
    return sameView(source) && samePane(target, active?.target) &&
      live?.online && live.connection === connection &&
      live.rows.get(target.block_id)?.cwd === reviewer.cwd &&
      taskStore.find(target)?.id === entry.id && reviewer.current();
  }

  function blocked() {
    if (reviewer.outcome) return reviewer.outcome;
    if (taskStore.get(entry.id)?.version !== entry.version)
      return tr("任务已更新，请核对最新内容");
    if (entry.targets.length >= 32) return tr("此任务已关联 32 个窗格。");
    if (entry.launches?.at(-1)?.state === "starting")
      return tr("正在启动，关闭窗口后可在任务列表查看进度");
    if (!sameAuthor() || host.value !== reviewer.target.host ||
        !machine(host.value)?.files || cwd.value !== reviewer.cwd ||
        !isolate.checked || mode.value !== "launch")
      return tr("工作树或会话已变化，请关闭后重新选择。");
    if (!profiles().length) return tr("尚未配置 ACP 程序");
  }

  function checkoutProblem(data) {
    if (data.root !== reviewer.cwd || !data.base || !reviewer.base ||
        !validResource("changes", data.root, reviewer.base, data.base))
      return "作者工作树已变化或不可用，请核对目录。";
    if (reviewer.head !== undefined && data.base !== reviewer.head)
      return "提交已变化。请重新查看后续变更，并核对评审者的提交。";
    if (data.base === reviewer.base) return "请先在作者工作树提交要评审的变更。";
  }

  function reviewFailure(result) {
    if (result?.state === "worktree")
      return tr("工作树创建未确认，请检查分支和目录。未启动 Agent。");
    if (result?.state === "conflict")
      return tr("已启动，但此窗格已关联其他任务。请先核对任务和会话列表。");
    if (result?.state === "stopped")
      return result.error ? agentUI.failure(result.error) : tr("启动已中止，请核对工作目录");
    return tr("启动结果未确认，请检查会话列表与目录，避免重复启动。");
  }

  function update() {
    const launching = mode.value === "launch";
    const linked = mode.value === "link";
    const custom = launching && program.value === "custom";
    const agent = program.value.startsWith("acp:");
    $("#programFields").hidden = !custom;
    command.required = custom;
    $("#taskLinkFields").hidden = !linked;
    $("#taskLaunchFields").hidden = !launching;
    effect.hidden = !launching;
    setMessage(
      $("#taskGoalHint"),
      launching && agent
        ? "任务目标在设备间同步，草稿只保留在当前页面。"
        : "目标在设备间同步。加入草稿后，由你确认发送。",
    );
    $("#isolateLabel").hidden = !machine(host.value)?.files;
    const checkout = launching && isolate.checked;
    $("#taskCheckout").hidden = !checkout;
    primary.required = linked && !entry.version;
    program.required = launching;
    cwd.required = launching && (checkout || program.value !== "shell");
    cwd.setCustomValidity(
      launching && cwd.value && !cwd.value.startsWith("/") ? tr("请输入绝对路径") : "",
    );
    branch.required = checkout;
    const problem = reviewer && !saving && blocked();
    program.disabled = branch.disabled = !!reviewer?.outcome;
    if (reviewer && !saving) {
      inspect.disabled = !!inspection || !!problem;
      if (problem) error.textContent = problem;
    }
    submit.disabled =
      saving ||
      !!problem ||
      (reviewer && !agent) ||
      (checkout && !repo) ||
      (launching && (!program.value || !machine(host.value)?.available));
    setMessage(
      submit,
      launching
        ? entry.version
          ? "启动并关联"
          : "创建并启动"
        : entry.version
          ? "保存"
          : "创建任务",
    );
    if (!launching) {
      submit.removeAttribute("aria-describedby");
      return;
    }
    submit.setAttribute("aria-describedby", "taskEffect");
    const lines = [
      displayHost(host.value) + " · " + program.selectedOptions[0].text,
    ];
    if (reviewer) {
      const head = repo?.base || reviewer.head;
      lines.push(tr(head ? "评审范围" : "起始提交") + " · " + resourceRevision(reviewer.base, head));
      effect.title = [reviewer.base, head].filter(Boolean).join(" → ");
    }
    if (checkout) {
      if (repo) {
        lines.push(reviewer
          ? tr("新分支") + " · " + branch.value
          : "HEAD " + repo.base.slice(0, 10) + " → " + branch.value);
        lines.push(repo.root + "-" + launchLabel());
      }
      lines.push(tr("从当前提交创建工作树，不复制未提交的修改。"));
    } else if (cwd.value) lines.push(cwd.value);
    if (agent || reviewer) {
      lines.push(tr("程序可使用主机账户的权限修改文件，也可能调用付费服务。"));
      lines.push(tr(reviewer
        ? "启动 Agent 后返回评审者选择。不会发送评审问题，也不会向新对话填入任务草稿。"
        : "任务目标会填入草稿，不会自动发送。"));
    } else if (program.value) lines.push(tr("程序使用目标主机上的默认权限和配置。"));
    effect.textContent = lines.join("\n");
  }

  function launchLabel(task = entry) {
    return (
      "ade-" + task.id.slice(0, 8) + (task.version ? "-" + task.version : "")
    );
  }

  function resetRepo() {
    inspection?.abort();
    inspection = repo = null;
    inspect.disabled = false;
    error.textContent = "";
    update();
  }

  inspect.onclick = async () => {
    if (!cwd.reportValidity()) return;
    resetRepo();
    if (inspect.disabled) return;
    inspection = new AbortController();
    const { signal } = inspection;
    inspect.disabled = true;
    try {
      const res = await fetch(
        "/api/" +
          host.value +
          "/files/task-repo?" +
          new URLSearchParams({ path: cwd.value }),
        { signal },
      );
      if (signal.aborted || !dialog.open) return;
      if (res.status === 401) return login();
      if (!res.ok) throw Error();
      const data = await res.json();
      if (signal.aborted || !dialog.open) return;
      if (reviewer) {
        if (blocked()) return;
        const issue = checkoutProblem(data);
        if (issue) {
          error.textContent = tr(issue);
          return;
        }
      }
      repo = data;
      cwd.value = repo.root;
    } catch {
      if (!signal.aborted && dialog.open)
        error.textContent = tr(reviewer
          ? "作者工作树已变化或不可用，请核对目录。"
          : "请选择有提交记录的 Git 仓库");
    } finally {
      if (!signal.aborted && dialog.open) {
        inspection = null;
        inspect.disabled = false;
        update();
        if (
          !inspect.disabled &&
          (!dialog.contains(document.activeElement) || document.activeElement === inspect)
        ) {
          inspect.focus({ preventScroll: true });
          $("#taskCheckout").scrollIntoView({ block: "nearest" });
        }
      }
    }
  };

  function updateLinks() {
    for (const box of others.querySelectorAll("input")) {
      box.disabled = !primary.value || box.value === primary.value;
      box.parentElement.hidden = box.disabled;
    }
    $("#taskMore").hidden = !primary.value || choices.size < 2;
  }

  function loadChoices(preferred) {
    const mixed = activeHosts().some((h) => h.runtime === "ade");
    primary.parentElement.dataset.msg = mixed ? "主窗格" : "主终端";
    $("#taskMore summary").dataset.msg = mixed ? "关联更多窗格" : "关联更多终端";
    mode.querySelector('[value="link"]').dataset.msg = mixed ? "关联已有窗格" : "关联已有终端";
    localizeTemplate(dialog);
    primary.replaceChildren(new Option(tr(mixed ? "不关联窗格" : "不关联终端"), ""));
    others.replaceChildren();
    $("#taskMore").open = false;
    choices = new Map();
    for (const t of [...entry.targets, ...allActivity()]) {
      const owner = taskStore.find(t);
      if (owner && owner.id !== entry.id) continue;
      if (!owner && taskStore.checkFor(t)) continue;
      const key = paneKey(t);
      if (choices.has(key)) continue;
      const { host, session_id, block_id } = t;
      const label = workInfo(t)?.session || t.label;
      const target = { host, session_id, block_id, label };
      choices.set(key, target);
      const info = workInfo(target);
      const name = [
        displayHost(host),
        terminalName(label, info),
        isAgent(t)
          ? ["ACP", info?.program !== label && info?.program, info?.cwd].filter(Boolean).join(" · ")
          : info?.conversation || info?.work || tr("暂时不可用"),
      ].join(" · ");
      primary.add(new Option(name, key));
      const row = element("label", "", others);
      const box = element("input", "", row);
      box.type = "checkbox";
      box.value = key;
      box.checked = entry.targets.some((other) => samePane(other, t));
      element("span", name, row);
    }
    if (preferred && choices.has(paneKey(preferred)))
      primary.value = paneKey(preferred);
    else if (!entry.version && choices.size === 1) primary.selectedIndex = 1;
    updateLinks();
  }

  function open(task, target = current, adding = false, reviewerSource = null) {
    if (dialog.open || !form.hidden || !layoutReady) return;
    if (saving)
      return undoNotice(
        tr("正在启动，关闭窗口后可在任务列表查看进度"),
        null,
        4000,
      );
    if (reviewerSource && (!task || !adding || !isAgent(target) || !reviewerSource.current()))
      return;
    directory?.abort();
    reviewer = reviewerSource && {
      ...reviewerSource, target,
      connection: agentStore.hosts.get(target.host)?.connection,
    };
    host.disabled = isolate.disabled = cwd.readOnly =
      terminals.hidden = terminals.disabled = !!reviewer;
    effect.removeAttribute("title");
    editor.reset();
    error.textContent = "";
    source = {
      pane: active,
      generation: active?.generation,
      workspace: currentWorkspace,
      page,
    };
    entry = task || {
      id: crypto.randomUUID(),
      version: 0,
      stage: "active",
      archived: false,
      targets: [],
    };
    setMessage(
      heading,
      reviewer ? "新建评审工作树" : adding ? "启动新终端或 Agent" : task ? "编辑任务" : "新建任务",
    );
    $("#taskStarting").hidden = !adding;
    $("#taskStarting").textContent = adding ? task.title : "";
    title.parentElement.hidden =
      goal.parentElement.hidden =
      $("#taskGoalHint").hidden =
        adding;
    title.value = task?.title || "";
    goal.value = task?.goal || "";
    $("#taskModeLabel").hidden = !!task;
    loadChoices(task ? task.targets[0] : target);
    mode.value = !adding && (task || choices.size) ? "link" : "launch";
    const hosts = reviewer ? [target.host] : activeHosts().map((h) => h.id);
    host.replaceChildren(...hosts.map((id) => new Option(displayHost(id), id)));
    if (machine(target?.host)?.available) host.value = target.host;
    loadPrograms();
    branch.value = launchLabel().replace("ade-", "ade/");
    cwd.value = reviewer?.cwd || "";
    cwd.title = cwd.value;
    if (reviewer) {
      isolate.checked = true;
      program.value = "";
    }
    resetRepo();
    dialog.showModal();
    if (!small.matches) (reviewer ? program : adding ? host : title).focus();
    if (target && !reviewer && (adding || !task) && target.host === host.value) {
      directory = new AbortController();
      const { signal } = directory;
      terminalDirectory(target, signal)
        .then((path) => {
          if (!signal.aborted && !cwd.value && !saving) {
            cwd.value = path;
            update();
          }
        })
        .catch(() => {});
    }
  }

  primary.onchange = updateLinks;
  mode.onchange = branch.oninput = update;
  program.onchange = () => {
    if (!reviewer || repo) error.textContent = "";
    update();
  };
  host.onchange = () => {
    directory?.abort();
    program.value = "";
    command.value = "";
    loadPrograms();
    cwd.value = "";
    isolate.checked = false;
    branch.value = launchLabel().replace("ade-", "ade/");
    resetRepo();
  };
  cwd.oninput = () => {
    directory?.abort();
    resetRepo();
  };
  isolate.onchange = resetRepo;
  $("#taskCancel").onclick = () => dialog.close();
  dialog.onclose = () => {
    if (dialog.open) return;
    directory?.abort();
    inspection?.abort();
    entry = source = reviewer = null;
    $("#taskStarting").textContent = "";
    editor.reset();
  };

  editor.onsubmit = async (event) => {
    event.preventDefault();
    if (saving || !dialog.open || !entry) return;
    if (reviewer) update();
    if (submit.disabled) return;
    const item = reviewer ? { ...entry } : {
      ...entry,
      title: title.value.trim(),
      goal: goal.value.trim(),
      targets: [],
    };
    if (!item.title) return title.focus();
    let launch;
    if (mode.value === "launch") {
      item.targets = entry.targets;
      launch = { host: host.value, cwd: cwd.value, program: program.value };
      if (program.value.startsWith("acp:")) {
        launch.program = "acp";
        launch.profile = program.value.slice(4);
        if (!profiles().includes(launch.profile)) {
          loadPrograms();
          error.textContent = tr("未找到所选配置");
          return update();
        }
      }
      if (program.value === "custom") launch.command = command.value;
      if (isolate.checked)
        Object.assign(launch, { branch: branch.value, base: repo.base });
    } else if (mode.value === "link" && primary.value) {
      item.targets.push(choices.get(primary.value));
      for (const box of others.querySelectorAll("input:checked:not(:disabled)"))
        item.targets.push(choices.get(box.value));
    }
    const original = entry,
      request = reviewer,
      group =
        launch && entry.targets.length
          ? workspaceOf(entry.targets[0])
          : currentWorkspace;
    saving = editor.querySelector("fieldset").disabled = submit.disabled = true;
    error.textContent = tr(
      launch ? "正在启动，关闭窗口后可在任务列表查看进度" : "保存中…",
    );
    try {
      const saved = await taskStore.save(item, launch);
      if (!saved) return;
      const result =
        launch &&
        saved.launches?.find((l) => l.label === launchLabel(original));
      const started = result?.state === "ready" ? result.target : null;
      const linked = started && taskStore.find(started)?.id === saved.id;
      // A reviewer is created for this picker, without visiting its pane.
      // The task version advances during a launch, so recheck the actual
      // link, checkout and author before returning the new conversation.
      if (request) {
        if (!dialog.open || request !== reviewer) return;
        if (!linked || saved.id !== original.id || !isAgent(started) ||
            result.host !== launch.host || started.host !== launch.host ||
            samePane(started, request.target) ||
            result.program !== "acp" || result.profile !== launch.profile ||
            result.source !== request.cwd || result.base !== launch.base ||
            result.branch !== launch.branch || result.cwd !== request.cwd + "-" + result.label) {
          request.outcome = reviewFailure(result);
          return;
        }
        if (document.hidden || !sameAuthor()) {
          request.outcome = tr("评审者已关联，请在任务中查看。");
          return;
        }
      }
      if (
        linked &&
        workspaces.includes(group) &&
        workspaceOf(started) === unassigned &&
        !tabForTarget(started, unassigned)
      ) {
        assignSession(group, started);
        saveLayout();
      }
      if (!dialog.open || original !== entry) return;
      const view = source;
      dialog.close();
      if (request) return request.created(result);
      if (launch?.program === "acp") {
        // A long checkout may finish while the user is working in another
        // pane. Never redirect them or put a goal in a different draft.
        if (document.hidden || !sameView(view)) return;
        if (
          linked &&
          isAgent(started) &&
          started.host === launch.host &&
          result.profile === launch.profile &&
          workspaceOf(started) === group &&
          workspaces.includes(group) &&
          window.agents.openTask(started, saved)
        ) return;
      }
      window.ade.show(saved);
    } catch (e) {
      if (request) {
        if (!dialog.open || request !== reviewer) return;
        if (!(e instanceof RangeError)) request.outcome = e.message;
        else if (e.message === tr("仓库已变化，请重新检查")) resetRepo();
      }
      if (original === entry) error.textContent = e.message;
      else if (form.hidden) undoNotice(e.message, null, 6000);
    } finally {
      saving =
        editor.querySelector("fieldset").disabled =
        submit.disabled =
          false;
      if (dialog.open && original === entry) {
        loadPrograms();
        update();
      }
    }
  };
  return { open };
})();
