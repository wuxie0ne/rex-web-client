// Quick Look and task references use the same inert, cancellable renderer.
// A new selection releases the old image and never displays its response.
const sourcePreview = (() => {
  Object.assign(messages, {
    "快速预览": "Quick Look",
    "快速预览（空格）": "Quick Look (Space)",
    "上一个文件": "Previous file",
    "下一个文件": "Next file",
    "在窗格中打开": "Open in pane",
    "↑ ↓ 切换文件 · 空格关闭": "↑ ↓ to browse · Space to close",
    "没有可显示的内容": "Nothing to display",
    "文件内容": "File contents",
    "终端输出片段": "Terminal excerpt",
    "差异基线": "Diff base",
    "只核对末尾最多 60 行输出": "Only the last 60 lines of available output are compared",
    "只核对预览部分": "Only the previewed portion is compared",
    "与关联时一致": "Matches the original reference",
    "与关联时的片段一致": "The excerpt matches the original reference",
    "与关联时不同": "Changed since the reference was added",
  });
  const labels = { file: "文件内容", diff: "文件差异", terminal: "终端输出片段" };
  const icons = { file: "document", diff: "branch", terminal: "terminal" };

  function node(parent, tag, cls, text = "") {
    const child = element(tag, text, parent);
    child.className = cls;
    return child;
  }

  function button(parent, cls, label, click, glyph) {
    const b = node(parent, "button", cls, glyph ? "" : tr(label));
    b.type = "button";
    if (glyph) {
      b.title = tr(label);
      icon(b, glyph);
    }
    b.onclick = click;
    return b;
  }

  function location(source, concise = false) {
    if (source.kind === "terminal") {
      const info = workInfo(source);
      if (concise && info) return [info.session, info.blockTag, info.cwd].filter(Boolean).join(" · ");
      return [info?.session, source.session_id, source.block_id]
        .filter((value, i) => value && (i !== 2 || !isHostTerminal(source))).join(" · ");
    }
    return source.kind === "diff" ? source.path.replace(/\/$/, "") + "/" + source.file : source.path;
  }

  const hostLabel = (source) => machine(source.host) ?
    displayHost(source.host) : source.host + " · " + tr("已移除");

  function describe(source) {
    return [hostLabel(source), location(source), resourceRevision(source.base, source.head)]
      .filter(Boolean).join(" · ");
  }

  function create(dialog, update, fingerprint = true, listed = false) {
    const address = node(dialog, "div", "referenceOrigin");
    const host = node(address, "strong", "");
    const path = node(address, "bdi", "");
    path.dir = "ltr";
    const meta = node(dialog, "small", "referenceMeta");
    const body = node(dialog, "div", "referenceBody");
    const status = node(dialog, "output", "referenceStatus");
    status.role = "status";
    let pending, objectURL, sample;

    function clear() {
      pending?.abort();
      if (objectURL) URL.revokeObjectURL(objectURL);
      objectURL = sample = null;
      body.replaceChildren();
    }

    function message(state, text) {
      status.dataset.state = state;
      status.textContent = text;
    }

    async function load(source, ref) {
      address.querySelector("svg")?.remove();
      icon(address, icons[source.kind]);
      host.textContent = hostLabel(source);
      path.textContent = location(source);
      body.scrollTo(0, 0);
      clear();
      update();
      meta.textContent = ref ? new Date(ref.created).toLocaleString() : tr(labels[source.kind]);
      message("loading", tr("读取中…"));
      pending = new AbortController();
      const { signal } = pending;
      try {
        const result = await referenceReader.read(source, signal, { fingerprint, listed });
        if (signal.aborted || !dialog.open) return;
        sample = result;
        const { base, head } = sample.source;
        meta.textContent = [
          tr(labels[source.kind]), sample.dimensions,
          Number.isSafeInteger(sample.size) && countLabel(sample.size, " 字节"),
          head ? base + " → " + head : base && tr("差异基线") + " " + base,
          ref && new Date(ref.created).toLocaleString(),
        ].filter(Boolean).join(" · ");
        if (sample.blob) {
          const image = node(body, "img", "");
          image.alt = location(source);
          image.src = objectURL = URL.createObjectURL(sample.blob);
        } else if (sample.format === "diff") {
          resources.patch(body, { diff: sample.text });
        } else {
          const pre = node(body, "pre", "", sample.text || tr("没有可显示的内容"));
          pre.tabIndex = 0;
        }
        const same = ref && ref.digest === sample.digest &&
          ref.partial === sample.partial && ref.format === sample.format;
        const partial = sample.partial || ref?.partial;
        const summary = !ref ? "" : !same ? "与关联时不同" :
          partial ? "与关联时的片段一致" : "与关联时一致";
        const scope = source.kind === "terminal" ? "只核对末尾最多 60 行输出" :
          partial ? (fingerprint ? "只核对预览部分" : "仅前 128 KiB") : "";
        message(!ref ? "ready" : same ? "same" : "changed",
          [summary, scope].filter(Boolean).map(tr).join(" · "));
      } catch (err) {
        if (!signal.aborted) message("unavailable", err.message);
      }
      if (!signal.aborted) update();
    }

    dialog.addEventListener("close", () => {
      clear();
      dialog.remove();
    }, { once: true });
    return { body, load, clear, message, get sample() { return sample; } };
  }

  function quick(sources, index, signal, finish, reply) {
    // A nonmodal draft in a neighbouring terminal can stay open.
    if (index < 0 || signal.aborted || document.querySelector("dialog:modal")) return;
    const dialog = node($("main"), "dialog", "referenceDialog quickLook");
    const finding = sources[index].kind === "diff";
    const title = tr(finding ? "查看送审行" : "快速预览");
    dialog.setAttribute("aria-label", title);
    const head = node(dialog, "header", "");
    node(head, "h2", "", title);
    const count = node(head, "small", "quickCount");
    const previous = button(head, "quickPrevious", finding ? "上一处引用" : "上一个文件", () => move(-1), "up");
    const next = button(head, "quickNext", finding ? "下一处引用" : "下一个文件", () => move(1), "down");
    button(head, "referenceRefresh", "刷新", () => move(0), "refresh");
    button(head, "referenceClose", "关闭", () => dialog.close(), "x");
    const view = create(dialog, update, false, finding);
    const choices = finding && node(dialog, "div", "reportSides");
    if (choices) view.body.before(choices);
    const footer = node(dialog, "footer", "");
    node(footer, "small", "", tr(finding ? "↑ ↓ 切换引用 · Esc 返回报告" : "↑ ↓ 切换文件 · 空格关闭"));
    const append = reply && button(footer, "quickDraft", "将位置加入草稿", () => {
      updateDraft();
      if (!append.disabled) dialog.close("draft");
    });
    const open = button(footer, "quickOpen primary", "在窗格中打开", () => dialog.close("open"));
    icon(open, "split");
    function updateDraft() {
      if (!reply) return;
      const reason = reply.problem(sources[index]);
      append.disabled = open.disabled || !!reason;
      append.title = reason || reply.title;
    }
    function update() {
      if (finding) reportLocations.show(choices, view, sources[index], updateDraft);
      open.disabled = !view.sample || (finding && !view.body.querySelector(".reportLine"));
      updateDraft();
    }
    function move(step) {
      if (!sources[index + step] || signal.aborted) return;
      index += step;
      count.textContent = (index + 1) + " / " + sources.length;
      previous.disabled = !index;
      next.disabled = index + 1 === sources.length;
      view.load(sources[index]);
    }
    const cancel = () => dialog.close();
    signal.addEventListener("abort", cancel, { once: true });
    if (reply) {
      window.addEventListener("ade-agents-changed", updateDraft);
      window.addEventListener("ade-tasks-changed", updateDraft);
    }
    dialog.onclose = () => {
      window.removeEventListener("ade-agents-changed", updateDraft);
      window.removeEventListener("ade-tasks-changed", updateDraft);
      signal.removeEventListener("abort", cancel);
      if (!signal.aborted) finish(index, dialog.returnValue);
    };
    dialog.onkeydown = (e) => {
      if (e.metaKey || e.altKey || e.ctrlKey || e.shiftKey || e.isComposing) return;
      if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        e.preventDefault();
        move(e.key === "ArrowDown" ? 1 : -1);
      } else if (!e.target.closest("button") && (e.key === " " || e.key === "Enter")) {
        e.preventDefault();
        if (!e.repeat) e.key === " " ? dialog.close() : open.click();
      }
    };
    view.body.tabIndex = 0;
    view.body.setAttribute("aria-label", title);
    dialog.showModal();
    view.body.focus();
    move(0);
  }

  return { node, button, hostLabel, describe, location, labels, icons, create, quick };
})();
