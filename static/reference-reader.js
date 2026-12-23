// Read only the explicitly requested source. The caller owns the returned
// preview and retains just its address and fingerprint after confirmation.
const referenceReader = (() => {
  Object.assign(messages, {
    资料来源无效: "Invalid reference source.",
    资料来源主机不可用或不支持此操作: "The source host is unavailable or does not support this operation.",
    "资料来源已变化，请重新选择": "The reference source changed. Select it again.",
    "无法读取资料，请检查连接后重试": "Could not read this reference. Check the connection and try again.",
    无权读取此资料: "You do not have permission to read this reference.",
    资料来源已移除或不可用: "The reference source was removed or is unavailable.",
    资料过大无法预览: "This reference is too large to preview.",
    "主机未返回比较起点，请升级该主机后重试": "The host did not report the Git base. Upgrade that host and try again.",
    "送审变更中没有此文件": "This file is not listed in the requested changes.",
    "送审文件列表不完整，无法核对此路径": "The change list is incomplete. Could not verify this path.",
    "请通过 HTTPS 或本机地址打开以核对资料": "Use HTTPS or localhost to verify references.",
  });

  const changed = "资料来源已变化，请重新选择";
  const unavailable = "资料来源主机不可用或不支持此操作";
  const id = /^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/;
  const limit = 128 << 10;
  class ReadError extends Error {}
  function fail(key) {
    throw new ReadError(tr(key));
  }

  function address(input, endpoint) {
    const { kind, host, path, file, base, head, session_id, block_id } = input;
    if (kind === "terminal") {
      if (typeof session_id !== "string" || typeof block_id !== "string")
        fail("资料来源无效");
      const valid = endpoint.runtime === "ade"
        ? isHostTerminal(input) && id.test(block_id)
        : session_id.startsWith("session:") && id.test(session_id.slice(8)) &&
          block_id.startsWith("block:") && id.test(block_id.slice(6));
      if (!valid) fail("资料来源无效");
      return { kind, host, session_id, block_id };
    }
    if (!endpoint.files) fail(unavailable);
    if (!validResource("preview", path)) fail("资料来源无效");
    if (["proc", "sys", "dev"].includes(path.split("/")[1])) fail("无权读取此资料");
    if (kind === "file" && path !== "/") return { kind, host, path };
    if (kind !== "diff" || typeof file !== "string" || !file ||
        file.split("/")[0] === ".git" || file.startsWith("/") ||
        !validResource("changes", (path === "/" ? "" : path) + "/" + file, base, head))
      fail("资料来源无效");
    return { kind, host, path, file, base, ...(head && { head }) };
  }

  async function get(url, signal) {
    const response = await fetch(url, { signal, cache: "no-store", redirect: "error" });
    if (response.status !== 200) throw response;
    return response;
  }

  async function screen(source, signal) {
    const response = await terminalSnapshot(source, signal);
    // Capture completeness varies by host. Even a complete capture becomes a
    // sample here. Bound long lines before decoding, at a UTF-8 boundary.
    const blob = await response.blob();
    if (blob.type !== "application/octet-stream") fail(changed);
    const bytes = new Uint8Array(await blob.slice(-limit).arrayBuffer());
    let start = 0;
    while (start < 3 && (bytes[start] & 0xc0) === 0x80) start++;
    const text = new TextDecoder("utf-8", { fatal: true }).decode(bytes.subarray(start));
    return {
      format: "screen",
      partial: true,
      text: text.trimEnd().split("\n").slice(-60).join("\n"),
    };
  }

  async function preview(source, signal, check, listed) {
    const { kind, host, path, file, base, head } = source;
    if (kind === "terminal") return screen(source, signal);
    const params = new URLSearchParams({ path });
    if (file && !listed) params.set("file", file);
    if (base) params.set("base", base);
    if (head) params.set("head", head);
    const url = "/api/" + encodeURIComponent(host) + "/files/";
    if (listed) {
      // A suggested filename is untrusted. Send only the known comparison
      // until the host confirms this exact path in that revision pair.
      if (kind !== "diff" || !head) fail("资料来源无效");
      const list = await (await get(url + "git-status?" + params, signal)).json();
      check();
      if (!resources.matchesComparison(list, source)) fail(changed);
      if (!list.items.some((item) => item.path === file))
        fail(list.truncated ? "送审文件列表不完整，无法核对此路径" : "送审变更中没有此文件");
      params.set("file", file);
    }
    const method = kind === "diff" ? "git-diff" : "preview";
    const response = await get(url + method + "?" + params, signal);
    const data = await response.json();
    check();
    if (kind === "diff") {
      if (data.repo !== true || data.root !== path || data.file !== file) fail(changed);
      if (!Object.hasOwn(data, "base")) fail("主机未返回比较起点，请升级该主机后重试");
      if (head !== data.head || !data.base || !validResource("changes", path, data.base, head) ||
          (base && base !== data.base) || typeof data.diff !== "string" ||
          typeof data.truncated !== "boolean") fail(changed);
      if (data.diff.length > 256 << 10) fail("资料过大无法预览");
      source.base = data.base;
      return { format: "diff", partial: data.truncated, text: data.diff };
    }
    if (data.image) {
      const blob = await resources.imageBlob(host, path, data, signal);
      const url = URL.createObjectURL(blob);
      try {
        const image = new Image();
        image.src = url;
        await image.decode();
        return { format: "image", partial: false, blob, size: blob.size,
          dimensions: image.naturalWidth + " × " + image.naturalHeight };
      } catch {
        fail("图片已变化或无法读取，请刷新");
      } finally {
        URL.revokeObjectURL(url);
      }
    }
    if (typeof data.text !== "string") fail("二进制或非 UTF-8 文件，无法预览");
    const size = new TextEncoder().encode(data.text).length;
    if (size > limit || !Number.isSafeInteger(data.size) ||
        data.truncated !== (data.size > limit) ||
        (!data.truncated && data.size !== size)) fail(changed);
    return { format: "text", partial: data.truncated, text: data.text, size: data.size };
  }

  async function read(input, signal = new AbortController().signal, { fingerprint = true, listed = false } = {}) {
    signal.throwIfAborted();
    if (fingerprint && !globalThis.crypto?.subtle) fail("请通过 HTTPS 或本机地址打开以核对资料");
    const endpoint = machine(input?.host);
    if (!endpoint?.available) fail(unavailable);
    const source = address(input, endpoint);
    function check() {
      signal.throwIfAborted();
      const live = machine(source.host);
      if (!live?.available) fail(unavailable);
      if (live.runtime !== endpoint.runtime || live.address !== endpoint.address ||
          live.url !== endpoint.url || live.files !== endpoint.files) fail(changed);
    }
    try {
      const body = await preview(source, signal, check, listed);
      check();
      if (!fingerprint) return { source, ...body };
      const bytes = body.blob ? await body.blob.arrayBuffer() : new TextEncoder().encode(body.text);
      const hash = await crypto.subtle.digest("SHA-256", bytes);
      check();
      const digest = Array.from(new Uint8Array(hash), (n) => n.toString(16).padStart(2, "0")).join("");
      return { source, digest, ...body };
    } catch (error) {
      signal.throwIfAborted();
      if (error instanceof ReadError) throw error;
      fail({
        401: "登录已失效",
        403: "无权读取此资料",
        404: "资料来源已移除或不可用",
        409: changed,
        410: "资料来源已移除或不可用",
        413: "资料过大无法预览",
        415: "无法预览文件",
        429: "请求较多，请稍后重试",
        501: source.kind === "terminal" ? "请升级 ADE 主机以只读方式获取终端输出。" :
          "请在执行主机上为 ADE 配置 Git 2.41 或更高版本。",
      }[error.status] || "无法读取资料，请检查连接后重试");
    }
  }
  return { read };
})();
