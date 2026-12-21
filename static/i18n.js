// The existing Chinese interface strings are the source keys. Never translate host data.
const messages = {
  "新终端的工作目录未确认，请核对后再开启输入":
    "Check the new terminal's directory before enabling input. The requested path could not be verified.",
  "已新建会话 · ": "Session created · ",
  "关闭会话…": "Close session…",
  "关闭会话 · ": "Close session · ",
  "关闭后程序会继续运行约一分钟，期间可撤销。":
    "Programs continue running for about a minute. You can undo the close during this time.",
  "已关闭视图 · ": "Closed view · ",
  "已关闭会话 · ": "Closed session · ",
  已恢复会话: "Session restored",
  "无法恢复，请刷新会话列表": "Could not restore. Refresh the session list.",
  关闭会话: "Close session",
  撤销: "Undo",
  已暂停: "Paused",
  终端通知: "Terminal notification",
  控制尺寸时同步终端主题: "Sync theme when controlling size",
  正在恢复输出: "Restoring output",
  "输出已恢复，当前只读": "Output restored in read-only mode",
  "已恢复为只读，请核对断线前的输入":
    "Reconnected read-only. Check your last input before retrying.",
  "退出码 ": "Exit code ",
  更多: "More",
  插入远程路径: "Insert remote path",
  添加本机附件: "Attach local files",
  插入到输入框: "Insert in draft",
  插入到终端: "Insert in terminal",
  筛选文件或目录: "Filter files or folders",
  路径格式: "Path format",
  相对路径: "Relative",
  绝对路径: "Absolute",
  当前目录: "This folder",
  终端详情: "Terminal details",
  监听端口: "Listening ports",
  终端输出: "Terminal output",
  复制当前屏幕: "Copy screen",
  复制历史输出: "Copy history",
  导出终端历史: "Export history",
  "已失去写入权限，草稿仍可复制":
    "Write access removed. You can still copy your draft.",
  "Rex · 只读浏览": "Rex · Read-only",
  "单文件最大 64 MiB。可切换到目录树浏览文件。":
    "64 MiB per file. Switch to the tree to browse files.",
  请先在这台机器上打开一个终端: "Open a terminal on this host first",
  "目录条目过多，请输入文件名前缀":
    "Too many entries. Filter by a name prefix.",
  "目录已变化，请重新选择或使用绝对路径":
    "Directory changed. Select again or use absolute paths.",
  "此路径包含控制字符，无法粘贴":
    "Cannot paste a path containing control characters",
  文件与终端位于不同机器: "The file and terminal are on different hosts",
  "仅支持添加文件，请先将文件夹打包": "To attach a folder, archive it first.",
  此终端无法同步主题: "Theme sync isn't available for this terminal",
  移除附件: "Remove attachment",
  移除路径: "Remove path",
  "确认时上传到目标机器的 {dir}，文件会保留在该机器上":
    "Files will upload to {dir} on the target host and stay there after use.",
  "上传未完成，未插入路径": "Upload incomplete. No paths inserted.",
  "已取消发送，已上传的文件保留在目标机器":
    "Send canceled. Uploaded files remain on the target.",
  "终端已变化，未发送": "Terminal changed. Nothing sent.",
  "上传完成，请确认后发送": "Uploaded. Confirm to send.",
  "需要支持此功能的 Rex 版本": "This Rex server does not support this feature",
  无监听端口: "No listening ports",
  部分进程不可见: "Some processes are not visible",
  目标机器上的地址: "Address on the target host",
  在浏览器中打开: "Open in browser",
  复制地址: "Copy address",
  可恢复: "Resume available",
  工作目录: "Working directory",
  终端尺寸: "Terminal size",
  本窗格控制: "This pane controls size",
  其他客户端控制: "Another client controls size",
  无人控制: "Unclaimed",
  接管尺寸: "Take control",
  交还尺寸: "Release control",
  输出超过限制: "Output exceeds the size limit",
  导出失败: "Export failed",
  没有可复制的内容: "Nothing to copy",
  快速切换: "Quick switch",
  命令面板: "Command palette",
  会话: "Sessions",
  程序: "Programs",
  前台程序: "Program",
  命令: "Commands",
  搜索范围: "Search in",
  搜索结果: "Results",
  "搜索会话、机器、标题或路径…": "Find sessions, hosts, titles or paths…",
  "搜索前台程序或应用…": "Find a program or app…",
  "搜索命令…": "Find a command…",
  没有匹配项: "No matches",
  换个关键词或搜索范围试试: "Try another search or category",
  选择: "Select",
  执行: "Run",
  查看: "View",
  关闭: "Close",
  在当前目录新建终端: "New terminal here",
  在此目录打开终端: "Open terminal here",
  在当前目录左右分屏: "Split right here",
  在当前目录上下分屏: "Split below here",
  上一个会话: "Previous session",
  重新打开关闭的视图: "Reopen closed view",
  切换明暗主题: "Toggle light and dark",
  下一个待处理: "Next waiting pane",
  后台通知: "Background notifications",
  筛选活动: "Filter activity",
  没有符合条件的活动: "No matching activity",
  等待授权: "Permission required",
  等待回答: "Question",
  等待认证: "Sign-in required",
  全部: "All",
  当前窗格: "Current pane",
  工作台: "Workspace",
  "已开启后台通知。仅在此页面处于后台时提醒。":
    "Notifications on. Only sent while this tab is in the background.",
  已关闭后台通知: "Background notifications off",
  "请在浏览器的网站设置中允许通知。":
    "Allow notifications in your browser’s site settings.",
  "当前浏览器不支持桌面通知。":
    "Desktop notifications are unavailable in this browser.",
  " 条结果": "result",
  移到顶部: "Move to top",
  上移: "Move up",
  下移: "Move down",
  回滚行数: "Scrollback lines",
  回到最新输出: "Jump to latest output",
  搜索终端: "Find in terminal",
  上一个匹配: "Previous match",
  下一个匹配: "Next match",
  关闭搜索: "Close search",
  允许的地址格式: "Allowed address patterns",
  传输任务: "Transfers",
  清除已结束记录: "Clear finished transfers",
  等待传输: "Queued",
  "连接中…": "Connecting…",
  上传完成: "Uploaded",
  已交给浏览器: "In browser downloads",
  已加入文件传输: "Added to Files · Transfers",

  上传到当前目录: "Upload to working directory",
  从当前目录下载: "Download from working directory",
  文件名: "File name",
  无法获取当前目录: "Working directory unavailable",
  未找到文件: "File not found",
  已下载: "Downloaded",
  读取中: "Receiving",
  发送中: "Sending",
  上传中: "Uploading",
  下载中: "Downloading",
  "超过 256 MiB，请从文件树下载": "Over 256 MiB. Download from the file tree.",

  光标动效: "Cursor motion",
  平滑: "Smooth",
  弹性: "Spring",
  无动效: "Off",
  连接延迟: "Connection latency",
  显示延迟: "Show latency",
  隐藏延迟: "Hide latency",
  "经服务端到目标 Rex 的控制连接往返时间，不含按键回显和绘制时间":
    "Control round trip via the web server to the target Rex server, excluding key echo and rendering",
  "Rex · 工作台": "Rex · Workspace",
  "连接到 Rex": "Connect to Rex",
  密码或一次性登录码: "Password or one-time code",
  输入密码或登录码: "Enter password or code",
  登录密码: "Login password",
  "使用 15 至 128 个字符。保存后，其他登录和未使用的登录码将失效。":
    "Use 15–128 characters. Saving signs out other sessions and invalidates unused login codes.",
  当前密码或新的登录码: "Current password or fresh one-time code",
  新密码: "New password",
  确认新密码: "Confirm new password",
  保存密码: "Save password",
  设置密码: "Set password",
  修改密码: "Change password",
  两次输入的密码不一致: "Passwords do not match",
  "请输入 15 至 128 个可打印字符，不能全为空格":
    "Use 15–128 printable characters, not all spaces",
  密码已保存: "Password saved",
  当前密码或登录码无效: "Invalid current password or code",
  "请稍后重试，或使用一次性登录码": "Try again later or use a one-time code",
  "保存失败，请重试": "Could not save. Try again.",
  进入工作台: "Open workspace",
  刷新会话: "Refresh sessions",
  新建会话: "New session",
  搜索会话: "Search sessions",
  终端: "Terminal",
  总览: "Overview",
  文件: "Files",
  设置: "Settings",
  退出登录: "Sign out",
  "退出失败，请重试": "Could not sign out. Try again.",
  "退出将放弃未保存的修改或中断文件传输，继续吗？":
    "Sign out and discard unsaved edits or interrupt file transfers?",
  切换侧栏: "Toggle sidebar",
  点击改名: "Click to rename",
  终端名称: "Terminal name",
  重新连接: "Reconnect",
  适应窗口: "Fit to window",
  复制选区: "Copy selection",
  左右分屏: "Split left and right",
  上下分屏: "Split top and bottom",
  最大化窗格: "Maximize pane",
  "关闭视图，保留会话": "Close view and keep session",
  终端工作台: "Terminal workspace",
  "选择已有窗格，或在远端启动新的 Shell":
    "Select a pane or start a new shell on a host",
  查找会话: "Find a session",
  终端按键: "Terminal keys",
  输入中文或粘贴文字: "Type or paste text",
  打开输入框: "Open text input",
  继续编辑草稿: "Continue editing draft",
  关闭并保留草稿: "Close and keep draft",
  "输入、粘贴或语音输入，按 Enter 换行":
    "Type, paste or dictate. Enter adds a new line.",
  仅插入: "Insert only",
  发送并回车: "Send with Enter",
  终端输入: "Terminal input",
  插入: "Insert",
  粘贴: "Paste",
  活动总览: "Activity overview",
  刷新: "Refresh",
  返回: "Back",
  拖动调整文件树高度: "Drag to resize the file tree",
  文件主机: "File host",
  文件路径: "File path",
  上一级目录: "Parent directory",
  回到会话目录: "Session directory",
  "输入目录或文件路径，按回车打开":
    "Enter a directory or file path and press Enter",
  "无法打开会话目录，已回到主目录":
    "Session directory unavailable. Opened home instead.",
  上传文件: "Upload file",
  新建目录: "New folder",
  "删除…": "Delete…",
  "删除文件 · ": "Delete file · ",
  "删除目录 · ": "Delete folder · ",
  永久删除: "Delete permanently",
  "已永久删除 ": "Permanently deleted ",
  "已重命名为 ": "Renamed to ",
  请先保存或关闭相关草稿: "Save or close related drafts first",
  "目标已变化，请刷新后重试": "Entry changed. Refresh and try again",
  "遇到挂载点，已停止删除，请刷新核对":
    "Stopped at a mount point. Refresh to check what was removed.",
  "无法确认删除结果，部分内容可能已删除，请核对目录":
    "Deletion could not be confirmed. Some entries may have been deleted. Check the folder.",
  "此目录及其全部内容将被永久删除，无法撤销。":
    "This folder and all its contents will be permanently deleted. This cannot be undone.",
  "此文件将被永久删除，无法撤销。":
    "This file will be permanently deleted. This cannot be undone.",
  新名称: "New name",
  刷新目录: "Refresh folder",
  收起文件: "Hide files",
  回到根目录: "Go to root",
  筛选当前目录: "Filter current folder",
  新目录名称: "Folder name",
  创建: "Create",
  取消: "Cancel",
  取消上传: "Cancel upload",
  拖动调整编辑区宽度: "Drag to resize the editor",
  文件树: "File tree",
  展开或还原编辑区: "Expand or restore editor",
  "收起编辑区，保留标签": "Hide editor and keep tabs",
  重新读取文件: "Reload file",
  查找与替换: "Find and replace",
  自动换行: "Word wrap",
  编辑: "Edit",
  "保存 Ctrl / Cmd + S": "Save (Ctrl / Cmd + S)",
  保存: "Save",
  退出编辑: "Exit editing",
  退出: "Exit",
  源码: "Source",
  预览: "Preview",
  下载磁盘上的文件: "Download file from disk",
  磁盘版本: "On disk",
  "以此版本为基准，保留草稿": "Use this version as the base and keep my draft",
  终端外观: "Preferences",
  恢复默认: "Reset defaults",
  导航位置: "Navigation",
  左侧栏: "Left sidebar",
  右侧栏: "Right sidebar",
  顶部标签: "Top tabs",
  底部标签: "Bottom tabs",
  窗格间距: "Pane spacing",
  舒适: "Comfortable",
  紧凑: "Compact",
  渲染器: "Renderer",
  "自动 · 检测硬件": "Automatic",
  外观: "Theme",
  跟随系统: "System",
  浅色: "Light",
  深色: "Dark",
  等宽字体: "Monospace font",
  字号: "Font size",
  行高: "Line height",
  桌面自动适应窗口: "Auto-fit desktop terminals",
  "❯ ~/src git status · 中文 0123456789": "❯ ~/src git status · Aa 0123456789",
  机器管理: "Hosts",
  添加机器: "Add host",
  连接方式: "Connection",
  服务地址: "Service URL",
  "请将 Rex HTTPS 地址加入服务端允许名单。打开终端后即可浏览文件，编辑文件需启用 SSH。":
    "Allow the Rex HTTPS origin on the web server. Open a terminal to browse files. Enable SSH to edit them.",
  "启用 SSH 编辑文件和粘贴图片": "Enable SSH for editing and image paste",
  "测试 SSH": "Test SSH",
  "保存 SSH 设置": "Save SSH settings",
  "正在核对主机和账号…": "Checking host and account…",
  "SSH 已验证，主机和账号一致": "SSH verified. Host and account match.",
  "SSH 与 HTTPS 的 Rex 主机或账号不匹配":
    "SSH and HTTPS point to different Rex hosts or accounts.",
  "请检查 HTTPS、SSH 别名、主机密钥和远端 Python":
    "Check HTTPS, SSH alias, host key and remote Python.",
  "请先在 Web 服务端配置受信任的 SSH 别名":
    "Configure a trusted SSH alias on the Web server first.",
  目录树: "Folders",
  原生传输: "Transfer",
  "Rex 文件传输": "Rex file transfer",
  上传到已有目录: "Upload to an existing directory",
  下载: "Download",
  下载文件路径: "File to download",
  选择文件: "Choose file",
  "请输入绝对路径或 ~/ 路径，不支持通配符":
    "Use an absolute or ~/ path without wildcards.",
  "文件超过 64 MiB": "File exceeds 64 MiB",
  "正在下载…": "Downloading…",
  已开始下载: "Download started",
  "下载失败，请检查路径和权限":
    "Download failed. Check the path and permissions.",
  "请在服务端 config.json 中设置 https_targets":
    "Configure https_targets in config.json on the Web server.",
  地址不在服务端允许名单中: "This origin is not on the server allowlist.",
  "连接失败，请检查 HTTPS 地址、证书和远端 Rex 权限":
    "Check the HTTPS origin, certificate and Rex access permissions.",
  终端与文件传输: "Terminal and file transfer",
  验证并添加: "Verify and add",
  "SSH 别名": "SSH alias",
  显示名称: "Display name",
  测试连接: "Test connection",
  添加: "Add",
  保存名称: "Save name",
  取消改名: "Cancel rename",
  请输入名称: "Enter a name",
  密码或登录码无效: "Invalid password or code",
  连接中: "Connecting",
  在线: "Online",
  暂无会话: "No sessions",
  " · 已结束": " · Ended",
  打开并启用此窗格的输入: "Open this pane with input enabled",
  管理会话: "Manage session",
  打开终端: "Open terminal",
  只读打开: "Open read-only",
  "● 离线": "● Offline",
  "未能读取机器，请刷新": "Could not load hosts. Refresh to retry.",
  "只读接回 ": "Reconnect read-only to ",
  项目文件: "Project files",
  复制: "Copy",
  全选: "Select all",
  重命名: "Rename",
  关闭输入: "Disable input",
  关闭视图: "Close view",
  同步中: "Syncing",
  此机器暂未开放截图粘贴: "Image paste is unavailable on this host",
  "图片超过 12 MiB": "Image exceeds 12 MiB",
  "正在粘贴…": "Pasting…",
  无法读取剪贴板图片: "Could not read the clipboard image",
  "剪贴板超过 8192 字符，请分段粘贴":
    "Paste in chunks of up to 8192 characters",
  "多行文本可能执行命令，确认粘贴？":
    "Pasting multiple lines can run commands. Continue?",
  "无法读取剪贴板，请使用系统粘贴": "Cannot read clipboard. Use system paste.",
  进程已退出: "Process exited",
  "进程已退出，请选择其他窗格": "Process exited. Choose another pane.",
  "点击改名 · ": "Click to rename · ",
  先在终端选择文本: "Select text in the terminal first",
  已复制: "Copied",
  浏览器不允许写剪贴板: "Clipboard access denied",
  开启输入: "Enable input",
  "输入文字试试 · 这里只回显，不执行命令":
    "Type to test echo. No commands will run.",
  "已连接，等待终端输出": "Connected. Waiting for output…",
  "只读 · ": "Read-only · ",
  可输入: "Input enabled",
  只读: "Read-only",
  只读模式: "Read-only mode",
  "当前只读，请先点击「开启输入」": "Read-only. Select Enable input to type.",
  "其他客户端正在管理尺寸，未调整": "Another client controls the terminal size",
  "将临时图片路径粘贴到 ": "Paste the temporary image path into ",
  " 的 ": " for ",
  "？不会自动发送。": "? Nothing will be sent automatically.",
  已取消: "Canceled",
  "请让 Pi 读取图片路径，手动发送":
    "Ask Pi to read the image path, then send manually",
  "请核对 ": "Check the ",
  " 附件后手动发送": " attachment before sending",
  "粘贴失败，请确认前台为 Codex、Pi 或 agy":
    "Paste failed. Bring Codex, Pi or agy to the foreground.",
  "输出积压，重新同步画面": "Output backlog. Resyncing…",
  无法解码终端: "Cannot decode terminal",
  "已断开 · 等待重连": "Disconnected · Reconnecting…",
  请重新登录: "Sign in again",
  "新建终端 · ": "New terminal · ",
  "新建失败 · ": "Could not create session · ",
  重试: "Retry",
  会话已删除: "Session deleted",
  "删除会话…": "Delete session…",
  "删除会话 · ": "Delete session · ",
  "将终止「": "All windows and programs in “",
  "」的所有窗口和程序。此操作无法撤销。":
    "” will be terminated. This cannot be undone.",
  确认删除: "Delete session",
  会话名称: "Session name",
  已移除: "Removed",
  登录已失效: "Login expired",
  请求失败: "Request failed",
  未授权: "Unauthorized",
  已停用: "Disabled",
  机器已停用或移除: "Host disabled or removed",
  "保存中…": "Saving…",
  "已移除连接，远端进程仍由 Rex 管理":
    "Connection removed. Remote processes remain managed by Rex.",
  配置已保存: "Settings saved",
  "正在验证 Rex API…": "Checking Rex API…",
  " 个会话": "session",
  暂无可添加的别名: "No aliases available",
  机器名称: "Host name",
  "固定 · ": "Built-in · ",
  已启用: "Enabled",
  别名不可用: "Alias unavailable",
  "本机 Rex": "Local Rex",
  "专用 SSH 转发": "Private SSH tunnel",
  检测: "Test",
  改名: "Rename",
  停用: "Disable",
  启用: "Enable",
  移除: "Remove",
  "移除连接 · ": "Remove host · ",
  "所有设备都会断开此连接，远端进程保留。":
    "All devices will disconnect. Remote processes will keep running.",
  确认移除: "Remove host",
  "读取配置…": "Loading settings…",
  未知: "Unknown",
  空闲: "Idle",
  进行中: "Working",
  待处理: "Blocked",
  完成: "Done",
  错误: "Error",
  "版本不兼容，需要 API 31": "Incompatible version. API 31 required.",
  暂时不可用: "Unavailable",
  " 个窗格": "pane",
  " · 连接失败": " · Connection failed",
  " · 正在读取…": " · Loading…",
  "放弃 ": "Discard unsaved changes to ",
  " 的未保存修改？": "?",
  不允许访问此路径: "Access to this path is denied",
  文件已移动或删除: "File moved or deleted",
  此目录条目过多: "Too many entries in this folder",
  "请求较多，请稍后重试": "Too many requests. Try again later.",
  "读取失败，请重试": "Could not read file. Try again.",
  "无法写入剪贴板，请检查浏览器权限":
    "Cannot write to clipboard. Check browser permissions.",
  复制路径: "Copy path",
  下载文件: "Download file",
  查找: "Find",
  编辑文件: "Edit file",
  保存文件: "Save file",
  关闭标签: "Close tab",
  "关闭 ": "Close ",
  "读取中…": "Reading…",
  "行 ": "Ln ",
  "  列 ": "  Col ",
  " 行": "line",
  "仅前 128 KiB": "First 128 KiB only",
  未保存: "Unsaved",
  编辑中: "Editing",
  可编辑: "Editable",
  " 字节": "byte",
  "超过 12 MiB，请下载查看": "Over 12 MiB. Download to view.",
  "正在加载图片…": "Loading image…",
  "图片已变化或无法读取，请刷新":
    "Image changed or unavailable. Refresh to retry.",
  " · 点击切换原图": " · Click for actual size",
  " · 二进制或非 UTF-8，请下载查看":
    " · Binary or non-UTF-8. Download to view.",
  无法预览文件: "Preview unavailable",
  请先关闭一个文件标签: "Close a file tab first",
  "超过 128 KiB，草稿已保留": "Over 128 KiB. Draft kept.",
  "保存冲突 · 文件已变化，未覆盖，草稿已保留":
    "File changed on disk. Nothing overwritten. Draft kept.",
  "正在读取磁盘版本…": "Reading disk version…",
  无法读取文本版本: "Text version unavailable",
  "磁盘文件已移动、删除或不可读": "File moved, deleted or unreadable",
  "已保存 · ": "Saved · ",
  "保存未确认，草稿已保留，请核对磁盘版本":
    "Save unconfirmed. Check disk version. Draft kept.",
  "已更新比较基准，核对后再保存": "Base updated. Review before saving.",
  "加载中…": "Loading…",
  空目录: "Empty folder",
  折叠目录: "Collapse folder",
  展开目录: "Expand folder",
  打开文件: "Open file",
  链接或特殊文件不可打开: "Links and special files cannot be opened",
  没有匹配文件: "No matches",
  "筛选当前目录 · ": "Filter folder · ",
  " 项": "item",
  名称不能包含路径: "Enter a name without a path",
  "正在准备 ": "Preparing ",
  已取消上传: "Upload canceled",
  "连接中断，请刷新核对结果": "Disconnected. Refresh to check the result.",
  "同名文件或目录已存在，未覆盖": "Name already exists. Nothing overwritten.",
  路径或权限不允许: "Invalid path or permission denied",
  磁盘空间不足: "Disk full",
  "操作失败，请重试": "Operation failed. Try again.",
  "已上传 ": "Uploaded ",
  "已创建 ": "Created ",
  "正在提交…": "Committing…",
  读取文件失败: "Could not read file",
  "拖动调整目录和编辑区宽度，双击均分":
    "Drag to resize the tree and editor. Double-click to reset.",
  "已打开 · ": "Open · ",
  " 个文件": "file",
  终端图片: "Terminal image",
  "请输入 1 至 128 个可见字符": "Enter 1–128 printable characters",
  "会话已不存在，请刷新列表": "Session no longer exists. Refresh the list.",
  "会话名称已变化，请刷新后再操作":
    "Session name changed. Refresh before retrying.",
  确认名称不匹配: "Confirmation name does not match",
  "Rex 未接受操作，请核对会话名称及状态":
    "Rex rejected the change. Check the session name and state.",
  "结果未确认，请先刷新会话列表":
    "Result unconfirmed. Refresh the session list.",
  "名称应为 1–40 个可见字符": "Enter 1–40 printable characters",
  "配置已更新，请刷新后重试": "Configuration changed. Refresh to retry.",
  "目标不在允许名单中或已达到 16 台上限":
    "Target not allowed or 16-host limit reached",
  此目标已添加: "Host already added",
  本机不支持此操作: "This action is unavailable for the local host",
  请选择有效的机器颜色和图标: "Choose a valid host color and icon",
  机器外观: "Host appearance",
  机器颜色: "Host color",
  机器图标: "Host icon",
  保存外观: "Save appearance",
  电脑: "Computer",
  服务器: "Server",
  云端: "Cloud",
  立方体: "Cube",
  代码: "Code",
  闪电: "Lightning",
  芯片: "Chip",
  石板灰: "Slate",
  紫罗兰: "Violet",
  青绿: "Teal",
  蓝色: "Blue",
  橙色: "Orange",
  玫红: "Rose",
  绿色: "Green",
  青色: "Cyan",
  粉色: "Pink",
  靛蓝: "Indigo",
  琥珀: "Amber",
  翡翠: "Emerald",
  红色: "Red",
  天蓝: "Sky",
  紫色: "Purple",
  橄榄绿: "Olive",
  棕色: "Brown",
  石墨: "Graphite",
  "SSH 别名未获授权": "SSH alias not authorized",
  请使用不同的机器名称: "Choose a different host name",
  "检测繁忙，请稍后重试": "Checks busy. Try again later.",
  请选择已授权的目标: "Choose an authorized host",
  "Rex API 不兼容，需要 rev 31": "Incompatible Rex API. Revision 31 required.",
  "连接失败，请在服务端检查 SSH、主机密钥和远端 Rex":
    "Connection failed. Check SSH, the host key and remote Rex on the server.",
  "配置保存失败，原配置未更改": "Save failed. Original settings unchanged.",
  语言: "Language",
  最近打开: "Recent",
  退格: "Backspace",
  "选择服务端已信任的 SSH 别名。文件读写使用该机器的登录账号权限。":
    "Choose a trusted SSH alias on the server. File access uses the permissions of the signed-in account on that host.",
};

const languageKey = "rexLanguage";
function tr(key) {
  return document.documentElement.lang === "en" && Object.hasOwn(messages, key)
    ? messages[key]
    : key;
}

function countLabel(count, unit) {
  const quantity = Number(count).toLocaleString(document.documentElement.lang);
  return document.documentElement.lang === "en"
    ? quantity + " " + tr(unit) + (Number(count) === 1 ? "" : "s")
    : quantity + unit;
}

// Only bind the original UI template. Cloned panes inherit the same bindings.
// Session names, file paths, document contents and terminal output are never scanned.
for (const el of document.querySelectorAll("title, #login *, main *")) {
  for (const attr of ["title", "aria-label", "placeholder"]) {
    const key = el.getAttribute(attr);
    if (key && Object.hasOwn(messages, key))
      el.setAttribute("data-msg-" + attr, key);
  }
  for (const node of el.childNodes) {
    if (node.nodeType !== Node.TEXT_NODE) continue;
    const key = node.data.trim().replace(/\s+/g, " ");
    if (Object.hasOwn(messages, key)) el.dataset.msg = key;
  }
}

// Dynamic status labels opt in. Compound labels are rendered by their owning view.
function setMessage(el, key) {
  el.dataset.msg = key;
  el.textContent = tr(key);
}
function localizeTemplate(root) {
  for (const el of root.querySelectorAll("[data-msg]")) {
    if (
      el.dataset.part === "route" &&
      el.closest("article")?.querySelector(".xterm")
    )
      continue;
    const text = [...el.childNodes].find(
      (n) => n.nodeType === Node.TEXT_NODE && n.data.trim(),
    );
    if (text) text.data = tr(el.dataset.msg);
  }
  for (const attr of ["title", "aria-label", "placeholder"]) {
    const key = "data-msg-" + attr;
    for (const el of root.querySelectorAll("[" + key + "]")) {
      el.setAttribute(attr, tr(el.getAttribute(key)));
      if (
        attr === "title" &&
        (el.dataset.icon || el.hasAttribute("aria-label"))
      )
        el.setAttribute("aria-label", el.title);
    }
  }
}

function applyLanguage(value) {
  const lang = value === "zh-CN" ? value : "en";
  document.documentElement.lang = lang;
  for (const select of document.querySelectorAll("[data-language]"))
    select.value = lang;
  localizeTemplate(document);
  document.getElementById("recent").dataset.caption = tr("最近打开");
}
applyLanguage(localStorage.getItem(languageKey));
for (const select of document.querySelectorAll("[data-language]")) {
  select.onchange = () => {
    const previous = document.documentElement.lang;
    applyLanguage(select.value);
    localStorage.setItem(languageKey, document.documentElement.lang);
    if (previous !== document.documentElement.lang)
      window.dispatchEvent(new Event("rex-language"));
  };
}
