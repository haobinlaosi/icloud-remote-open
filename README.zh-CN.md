# MCP File Card

[English](README.md) · [剪贴板协议](docs/PROTOCOL.md) · [macOS 权限技术说明](docs/MACOS_TCC_NOTES.md)

一键在本地直接打开或访达定位 AI 生成的文件，也支持在另一台 Mac 上通过 iCloud 云盘与通用剪贴板无缝远程打开或定位。

**发送端**运行 Python MCP 服务，**接收端**运行原生 Swift 后台应用。iCloud 云盘同步文件，通用剪贴板传递带动作前缀的相对路径。无需第三方库、监听端口或另建中转服务。

| 想做什么 | 在发送端操作 | 在接收端操作 |
| --- | --- | --- |
| 查看 PDF 或编辑文档 | Open Locally | Remote Open，用默认应用打开 |
| 快速找到文件，不等下载 | Reveal Locally | Remote Reveal，在访达中选中 |
| 浏览文件夹 | Open Locally | Remote Open，在访达中打开 |

后台脚本可能在 iCloud 文件尚未下载时就请求打开，也可能遇到预览的 Cocoa 257 错误或 Word 的文件授权弹窗。接收端改用签名的 AppKit 应用，等待数据就绪并复核文件身份。应用没有 Dock 图标，无需完全磁盘访问权限，也不申请访达自动化权限。

```mermaid
flowchart LR
  A["发送端 · MCP 客户端"] --> B["show_open_card"]
  B -->|本地按钮| C["发送端应用或访达"]
  B -->|远程按钮| D["通用剪贴板"]
  D --> E["接收端 · Swift 辅助应用"]
  F["iCloud 云盘"] -->|同步文件| E
  E -->|打开| G["默认应用或访达"]
  E -->|定位| H["访达选中文件"]
```

## 快速开始

1. 两台 Mac 登录同一 Apple 账户并启用 iCloud 云盘。按 [Apple 通用剪贴板说明](https://support.apple.com/en-us/102430)检查设备距离、无线局域网、蓝牙和接力。两台设备相距较远时，需要可信的远程桌面剪贴板同步功能，将纯文本传到接收端。仅启用 iCloud 云盘不能传递打开请求。
2. 接收端使用已登录的图形会话，安装带 Swift 和 macOS 15.4 或更新 SDK 的 Xcode 命令行工具。缺少工具时运行 `xcode-select --install`。两台 Mac 均使用 Python 3.9 或更新版本。
3. 在**接收端**双击 `helper/Install.command`，或在仓库根目录运行下面的第一条命令。后两条命令分别检查服务状态、实际打开临时文本文档。

```sh
python3 helper/install.py install
python3 helper/install.py status
python3 helper/install.py smoke
```

请以当前登录用户运行，无需 sudo。若系统询问，请允许访问 iCloud 云盘及剪贴板。安装时只探测样本的元数据，冒烟测试会走原生打开流程，不写入剪贴板。默认情况下，两者各自在 iCloud 根目录创建并清理一个临时文本文件。也可在任一命令后加 `--sample 'Reports/Example.pdf'`，使用已有普通文件。辅助应用会保留指定的样本。

4. 配置 MCP 前，先在**发送端**执行下列命令。把示例替换为两端都已同步的文件相对于 iCloud 根目录的实际路径。

```sh
printf '%s' 'ICLOUD_REVEAL_V1:Reports/Example.pdf' | pbcopy
```

5. 按下文注册服务。请 Agent 使用 `{"items":["Reports/Example.pdf","Reports"]}` 调用 `show_open_card`。卡片里的 **Remote 指接收端**，Locally 指运行 MCP 服务的发送端。如果客户端禁止写入剪贴板，按 **⌘C** 复制已选中的请求。纯文本客户端会显示每行一条的请求，只复制需要的一行，不带换行符。

## MCP 客户端配置

服务运行在发送端。将 `/absolute/path/to` 换成仓库所在父目录的真实绝对路径。若 Python 3 位于其他位置，也需更新命令路径。将条目合并到已有配置并重新加载客户端。[MCP Apps](https://modelcontextprotocol.io/extensions/apps/overview) 卡片渲染与剪贴板权限因客户端和版本而异，连通 stdio 后仍可能只显示文本。

### Antigravity 和 Claude Desktop

下面的 JSON 同时适用于 [Antigravity 的 MCP 配置](https://antigravity.google/docs/mcp/?tab=ide)（`~/.gemini/config/mcp_config.json`，以客户端显示的路径为准）和 [Claude Desktop 的配置](https://modelcontextprotocol.io/docs/develop/connect-local-servers)（`~/Library/Application Support/Claude/claude_desktop_config.json`）。

```json
{
  "mcpServers": {
    "icloud-remote-open": {
      "command": "/usr/bin/python3",
      "args": ["-I", "-B", "/absolute/path/to/icloud-remote-open/mcp-server/server.py"]
    }
  }
}
```

### Codex

在 [Codex MCP 配置](https://developers.openai.com/codex/mcp/) `~/.codex/config.toml` 中加入下表。

```toml
[mcp_servers.icloud-remote-open]
command = "/usr/bin/python3"
args = ["-I", "-B", "/absolute/path/to/icloud-remote-open/mcp-server/server.py"]
```

### 可选配置

| 发送端环境变量 | 含义 |
| --- | --- |
| `ICLOUD_REMOTE_OPEN_ROOT` | 默认是 `~/Library/Mobile Documents/com~apple~CloudDocs`。替代目录应与接收端的完整根目录对应，路径按此目录计算。 |
| `ICLOUD_REMOTE_OPEN_EXCLUDED` | 额外排除的目录名，用英文逗号分隔，例如 `Archive,Drafts`。 |

服务每次接收 1 至 32 个已存在的文件或文件夹，支持路径字符串或包含 `path` 字段的对象。可以传相对路径、根目录内的绝对路径，或以 `~/` 开头的路径。不合规的项目会被过滤。发送端本地按钮使用内存中的临时标识，调用系统打开工具前会重新检查目标。服务重启后需刷新旧卡片。

接收端可创建 `~/.config/icloud-remote-open/config.json`，然后重新运行 `install` 加载配置。

```json
{
  "excludedDirs": ["Archive", "Drafts"],
  "openPrefixes": ["DOC_V1:"],
  "revealPrefixes": ["LOCATE_V1:"]
}
```

两端配置互相独立，要在两端都排除目录，请分别配置。额外前缀须唯一，以大写英文字母开头，后续可含大写英文字母、数字和下划线，冒号前共 3 至 64 个字符，以英文冒号结尾。配置非法时应用会拒绝启动。自定义规则只做增补，标准前缀始终保留。

## 安全与隐私

- **剪贴板是信任边界。** 协议不验证发送方身份。任何能写入剪贴板的程序都可能触发符合规则的请求。只在需要接收的设备上启用辅助应用。MCP 客户端、剪贴板历史工具和相连设备可能看到文件名及相对路径。服务不发送文件内容。
- **只打开可信文档。** 接收端只处理 iCloud 云盘内的项目，拒绝路径穿越、软链、隐藏项、访达替身、包、可执行文件和特殊文件。普通文件须精确匹配允许的扩展名，中间目录同样检查危险后缀。详见[源码中的允许和拒绝列表](helper/iCloudRemoteOpen.swift)。合法扩展名不保证内容安全。
- **排除目录。** 两端默认排除 `node_modules`、`__pycache__` 和 `_to_delete`。目录名会先做 Unicode 规范化与大小写折叠，匹配任意层级。接收端独立校验。
- **剪贴板恢复。** 启动时不回放旧指令。辅助应用轮询变化，在内存中保留上一条文本，发现已知敏感类型会清空缓存。恢复时使用 `.currentHostOnly`，只还原纯文本，检测到并发改写时放弃处理。未标记的敏感文本无法可靠识别。相同动作和路径在 3 秒内只触发一次，打开与定位独立计时。
- **安装位置。** 应用位于 `~/Applications/iCloudRemoteOpen.app`，启动项位于 `~/Library/LaunchAgents/io.github.icloud-remote-open.helper.plist`。事件日志 `~/Library/Application Support/iCloudRemoteOpen/events.log` 只记录时间、进程号和状态码。安装失败时，安装器会尝试恢复原文件与服务状态。

## 常见问题

**如何停用或卸载？** 运行 `python3 helper/install.py disable` 可停止服务并禁止下次登录启动。重新运行 `install` 可启用。运行 `python3 helper/install.py uninstall` 会将托管文件移到 Application Support 下的恢复目录，保留配置和备份。

**为什么第二次点击没反应？** 等待 3 秒，执行 `status`，检查普通文本能否跨设备复制，再尝试在接收端直接复制同一条单行请求。只有新发生的剪贴板变化才会触发处理。

**为什么能定位却不能打开？** 定位可直接选中占位文件。打开需要等待数据落地，文件身份发生变化时也会中止。可先在访达里下载后重试。遇到 Cocoa 257、Word 授权提示或签名变化，请参阅 [macOS TCC 技术说明](docs/MACOS_TCC_NOTES.md)。系统与目标应用仍各自执行权限策略。

**必须有签名证书吗？** 不必。安装器优先使用开发者证书，没有合适证书时使用 ad-hoc 签名。源码与应用配置未变且验签通过时，直接复用已有应用，减少重复授权。

## 离线测试

```sh
python3 helper/tests/test_helper.py
python3 mcp-server/tests/test_server.py
```

接收端测试需在 macOS 上运行。测试会将 Swift 编译警告视为错误，验证签名，并使用模拟剪贴板、临时目录和模拟的 launchd 操作。实际 iCloud 同步、系统授权弹窗与目标应用需在双机环境验证。

[MIT 许可证](LICENSE)
