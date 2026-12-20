# 参与开发

先按[安装说明](docs/setup.md)准备 mise 环境。请在仓库根目录运行命令。

## 从哪里开始

| 目录或文件 | 职责 |
| --- | --- |
| `server.py`、`passwords.py` | HTTP、WebSocket、登录和会话权限 |
| `machines.py`、`rexapi.py`、`session_ops.py` | 主机、Rex 控制与数据连接、会话操作 |
| `files.py`、`remote_read.py`、`native_files.py`、`attachments.py` | 文件系统、原生传输和截图 |
| `static/`、`editor.js` | 浏览器工作台与编辑器入口 |
| `tests/` | 单测、浏览器测试与集成探针 |
| `deploy/` | systemd 用户服务示例 |
| `docs/` | [架构](docs/architecture.md)、[协议笔记](docs/protocol.md)与[验证记录](docs/results.md) |

## 提交前

```sh
mise run build
mise exec -- ruff check .
mise run test
git diff --check
```

修改界面时同步英文和简体中文，检查窄屏和桌面布局。修改终端时请检查首次接入、输入、刷新后只读恢复及会话隔离。参见[测试指南](docs/testing.md)选择对应测试。只在临时会话中执行写入测试，测试结束后清理。

报告问题时请附上浏览器、Rex 版本、API revision、连接方式和最短复现步骤。用示例数据替换主机名、私有地址、用户名和终端输出。不要上传个人配置、密钥、登录码、Cookie 或状态目录。
