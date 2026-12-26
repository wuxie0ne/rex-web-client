// Report text supplies suggestions, never a host, checkout or revision.
// Even a well-formed filename has to appear in the verified Git change list.
const reportLocations = (() => {
  Object.assign(messages, {
    "查看送审行": "Inspect reviewed line",
    "将位置加入草稿": "Add location to draft",
    "仅追加文件名、行号和所选提交，不含代码。":
      "Append the filename, lines and selected commit without copying code.",
    "返回报告": "Back to report",
    "原报告已不可用": "The original report is no longer available.",
    "上一处引用": "Previous location",
    "下一处引用": "Next location",
    "↑ ↓ 切换引用 · Esc 返回报告": "↑ ↓ to browse · Esc to return to report",
    "基准版本": "Base",
    "评审版本": "Reviewed",
    "此差异未显示引用的行": "The referenced lines are outside this patch.",
    "差异显示不完整，无法定位引用行": "The patch is incomplete. Could not locate the referenced lines.",
  });

  function matches(text, range) {
    // Backticks allow an explicit name with spaces. For plain text require
    // a complete token so a URL or a parent path cannot yield a suffix.
    const tokens = /\x60[^\x60\r\n]{1,4095}\x60|(?<![^\s([{"'“‘（【，：*])[\p{L}\p{M}\p{N}_./+@-]{1,4095}(?::|#L)\d{1,9}(?:-L?\d{1,9}|:\d{1,9})?(?=$|[\s)\]}"'”’）】。，：,;!*]|\.(?:$|\s)|:(?:$|\s))/gu;
    const result = [];
    for (const match of text.matchAll(tokens)) {
      const quoted = match[0].startsWith("\x60");
      const label = quoted ? match[0].slice(1, -1) : match[0];
      const parts = label.match(/^([^:#\p{Cc}\p{Cf}]+)(?::|#L)([1-9]\d{0,8})(?:-L?([1-9]\d{0,8})|:\d{1,9})?$/u);
      if (!parts) continue;
      const start = Number(parts[2]), end = Number(parts[3] || parts[2]);
      if (end < start) continue;
      let file = parts[1];
      if (file.startsWith("/")) {
        const root = [range.source, range.worker].find((dir) => file.startsWith(dir + "/"));
        if (!root) continue;
        file = file.slice(root.length + 1);
      } else if (file.startsWith("./")) file = file.slice(2);
      if (!/[./]/.test(file) && !/^(?:Dockerfile|Makefile|Rakefile|Gemfile|LICENSE|README)$/.test(file))
        continue;
      if (!adeModel.validResource("preview", "/" + file) || file.split("/").includes(".git")) continue;
      result.push({ index: match.index + Number(quoted), label, file, start, end });
      if (result.length === 64) break;
    }
    return result;
  }

  function bind(body, range, host, panel, message, draft) {
    const text = body.textContent;
    const list = matches(text, range);
    if (!list.length) return;
    const { source: path, base, head } = range;
    const life = new AbortController();
    const signal = AbortSignal.any([host.lifetime.signal, life.signal]);
    const sources = list.map(({ file, start, end }) => ({
      kind: "diff", host: host.id, path, base, head, file, start, end,
    }));
    const origin = panel.target;
    const valid = () => body.isConnected && panel.target === origin && active === panel &&
      page === "panes" && form.hidden && !signal.aborted;
    const links = [];
    body.replaceChildren();
    let offset = 0;
    for (const [index, { index: at, label }] of list.entries()) {
      body.append(text.slice(offset, at));
      const link = element("button", label, body);
      link.type = "button";
      link.className = "reportLocation";
      link.title = [tr("查看送审行"), displayHost(host.id), path, resourceRevision(base, head)].join(" · ");
      link.onclick = (event) => {
        if (!valid()) return;
        const selection = getSelection();
        if (event.detail && !selection?.isCollapsed && selection?.containsNode(link, true)) return;
        const reply = quotedDraft.location(draft, host, panel, message);
        sourcePreview.quick(sources, index, signal, (selected, action) => {
          if (!valid()) return;
          links[selected].focus({ preventScroll: true });
          links[selected].scrollIntoView({ block: "nearest" });
          if (action === "draft") return reply.append(sources[selected]);
          if (action === "open") resources.openLocation(panel, sources[selected], {
            target: origin, id: message.id, label: message.peer_name,
          });
        }, reply);
      };
      links.push(link);
      offset = at + label.length;
    }
    body.append(text.slice(offset));
    return () => life.abort();
  }

  // A hunk can contain L42 on both sides. Never turn a deletion into a
  // location in the new file or invent a location in an omitted hunk.
  function rows(pre, source, side) {
    if (!pre) return [];
    const found = [...pre.querySelectorAll("[data-line]")].filter((el) => {
      const n = Number(el.dataset[side]);
      return n >= source.start && n <= source.end;
    });
    return found.length === source.end - source.start + 1 ? found : [];
  }

  function mark(pre, source, side, center = true) {
    if (!pre) return false;
    pre.dataset.side = side;
    const found = rows(pre, source, side);
    for (const el of pre.querySelectorAll(".reportLine")) el.classList.remove("reportLine");
    for (const el of found) el.classList.add("reportLine");
    if (center) found[0]?.scrollIntoView({ block: "center" });
    return !!found.length;
  }

  function show(choices, view, source, update) {
    choices.replaceChildren();
    if (!view.sample) return;
    const pre = view.body.querySelector(".resourcePatch");
    if (view.sample.partial || pre?.hasAttribute("data-plain"))
      return view.message("unavailable", tr("差异显示不完整，无法定位引用行"));
    const line = "L" + source.start + (source.end === source.start ? "" : "–" + source.end);
    element("b", line, choices);
    const options = [];
    const pick = (side) => {
      source.side = side;
      for (const b of options) b.ariaPressed = String(b.dataset.side === side);
      mark(pre, source, side);
      update();
    };
    for (const [side, label, commit] of [
      ["before", "基准版本", source.base], ["after", "评审版本", source.head],
    ]) {
      const b = element("button", tr(label) + " · " + commit.slice(0, 10), choices);
      b.type = "button";
      b.title = commit;
      b.disabled = !rows(pre, source, side).length;
      b.dataset.side = side;
      b.onclick = () => pick(side);
      options.push(b);
    }
    const available = options.find((b) => b.dataset.side === (source.side || "after") && !b.disabled)
      || options.find((b) => !b.disabled);
    if (available) pick(available.dataset.side);
    else view.message("unavailable", tr("此差异未显示引用的行"));
  }

  return { bind, show, mark };
})();
