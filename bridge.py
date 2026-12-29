"""BridgeChat Windows. Startup, per-user paths, stdio and isolated health check."""
from __future__ import annotations

import ctypes
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))  # embedded Python uses isolated ._pth
INSTALL = HERE.parent
FLAGS = ["-I", "-B", "-X", "utf8"]
CLIENTS = ("workbuddy", "codex")


def folder(csidl):
    if os.name != "nt":
        raise RuntimeError("仅可在 Windows 本机打开。")
    value = ctypes.create_unicode_buffer(32768)
    if ctypes.windll.shell32.SHGetFolderPathW(None, csidl, None, 0, value) != 0:
        raise RuntimeError("无法取得 Windows 用户目录。")
    path = Path(value.value)
    if not path.is_absolute():
        raise RuntimeError("Windows 用户目录不可用。")
    return path


def data_root():
    return folder(28) / "BridgeChatWin" / "data"


def manager_for(install):
    from connections import Manager
    alternate = os.getenv("CODEX_HOME", "").strip()
    return Manager(folder(40), folder(28), folder(26), data_root(), install,
                   codex_home=Path(alternate) if alternate else None)


def alert(text):
    if os.name == "nt":
        ctypes.windll.user32.MessageBoxW(None, text, "BridgeChat Windows", 0x10 | 0x10000)
    elif sys.stderr:
        print(text, file=sys.stderr)


def verify_registration(tmp, install):
    """Exercise native file locking, backup, replace, read-back and undo on dummy files only."""
    from connections import Manager
    user = tmp / "本机 测试"
    manager = Manager(user, user / "Local", user / "Roaming", tmp / "private", install, native=False)
    for client in CLIENTS:
        path = manager.paths[client]
        if not path.is_relative_to(tmp):
            raise RuntimeError("临时配置位置无效。")
        raw = b'{"mcpServers":{}}' if client == "workbuddy" else b'# test\r\n'
        path.parent.mkdir(parents=True)
        path.write_bytes(raw)
        for _ in range(2):
            info = manager.sync(client)
            if info["error"] or not info["registered"] or not info["backup"]:
                raise RuntimeError("本机配置写入自检未通过，请检查用户目录读写权限。")
        if len(list((tmp / "private/backups").glob(client + "-*.bak"))) != 1:
            raise RuntimeError("重复连接自检失败。")
        result = manager.sync(client, "disable")
        if result["error"] or path.read_bytes() != raw or not result["paused"]:
            raise RuntimeError("本机撤销自检失败。")


def probe(parent: Path):
    """Run both processes in a fresh disposable room. No real client settings or activity."""
    def call(i, method, **params):
        msg = dict(jsonrpc="2.0", method=method, params=params)
        if i:
            msg["id"] = i
        return json.dumps(msg).encode("ascii") + b"\n"

    def request(client, tool, **args):
        messages = (call(1, "initialize", protocolVersion="2025-06-18",
                         capabilities={}, clientInfo=dict(name="local-check", version="1"))
                    + call(None, "notifications/initialized") + call(2, "tools/list")
                    + call(3, "tools/call", name="bridgechat_status", arguments={})
                    + call(4, "tools/call", name=tool, arguments=args))
        run = subprocess.run([str(exe), *FLAGS, str(HERE / "bridge.py"), "probe", client, str(tmp)],
                             input=messages, capture_output=True, timeout=12, cwd=HERE,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), check=True)
        replies = [json.loads(line)["result"] for line in run.stdout.splitlines()]
        if (len(replies[1]["tools"]) != 10 or
                json.loads(replies[2]["content"][0]["text"])["sender_id"] != client):
            raise RuntimeError("身份检查失败")
        body = json.loads(replies[3]["content"][0]["text"])
        if not body.get("ok"):
            raise RuntimeError("读写检查失败")
        return body

    parent.mkdir(parents=True, exist_ok=True)
    exe = INSTALL / "runtime" / "python.exe" if os.name == "nt" else Path(sys.executable)
    with tempfile.TemporaryDirectory(prefix="bc-check-", dir=parent) as tmp:
        sandbox = Path(tmp)
        if os.name == "nt":
            target = INSTALL
        else:
            target = sandbox / "mock"
            for name in ("runtime/python.exe", "app/bridge.py"):
                (target / name).parent.mkdir(parents=True, exist_ok=True)
                (target / name).touch()
        verify_registration(sandbox, target)
        Path(tmp, ".diagnostics").touch()
        sample = "本机测试-" + secrets.token_hex(6)
        for client, other in (CLIENTS, CLIENTS[::-1]):
            output = request(client, "bridgechat_post", message=sample)
            entry = request(other, "bridgechat_read_room", limit=1)["recent_messages"][-1]
            if (entry["text"], entry["sender"], entry["id"]) != (sample, client, output["id"]):
                raise RuntimeError("收发检查失败")


def main(args):
    if len(args) == 3 and args[0] == "probe" and args[1] in CLIENTS:
        tmp = Path(args[2])
        if not tmp.is_absolute() or not tmp.name.startswith("bc-check-") or not (tmp / ".diagnostics").is_file():
            return 2
        from mcp_server import serve
        serve(tmp, args[1])
        return 0
    if os.name != "nt":
        return 2
    if len(args) == 2 and args[0] == "mcp" and args[1] in CLIENTS:
        from mcp_server import serve
        serve(data_root(), args[1])
        return 0
    if args != ["start"]:
        return 2
    try:
        from desk import start
        start(data_root(), lambda: manager_for(INSTALL))
    except Exception as error:
        alert((str(error) if type(error) is RuntimeError else
               "工作台启动失败。请检查本机数据目录权限和磁盘空间，关闭其他安装程序后再试。"
               "如仍失败，请重新安装。") + "\n错误类型 " + type(error).__name__)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
