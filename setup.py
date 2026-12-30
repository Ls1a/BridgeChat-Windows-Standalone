"""Per-user staged installation. No user configuration is touched by file deployment."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE / "app"))
import bridge
from platform_win import Instance

MANIFEST = "BridgeChatWin.manifest.json"


def digest(path):
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def normal(root, path):
    if not path.is_relative_to(root):
        raise RuntimeError("安装路径无效。")
    while True:
        if path.is_symlink() or path.is_junction():
            raise RuntimeError("目标目录含链接，已停止以保护原有文件。")
        if path == root:
            return
        path = path.parent


def validate_install(dest):
    """Load the deployed interpreter and run the transport probe while rollback is possible."""
    subprocess.run([str(dest / "runtime/python.exe"), "-I", "-B", "-X", "utf8",
                    str(dest / "app/setup.py"), "verify", str(dest)], cwd=dest,
                   check=True, timeout=60, creationflags=subprocess.CREATE_NO_WINDOW)


def deploy(bundle, dest, validate=None):
    normal(dest.parent, dest)
    manifest = bundle / MANIFEST
    entries = json.loads(manifest.read_bytes())
    marker = dest / MANIFEST
    normal(dest, marker)
    if dest.exists() and any(dest.iterdir()) and not marker.is_file():
        raise RuntimeError("安装目录被其他文件占用，请先保留已有文件并移走同名目录。")
    changed = []
    for name, expected in entries.items():
        components = name.split("/")
        if (components[0] not in ("runtime", "app") or not all(
                k not in ("", ".", "..") and ":" not in k and "\\" not in k for k in components)):
            raise RuntimeError("安装清单无效。")
        src, dst = bundle / name, dest / name
        normal(dest, dst)
        if digest(src) != expected:
            raise RuntimeError("安装包文件不完整，请重新取得安装包。")
        if not dst.is_file() or digest(dst) != expected:
            changed.append(name)
    if marker.is_file() and not changed and manifest.read_bytes() == marker.read_bytes():
        return 0
    changed.append(MANIFEST)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="bc-stage-", dir=dest.parent) as tmp:
        stage = Path(tmp)
        for name in changed:
            prepared = stage / "new" / name
            prepared.parent.mkdir(exist_ok=True, parents=True)
            shutil.copyfile(bundle / name, prepared)
            if digest(prepared) != digest(bundle / name):
                raise RuntimeError("复制后校验失败，请检查磁盘空间。")
        if not dest.exists():
            (stage / "new").rename(dest)
            return len(changed)
        replaced = []
        try:
            for name in changed:
                path = dest / name
                path.parent.mkdir(parents=True, exist_ok=True)
                old = stage / "old" / name
                if path.exists():
                    old.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(path, old)
                os.replace(stage / "new" / name, path)
                replaced.append((path, old))
            if validate:
                validate(dest)
        except Exception:
            for path, old in reversed(replaced):
                if old.exists():
                    os.replace(old, path)
                else:
                    path.unlink(missing_ok=True)
            raise
    return len(changed)


@contextmanager
def maintenance(data):
    lock = Instance(data)
    stop = data / "stop"
    try:
        if not lock.acquire():
            stop.touch()
            for _ in range(120):
                time.sleep(.12)
                if lock.acquire():
                    break
            else:
                raise RuntimeError("工作台仍在使用中，请先点击工作台的退出按钮。")
        yield
    finally:
        stop.unlink(missing_ok=True)
        lock.close()


def detach(manager, data):
    # Preserve explicitly disabled connections across uninstall/reinstall. While removing
    # the program use temporary pause markers to revoke already-running transports.
    for client in bridge.CLIENTS:
        receipt = data / (client + ".registration.json")
        if not receipt.is_file():
            continue
        # Leave ownership checks to Manager. It compares the normalized Windows
        # path (including drive-letter case) and the registered command.
        before = manager.sync(client, "check")
        if before.get("error"):
            raise RuntimeError("请先在客户端核对 bridgechat_win 条目后重试。\n" + before["detail"])
    for client in bridge.CLIENTS:
        receipt = data / (client + ".registration.json")
        prior = data / (client + ".paused")
        temp = data / (client + ".uninstall")
        if not prior.exists():
            temp.touch()
        if receipt.is_file():
            result = manager.sync(client, "disable")
            if result.get("error") or result["registered"]:
                raise RuntimeError("连接未能安全撤销，已保留程序和数据。\n" + result["detail"])
            receipt.unlink(missing_ok=True)
        else:
            prior.touch()


def after_install(data):
    for client in bridge.CLIENTS:
        flag = data / (client + ".uninstall")
        if flag.exists():
            (data / (client + ".paused")).unlink(missing_ok=True)
            flag.unlink()


def install_location(path):
    # Reserve only a dedicated local subfolder. Never put uninstall entries in a user-selected parent.
    import ctypes
    import re
    dest = Path(path)
    if (not dest.is_absolute() or dest.name.lower() != "bridgechatwin" or len(str(dest)) > 175
            or not re.fullmatch(r"[A-Za-z]:", dest.drive)
            or any(piece.endswith((" ", ".")) or piece.startswith(" ") or
                   re.search(r'[<>:"|?*\x00-\x1f]',piece) or os.path.isreserved(piece)
                   for piece in dest.parts[1:])
            or ctypes.windll.kernel32.GetDriveTypeW(dest.anchor) != 3):
        raise RuntimeError("请选择本机固定磁盘上的普通文件夹，路径不能过长。")
    normal(Path(dest.anchor), dest)
    return dest


def main(args):
    if os.name != "nt" or len(args) != 2:
        return 1
    update = args[0] == "update"
    previous = None
    try:
        dest = install_location(args[1])
        if args[0] == "verify" and BASE == dest:
            import desk, mcp_server, cli_agents, wb_direct
            bridge.probe(bridge.data_root().parent / "checks")
            return 0
        if update:
            normal(dest,dest / MANIFEST)
            previous = (dest / MANIFEST).read_bytes()
        if args[0] == "remove" and not (dest / MANIFEST).is_file():
            raise RuntimeError("未找到原安装记录，请用原安装包修复。")
        data = bridge.data_root()
        with maintenance(data):
            if args[0] in ("install","update"):
                # Verify the actual embedded interpreter and the app's dependencies
                # before replacing any files. Run the transport probe in a disposable room.
                import desk, connections, mcp_server, cli_agents, dependencies, wb_direct, partners, catalog, peer, fulltext, wb_login
                bridge.probe(data.parent / "checks")
                deploy(BASE, dest, validate_install if (dest / MANIFEST).is_file() else None)
                after_install(data)
            elif args[0] == "remove" and BASE == dest:
                detach(bridge.manager_for(dest), data)
                for actor in ("workbuddy","openai","deepseek"):
                    target = data / (actor + ".provider")
                    normal(data,target)
                    target.unlink(missing_ok=True)
                time.sleep(1.25)
            else:
                return 1
        return 0
    except Exception as error:
        if update:
            # Signal a safe relaunch only when every previous program file was restored.
            try:
                if previous and previous == (dest / MANIFEST).read_bytes():
                    entries=json.loads(previous)
                    if "runtime/pythonw.exe" in entries and "app/bridge.py" in entries and all(
                            digest(dest / name) == expected for name,expected in entries.items()):
                        return 3
            except Exception:
                pass
            return 2
        if args[0] == "verify":
            return 2
        msg = str(error) if type(error) is RuntimeError else (
            "文件可能正在使用或安装包不完整。请关闭本版工作台和两个客户端，检查磁盘空间后重试。"
            "\n错误类型 " + type(error).__name__)
        bridge.alert(msg)
        return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
