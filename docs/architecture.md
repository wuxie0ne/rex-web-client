# 架构与兼容性

[首页](../README.md) · [协议笔记](protocol.md) · [实测记录](results.md)

浏览器只连接 Rex Web。每个窗格绑定主机、会话和 block ID。Web 负责登录、来源校验、目标选择与转发，官方 Rex Server 持有 PTY 和会话。

| 接入方式 | 终端与状态 | 文件 |
| --- | --- | --- |
| 本机 Unix socket | Rex | 本机文件系统 |
| HTTPS / WSS | Rex | 原生单文件传输，可另绑定 SSH |
| SSH 转发 Unix socket | Rex | SSH 与远端 Python 3 |

## 选型与边界

协议依据为 [官方 API](https://www.superlogical.com/rex/docs/reference/api) 与通过两端 socket 读取的 GET /llms.txt、api describe。参考 [Rex Rune](https://github.com/shuv1337/rex-rune) 的 SSH 生命周期和 [Chompy](https://github.com/jeffarese/chompy) 的首屏边界。没有复制这些客户端代码，也没有引入 Rex SDK。

- Python + aiohttp 同时支持 Unix WebSocket 客户端和 HTTP 服务。rexapi.py 只协商 rev 31，控制与数据分离。正式链路无 CLI 抓屏。CLI 只用于对照及临时资源生命周期。
- 浏览器先接尺寸与 GHOSTSNP，通过 Ghostty 官方 WASM 解码为 VT，再按顺序向 xterm.js 写入增量字节。该快照和后续输出来自同一数据流，避免另行 format 造成同步竞态。每次连接都重新 attach、换票、重建终端。未实现 RESUME 字节续传、完整历史、主题和复杂图形保真。快照缓冲上限 32 MiB，单个 Rex WS 消息 16 MiB，首屏 VT 输出 8 MiB。超限或解码失败须单独排查。
- [Ghostty 官方 tip 发布物](https://github.com/ghostty-org/ghostty/releases/tag/tip) ghostty-vt-small.wasm 固定在 static/ghostty.wasm，发布元数据 target_commitish 为 18a63623ef8699cfe2c98e1c001935613c9d362d，SHA-256 为 1ffc6ea66cf61cc230ffd5a5454555ce6334b3c0604787f8e5b820db2f89793d，许可见 static/ghostty.LICENSE。tip 会变化，不能直接替换。升级前重验快照 ABI、协议 schema 和双机测试。
