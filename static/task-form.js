// Freeze the choices while the dialog is open. A new session, changed
// foreground process or remote task edit must never move a selection.
window.taskForm = (() => {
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
    command = $("#taskCommand"),
    cwd = $("#taskCwd"),
    isolate = $("#taskIsolate"),
    branch = $("#taskBranch"),
    inspect = $("#taskInspect"),
    effect = $("#taskEffect"),
    error = $("#taskError"),
    submit = $("#taskSave");
  let entry,
    choices,
    repo,
    inspection,
    directory,
    saving = false;

  function update() {
    const launching = mode.value === "launch";
    const linked = mode.value === "link";
    const custom = launching && program.value === "custom";
    $("#programFields").hidden = !custom;
    command.required = custom;
    $("#taskLinkFields").hidden = !linked;
    $("#taskLaunchFields").hidden = !launching;
    $("#isolateLabel").hidden = !machine(host.value)?.files;
    const checkout = launching && isolate.checked;
    $("#taskCheckout").hidden = !checkout;
    primary.required = linked && !entry.version;
    cwd.required = launching && (checkout || program.value !== "shell");
    branch.required = checkout;
    submit.disabled = saving || (checkout && !repo);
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
    if (!launching) return;
    const lines = [
      displayHost(host.value) + " · " + program.selectedOptions[0].text,
    ];
    if (checkout) {
      if (repo) {
        lines.push("HEAD " + repo.base.slice(0, 10) + " → " + branch.value);
        lines.push(repo.root + "-" + launchLabel());
      }
      lines.push(tr("从当前提交创建工作树，不复制未提交的修改。"));
    }
    lines.push(tr("程序使用目标主机上的默认权限和配置。"));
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
    if (!cwd.value) return cwd.reportValidity();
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
      if (!signal.aborted) inspect.disabled = false;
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

  function open(task, target = current, adding = false) {
    if (dialog.open || !form.hidden || !layoutReady) return;
    if (saving)
      return undoNotice(
        tr("正在启动，关闭窗口后可在任务列表查看进度"),
        null,
        4000,
      );
    editor.reset();
    error.textContent = "";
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
    branch.value = launchLabel().replace("ade-", "ade/");
    cwd.value = "";
    resetRepo();
    dialog.showModal();
    if (!small.matches) (adding ? host : title).focus();
    if (target && (adding || !task) && target.host === host.value) {
      directory = new AbortController();
      const { signal } = directory;
      terminalDirectory(target, signal)
        .then((path) => {
          if (!signal.aborted && !cwd.value && !saving) cwd.value = path;
        })
        .catch(() => {});
    }
  }

  primary.onchange = updateLinks;
  mode.onchange = program.onchange = branch.oninput = update;
  host.onchange = () => {
    directory?.abort();
    cwd.value = "";
    isolate.checked = false;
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
    entry = null;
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
      const started =
        launch &&
        saved.launches?.find((l) => l.label === launchLabel(original))?.target;
      if (
        started &&
        workspaces.includes(group) &&
        workspaceOf(started) === unassigned &&
        !tabForTarget(started, unassigned)
      ) {
        assignSession(group, started);
        saveLayout();
      }
      if (!dialog.open || original !== entry) return;
      dialog.close();
      window.ade.show(saved);
    } catch (e) {
      if (original === entry) error.textContent = e.message;
      else if (form.hidden) undoNotice(e.message, null, 6000);
    } finally {
      saving =
        editor.querySelector("fieldset").disabled =
        submit.disabled =
          false;
    }
  };
  return { open };
})();
