"""Per-user Windows MCP registration. No subprocesses or client credentials."""
from __future__ import annotations

import ctypes
import hashlib
import json
import ntpath
import os
import re
import stat
import time
import tomllib
import uuid
from contextlib import contextmanager, nullcontext
from pathlib import Path

NAME = "bridgechat_win"
MAX_SIZE = 4 * 1024 * 1024
CODEX = "OpenAI.Codex_2p2nqsd0c76g0"
CHATGPT = "OpenAI.ChatGPT-Desktop_2p2nqsd0c76g0"
WB_ID = "BFD312E9-1019-4F57-9F44-F86246833B50"
BOM = b"\xef\xbb\xbf"


class Issue(Exception):
    """Only these fixed, credential-free messages can be displayed verbatim."""


def _packaged_gui(family):
    """Ask Windows about packages registered for *this* user. Never run a CLI alias."""
    try:
        k = ctypes.WinDLL("kernel32")
        u32, ref = ctypes.c_uint32, ctypes.byref
        count, length = u32(), u32()
        if k.GetPackagesByPackageFamily(family, ref(count), None, ref(length), None) != 122:
            return ""
        if not (0 < count.value < 512 and 0 < length.value < 1_000_000):
            return ""
        names = (ctypes.c_wchar_p * count.value)()
        buf = ctypes.create_unicode_buffer(length.value)
        if k.GetPackagesByPackageFamily(family, ref(count), names, ref(length), buf):
            return ""
        ids = set()
        for name in names[:count.value]:
            handle = ctypes.c_void_p()
            if not name or k.OpenPackageInfoByFullName(name, 0, ref(handle)):
                continue
            try:
                size, n = u32(), u32()
                if k.GetPackageApplicationIds(handle, ref(size), None, ref(n)) != 122:
                    continue
                if not (0 < size.value < 1_000_000):
                    continue
                raw = ctypes.create_string_buffer(size.value)
                if not k.GetPackageApplicationIds(handle, ref(size), raw, ref(n)):
                    # Match whole, known UTF-16 application IDs; never dereference pointers.
                    for app in ("App", "ChatGPT", "Codex", "ChatGPTDesktop"):
                        token = (family + "!" + app + "\0").encode("utf-16-le")
                        if token in raw.raw[:size.value]:
                            ids.add(app)
            finally:
                k.ClosePackageInfo(handle)
        for app in ("App", "ChatGPT", "Codex", "ChatGPTDesktop"):
            if app in ids:
                return "shell:AppsFolder\\" + family + "!" + app
    except (OSError, ValueError, AttributeError, ctypes.ArgumentError):
        pass
    return ""


def _workbuddy_path(value, field):
    """Read a launcher path, never a command line, from the known WorkBuddy keys."""
    value = value.strip()
    if field == "DisplayIcon":
        value = re.sub(r",\s*-?[0-9]+$", "", value).rstrip()
    if value.startswith('"') and value.endswith('"'):
        value = value[1:-1]
    value = os.path.expandvars(value)
    if not re.fullmatch(r'[A-Za-z]:[\\/][^:"<>|?*\x00-\x1f]+', value):
        return None
    path = Path(value)
    if field == "InstallLocation":
        path /= "WorkBuddy.exe"
    if path.is_absolute() and ".." not in path.parts and path.name.casefold() == "workbuddy.exe":
        return path
    return None


def _workbuddy_candidates():
    import winreg
    base = r"Software\Microsoft\Windows\CurrentVersion"
    entries = [(r"App Paths\WorkBuddy.exe", "")]
    for key in (WB_ID, "{" + WB_ID + "}", "{" + WB_ID + "}_is1", "{" + WB_ID + "}}_is1"):
        entries.append(("Uninstall\\" + key, "InstallLocation"))
        entries.append(("Uninstall\\" + key, "DisplayIcon"))
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
            for sub, field in entries:
                try:
                    with winreg.OpenKey(hive, base + "\\" + sub, 0, winreg.KEY_READ | view) as key:
                        value, kind = winreg.QueryValueEx(key, field)
                        if kind not in (winreg.REG_SZ, winreg.REG_EXPAND_SZ):
                            continue
                        path = _workbuddy_path(value, field)
                        if path is not None:
                            yield path
                except (OSError, ValueError):
                    continue


def _guard(path):
    if not path.is_absolute() or ".." in path.parts or str(path).startswith("\\\\"):
        raise Issue("配置路径必须是本机绝对路径，请检查客户端目录。")
    for part in (*path.parents, path):
        if part.is_symlink() or part.is_junction():
            raise Issue("检测到路径链接，已保留原文件。请在客户端手动配置。")


def _read(path):
    _guard(path)
    try:
        info = path.stat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > MAX_SIZE:
        raise Issue("配置过大、不是普通文件或有硬链接。请检查文件后重试。")
    with path.open("rb") as f:
        raw = f.read(MAX_SIZE + 1)
    if len(raw) > MAX_SIZE:
        raise Issue("配置超过 4 MB。请在客户端手动配置。")
    return raw


def _new(path, raw):
    _guard(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
    with os.fdopen(fd, "wb") as stream:
        stream.write(raw)
        stream.flush()
        os.fsync(stream.fileno())


def _save(path, raw, before):
    """Same-directory publication, including ACL preservation on existing Windows files."""
    if len(raw) > MAX_SIZE:
        raise Issue("写入后配置会超过 4 MB，已保留原文件。")
    temp = path.with_name("." + uuid.uuid4().hex + ".tmp")
    try:
        _new(temp, raw)
        if _read(path) != before:
            raise Issue("另一程序正在修改配置，请稍后重试。")
        if before is None:
            if os.name == "nt":
                os.rename(temp, path)  # Windows rename refuses an existing destination.
            else:
                os.link(temp, path)
                temp.unlink()
        elif os.name == "nt":
            k = ctypes.WinDLL("kernel32", use_last_error=True)
            if not k.ReplaceFileW(str(path), str(temp), None, 0, None, None):
                raise ctypes.WinError(ctypes.get_last_error())
        else:
            os.replace(temp, path)
        if _read(path) != raw:
            raise Issue("配置回读时发生变化。请核对客户端设置及本地备份。")
    finally:
        temp.unlink(missing_ok=True)


@contextmanager
def _lock(path):
    """Serialize startup, periodic repair, manual changes and uninstall across processes."""
    _guard(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as f:
        for _ in range(80):
            try:
                f.seek(0)
                if os.name == "nt":
                    import msvcrt
                    msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                time.sleep(0.025)
        else:
            raise Issue("另一项配置操作正在进行，请稍后重试。")
        yield  # Closing the handle releases the OS lock even on abnormal exit.


def _unique(pairs):
    d = dict(pairs)
    if len(d) != len(pairs):
        raise ValueError
    return d


def _invalid(_):
    raise ValueError


def _json_mask(text):
    """Mask JSONC comments and trailing commas, retaining character offsets."""
    tokens = re.compile(r'"(?:[^"\\]|\\.)*"|//[^\r\n]*|/\*.*?\*/', re.S)
    masked = tokens.sub(lambda m: m[0] if m[0].startswith('"') else " " * len(m[0]), text)
    # Iterate over quoted strings here as well, so that e.g. ",}" stays intact.
    def trailing(match):
        if match[0] != ",":
            return match[0]
        i = match.start() - 1
        while i >= 0 and masked[i].isspace():
            i -= 1
        return " " if i >= 0 and masked[i] not in "[{,:" else ","
    return re.sub(r'"(?:[^"\\]|\\.)*"|,(?=\s*[}\]])', trailing, masked)


def _fields(mask, opening):
    """Key -> (key start, value start, value end) in a prevalidated JSON object."""
    decode = json.JSONDecoder().raw_decode
    skip = re.compile(r"\s*").match
    pos = skip(mask, opening + 1).end()
    fields = {}
    while mask[pos] != "}":
        key, end = decode(mask, pos)
        start = skip(mask, skip(mask, end).end() + 1).end()
        _, end = decode(mask, start)
        fields[key] = pos, start, end
        pos = skip(mask, end).end()
        if mask[pos] == ",":
            pos = skip(mask, pos + 1).end()
    return fields, pos


def _json_edit(text, spec, remove):
    mask = _json_mask(text)
    root = mask.index("{")
    fields, close = _fields(mask, root)
    group = fields.get("mcpServers")
    if group:
        root = group[1]
        fields, close = _fields(mask, root)
    if not remove:
        nl = "\r\n" if "\r\n" in text else "\n"
        key, obj = (NAME, spec) if group else ("mcpServers", {NAME: spec})
        field = json.dumps(key) + ": " + json.dumps(obj, ensure_ascii=False)
        indent = "    " if group else "  "
        suffix = "," if fields else nl + indent[:-2]
        return text[:root + 1] + nl + indent + field + suffix + text[root + 1:]
    start, _, end = fields[NAME]
    keys = list(fields)
    i = keys.index(NAME)
    if i + 1 < len(keys):
        comma = mask.index(",", end, fields[keys[i + 1]][0])
    elif i:
        comma = mask.index(",", fields[keys[i - 1]][2], start)
    else:
        # Only the final trailing comma, if any, is absent from mask.
        tail = text[end:close]
        stripped = re.sub(r"//[^\r\n]*|/\*.*?\*/", lambda m: " " * len(m[0]), tail, flags=re.S)
        comma = end + stripped.index(",") if "," in stripped else None
    if comma is not None:
        text = text[:comma] + " " + text[comma + 1:]
    return text[:start] + text[end:]


def _toml_edit(text, spec, remove):
    nl = "\r\n" if "\r\n" in text else "\n"
    command, args = (json.dumps(spec[k], ensure_ascii=False) for k in ("command", "args"))
    block = f"[mcp_servers.{NAME}]{nl}command = {command}{nl}args = {args}{nl}"
    inline = f"{NAME} = {{command = {command}, args = {args}}}"
    if not remove:
        out = text + (nl if text and not text.endswith("\n") else "") + block
        try:
            tomllib.loads(out)
            return out
        except ValueError:
            # Inline tables are sealed and must be edited in place.
            match = re.search(r"""(?m)^[ \t]*(?:mcp_servers|'mcp_servers'|"mcp_servers")\s*=\s*\{""", text)
            if match:
                pos = match.end()
                comma = ", " if tomllib.loads(text)["mcp_servers"] else ""
                return text[:pos] + inline + comma + text[pos:]
    else:
        header = re.search(
            r"""(?m)^[ \t]*\[[ \t]*(?:mcp_servers|'mcp_servers'|"mcp_servers")[ \t]*\.[ \t]*"""
            r"""(?:bridgechat_win|'bridgechat_win'|"bridgechat_win")[ \t]*\]""", text)
        if header:
            # A client may have reformatted the table or its string literals.
            # Keep standalone comments at the end of this table in place.
            following = re.search(r"(?m)^[ \t]*\[", text[header.end():])
            end = header.end() + following.start() if following else len(text)
            part = text[header.start():end]
            if _same_registration(tomllib.loads(part)["mcp_servers"][NAME], spec):
                rest = "".join(line for line in part.splitlines(True)
                               if not line.strip() or line.lstrip().startswith("#"))
                return text[:header.start()] + rest + text[end:]
        if inline in text:
            return re.sub(re.escape(inline) + r"(?:, )?", "", text, count=1)
    raise Issue("Codex 配置布局已变化，请在客户端核对 bridgechat_win。原文件已保留。")


def _parse(client, text):
    if client == "workbuddy":
        doc = json.loads(_json_mask(text), object_pairs_hook=_unique, parse_constant=_invalid)
        group = "mcpServers"
    else:
        doc = tomllib.loads(text)
        group = "mcp_servers"
    if not isinstance(doc, dict) or not isinstance(doc.get(group, {}), dict):
        raise ValueError
    return doc, group


def _edit(client, text, spec, remove=False):
    doc, group = _parse(client, text)
    if remove:
        del doc[group][NAME]
    else:
        doc.setdefault(group, {})[NAME] = spec
    edit = _json_edit if client == "workbuddy" else _toml_edit
    out = edit(text, spec, remove)
    changed = _parse(client, out)[0]
    # Removing the last [mcp_servers.name] can also remove its implicit parent.
    if remove and client == "codex" and not doc[group] and group not in changed:
        del doc[group]
    if changed != doc:
        raise Issue("无法安全保留其他设置。请在客户端核对配置。")
    return out


def _hash(raw):
    return hashlib.sha256(raw).hexdigest()


def _equivalent(entry, spec):
    if not isinstance(entry, dict) or not isinstance(entry.get("command"), str):
        return False
    args = entry.get("args")
    return (ntpath.normcase(entry["command"]) == ntpath.normcase(spec["command"])
            and isinstance(args, list) and len(args) >= 3 and isinstance(args[-3], str)
            and ntpath.normcase(args[-3]) == ntpath.normcase(spec["args"][-3])
            and args[-2:] == spec["args"][-2:])


def _same_registration(entry, spec):
    if not isinstance(entry, dict):
        return False
    # A client may materialize the defaults when saving its UI. Never re-enable
    # a client-disabled entry or discard additional arguments / custom options.
    defaults = {"enabled": True, "disabled": False, "type": "stdio", "env": {}}
    return (entry.keys() >= spec.keys() and all(entry[k] == v for k, v in spec.items())
            and all(k in defaults and type(entry[k]) is type(defaults[k]) and entry[k] == defaults[k]
                    for k in entry.keys() - spec.keys()))


class Manager:
    def __init__(self, home: Path, local: Path, roaming: Path, data_dir: Path,
                 install_dir: Path, codex_home: Path | None = None, *, native=None):
        self.home, self.local, self.roaming = Path(home), Path(local), Path(roaming)
        self.data, self.install = Path(data_dir), Path(install_dir)
        self.paths = {
            "codex": (Path(codex_home) if codex_home is not None else self.home / ".codex") / "config.toml",
            "workbuddy": self.home / ".workbuddy" / "mcp.json",
        }
        self.native = os.name == "nt" if native is None else native

    def spec(self, client):
        return {"command": str(self.install / "runtime" / "python.exe"),
                "args": ["-I", "-B", "-X", "utf8", str(self.install / "app" / "bridge.py"), "mcp", client]}

    def _discover(self, client, path):
        folder = path.parent.is_dir()
        roots = [self.local / "Programs"]
        if self.native:
            roots.extend(Path(os.environ[v]) for v in ("ProgramFiles", "ProgramFiles(x86)") if os.environ.get(v))
        if client == "codex":
            if self.native:
                gui = _packaged_gui(CODEX)
                if gui:
                    return True, gui, ""
            guis = [p / d / "Codex.exe" for p in roots for d in ("Codex", "OpenAI/Codex")]
        else:
            guis = [p / d / "WorkBuddy.exe" for p in roots for d in ("WorkBuddy", "Tencent/WorkBuddy")]
            if self.native:
                guis.extend(_workbuddy_candidates())
        for gui in guis:
            if gui.is_absolute() and gui.is_file() and not gui.is_symlink():
                return True, str(gui), ""
        if client == "codex":
            if self.native and folder:
                gui = _packaged_gui(CHATGPT)
                if gui:
                    return True, gui, "发现 ChatGPT 桌面版，请切换至本机 Codex。"
            cli = [self.local / "Programs/OpenAI/Codex/bin/codex.exe", self.roaming / "npm/codex.cmd",
                   self.home / ".local/bin/codex.exe", self.local / "Microsoft/WindowsApps/codex.exe"]
            if any(p.is_file() for p in cli):
                return True, "", "已检测到命令行入口，请自行打开 Codex。"
        if folder:
            return True, "", "仅发现配置目录，请确认客户端已安装并手动打开。"
        return False, "", "未检测到客户端，请安装后打开并登录。"

    def _backup(self, client, raw):
        if raw is None:
            return ""
        path = self.data / "backups" / f"{client}-{time.time_ns()}-{uuid.uuid4().hex[:8]}.bak"
        _new(path, raw)
        if _read(path) != raw:
            raise Issue("备份核对失败，未修改配置。")
        return path.name

    def _apply(self, client, action, path, state, result):
        pause = self.data / (client + ".paused")
        if action == "disable" and not pause.exists():
            _new(pause, b"")
        result["paused"] = pause.exists()
        # One receipt belongs to exactly one configuration path. In particular,
        # switching CODEX_HOME must never orphan an earlier user's registration.
        prior = _read(state)
        receipt = json.loads(prior, object_pairs_hook=_unique) if prior is not None else {}
        path_id = _hash(os.path.normcase(str(path)).encode())
        if prior is not None and (not isinstance(receipt, dict) or receipt.get("path") != path_id):
            setting = "CODEX_HOME" if client == "codex" else "WorkBuddy 用户目录"
            raise Issue(f"配置路径与已有记录不同。请恢复原 {setting} 并撤销旧连接，再到新路径重新启用。")
        if result["paused"] and action == "auto":
            return "已暂停自动接入。"
        _guard(path)
        detected, launch, note = self._discover(client, path)
        result.update(detected=detected, launch=launch)
        if not detected and action in ("check", "auto"):
            return note
        raw = _read(path)
        text = (raw.decode("utf-8-sig") if raw is not None else ("{}" if client == "workbuddy" else ""))
        prefix = BOM if raw and raw.startswith(BOM) else b""
        doc, group = _parse(client, text)
        servers = doc.get(group, {})
        spec = self.spec(client)
        if NAME in servers and not _same_registration(servers[NAME], spec):
            raise Issue("同名连接已存在或已被修改。请在客户端核对 bridgechat_win，未覆盖原设置。")
        registered = NAME in servers
        result["registered"] = registered
        if action == "disable":
            if not registered:
                # A client may already have removed the entry or the entire file.
                # Release its receipt only after verifying the original path.
                if prior is not None:
                    state.unlink()
                return "已暂停，无需移除连接。"
            if prior is None:
                raise Issue("已暂停。此连接没有本版安装记录，请在客户端核对后自行移除。")
            restored = None
            if receipt.get("after") == _hash(raw):
                backup = receipt.get("backup")
                if isinstance(backup, str) and re.fullmatch(client + r"-\d+-[a-f0-9]{8}\.bak", backup):
                    original = _read(self.data / "backups" / backup)
                    if original is not None and receipt.get("before") == _hash(original):
                        restored = original
                elif backup == "":
                    restored = b"{}\n" if client == "workbuddy" else b""
            if restored is None:
                restored = prefix + _edit(client, text, spec, remove=True).encode()
            self._backup(client, raw)
            _save(path, restored, raw)
            state.unlink(missing_ok=True)
            result["registered"] = False
            return "已撤销本版连接并暂停自动接入。"
        if not registered:
            for name, server in servers.items():
                if name.casefold() == NAME or _equivalent(server, spec):
                    raise Issue("发现重名或等效连接。请在客户端核对，已避免重复添加。")
            if action == "check":
                return "已暂停自动接入。" if result["paused"] else note + "尚未配置。"
            if not self.install.is_absolute() or not all(p.is_file() for p in
                    (Path(spec["command"]), Path(spec["args"][4]))):
                raise Issue("本版运行文件不完整，请重新安装 BridgeChat。")
            out = prefix + _edit(client, text, spec).encode()
            receipt = {"path": path_id, "backup": self._backup(client, raw),
                       "before": _hash(raw or b""), "after": _hash(out)}
            _save(state, json.dumps(receipt).encode(), prior)
            _save(path, out, raw)
            result["registered"] = True
        if action == "enable" and result["paused"]:
            pause.unlink()
            result["paused"] = False
        if result["paused"]:
            return "已暂停，配置条目仍在。请核对客户端设置。"
        return note + ("配置已核对。" if registered else "已写入配置。") + "请在客户端确认登录及 MCP 信任，必要时重启客户端。"

    def sync(self, client, action="auto"):
        if client not in self.paths or action not in ("check", "enable", "disable", "auto"):
            raise ValueError("未知客户端或操作")
        path = self.paths[client]
        result = dict(detected=False, registered=False, paused=False, detail="", path=str(path),
                      backup="", launch="", error=False)
        try:
            state = self.data / (client + ".registration.json")
            lock = _lock(self.data / (client + ".lock")) if action != "check" else nullcontext()
            with lock:
                result["detail"] = self._apply(client, action, path, state, result)
        except Issue as e:
            result.update(error=True, detail=str(e))
        except (ValueError, RecursionError, OverflowError, IndexError):
            result.update(error=True, detail="请检查配置的 UTF-8 编码、格式和重复项，原设置已保留。")
        except OSError:
            result.update(error=True, detail="无法读写配置或备份。请检查文件占用、当前用户权限和磁盘空间后重试。")
        try:
            folder = self.data / "backups"
            _guard(folder)
            latest = max(folder.glob(client + "-*.bak"), default=None)
            if latest:
                result["backup"] = str(latest)
        except (Issue, OSError):
            pass
        return result
