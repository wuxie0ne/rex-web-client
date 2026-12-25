// Files, not terminal panes, own the lifetime of transfers in this tab.
const transfers = (() => {
  const list = $("#transferList"),
    toggle = $("#toggleTransfers"),
    clear = $("#clearTransfers"),
    files = $("#filesButton");
  const jobs = [];
  let lifetime = new AbortController();
  const active = (j) => !j.done;
  function expand(open) {
    toggle.setAttribute("aria-expanded", String(open));
    list.hidden = !open;
  }
  toggle.onclick = () => expand(list.hidden);
  function summary() {
    const pending = jobs.filter(active).length;
    $("#transferCount").textContent = pending || jobs.length || "";
    const badge = pending || (jobs.some((j) => j.error) ? "!" : "");
    if (badge) files.dataset.tasks = badge;
    else delete files.dataset.tasks;
    clear.hidden = !jobs.some((j) => j.done);
    toggle.disabled = !jobs.length;
    if (!jobs.length) expand(false);
  }
  function remove(j) {
    jobs.splice(jobs.indexOf(j), 1);
    j.row.remove();
  }
  clear.onclick = () => {
    for (const j of [...jobs]) if (j.done) remove(j);
    summary();
  };
  function show(j, key) {
    j.key = key;
    j.status.textContent = tr(key);
  }
  window.addEventListener("rex-language", () => {
    for (const j of jobs) {
      show(j, j.key);
      j.cancel.title = tr("取消");
      j.cancel.setAttribute("aria-label", j.cancel.title);
    }
  });
  function finish(j, key, error = false) {
    if (j.done) return;
    j.done = true;
    j.error = error;
    j.controller.abort();
    j.row.dataset.state = error
      ? "error"
      : key === "已取消"
        ? "canceled"
        : "done";
    j.cancel.hidden = j.meter.hidden = true;
    j.rate.textContent = "";
    show(j, key);
    const callback = j.callback;
    j.file = j.parts = j.callback = null;

    const history = jobs.filter((t) => t.done);
    if (history.length > 40) remove(history[0]);
    summary();
    queueMicrotask(pump);
    callback?.(key, j.path);
  }
  function enqueue(host, path, file, native, callback, expectedSize) {
    const controller = new AbortController();
    const name = path.split("/").pop();
    const row = element("div", "", list);
    row.className = "transferItem";
    row.dataset.state = "waiting";
    const direction = element("span", "", row);
    icon(direction, file ? "upload" : "download");
    const details = element("div", "", row);
    element("strong", name, details).title = path;
    const origin =
      displayHost(host) + " · " + (path.slice(0, -name.length) || "/");
    element("small", origin, details).title = origin;
    const meter = element("progress", "", details);
    meter.max = 100;
    meter.hidden = true;
    const line = element("div", "", details);
    const status = element("span", "", line),
      rate = element("span", "", line);
    rate.className = "transferRate";
    const cancel = element("button", "", row);
    cancel.title = tr("取消");
    icon(cancel, "x");
    const j = {
      controller,
      signal: controller.signal,
      host,
      base: "/api/" + host + "/",
      path,
      name,
      file,
      native,
      callback,
      row,
      meter,
      status,
      rate,
      cancel,
      expectedSize,
      received: 0,
      parts: [],
    };
    cancel.onclick = () => finish(j, "已取消");
    show(j, "等待传输");
    jobs.push(j);
    list.prepend(row);
    list.scrollTop = 0;
    expand(true);
    summary();
    pump();
    return () => {
      if (!j.done && !j.cancel.disabled) cancel.click();
    };
  }
  function pump() {
    const running = jobs.filter((j) => !j.done && j.running);
    for (const j of jobs) {
      if (running.length >= 3) break;
      if (j.done || j.running) continue;
      if (
        running.some(
          (other) =>
            other.host === j.host &&
            other.path === j.path &&
            (other.file || j.file),
        )
      )
        continue;
      running.push(j);
      j.running = true;
      j.row.dataset.state = "running";
      show(j, "连接中…");
      run(j);
    }
  }
  function progress(j, phase, n, total) {
    if (j.done) return;
    if (j.phase !== phase) {
      j.phase = phase;
      j.start = performance.now();
      show(
        j,
        {
          send: "发送中",
          receive: "读取中",
          upload: "上传中",
          download: "下载中",
        }[phase],
      );
    }
    const { meter, rate } = j;
    const speed = n / Math.max(0.001, performance.now() - j.start) / 1024;
    meter.hidden = false;
    meter.value = total ? Math.floor((n * 100) / total) : 100;
    rate.textContent =
      meter.value +
      "% · " +
      (speed >= 1024
        ? (speed / 1024).toFixed(1) + " MiB/s"
        : speed.toFixed(1) + " KiB/s");
    if (phase === "send" && n === total) {
      j.cancel.disabled = true;
      show(j, "正在提交…");
    }
  }
  function socketTransfer(j) {
    return new Promise((resolve, reject) => {
      const url = new URL(
        j.base + (j.native ? "native/write" : "files/write"),
        location.href,
      );
      url.protocol = location.protocol === "https:" ? "wss:" : "ws:";
      const ws = new WebSocket(url);
      ws.binaryType = "arraybuffer";
      j.signal.addEventListener("abort", () => ws.close(), { once: true });
      const file = j.file;
      // Count unacknowledged bytes, including the browser's socket buffer.
      // Only one reader advances sent, even when replies arrive mid-slice.
      const chunkSize = 262144;
      let sent = 0, acknowledged = null, reading = false;
      async function fillWindow() {
        if (reading) return;
        reading = true;
        try {
          while (sent < file.size && sent - acknowledged < 4 * chunkSize) {
            const chunk = await file.slice(sent, sent + chunkSize).arrayBuffer();
            if (j.done || ws.readyState !== WebSocket.OPEN) return;
            if (chunk.byteLength !== Math.min(chunkSize, file.size - sent))
              throw Error();
            ws.send(chunk);
            sent += chunk.byteLength;
          }
        } finally {
          reading = false;
        }
      }
      ws.onopen = () =>
        ws.send(
          JSON.stringify({
            action: file ? "upload" : "download",
            path: j.path,
            size: file?.size,
            progress: true,
          }),
        );
      ws.onclose = () => reject();
      ws.onmessage = async (event) => {
        if (j.done) return;
        try {
          if (typeof event.data !== "string") return append(j, event.data);
          const m = JSON.parse(event.data);
          if (m.error) throw m.error;
          if (m.done) return resolve();
          if (m.phase) {
            j.total = m.total;
            return progress(j, m.phase, m.bytes, m.total);
          }
          const expected = acknowledged === null
            ? 0 : Math.min(file.size, acknowledged + chunkSize);
          if (m.received !== expected || m.received > sent || acknowledged === file.size)
            throw Error();
          acknowledged = m.received;
          progress(j, "upload", m.received, file.size);
          if (m.received === file.size) {
            j.cancel.disabled = !j.native;
            show(j, "正在提交…");
            ws.send("commit");
            return;
          }
          await fillWindow();
        } catch (err) {
          reject(err);
        }
      };
    });
  }
  function append(j, part) {
    j.received += part.byteLength;
    if (j.received > j.total) throw Error();
    j.parts.push(part);
    progress(j, "download", j.received, j.total);
  }
  // Include completed Blob URLs until the browser has had time to start saving.
  let blobBytes = 0;
  function fitsInMemory(size) {
    const limit = (small.matches ? 16 : 64) * 1024 * 1024;
    if (!Number.isSafeInteger(size) || size < 0 || size > limit) return false;
    let used = blobBytes;
    for (const job of jobs) if (!job.done && !job.file) used += job.total || 0;
    return used + size <= limit * 2;
  }
  function handOff(j, url) {
    if (j.done) return;
    const link = document.createElement("a");
    link.href = url;
    link.download = j.name;
    link.click();
    finish(j, "已交给浏览器");
  }
  async function localDownload(j) {
    const url =
      j.base + "files/download?" + new URLSearchParams({ path: j.path });
    if (j.expectedSize != null && !fitsInMemory(j.expectedSize))
      return handOff(j, url);
    const res = await fetch(url, { signal: j.signal });
    if (!res.ok) throw res.status;
    // Preview sizes can be stale. Reserve only after checking the actual length.
    const size = Number(res.headers.get("Content-Length") ?? NaN);
    if (!fitsInMemory(size)) {
      await res.body.cancel();
      return handOff(j, url);
    }
    j.total = size;
    progress(j, "download", 0, j.total);
    const reader = res.body.getReader();
    while (true) {
      const { done, value } = await reader.read();
      if (done) return;
      append(j, value);
    }
  }
  async function run(j) {
    try {
      if (!machine(j.host)?.available) throw Error();
      if (j.native && j.file?.size > 64 * 1024 * 1024) throw 413;
      if (j.file || j.native) await socketTransfer(j);
      else await localDownload(j);
      if (j.done) return;
      if (!j.file) {
        if (j.received !== j.total) throw Error();
        const link = document.createElement("a");
        link.href = URL.createObjectURL(
          new Blob(j.parts, { type: "application/octet-stream" }),
        );
        link.download = j.name;
        link.click();
        const size = j.total;
        blobBytes += size;
        setTimeout(() => {
          URL.revokeObjectURL(link.href);
          blobBytes -= size;
        }, 60000);
      }
      finish(j, j.file ? "上传完成" : "已下载");
    } catch (code) {
      if (j.done) return;
      if (code === 401) return login();
      finish(
        j,
        {
          400: "请输入绝对路径或 ~/ 路径，不支持通配符",
          403: "路径或权限不允许",
          404: "未找到文件",
          409: "同名文件或目录已存在，未覆盖",
          413: "文件超过 64 MiB",
          507: "磁盘空间不足",
        }[code] || "操作失败，请重试",
        true,
      );
    }
  }
  return {
    enqueue,
    download(host, path, size) {
      enqueue(host, path, null, false, null, size);
    },
    get busy() {
      return jobs.some(active);
    },
    get signal() {
      return lifetime.signal;
    },
    reset() {
      lifetime.abort();
      lifetime = new AbortController();
      for (const j of jobs) {
        j.done = true;
        j.controller.abort();
        j.file = j.parts = j.callback = null;
      }
      jobs.length = 0;
      list.replaceChildren();
      summary();
    },
  };
})();

function paneTransfers(panel) {
  const find = (selector) => panel.root.querySelector(selector),
    menu = find('[data-part="paneMenu"]'),
    bar = find(".transferBar"),
    label = bar.querySelector(".transferLabel"),
    input = bar.querySelector("input"),
    submit = bar.querySelector("[type=submit]");
  let target, request, last;
  function close() {
    request?.abort();
    request = null;
    bar.hidePopover();
  }
  bar.querySelector("[type=button]").onclick = close;
  function queue(t, dir, name, file) {
    const path = dir.replace(/\/$/, "") + "/" + name;
    transfers.enqueue(
      t.host,
      path,
      file,
      machine(t.host)?.transport === "https",
      (key) => {
        if (target === t && (key === "上传完成" || key === "已下载"))
          last = { dir, name };
      },
    );
  }
  function upload() {
    const picker = document.createElement("input"),
      original = target;
    picker.type = "file";
    picker.multiple = true;
    picker.onchange = async () => {
      if (target !== original || !picker.files.length) return;
      const signal = transfers.signal;
      try {
        const dir = await terminalDirectory(original, signal);
        if (signal.aborted) return;
        for (const f of picker.files) queue(original, dir, f.name, f);
        if (target === original)
          panel.notice(tr("已加入文件传输"), "check", 1600);
      } catch {
        if (target === original)
          panel.notice(tr("无法获取当前目录"), "error", 3000);
      }
    };
    picker.click();
  }
  async function download() {
    if (bar.matches(":popover-open")) return close();
    const t = target;
    request?.abort();
    const { signal } = (request = new AbortController());
    input.value = "";
    input.disabled = submit.disabled = true;
    label.textContent = tr("连接中…");
    showPopup(bar, menu);
    try {
      const dir = await terminalDirectory(t, signal);
      if (signal.aborted || !bar.matches(":popover-open")) return;
      label.title = label.textContent = dir;
      input.disabled = submit.disabled = false;
      input.value = last?.dir === dir ? last.name : "";
      input.focus();
      input.select();
      submit.onclick = () => {
        if (
          !input.value ||
          [".", ".."].includes(input.value) ||
          /[\/\\]/.test(input.value)
        ) {
          label.textContent = tr("名称不能包含路径");
          return;
        }
        if (t !== target || signal.aborted) return;
        queue(t, dir, input.value, null);
        close();
        panel.notice(tr("已加入文件传输"), "check", 1600);
      };
    } catch {
      if (!signal.aborted) label.textContent = tr("无法获取当前目录");
    }
  }
  input.onkeydown = (e) => {
    if (e.key === "Enter" && !e.isComposing) {
      e.preventDefault();
      e.stopPropagation();
      submit.click();
    }
  };
  return {
    get busy() {
      return bar.matches(":popover-open");
    },
    bind(next) {
      if (target !== next) {
        close();
        last = null;
        target = next;
      }
    },
    upload,
    download,
  };
}
