# 测试指南

[首页](../README.md) · [贡献指南](../CONTRIBUTING.md) · [实测记录](results.md)

## 本地检查

```sh
mise run test
mise exec -- .venv/bin/playwright install chromium --only-shell
mise run files-test
mise run appearance-test
mise run password-test
```

## 需要 Rex 的集成测试

部分命令会创建临时会话、写文件或连接远端。请使用专用测试环境。

```sh
mise run doctor
mise run tui-test  # 需要本机 Rex、vi（Vim）和 tmux，结束后删除临时会话
mise run https-test
mise run activity-test
mise run native-files-test
REX_TEST_SSH=devbox mise run machines-test
REX_TEST_SSH=devbox mise run write-test
```

要复测已配置的真实 HTTPS 主机，在 Web 主机、运行 Web 的账号下执行以下命令。将 `HOST_ID` 替换为 `mise run doctor` 输出行首的主机 ID。

```sh
mise run doctor
mise run https-live-test HOST_ID
```

`https-live-test` 仅接受已启用且在允许名单中的 HTTPS 主机。它通过官方 Rex CLI 在目标机创建临时 Python 3 会话，在 /var/tmp 创建私有目录。隔离的 Web 测试实例通过真实 HTTPS/WSS 连接，Chromium 验证回显、断线只读恢复、文件冲突和下载内容。无需 SSH。测试结束会清理临时目录并复核测试会话已退出。若网络中断导致清理失败，请核对输出中的完整 session ID。该测试不会修改线上机器配置，也不验证其他 Tailnet 设备的授权。浏览器需要 Playwright Chromium 及运行库。在缺少系统依赖的 Linux 环境可使用预备好的用户级 `~/.local/share/rex-web/playwright/lib` 和同级 fonts.conf。

https-test 需要 openssl 和官方 Rex，用临时证书和仅回环双向 TLS 转发测试真实终端，在当前机器新建并清理临时 cat 窗格。同时用 /var/tmp 临时目录验证浏览器上传下载。远端测试需同时传入 REX_TEST_SOCKET 和对应的 REX_TEST_SSH 用于准备目录并测试可选 SSH 开关。此测试不验证 Tailscale 身份策略。

activity-test 用两个 Chromium 页面观察临时会话的创建、改名、OSC 7501 上报和删除。可指定 REX_TEST_SOCKET。

native-files-test 创建临时 Rex FS 会话和 /var/tmp 下的私有临时目录，验证随机文件双向传输，结束后清理。默认测本机。测试远端时同时提供指向目标 Rex 的 REX_TEST_SOCKET 和同机的 REX_TEST_SSH 别名。SSH 用于准备与清理测试目录，传输使用 Rex 数据通道。先下载随机标记确认两者指向相同目录，再上传。网页在此协议上仅开放单文件传输。

将 devbox 换成测试用 SSH 别名。machines-test 和 write-test 会创建临时会话或文件。历史双机工作台、模型附件和性能脚本仍依赖专用测试环境，不能直接套用到新安装。旧双机探针中的 `B`、`C` 是测试代号，无需在运行配置中添加同名字段。探针默认使用本机 socket 和 `tunnel.sh` 的 `/run/user/<uid>/rex-web/c.sock`。测试别名用 `REX_TEST_SSH` 指定，无需配置 `legacy_tunnel`。
