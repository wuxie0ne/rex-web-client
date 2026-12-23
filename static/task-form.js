// Freeze the choices while the dialog is open. A new session, changed
// foreground process or remote task edit must never move a selection.
window.taskForm = (() => {
  Object.assign(messages, {
    "终端程序": "Terminal programs",
    "ACP 对话": "ACP conversations",
    "请选择启动程序": "Choose a program",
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
    const available = profiles();
    const key = JSON.stringify([
      host.value,
      available,
      document.documentElement.lang,
    ]);
    if (key === programKey) return;
    programKey = key;
    const chosen = program.value;
    program.options[0].text = tr("请选择启动程序");
    $("#taskTerminalPrograms").label = tr("终端程序");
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
    submit.disabled =
      saving ||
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
    if (checkout) {
      if (repo) {
        lines.push("HEAD " + repo.base.slice(0, 10) + " → " + branch.value);
        lines.push(repo.root + "-" + launchLabel());
      }
      lines.push(tr("从当前提交创建工作树，不复制未提交的修改。"));
    } else if (cwd.value) lines.push(cwd.value);
    if (agent) {
      lines.push(tr("程序可使用主机账户的权限修改文件，也可能调用付费服务。"));
      lines.push(tr("任务目标会填入草稿，不会自动发送。"));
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
      if (res.status === 401) return login();
      if (!res.ok) throw Error();
      const data = await res.json();
      if (signal.aborted) return;
      repo = data;
      cwd.value = repo.root;
      update();
    } catch {
      if (!signal.aborted)
        error.textContent = tr("请选择有提交记录的 Git 仓库");
    } finally {
      if (!signal.aborted) {
        inspect.disabled = false;
        if (
          dialog.open &&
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
      adding ? "启动新终端或 Agent" : task ? "编辑任务" : "新建任务",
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
    host.replaceChildren(
      ...activeHosts().map((h) => new Option(displayHost(h.id), h.id)),
    );
    if (machine(target?.host)?.available) host.value = target.host;
    loadPrograms();
    branch.value = launchLabel().replace("ade-", "ade/");
    cwd.value = reviewerSource?.cwd || "";
    if (reviewerSource) {
      isolate.checked = true;
      program.value = "";
    }
    resetRepo();
    dialog.showModal();
    if (!small.matches) (reviewerSource ? program : adding ? host : title).focus();
    if (target && !reviewerSource && (adding || !task) && target.host === host.value) {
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
    error.textContent = "";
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
    entry = source = null;
    $("#taskStarting").textContent = "";
    editor.reset();
  };

  editor.onsubmit = async (event) => {
    event.preventDefault();
    if (saving || submit.disabled || !entry) return;
    const item = {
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
      if (launch?.program === "acp") {
        // A long checkout may finish while the user is working in another
        // pane. Never redirect them or put a goal in a different draft.
        if (
          !form.hidden ||
          document.hidden ||
          !layoutReady ||
          view.pane !== active ||
          view.generation !== active?.generation ||
          view.workspace !== currentWorkspace ||
          view.page !== page
        ) return;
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
