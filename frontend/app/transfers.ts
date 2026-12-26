import { terminalNetwork } from "../terminal/network.ts";
import { fitsDownload } from "../transport/download.ts";
import { nextTransfers, uploadFile } from "../transport/upload.ts";
import { login } from "./auth.ts";
import { $, element, icon, localKey } from "./dom.ts";
import { tr } from "./i18n.ts";
import { displayHost, machine } from "./machines.ts";
import { terminalDirectory } from "./sessions.ts";
import { showPopup, small } from "./workspace.ts";

let transfers;

export function paneTransfers(panel) {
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
    if (e.key === "Enter" && localKey(e)) {
      e.preventDefault();
      e.stopPropagation();
      if (!e.repeat) submit.click();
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

export function initTransfers() {
  // Files, not terminal panes, own the lifetime of transfers in this tab.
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
  window.addEventListener("portico-language", () => {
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
  function enqueue(host, path, file, callback, expectedSize, source?) {
    const controller = new AbortController();
    const name = path.split("/").pop();
    const row = element("div", "", list);
    row.className = "transferItem";
    row.dataset.state = "waiting";
    const direction = element("span", "", row);
    icon(direction, source ? "copy" : file ? "upload" : "download");
    const details = element("div", "", row);
    element("strong", name, details).title = path;
    const origin =
      (source ? displayHost(source.host) + " → " : "") + displayHost(host) + " · " + (path.slice(0, -name.length) || "/");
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
      callback,
      row,
      meter,
      status,
      rate,
      cancel,
      source,
      expectedSize,
      done: false,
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
    for (const j of nextTransfers(jobs, constrained)) {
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
          copy: "正在跨主机复制",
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
  }
  const constrained = (host) => terminalNetwork.isConstrained(host);
  function socketTransfer(j) {
    const size = (j.source ?? j.file).size;
    return uploadFile(j, constrained, (received) => {
      progress(j, j.source ? "copy" : "upload", received, size);
      if (received === size) {
        j.cancel.disabled = true;
        show(j, "正在提交…");
      }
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
    return fitsDownload(size, small.matches, blobBytes, jobs);
  }
  function handOff(j, url) {
    if (j.done) return;
    const link = document.createElement("a");
    link.href = url;
    link.download = j.name;
    link.click();
    finish(j, "已交给浏览器");
  }
  async function downloadFile(j) {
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
      if (j.source && !machine(j.source.host)?.available) throw Error();
      if (j.file || j.source) await socketTransfer(j);
      else await downloadFile(j);
      if (j.done) return;
      if (!j.file && !j.source) {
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
      finish(j, j.source ? "跨主机复制完成" : j.file ? "上传完成" : "已下载");
    } catch (code) {
      if (j.done) return;
      if (code === 401) return login();
      finish(
        j,
        {
          unconfirmed: "连接中断，请刷新核对结果",
          400: "请输入绝对路径或 ~/ 路径，不支持通配符",
          403: "路径或权限不允许",
          404: "未找到文件",
          409: "同名文件或目录已存在，未覆盖",
          412: "源文件大小已变化，请刷新后重试",
          413: "文件超出大小限制",
          507: "磁盘空间不足",
        }[code] || "操作失败，请重试",
        true,
      );
    }
  }
  transfers = {
    enqueue,
    copy(source, host, path, callback) {
      enqueue(host, path, null, callback, source.size, source);
    },
    download(host, path, size) {
      enqueue(host, path, null, null, size);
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
}

export { transfers };
