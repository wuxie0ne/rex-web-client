# Rex Web

在浏览器里打开多台机器上已有的 [Rex](https://www.superlogical.com/rex/docs/reference/api) 终端。关掉标签页，任务继续在原机器上运行。换个设备，接回同一个窗格。

[安装与接入](docs/setup.md) · [使用指南](docs/guide.md) · [架构与兼容性](docs/architecture.md) · [贡献指南](CONTRIBUTING.md) · [MIT](LICENSE)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/workspace-dark.png">
  <img src="docs/assets/workspace.png" alt="Rex Web 桌面分栏示例，左侧查看前端构建，右侧跟踪另一台机器的 API 日志">
</picture>

*实际工作台截图，主机和终端内容使用演示数据。*

- **多机分栏**　在同一页管理会话、并排查看终端。手机上从状态总览点回窗格。
- **断线重接**　重新获取画面，默认只读，不重放按键。任务能否跨服务器重启恢复由 Rex 决定。
- **文件与截图**　Rex HTTPS 支持单文件上传和下载。本机或已配置 SSH 的远端还可浏览目录、编辑文件和粘贴截图。

## 快速开始

在 Linux 上准备好 [mise](https://mise.jdx.dev/) 和正在运行的官方 Rex Server（API rev 31）。用运行 Rex 的账号进入项目目录，检查 [mise.toml](mise.toml) 后执行以下命令。

```sh
mise trust ./mise.toml
mise install
mise run setup
mise run doctor
mise run serve
```

打开 [本机工作台](http://127.0.0.1:17832)，用终端输出的一次性码登录。可在设置中添加机器、设置登录密码或切换中文。

**仅限个人私有访问。** 登录者可以执行命令和永久删除文件。跨设备使用请先配置[私有 HTTPS 入口](docs/setup.md#后台运行和私有访问)，不要直接暴露到公网。
