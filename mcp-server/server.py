"""iCloud Remote Open — newline-delimited MCP over stdio, standard library only."""
from collections import OrderedDict
import ctypes as c
import errno
import json
import os
from pathlib import Path
import secrets
import stat
import subprocess
import sys
import unicodedata

DEFAULT = Path.home() / "Library/Mobile Documents/com~apple~CloudDocs"
CARD = "ui://icloud-remote-open/card.html"
HTML = Path(__file__).with_name("ui") / "card.html"
MIME = "text/html;profile=mcp-app"
VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
ALLOWED = set("""pdf md markdown txt csv tsv rtf rtfd doc docx xls xlsx ppt pptx pages numbers key
jpg jpeg png webp heic tif tiff gif bmp avif mp4 mov m4v webm mkv avi aac mp3 m4a flac wav html
htm json ipynb epub""".split())
BLOCKED = set("""app pkg mpkg bundle plugin framework workflow kext prefpane saver action command tool
scpt scptd applescript shortcuts shortcut automator executable xpc appex osax component qlgenerator
mdimporter service systemextension sh zsh bash fish csh ksh run bin py pyc rb pl js jxa php lua tcl
swift dylib so exe bat cmd ps1 jar url webloc inetloc dmg iso""".split())
PACKAGES = {"pages", "key", "numbers", "rtfd", "photoslibrary", "xcodeproj", "playground"}
HANDLES = OrderedDict()


def key(name):
    return unicodedata.normalize("NFKC", name).strip().casefold()


if sys.platform == "darwin":
    # Apple's system Python lacks os.getxattr. Read only FinderInfo, without following links.
    getxattr = c.CDLL(None, use_errno=True).getxattr
    getxattr.argtypes = [c.c_char_p, c.c_char_p, c.c_void_p, c.c_size_t, c.c_uint32, c.c_int]
    getxattr.restype = c.c_ssize_t


def finder_flags(path):
    if sys.platform != "darwin":
        return 0
    data = c.create_string_buffer(32)
    size = getxattr(os.fsencode(path), b"com.apple.FinderInfo", data, len(data), 0, 1)
    if size < 0:
        code = c.get_errno()
        if code == getattr(errno, "ENOATTR", 93):
            return 0
        raise OSError(code, "Cannot inspect Finder metadata")
    return int.from_bytes(data[8:10], "big")


def resolve(raw):
    """Check original spelling before filesystem access. Never resolve a link into scope."""
    root = Path(os.environ.get("ICLOUD_REMOTE_OPEN_ROOT", DEFAULT)).expanduser()
    if not root.is_absolute() or root == Path("/") or ".." in root.parts:
        raise ValueError
    if not isinstance(raw, str):
        raise ValueError
    if raw.startswith("~/"):
        raw = str(Path.home()) + raw[1:]
    if raw.startswith("/"):
        prefix = str(root) + "/"
        if not raw.startswith(prefix):
            raise ValueError
        raw = raw[len(prefix):]
    if len(raw) > 4096 or any(unicodedata.category(c) in {"Cc", "Cf", "Cs", "Zl", "Zp"} for c in raw):
        raise ValueError
    names = unicodedata.normalize("NFC", raw).split("/")
    exclusions = {"node_modules", "__pycache__", "_to_delete"}
    exclusions.update(key(x) for x in os.getenv("ICLOUD_REMOTE_OPEN_EXCLUDED", "").split(","))
    for name in names:
        k = key(name)
        if (not k or k in exclusions or k.startswith(".") or ".." in k or
                any(c in k for c in "/\\:") or Path(k).suffix[1:] in BLOCKED):
            raise ValueError
    for folder in [*reversed(root.parents), root]:
        if not stat.S_ISDIR(folder.lstat().st_mode):
            raise ValueError
    path = root
    for index, name in enumerate(names):
        path /= name
        info = path.lstat()
        directory = stat.S_ISDIR(info.st_mode)
        ext = path.suffix[1:].lower()
        if directory:
            if ext in PACKAGES:
                raise ValueError
        elif (not stat.S_ISREG(info.st_mode) or index != len(names) - 1
              or info.st_mode & 0o111 or ext not in ALLOWED):
            raise ValueError
        # kIsAlias, kIsInvisible, and the package bit on directories.
        if getattr(info, "st_flags", 0) & 0x8000 or finder_flags(path) & (0xE000 if directory else 0xC000):
            raise ValueError
    if not os.access(path, os.R_OK):
        raise ValueError
    return path, "/".join(names), directory, info.st_dev, info.st_ino


def describe(raw):
    target = resolve(raw)
    path, rel, directory, _, _ = target
    handle = secrets.token_urlsafe(20)
    HANDLES[handle] = target
    if len(HANDLES) > 512:
        HANDLES.popitem(last=False)
    item = dict(path=rel, kind="folder" if directory else "file",
                handle=handle, openToken="ICLOUD_OPEN_V1:" + rel)
    if not directory:
        item["revealToken"] = "ICLOUD_REVEAL_V1:" + rel
    return item


def message(text, error=False):
    return {"isError": error, "content": [{"type": "text", "text": text}]}


def show_open_card(args):
    entries = args.get("items")
    if not isinstance(entries, list) or not 1 <= len(entries) <= 32:
        return message("Provide 1–32 files or folders.", True)
    items = []
    for entry in entries:
        try:
            items.append(describe(entry.get("path") if isinstance(entry, dict) else entry))
        except (ValueError, OSError):
            continue
    if not items:
        return message("No eligible iCloud items.", True)
    title = args.get("title")
    if not isinstance(title, str) or not title.strip():
        title = "iCloud Drive"
    # Text-only clients still get copyable instructions. Do not echo excluded paths.
    result = message("Copy one line on the sender to request an action.\n" +
                     "\n".join(item[k] for item in items for k in ("openToken", "revealToken") if k in item))
    result["structuredContent"] = dict(title=title[:120], items=items)
    return result


def local_action(args):
    handle, mode = args.get("handle"), args.get("mode")
    previous = HANDLES.get(handle) if isinstance(handle, str) else None
    if not previous or mode not in ("open", "reveal") or (mode == "reveal" and previous[2]):
        return message("Invalid action or expired card.", True)
    try:
        if resolve(previous[1]) != previous:
            raise ValueError
        cmd = ["/usr/bin/open"] + (["-R"] if mode == "reveal" else []) + [str(previous[0])]
        subprocess.run(cmd, check=True, timeout=15, capture_output=True)
        return message("Sent to macOS.")
    except (OSError, ValueError, subprocess.SubprocessError):
        return message("Unavailable or changed. Refresh the card.", True)


TOOLS = [
    {"name": "show_open_card", "description": "Present existing iCloud files or folders. "
     "Use relative paths or absolute paths inside the configured root.",
     "inputSchema": {"type": "object", "required": ["items"], "properties": {
         "title": {"type": "string"}, "items": {"type": "array", "minItems": 1, "maxItems": 32,
         "items": {"oneOf": [{"type": "string"}, {"type": "object", "required": ["path"],
                             "properties": {"path": {"type": "string"}}}]}}}},
     "_meta": {"ui": {"resourceUri": CARD}}},
    {"name": "open_local_path", "description": "Open or reveal a card item on the sender.",
     "inputSchema": {"type": "object", "required": ["handle", "mode"], "properties": {
         "handle": {"type": "string"}, "mode": {"type": "string", "enum": ["open", "reveal"]}}},
     "_meta": {"ui": {"visibility": ["app"]}}},
]


def handle_request(req):
    if not isinstance(req, dict):
        return {"id": None, "jsonrpc": "2.0", "error": {"code": -32600, "message": "Invalid request"}}
    if "id" not in req:
        return None
    response = {"jsonrpc": "2.0", "id": req["id"]}

    def error(code, text):
        return dict(response, error={"code": code, "message": text})

    method, params = req.get("method"), req.get("params", {})
    if not isinstance(params, dict):
        return error(-32602, "Invalid params")
    if method == "initialize":
        version = params.get("protocolVersion")
        result = dict(protocolVersion=version if version in VERSIONS else VERSIONS[0],
                      serverInfo=dict(name="icloud-remote-open", version="1.0.0"),
                      capabilities={"tools": {}, "resources": {}})
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": TOOLS}
    elif method == "tools/call":
        tool = params.get("name")
        args = params.get("arguments", {})
        if not isinstance(args, dict):
            return error(-32602, "Invalid arguments")
        if tool == "show_open_card":
            result = show_open_card(args)
        elif tool == "open_local_path":
            result = local_action(args)
        else:
            return error(-32602, "Unknown tool")
    elif method == "resources/list":
        result = {"resources": [dict(name="iCloud Remote Open", uri=CARD, mimeType=MIME)]}
    elif method == "resources/templates/list":
        result = {"resourceTemplates": []}
    elif method == "resources/read":
        if params.get("uri") != CARD:
            return error(-32002, "Unknown resource")
        result = {"contents": [dict(uri=CARD, mimeType=MIME, text=HTML.read_text(encoding="utf-8"),
                                   _meta={"ui": {"permissions": {"clipboardWrite": {}}}})]}
    else:
        return error(-32601, "Unknown method")
    return dict(response, result=result)


def main():
    for line in sys.stdin.buffer:
        try:
            req = json.loads(line)
        except (ValueError, RecursionError):
            print('{"jsonrpc":"2.0","id":null,"error":{"code":-32700,"message":"Parse error"}}', flush=True)
            continue
        try:
            response = handle_request(req)
        except Exception:
            response = dict(jsonrpc="2.0", id=req.get("id") if isinstance(req, dict) else None,
                            error=dict(code=-32603, message="Request failed"))
        if response is not None:
            print(json.dumps(response), flush=True)


if __name__ == "__main__":
    main()
