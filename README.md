# MCP File Card

[简体中文](README.zh-CN.md) · [Clipboard protocol](docs/PROTOCOL.md) · [macOS permissions](docs/MACOS_TCC_NOTES.md)

Open or reveal AI-generated files locally in one click — or open & reveal them seamlessly on another Mac via iCloud Drive and Universal Clipboard.

The **sender** runs a small Python MCP server. The **receiver** runs a native Swift menu-less background app. iCloud Drive syncs the files. Universal Clipboard carries a short relative path. No third-party libraries, listening port or separate relay service are required.

| When you want to… | On the sender | On the receiver |
| --- | --- | --- |
| Read a PDF or edit a document | Open Locally | Remote Open in the default app |
| Find a file without waiting for its contents | Reveal Locally | Remote Reveal in Finder |
| Browse a folder | Open Locally | Remote Open in Finder |

A bare background script can hand off a URL before an iCloud file is ready or encounter permission errors in Preview or Word. The receiver uses a signed AppKit bundle, checks file availability and revalidates identity. It has no Dock icon and requests neither Full Disk Access nor permission to automate Finder.

```mermaid
flowchart LR
  A["Sender · MCP client"] --> B["show_open_card"]
  B -->|Local| C["Sender apps / Finder"]
  B -->|Remote| D["Universal Clipboard"]
  D --> E["Receiver · Swift helper"]
  F["iCloud Drive"] -->|Synced files| E
  E -->|Open| G["Default app / Finder"]
  E -->|Reveal| H["Finder selection"]
```

## Quick start

1. Enable iCloud Drive on both Macs and use the same Apple Account. Check [Universal Clipboard requirements](https://support.apple.com/en-us/102430), including proximity, Wi-Fi, Bluetooth and Handoff. For distant Macs, use a trusted remote desktop clipboard bridge that carries plain text to the receiver. iCloud Drive alone does not transport requests.
2. On the receiver, use a graphical login and a current Xcode Command Line Tools installation with Swift and the macOS 15.4 SDK or newer. Use Python 3.9+ on both sides. Run `xcode-select --install` if the tools are missing.
3. From the repository root on the **receiver**, double-click `helper/Install.command` or run the first command below. Run the next two to check the service and open a temporary text document.

```sh
python3 helper/install.py install
python3 helper/install.py status
python3 helper/install.py smoke
```

Allow iCloud Drive and pasteboard access if prompted. Run as the logged-in user without sudo. Installation performs a metadata probe. Smoke dispatches a real open without touching the clipboard. By default each creates and cleans up its own short-lived text sample in iCloud Drive. To use an existing regular file, pass `--sample 'Reports/Example.pdf'` to either command. The helper leaves supplied samples in place.

4. With an existing file synced on both Macs, test from the **sender** before adding an MCP client. Replace the example with its actual iCloud-relative path.

```sh
printf '%s' 'ICLOUD_REVEAL_V1:Reports/Example.pdf' | pbcopy
```

5. Register the server below. Ask your agent to call `show_open_card` with `{"items":["Reports/Example.pdf","Reports"]}`. On a card, **Remote** always means the receiving Mac. If clipboard writing is blocked, press **⌘C** on the selected request. A text-only host shows one request per line. Copy exactly one line without a newline.

## MCP clients

Run the server on the sender. Replace `/absolute/path/to` with the actual parent of your checkout. Use the absolute path to Python 3 if it differs. Merge the entry into your existing configuration and reload the client. [MCP Apps](https://modelcontextprotocol.io/extensions/apps/overview) rendering and clipboard permissions vary by client and version. A stdio connection alone does not imply card support.

### Antigravity and Claude Desktop

Use the same JSON in [Antigravity's MCP configuration](https://antigravity.google/docs/mcp/?tab=ide) (`~/.gemini/config/mcp_config.json`, or the path shown by your client) or [Claude Desktop's configuration](https://modelcontextprotocol.io/docs/develop/connect-local-servers) (`~/Library/Application Support/Claude/claude_desktop_config.json`).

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

Add this table to [Codex MCP settings](https://developers.openai.com/codex/mcp/) in `~/.codex/config.toml`.

```toml
[mcp_servers.icloud-remote-open]
command = "/usr/bin/python3"
args = ["-I", "-B", "/absolute/path/to/icloud-remote-open/mcp-server/server.py"]
```

### Optional settings

| Sender environment | Meaning |
| --- | --- |
| `ICLOUD_REMOTE_OPEN_ROOT` | Defaults to `~/Library/Mobile Documents/com~apple~CloudDocs`. An override must mirror the receiver's entire root. Paths are relative to this directory. |
| `ICLOUD_REMOTE_OPEN_EXCLUDED` | Additional component names separated by commas, for example `Archive,Drafts`. |

The server accepts 1–32 existing files or directories per call, as strings or objects with a `path` field. Relative paths, absolute in-root paths and paths starting with `~/` are supported. Ineligible items are filtered. Local buttons use a short-lived in-memory handle and recheck the target before invoking the sender's system opener. Refresh old cards after restarting the server.

On the receiver, optionally create `~/.config/icloud-remote-open/config.json` and rerun `install` to reload it.

```json
{
  "excludedDirs": ["Archive", "Drafts"],
  "openPrefixes": ["DOC_V1:"],
  "revealPrefixes": ["LOCATE_V1:"]
}
```

Settings are additive and independent on each Mac. Configure both to enforce matching exclusions. Aliases are optional, unique uppercase ASCII identifiers of 3–64 characters starting with a letter, followed by a colon. Digits and underscores are allowed after the first letter. Invalid configuration stops startup. The standard prefixes always work.

## Security and privacy

- **Trust the clipboard.** Any writer can request an eligible action. There is no sender authentication. Run the helper only on the intended receiver. File names and relative paths are visible to the MCP host, clipboard history and connected devices. The server sends no file contents.
- **Trust the documents.** The receiver confines actions to iCloud Drive. It blocks traversal, symlinks, hidden items, Finder aliases, packages, executable files and special files. It checks exact extensions and rejects dangerous suffixes on intermediate folders. See the [allowlist and blocklist](helper/iCloudRemoteOpen.swift). Documents can still contain active content.
- **Keep exclusions local.** Both sides exclude `node_modules`, `__pycache__` and `_to_delete` by default. Receiver checks remain authoritative. Folder names match at any depth after normalization and case folding.
- **Clipboard behavior.** No startup replay. The helper polls for changes and remembers the last text in memory. Recognized sensitive types clear the cache. Restoration uses `.currentHostOnly`, preserves plain text only and yields to detected clipboard changes. Unmarked secrets cannot be recognized reliably. Repeats of the same action and path are suppressed for three seconds.
- **Installation.** The app lives at `~/Applications/iCloudRemoteOpen.app`. The agent is `~/Library/LaunchAgents/io.github.icloud-remote-open.helper.plist`. Event logs under `~/Library/Application Support/iCloudRemoteOpen/events.log` contain timestamps, process IDs and status codes. Failed installs attempt to restore prior files and service state.

## FAQ

**How do I stop or remove it?** Run `python3 helper/install.py disable` to stop the service across logins. Rerun `install` to enable it. `python3 helper/install.py uninstall` moves the managed files to a recovery directory under Application Support. Configuration and backups remain.

**Why does a second click do nothing?** Wait three seconds. Check `status`, verify ordinary text can cross machines, and try the same single-line request directly on the receiver. Only new clipboard changes count.

**Why does Reveal work while Open fails?** Reveal can select a placeholder. Open waits for local data and rejects identity changes. Download the file in Finder and retry. For Cocoa 257, Word prompts or signing changes, see [macOS TCC notes](docs/MACOS_TCC_NOTES.md). App and OS policies still apply.

**Do I need a signing certificate?** No. The installer prefers a developer identity and otherwise signs ad hoc. An unchanged, verified build is reused to avoid unnecessary permission churn.

## Offline tests

```sh
python3 helper/tests/test_helper.py
python3 mcp-server/tests/test_server.py
```

The helper suite runs on macOS, compiles Swift with warnings as errors and verifies the signed app. It uses fixture clipboard data, temporary directories and simulated launchd operations. Actual iCloud sync, privacy prompts and destination apps require a two-Mac check.

[MIT License](LICENSE)
