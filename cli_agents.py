"""Bounded, non-interactive CLI turns, independent of MCP registration.

Detection only tests for known files. A CLI path is not proof of login or
message delivery. Only a completed structured response counts as a reply.
"""
from __future__ import annotations

from contextlib import contextmanager
import ctypes
import hashlib
import io
import json
import os
from pathlib import Path
import re
import signal
import sqlite3
import subprocess
import tempfile
import threading
import time
from urllib.parse import unquote

from room import _UNSAFE

# Explicit executables only. Never invoke a .cmd shim or use the shell.
_CLIENTS = {
    "codex": ("Codex CLI", "codex.exe", "https://developers.openai.com/codex/cli/"),
    "wbcode": ("WorkBuddy Code CLI", "codebuddy.exe", "https://www.codebuddy.cn/docs/cli/installation"),
    "antigravity": ("Antigravity CLI", "agy.exe", "https://antigravity.google/docs/getting-started/?tab=cli"),
    "grokbuild": ("Grok Build", "grok.exe", "https://github.com/xai-org/grok-build"),
}
_NPM = {"codex": "@openai/codex/bin/codex.js", "wbcode": "@tencent-ai/codebuddy-code/bin/codebuddy"}


def _package_roots():
    """Query the current user's MSIX packages, without walking WindowsApps."""
    try:
        k = ctypes.WinDLL("kernel32")
        u32, ref = ctypes.c_uint32, ctypes.byref
        for family in ("OpenAI.Codex_2p2nqsd0c76g0", "OpenAI.ChatGPT-Desktop_2p2nqsd0c76g0"):
            count, length = u32(), u32()
            if k.GetPackagesByPackageFamily(family, ref(count), None, ref(length), None) != 122:
                continue
            if not (0 < count.value < 512 and 0 < length.value < 1_000_000):
                continue
            names = (ctypes.c_wchar_p * count.value)()
            buf = ctypes.create_unicode_buffer(length.value)
            if k.GetPackagesByPackageFamily(family, ref(count), names, ref(length), buf):
                continue
            for name in names[:count.value]:
                size = u32()
                if not name or k.GetPackagePathByFullName(name, ref(size), None) != 122:
                    continue
                if not 0 < size.value <= 32768:
                    continue
                path = ctypes.create_unicode_buffer(size.value)
                if not k.GetPackagePathByFullName(name, ref(size), path):
                    yield Path(path.value)
    except (AttributeError, OSError):
        return


def _local(path):
    return path.is_absolute() and not str(path).startswith(("\\\\", "//")) and ".." not in path.parts


def _file(path):
    try:
        return _local(path) and path.is_file() and not path.is_symlink() and path.stat().st_size > 0
    except OSError:
        return False


def _git_bash():
    """Use an existing Git for Windows installation without inheriting the host PATH."""
    explicit = Path(os.environ.get("CODEBUDDY_CODE_GIT_BASH_PATH", ""))
    if explicit.name.lower() == "bash.exe" and _file(explicit):
        return explicit
    for entry in os.get_exec_path():
        folder = Path(entry.strip('"'))
        if folder.name.lower() not in ("cmd", "bin") or not _file(folder / "git.exe"):
            continue
        candidate = folder.parent / "bin" / "bash.exe"
        if _file(candidate):
            return candidate


class CliAgents:
    def __init__(self, home: Path, local: Path, roaming: Path, data_dir: Path, *, native: bool = True):
        self.home, self.local, self.roaming, self.root = map(Path, (home, local, roaming, data_dir))
        self.native = native
        self.tools = self.root / "tools"
        self._session_lock = threading.Lock()
        self._busy = set()
        self._consoles = {}
        self._catalog = None

    def _paths(self, actor):
        name = _CLIENTS[actor][1]
        folder = self.tools / actor
        yield folder / "bin" / name
        yield folder / name
        extra = []
        if self.native:
            for path in os.get_exec_path():
                candidate = Path(path.strip('"'))
                if _local(candidate):
                    extra.append(candidate)
        program_files = []
        if self.native:
            for key in ("ProgramFiles", "ProgramFiles(x86)"):
                base = Path(os.environ.get(key, ""))
                if _local(base):
                    program_files.append(base)
        yield self.home / ".local/bin" / name
        if actor == "codex":
            yield self.home / ".codex/bin" / name
            for base in (self.local / "Programs", *program_files):
                for relative in ("OpenAI/Codex/bin", "OpenAI/Codex/resources", "Codex/bin",
                                 "Codex/resources", "Codex/resources/bin"):
                    yield base / relative / name
            if self.native:
                for base in _package_roots():
                    yield base / "app/resources" / name
                    yield base / "app/resources/bin" / name
        elif actor == "wbcode":
            yield self.local / "codebuddy/bin" / name
        elif actor == "antigravity":
            yield self.local / "agy/bin" / name
            yield self.home / ".antigravity/bin" / name
        else:
            yield self.home / ".grok/bin" / name
            yield self.local / "grok/bin" / name
        for directory in extra:
            # Windows filenames are case insensitive. A desktop Codex.exe
            # at the root of its Electron installation is NOT the CLI.
            if actor == "codex" and (directory / "resources").is_dir():
                continue
            yield directory / name
        if actor not in _NPM:
            return
        prefixes = [folder, self.tools, self.roaming / "npm", *(b / "nodejs" for b in program_files), *extra]
        for prefix in dict.fromkeys(prefixes):
            modules = prefix / "node_modules"
            if actor == "codex":
                for base in (modules, modules / "@openai/codex/node_modules"):
                    for package in ("@openai/codex-win32-x64", "@openai/codex"):
                        yield base / package / "bin" / name
                        yield base / package / "vendor/x86_64-pc-windows-msvc/codex" / name
            js = modules / _NPM[actor]
            if _file(js):
                for directory in (prefix, self.tools / "node", *prefixes):
                    node = directory / "node.exe"
                    if _file(node):
                        yield (node, js)
                        return

    def _resolve(self, actor):
        if not isinstance(actor, str) or actor not in _CLIENTS:
            raise RuntimeError("请选择已支持的命令行助手。")
        if self.native and os.name != "nt":
            return []
        try:
            for path in self._paths(actor):
                if isinstance(path, tuple):
                    return list(map(str, path))
                if _file(path):
                    return [str(path)]
        except OSError:
            pass
        return []

    def inspect(self, actor):
        ready = bool(self._resolve(actor))
        name, _, url = _CLIENTS[actor]
        detail = (f"已检测到 {name}。请使用自己的账号登录，首次收发后可确认可用性。"
                  if ready else f"未检测到 {name}。请安装后重新检测，并由本人登录。")
        return dict(available=ready, detail=detail, url=url, can_login=ready and self.native)

    def _env(self, actor, exe):
        env = {}
        if self.native:
            for key in ("SystemRoot", "SystemDrive", "WINDIR", "COMSPEC", "PATHEXT",
                        "ProgramFiles", "ProgramFiles(x86)", "ProgramW6432", "ProgramData",
                        "USERNAME", "USERDOMAIN", "HOMEDRIVE", "HOMEPATH", "TEMP", "TMP",
                        "PROCESSOR_ARCHITECTURE", "NUMBER_OF_PROCESSORS"):
                if key in os.environ:
                    env[key] = os.environ[key]
            if actor == "codex" and _local(Path(os.environ.get("CODEX_HOME", ""))):
                env["CODEX_HOME"] = os.environ["CODEX_HOME"]
            system = Path(os.environ["SystemRoot"])
            env["PATH"] = os.pathsep.join(map(str, [system / "System32", system, Path(exe).parent]))
        env.update(HOME=str(self.home), USERPROFILE=str(self.home), APPDATA=str(self.roaming),
                   LOCALAPPDATA=str(self.local), BRIDGECHAT_SUBTURN="1", NO_COLOR="1")
        if actor == "wbcode":
            if self.native and (bash := _git_bash()):
                env["CODEBUDDY_CODE_GIT_BASH_PATH"] = str(bash)
            env["CODEBUDDY_CODE_DISABLE_BACKGROUND_TASKS"] = "1"
            env["CODEBUDDY_AGENT_HOME_ENABLED"] = "0"
        return env

    def _command(self, actor):
        if os.environ.get("BRIDGECHAT_SUBTURN") == "1":
            raise RuntimeError("本轮禁止再次派单。")
        cmd = self._resolve(actor)
        if not cmd:
            raise RuntimeError(self.inspect(actor)["detail"])
        return cmd

    def login_status(self, cancel: threading.Event) -> bool | None:
        """Explicit Codex credential-presence check. Never expose CLI diagnostics."""
        if cancel.is_set():
            return None
        try:
            cmd = self._command("codex")
            env = self._env("codex", cmd[0])
            temp = self.root / "runs"
            temp.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(prefix="status-", dir=temp) as folder:
                code, out, err = _execute(cmd + ["login", "status"], folder, env, b"", cancel, 6)
            if cancel.is_set():
                return None
            if code == 0:
                return True
            # Exit 1 also covers configuration errors and unreadable credentials.
            if code == 1 and (err.strip() or out.strip()).lower() == b"not logged in":
                return False
        except (OSError, RuntimeError, ValueError, KeyError, subprocess.SubprocessError):
            pass
        return None

    def codex_models(self, cancel=None):
        """Ask this installation's app-server. Never open a thread or request a turn."""
        cancel = cancel if cancel is not None else threading.Event()
        self._catalog = None
        cmd = self._command("codex")
        try:
            env = self._env("codex", cmd[0])
            temp = self.root / "runs"
            temp.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(prefix="models-", dir=temp) as folder:
                code, out, _ = _execute(cmd + ["app-server", "--stdio"], folder, env, b"", cancel, 12,
                                        exchange=_model_list)
            if code or not out:
                raise ValueError()
            models = _parse_models(json.loads(out))
            if not models:
                raise ValueError()
            self._catalog = (time.monotonic() + 300, tuple(cmd),
                             {m["model"]: frozenset(m["efforts"]) for m in models})
            return models
        except (OSError, ValueError, TypeError, KeyError, RecursionError, subprocess.SubprocessError):
            raise RuntimeError("无法读取 Codex 可选模型，请确认工具已安装、账号已登录后刷新。") from None

    def _check_model(self, actor, cmd, model, effort, cancel):
        if not isinstance(model, str) or not isinstance(effort, str):
            raise RuntimeError("模型或思考程度格式无效。")
        if not model and not effort:
            return
        if actor != "codex" or not model:
            raise RuntimeError("请先选择 Codex 模型。")
        catalog = self._catalog
        if not catalog or time.monotonic() >= catalog[0] or tuple(cmd) != catalog[1]:
            self.codex_models(cancel)
            catalog = self._catalog
        if (not catalog or tuple(cmd) != catalog[1] or model not in catalog[2]
                or (effort and effort not in catalog[2][model])):
            raise RuntimeError("该 Codex 模型或思考程度当前不可用，请刷新列表重新选择。")

    def login(self, actor):
        """Only called by an explicit login button. Never collect login responses."""
        cmd = self._command(actor)
        if not self.native or os.name != "nt":
            raise RuntimeError("仅可在 Windows 上由本人登录。")
        if actor != "wbcode":
            cmd.append("login")
        try:
            directory = self.root / "login" / actor
            directory.mkdir(parents=True, exist_ok=True)
            subprocess.Popen(cmd, cwd=directory, env=self._env(actor, cmd[0]),
                             creationflags=subprocess.CREATE_NEW_CONSOLE, close_fds=True)
        except (OSError, ValueError, KeyError):
            raise RuntimeError("无法打开登录窗口，请通过官方命令行工具自行登录。") from None
        return "已打开登录窗口。请本人确认账号与授权，登录完成后关闭窗口，再回来发消息。"

    def run(self, actor, prompt: str, cancel: threading.Event, timeout: float = 180, *, model="", effort="") -> str:
        """Original single-turn path remains disposable, including when called by previews."""
        _validate_prompt(prompt, cancel)
        cmd = self._command(actor)
        try:
            temp = self.root / "runs"
            temp.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(prefix="turn-", dir=temp) as directory:
                return self._exchange(actor, cmd, prompt, cancel, timeout, Path(directory), None,
                                      model=model, effort=effort)[0]
        except (OSError, ValueError, KeyError, subprocess.SubprocessError):
            raise RuntimeError("无法安全启动或清理命令行助手，请确认已安装最新版且本地目录可写。") from None

    def _exchange(self, actor, cmd, prompt, cancel, timeout, directory, session_id, *, model="", effort=""):
        self._check_model(actor, cmd, model, effort, cancel)
        env = self._env(actor, cmd[0])
        args, payload = _request(actor, prompt, directory, session_id=session_id, model=model, effort=effort)
        code, out, err = _execute(cmd + args, directory, env, payload, cancel, timeout)
        if code:
            # Never imply a safe retry if a Codex resume emitted any protocol output.
            if (actor == "codex" and session_id and not out and
                    re.search(rb"\bthread-store conflict:[^\r\n]{0,1024}\balready has an active writer\b", err, re.I)):
                raise RuntimeError("Codex 原对话正被占用，这一步尚未开始。请等当前操作结束，关闭占用该对话的窗口，"
                                   "再到「任务记录」点「重试」。未自动切换会话或重发。")
            if session_id and re.search(rb"(session|thread|conversation).{0,40}(not found|does not exist|missing)"
                                        rb"|no (saved )?(session|conversation|thread)", (err + out)[:32768], re.I):
                raise RuntimeError("原对话未找到，请确认账号与本机历史，或选择新建对话。未自动改用其他会话。")
            raise _failure(actor, err, out)
        try:
            reply = _read_result(actor, out)
            returned = _response_id(actor, out, session_id) if session_id is not None else ""
        except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
            raise _failure(actor, err, out) from None
        if not isinstance(reply, str) or not reply.strip():
            raise _failure(actor, err, out)
        if len(reply) > 64000 or _unsafe(reply):
            raise RuntimeError("回复过长、含隐藏字符或疑似凭据，已拦截。请改为简短的纯文字回复。")
        return reply.strip(), returned

    @contextmanager
    def _session(self, actor, scope, session_id):
        """Only ID hashes are recorded here. The host owns the actual IDs and conversation mapping."""
        if (actor not in ("codex", "wbcode") or not isinstance(scope, str)
                or not re.fullmatch(r"[0-9a-f]{32}", scope) or not isinstance(session_id, str)
                or (session_id and not _is_id(session_id))):
            raise RuntimeError("助手、频道或会话编号无效。")
        if os.environ.get("BRIDGECHAT_SUBTURN") == "1":
            raise RuntimeError("本轮禁止再次派单。")
        key = (actor, scope)
        with self._session_lock:
            console = self._consoles.get(key)
            if console and console.poll() is None:
                raise RuntimeError("此对话正在 WorkBuddy Code CLI 窗口中使用，请先退出该窗口。")
            self._consoles.pop(key, None)
            if key in self._busy:
                raise RuntimeError("此对话正在处理消息，请稍后重试。")
            self._busy.add(key)
        db = None
        try:
            base = self.root / "native-chats"
            directory = base / actor / scope / "workspace"
            for folder in (base, base / actor, directory.parent, directory):
                if folder.is_symlink() or folder.is_junction():
                    raise RuntimeError("会话工作目录不安全，已停止。")
                if session_id and not folder.is_dir():
                    raise RuntimeError("此频道的本地会话记录缺失，请新建对话。")
                folder.mkdir(parents=True, exist_ok=True)
            owners = base / "owners.db"
            if owners.is_symlink() or (session_id and not owners.is_file()):
                raise RuntimeError("未找到本机的会话归属记录，请新建对话。")
            db = sqlite3.connect(owners, timeout=3)
            with db:
                db.execute("CREATE TABLE IF NOT EXISTS owners (actor TEXT, scope TEXT, digest TEXT,"
                           "PRIMARY KEY(actor,scope), UNIQUE(actor,digest))")
                row = db.execute("SELECT digest FROM owners WHERE actor=? AND scope=?", key).fetchone()
            if session_id:
                if not row or row[0] != _id_hash(session_id):
                    raise RuntimeError("原会话与当前频道不匹配，已停止。请确认选择的频道。")
            elif row:
                raise RuntimeError("此频道已有对话，请使用原会话继续或另行新建。")
            yield directory, db
        except (OSError, ValueError, KeyError, sqlite3.Error, subprocess.SubprocessError):
            raise RuntimeError("无法安全使用此对话，请确认原客户端可用且本地会话目录正常。") from None
        finally:
            if db is not None:
                db.close()
            with self._session_lock:
                self._busy.discard(key)

    def run_session(self, actor, prompt, cancel, scope, session_id="", timeout=180, *, model="", effort=""):
        """An empty ID creates a thread. A failed resume is never retried as a new request."""
        _validate_prompt(prompt, cancel, persistent_actor=actor)
        with self._session(actor, scope, session_id) as (directory, db):
            cmd = self._command(actor)
            result, returned = self._exchange(actor, cmd, prompt, cancel, timeout, directory, session_id,
                                              model=model, effort=effort)
            if cancel.is_set():
                raise RuntimeError("已停止。")
            if not session_id:
                with db:
                    db.execute("INSERT INTO owners VALUES (?,?,?)", (actor, scope, _id_hash(returned)))
            return result, returned

    def open_session(self, actor, scope, session_id):
        """Open manually, or by opt-in for Codex after queued writes finish."""
        if not session_id:
            raise RuntimeError("尚未建立可打开的对话。")
        with self._session(actor, scope, session_id) as (directory, _):
            if not self.native or os.name != "nt":
                raise RuntimeError("仅可在本人 Windows 电脑上打开会话。")
            if actor == "codex":
                try:
                    os.startfile("codex://threads/" + session_id)
                except (OSError, AttributeError):
                    raise RuntimeError("无法打开本机 Codex 对话链接，请确认已安装桌面版并登录同一账号。") from None
                return "已请求桌面版打开指定 Codex 对话。若未显示，请确认使用同一本机账号与会话目录。"
            cmd = self._command(actor)
            process = subprocess.Popen(cmd + ["--resume", session_id] + _wb_safety(),
                                       cwd=directory, env=self._env(actor, cmd[0]),
                                       creationflags=subprocess.CREATE_NEW_CONSOLE, close_fds=True)
            with self._session_lock:
                self._consoles[actor, scope] = process
            return "已打开 WorkBuddy Code CLI 命令行对话。返回 BridgeChat 续聊前请先退出该窗口。"


def _validate_prompt(prompt, cancel, *, persistent_actor=None):
    if cancel.is_set():
        raise RuntimeError("已停止。")
    transcript = (persistent_actor in ("codex", "wbcode") and isinstance(prompt, str)
                  and prompt.startswith("【BridgeChat 会话记录】"))
    limit = 44_000 if transcript else 20_000
    if not isinstance(prompt, str) or len(prompt) > limit or not prompt.strip() or _unsafe(prompt):
        raise RuntimeError(f"请检查正文，限 1 至 {limit} 字，请勿发送凭据或隐藏字符。")


def _is_id(value):
    return (isinstance(value, str)
            and bool(re.fullmatch(r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}", value))
            and value.replace("-", "") != "0" * 32)


def _id_hash(value):
    return hashlib.sha256(value.encode("ascii")).hexdigest()


def _response_id(actor, raw, expected):
    if actor == "wbcode":
        returned = json.loads(raw.decode("utf-8-sig")).get("session_id")
    else:
        events = [json.loads(line) for line in raw.decode("utf-8-sig").split("\n") if line.strip()]
        starts = [e.get("thread_id") for e in events if e["type"] == "thread.started"]
        returned = starts[0] if len(starts) == 1 else None
        if (any(e.get("thread_id", returned) != returned for e in events)
                or sum(e["type"] == "turn.completed" for e in events) != 1):
            returned = None
    if not _is_id(returned) or (expected and expected != returned):
        raise RuntimeError("助手没有返回可核对的原会话编号，已停止。请确认原对话仍可用。")
    return returned


def _unsafe(value):
    return _UNSAFE.search(unquote(unquote(value))) or re.fullmatch(r"\d{6,8}|\d{3}[ -]\d{3}", value.strip())


def _failure(actor, err, out):
    # Use diagnostics for classification only. Never return any raw output on error.
    label = _CLIENTS[actor][0]
    msg = (err[:32768] + out[-32768:]).decode("utf-8", "ignore").lower()
    if re.search(r"unauthori[sz]ed|not authenticated|please (log|sign) in|login|authenticat|401\b|登录|登陆", msg):
        return RuntimeError(f"请在 {label} 里使用自己的账号登录并确认授权，再重新发送。")
    if re.search(r"quota|rate limit|too many requests|429\b|余额|额度|配额", msg):
        return RuntimeError(f"{label} 调用受限，请核对账号额度或稍后重试。")
    if re.search(r"forbidden|403\b|permission denied|无权限", msg):
        return RuntimeError(f"请核对 {label} 的账号、权限与可用模型。")
    if re.search(r"unknown (option|flag|argument)|unexpected argument|unrecognized|unsupported option", msg):
        return RuntimeError(f"当前 {label} 不支持所需的只读参数，请更新到官方最新版。")
    if re.search(r"network|connect|timeout|dns|网络|超时", msg):
        return RuntimeError(f"{label} 网络连接未完成，请检查网络和服务状态。")
    return RuntimeError(f"{label} 未返回完整答复。请确认版本、登录和账号权限。")


class _WindowsJob:
    """Own exactly this turn's process tree, even if BridgeChat crashes."""

    def __init__(self):
        class Limits(ctypes.Structure):
            _fields_ = [("process_time", ctypes.c_int64), ("job_time", ctypes.c_int64),
                        ("flags", ctypes.c_uint32), ("min_ws", ctypes.c_size_t),
                        ("max_ws", ctypes.c_size_t), ("count", ctypes.c_uint32),
                        ("affinity", ctypes.c_size_t), ("priority", ctypes.c_uint32),
                        ("scheduling", ctypes.c_uint32), ("io", ctypes.c_uint64 * 6),
                        ("memory", ctypes.c_size_t * 4)]

        self.k = ctypes.WinDLL("kernel32", use_last_error=True)
        self.k.CreateJobObjectW.restype = ctypes.c_void_p
        self.handle = ctypes.c_void_p(self.k.CreateJobObjectW(None, None))
        if not self.handle:
            raise OSError()
        limits = Limits(flags=0x2000)  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not self.k.SetInformationJobObject(self.handle, 9, ctypes.byref(limits), ctypes.sizeof(limits)):
            self.close()
            raise OSError()

    def assign(self, proc):
        if not self.k.AssignProcessToJobObject(self.handle, ctypes.c_void_p(int(proc._handle))):
            raise OSError()

    def close(self):
        if self.handle:
            self.k.CloseHandle(self.handle)
            self.handle = None


def _model_list(stdin, stdout):
    """Bounded JSONL exchange. Keep stdin open until the server replies to the last page."""
    def send(method, params=None, request=None):
        obj = dict(method=method)
        if request is not None:
            obj.update(id=request, params=params)
        stdin.write(json.dumps(obj).encode("ascii") + b"\n")
        stdin.flush()

    remaining = 4_194_304
    def response(request):
        nonlocal remaining
        while remaining > 0:
            line = stdout.readline(remaining + 1)
            remaining -= len(line)
            if not line or remaining < 0:
                break
            obj = json.loads(line)
            if not isinstance(obj, dict) or "method" in obj or obj.get("id") != request:
                continue
            if "error" in obj or not isinstance(obj.get("result"), dict):
                break
            return obj["result"]
        raise ValueError()

    from edition import VERSION
    send("initialize", {"clientInfo": {"name": "bridgechat_win", "title": "BridgeChat", "version": VERSION},
                        "capabilities": {"experimentalApi": False}}, 1)
    response(1)
    send("initialized")
    models, params = [], {"includeHidden": False, "limit": 100}
    for request in range(2, 22):
        send("model/list", params, request)
        result = response(request)
        if not isinstance(result.get("data"), list):
            raise ValueError()
        models.extend(result["data"])
        cursor = result.get("nextCursor")
        if not cursor:
            return json.dumps(models, ensure_ascii=False).encode("utf-8")
        if not isinstance(cursor, str) or len(cursor) > 4096 or cursor == params.get("cursor"):
            raise ValueError()
        params["cursor"] = cursor
    raise ValueError()


def _parse_models(rows):
    if not isinstance(rows, list):
        raise ValueError()
    models = {}
    for row in rows:
        if not isinstance(row, dict) or row.get("hidden", False) is not False:
            continue
        model = row.get("model")
        if (not isinstance(model, str) or not re.fullmatch(r"[A-Za-z0-9][\w.:/-]{0,127}", model, re.ASCII)
                or model in models or _unsafe(model)):
            continue
        name = row.get("displayName")
        if not isinstance(name, str) or not name.strip() or not name.isprintable() or len(name) > 120 or _unsafe(name):
            name = model
        efforts = []
        for entry in row.get("supportedReasoningEfforts") or []:
            value = entry.get("reasoningEffort") if isinstance(entry, dict) else None
            if isinstance(value, str) and re.fullmatch(r"[a-z][a-z0-9_-]{0,40}", value) and value not in efforts:
                efforts.append(value)
        default = row.get("defaultReasoningEffort")
        models[model] = dict(model=model, name=name.strip(), default=row.get("isDefault") is True,
                             efforts=efforts, default_effort=default if default in efforts else "")
    return list(models.values())


def _execute(command, directory, env, payload, cancel, timeout, *, exchange=None):
    """Bound both pipes while still allowing cancellation during a blocked write."""
    if timeout <= 0:
        raise RuntimeError("本轮已超时。")
    deadline = time.monotonic() + timeout
    stdout, stderr = bytearray(), bytearray()
    excessive = threading.Event()

    def reader(pipe, dest):
        with pipe:
            try:
                while buf := pipe.read(65536):
                    if len(dest) + len(buf) > 4_194_304:
                        excessive.set()
                        return
                    dest.extend(buf)
            except OSError:
                pass

    def writer(pipe):
        with pipe:
            try:
                remaining = memoryview(payload)
                while remaining:
                    size = pipe.write(remaining[:16384])
                    if not size:
                        break
                    remaining = remaining[size:]
            except OSError:
                pass

    def dialog(outpipe, inpipe):
        try:
            with io.BufferedReader(outpipe) as source, io.BufferedWriter(inpipe) as sink:
                stdout.extend(exchange(sink, source))
        except (OSError, ValueError, TypeError, KeyError, RecursionError):
            pass

    if cancel.is_set():
        raise RuntimeError("已停止。")
    threads = []
    proc = None
    job = _WindowsJob() if os.name == "nt" else None
    try:
        proc = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, shell=False, env=env, cwd=directory,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                                bufsize=0, start_new_session=job is None, close_fds=True)
        if job:
            job.assign(proc)
        tasks = [(reader, (proc.stderr, stderr))]
        if exchange:
            tasks.append((dialog, (proc.stdout, proc.stdin)))
        else:
            tasks.extend([(reader, (proc.stdout, stdout)), (writer, (proc.stdin,))])
        for f, args in tasks:
            t = threading.Thread(target=f, args=args, daemon=True)
            t.start()
            threads.append(t)
        while proc.poll() is None and not excessive.is_set():
            if cancel.wait(0.04):
                raise RuntimeError("已停止。")
            if time.monotonic() >= deadline:
                raise RuntimeError("助手回复超时，已停止本轮。请检查登录或稍后重试。")
    finally:
        if job:
            job.close()
        elif proc:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        if proc:
            if proc.poll() is None:
                proc.kill()
            proc.wait(timeout=4)
            for t in threads:
                t.join(timeout=1)
            for pipe in (proc.stdin, proc.stdout, proc.stderr):
                pipe.close()
    if cancel.is_set():
        raise RuntimeError("已停止。")
    if excessive.is_set():
        raise RuntimeError("助手输出过长，已停止本轮。请缩短问题。")
    if any(t.is_alive() for t in threads):
        raise RuntimeError("助手没有正常结束，请检查账号状态。")
    return proc.returncode, bytes(stdout), bytes(stderr)


def _wb_safety():
    return ["--tools", "", "--strict-mcp-config", "--permission-mode", "dontAsk",
            "--settings", '{"disableAllHooks":true}']


def _request(actor, prompt, directory, *, session_id=None, model="", effort=""):
    prompt = ("仅依据下文进行一次文字回复。禁止调用工具、读取文件、运行命令或发起其他任务。\n" + prompt)
    payload = prompt.encode("utf-8")
    if actor == "codex":
        # --ignore-user-config skips ordinary MCP servers and local overrides.
        args = ["exec", "--ignore-user-config", "--sandbox", "read-only",
                "--skip-git-repo-check", "--json"]
        if model:
            args.extend(["--model", model])
        if effort:
            args.extend(["--effort", effort])
        for feature in ("shell_tool", "unified_exec", "apps", "multi_agent", "multi_agent_v2",
                        "hooks", "plugin_hooks", "shell_snapshot", "memories",
                        "plugins", "remote_plugin", "code_mode", "js_repl", "view_image",
                        "image_generation", "remote_control", "agent_message_board"):
            args.extend(["-c", f"features.{feature}=false"])
        for option in ('web_search="disabled"', "project_doc_max_bytes=0"):
            args.extend(["-c", option])
        if session_id is None:
            args.extend(["--ephemeral", "-c", 'history.persistence="none"'])
        else:
            args.extend(["-C", str(directory)])
            if session_id:
                args.extend(["resume", session_id])
        args.append("-")
    elif actor == "wbcode":
        args = ["-p", "--output-format", "json"] + _wb_safety()
        if session_id is None:
            args.append("--no-session-persistence")
        elif session_id:
            args.extend(["--resume", session_id])
    elif actor == "antigravity":
        settings = {"agentMode": "", "toolPermission": "strict", "allowNonWorkspaceAccess": False,
                    "permissions": {"deny": ["command(*)", "read_file(*)", "write_file(*)",
                                              "mcp(*)", "read_url(*)", "execute_url(*)", "unsandboxed(*)"]}}
        args = ["--no-server", "--disable-slash-commands", "--input-format", "stream-json",
                "--output-format", "stream-json", "--settings", json.dumps(settings)]
        request = {"event": "user", "message": {"content": prompt}}
        payload = (json.dumps(request, ensure_ascii=False) + "\n").encode("utf-8")
    elif actor == "grokbuild":
        # Grok's headless CLI does not accept stdin. Never pass text in argv.
        with (directory / "prompt.txt").open("xb") as f:
            f.write(payload)
        payload = b""
        args = ["--prompt-file", "prompt.txt", "--verbatim", "--tools", "", "--deny", "MCPTool",
                "--no-subagents", "--disable-web-search", "--max-turns", "1", "--no-auto-update",
                "--no-memory", "--output-format", "json"]
    else:
        raise RuntimeError("请选择已支持的命令行助手。")
    return args, payload


def _read_result(actor, raw):
    """Never display diagnostics, tool inputs, hidden reasoning or unfinished turns."""
    text = raw.decode("utf-8-sig")
    if actor == "wbcode":
        item = json.loads(text)
        if (item.get("type") == "result" and item.get("subtype") == "success"
                and not item.get("is_error") and not item.get("permission_denials")):
            return item["result"]
    elif actor == "grokbuild":
        item = json.loads(text)
        if item["stopReason"] == "end_turn" and not item.get("error"):
            return item["text"]
    else:
        result = None
        completed = False
        for line in text.split("\n"):
            if not line.strip():
                continue
            event = json.loads(line)
            if actor == "codex":
                kind = event["type"]
                if kind == "turn.failed" or (kind == "turn.started" and completed):
                    raise ValueError()
                if kind.startswith("item."):
                    item = event["item"]
                    if item.get("type") not in ("agent_message", "reasoning", "todo_list"):
                        raise ValueError()
                    if (kind == "item.completed" and item.get("type") == "agent_message"
                            and item.get("phase") in ("final_answer", None)):
                        if completed:
                            raise ValueError()
                        result = item["text"]
                elif kind == "turn.completed":
                    completed = True
            elif actor == "antigravity":
                if event["event"] in ("tool_call", "tool_result", "error"):
                    raise ValueError()
                if event["event"] == "step_update" and event["step_update"].get("step_type") == "tool":
                    raise ValueError()
                if event["event"] == "result":
                    item = event["result"]
                    if completed or item["status"] != "SUCCESS":
                        raise ValueError()
                    result = item["response"]
                    completed = True
        if completed:
            return result
    raise ValueError()
