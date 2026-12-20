# 安装与接入

[首页](../README.md) · [工作台使用](guide.md) · [测试](testing.md)

## 启动

在已经运行官方 Rex Server（API rev 31）且已安装 [mise](https://mise.jdx.dev/) 的 Linux 主机上，用运行 Rex 的账号执行以下命令。首次启动前请检查 mise.toml。

```sh
mise trust ./mise.toml
mise install
mise run setup
mise run doctor
mise run serve
```

打开 http://127.0.0.1:17832 ，使用终端输出的一次性登录码。默认只接入本机，名称来自系统主机名，socket 为 `/run/user/<uid>/rex/server.sock`。如需调整，复制 [config.example.json](../config.example.json) 为 config.json，按需添加 `local_socket`。

**仅供同一位受信任的操作者使用。** 登录后可以执行命令、删除会话、访问本机和已接入机器上相应账号可读写的文件，包括敏感配置。终端只读开关用于防误触，不限制文件权限。请勿开放公网或与其他人共享登录码。

### 配置项

Web 从启动目录读取 `config.json`，文件不存在时使用 `config.example.json`。两者不会合并。个人配置不提交到 Git，修改后由操作者重启 Web。日常添加、改名、启停、移除机器在设置页完成。

| 字段 | 何时需要 | 用途 |
| --- | --- | --- |
| `port` | 必填 | Web 在 127.0.0.1 上监听的端口，示例为 17832 |
| `origin` | 必填 | 浏览器实际访问的唯一入口，含协议和非默认端口，不带路径或末尾斜杠。反向代理的外部端口可以和 `port` 不同 |
| `https_targets` | 接入远程 Rex HTTPS 时 | 允许的远端地址或域名规则数组，省略或填 `[]` 时不允许远端 HTTPS 连接。无须列出 Web 自己的入口 |
| `ssh_targets` | 需要限制 SSH 候选时 | 省略时读取本机 SSH 配置里的明确别名，填 `[]` 时关闭所有 SSH 候选。仅列出别名不会自动连接 |
| `local_socket` | 本机 Rex 使用非默认路径时 | 默认随运行账号的 UID 推导，不需要固定用户编号 |
| `local_id` | 迁移旧版时 | 新安装默认 `local`。已使用的 ID 请保持稳定，机器记录和浏览器布局用它关联本机 |

本机显示名默认取系统主机名。已有机器记录时，直接在网页改名。`labels` 与 `initial_ssh` 保留给旧版迁移，新安装无需填写。

### 后台运行和私有访问

按实际安装目录调整 [deploy/rex-web.service](../deploy/rex-web.service) 的 WorkingDirectory 和 ExecStart，复制到 ~/.config/systemd/user/ 后执行以下命令。先停止前台实例。

```sh
systemctl --user daemon-reload
systemctl --user enable --now rex-web.service
mise run login-code
```

服务模式下同一系统用户可生成五分钟有效的一次性登录码。重启 Web 需要重新登录。停止后台服务可执行 `systemctl --user disable --now rex-web.service`。

跨设备请使用已认证的私有 HTTPS 入口，代理到本机回环端口，保留 Host、Origin 并支持 WebSocket 升级。将 config.json 的 origin 设为浏览器实际访问的完整源，含协议和非默认端口，不带路径或结尾斜杠。修改配置后重启 Web。

在「设置」右上角点「退出登录」（Sign out）可撤销当前浏览器的登录，断开共用该登录的终端和上传连接，其他设备的独立登录与 Rex 任务继续运行。退出前先保存草稿。桌面端按站点在浏览器本地保留分栏、比例、焦点和会话标识及名称。刷新优先使用本标签的布局，新标签读取最近保存的布局。登录后按只读方式重新连接，不保存输入授权。清除站点数据会移除这些偏好。手机仍使用单窗格。

登录自然到期时，留在当前页面重新认证可恢复内存中的草稿。系统会检查远端版本，保留外部修改冲突，并按只读重新连接窗格。刷新、关页或主动退出会丢失未保存内容。登录过期、退出或停用机器会中断正在上传的连接。已经提交的操作可能完成，请刷新核对。

### 登录密码

用一次性码登录后，在「设置 → 登录密码」设置 15 至 128 个可打印字符的密码。以后可在同一登录框使用密码或一次性码。修改时填写当前密码或尚未使用的一次性码。忘记密码且已退出时，需要两个不同的码，分别用于登录和改密。后台服务可用 `mise run login-code` 按需生成。

状态目录的 `password.json` 仅存盐和 scrypt 校验值。保存后其他登录和未使用的码失效，当前登录保持。60 秒内密码验证失败 5 次会暂时限制密码验证，一次性码仍可用。

### 在网页管理机器

本机 Unix、SSH 和 HTTPS 目标可以同时存在。浏览器只访问 Web 入口。连接测试中 RPC 时间为连接建立后一次 server.version 调用的耗时，不含 TLS 握手、终端首屏和程序回显。

#### 机器颜色与图标

在「设置 → 机器管理」点击机器名称左侧的图标，选择颜色和图标，预览后点「保存外观」。点「取消」或在选择区按 Esc 放弃修改。新建机器时可以展开「机器外观」自行选择，也可以使用自动分配的颜色。本机、SSH 和 HTTPS 主机都支持修改。

18 种颜色优先分配尚未使用的颜色，手动选择允许重复。已有机器按保存顺序补齐默认颜色和图标，首次保存机器配置时一并写入 `machines.json`。会话栏、终端标题栏和活动总览使用同一设置。其他设备刷新网页即可读取，无须编辑 `config.json`。

#### Rex HTTPS

1. 自行准备[官方 Rex HTTPS 入口](https://www.superlogical.com/rex/docs/linux/remote-access)，确认 Web 服务账号可访问该入口，且入口已限制访问者。可自行选用 Tailscale 等私有网络方案。Web 不负责网络注册、监听或 ACL 设置。机器已加入私网并不代表 Rex 已提供 HTTPS。
2. 在 Web 服务端的 config.json 中配置可信的 HTTPS 地址或域名范围，重启 Web 一次。之后在网页内增删范围内的主机即可。下面仅为示例，请保留原有的 port、origin 等设置。

```json
{
  "port": 17832,
  "origin": "http://127.0.0.1:17832",
  "https_targets": ["https://rex.example.com", "*.your-tailnet.ts.net"]
}
```

3. 「设置 → 机器管理 → 添加机器」选择默认的 Rex HTTPS，输入或选择允许的地址。测试通过后点「验证并添加」。添加时重新验证 TLS、Rex rev 31 握手、版本和会话列表。成功后仍需打开真实窗格验证数据流。可使用 `mise run doctor` 检查已保存的机器。
4. 只接受小写 DNS 域名和可选端口。配置中不带路径、末尾斜杠、查询或凭据。禁止跳转和明文 HTTP。按操作系统的可信 CA 校验证书与主机名。没有配置 https_targets 时默认不允许新地址。移除允许项并重启 Web 后，已保存的条目失去授权。
   - `*.your-tailnet.ts.net` 等价于 `https://*.your-tailnet.ts.net`。星号只匹配最左侧域名中的非空部分，不跨点。默认规则匹配不写端口的地址，指定端口需单独配置，如 `https://*.your-tailnet.ts.net:8443`。
   - 通配符会允许登录用户让 Web 连接匹配的所有主机，包括将来新加入的设备。只使用受信任的专属域名。若只有部分节点运行 Rex，可配置更窄的 `https://rex-*.your-tailnet.ts.net` 或列出完整地址。网页里填写具体地址，例如 `https://rex-dev.your-tailnet.ts.net`。不要将通配符用于 Web 入口 `origin`。
5. 保持「启用 SSH 浏览目录和粘贴图片」关闭即可使用终端、会话、状态推送和原生单文件上传下载。无需部署 Agent。想完全禁用 SSH 候选项时，在 config.json 设置 `"ssh_targets": []`。
6. 如需目录树、编辑和截图粘贴，在新增表单或对应 HTTPS 主机卡片勾选 SSH，选择服务端允许的别名，点击「测试 SSH」，再点「验证并添加」或「保存 SSH 设置」。测试会验证 SSH 登录、远端 /usr/bin/python3 可执行、socket 转发，并比较两边 Rex server.status 的 host_id。缺少标识或主机账号不一致时拒绝绑定。保存时重新测试。变更 SSH 配置后应重新检测，运行期间不会在每次读文件时重验主机标识。
7. HTTPS 主机默认显示原生传输。已启用 SSH 时可点击「目录树」进入文件管理，再点「原生传输」返回。取消勾选并保存即可解除绑定，终端保持 HTTPS 连接。SSH 出现故障时仍可切回原生传输。原有纯 SSH 连接依赖隧道，未自动转换。若要停用其 SSH 依赖，请先添加并验证独立 HTTPS 入口。

#### SSH

1. 在 Web 服务账号的 ~/.ssh/config 配好具体 Host 别名，先在命令行核对主机密钥，确认无需交互即可登录。目标机需要可用的 Rex Server 和 Linux Python 3 环境。
2. 在「设置 → 机器」选择别名、验证并添加。可改名、停用、重新启用或移除远程机器。本机可改名。浏览器不能提交任意 SSH 地址。转发由 Web 服务管理，无需单独启动隧道。
3. 默认从上述配置文件的 Host 行读取明确的别名。建议在 config.json 指定允许列表，例如 `"ssh_targets": ["devbox"]`。空数组关闭添加。变更后重启服务。

机器列表保存在 `~/.local/state/rex-web/machines.json`，可用 REX_WEB_STATE_DIR 更改存放目录。旧版固定主机部署如要保留历史 ID，可在私有 config.json 指定 local_id、local_socket 和 initial_ssh（机器 ID 到 SSH 别名的映射，仅在没有持久化记录时初始化）。升级后请重新检查全部主机的文件访问范围。
