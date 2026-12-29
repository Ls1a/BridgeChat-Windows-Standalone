"""User-requested, per-profile Windows CLI packages. No code runs at install time.

Pinned distribution hashes from Tencent's official release checksums.txt and the
OpenAI npm native package's dist.integrity, respectively. Keep vendor trees intact.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import http.client
from pathlib import Path
import re
import ssl
import stat
import struct
import sys
import tarfile
import tempfile
import threading
import time
from urllib.parse import urlsplit
import zipfile


@dataclass(frozen=True)
class _Package:
    name: str
    url: str
    algo: str
    digest: str
    entry: str
    required: tuple[str, ...]


_PACKAGES = {
    "wbcode": _Package(
        "WorkBuddy Code CLI 2.192.0",
        "https://acc-1258344699.cos.accelerate.myqcloud.com/@tencent-ai/codebuddy-code/"
        "releases/download/2.192.0/codebuddy-code_Windows_x86_64.zip",
        "sha256",
        "9a19536599d2e78b69696c21bb4cb6943cf60c3eb5883c74fbc1026d8ba411cc",
        "codebuddy.exe",
        ("vendor/sandbox-center-runtime-kit/manifest.json", "vendor/genie-trash/win32-x64.exe")),
    "codex": _Package(
        "Codex CLI 0.180.0",
        "https://registry.npmjs.org/@openai/codex/-/codex-0.180.0-win32-x64.tgz",
        "sha512",
        "77696f2fcf4f1b622a50ea05eba11e18e50ff6cc215dc5c3ae370452a7f4a04c"
        "1aea35166c61a98baa67656ba0af852caac1cd70f80c940e499c720d447ea0d1",
        "bin/codex.exe",
        ("bin/codex-code-mode-host.exe", "codex-resources/codex-command-runner.exe",
         "codex-resources/codex-windows-sandbox-setup.exe", "codex-path/rg.exe", "codex-package.json")),
}
_LOCKS = {actor: threading.Lock() for actor in _PACKAGES}
_VENDOR = "package/vendor/x86_64-pc-windows-msvc/"
_MAX_DOWNLOAD = 384 << 20
_MAX_UNPACKED = 640 << 20
_CHUNK = 1024 * 512
_INVALID = "官方安装包格式或内容不符，已停止安装。"
_BLOCKED = "安装位置含链接或非本机目录，已停止安装。"
_ALREADY = "该工具的独立目录已存在，已保留所有文件。请重新检测，或先核对独立工具目录。"
_NETWORK = "无法下载官方安装包。请检查网络和单位软件安装策略，稍后重试。"


class _Issue(RuntimeError):
    """Fixed, safe text only."""


def _guard(path):
    if not path.is_absolute() or ".." in path.parts or str(path).startswith("\\\\"):
        raise _Issue(_BLOCKED)
    for part in (*path.parents, path):
        if part.is_symlink() or part.is_junction():
            raise _Issue(_BLOCKED)


def _download(spec, out, *, limit=None):
    ceiling = limit or _MAX_DOWNLOAD
    if sys.platform != "win32":
        raise _Issue("仅可在 Windows x64 电脑中下载独立命令行工具。")
    target = urlsplit(spec.url)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_default_certs()
    # No redirect handling, cookies, local credentials, proxy credentials or script interpreter.
    deadline = time.monotonic() + 3600
    size = None
    for attempt in range(3):
        if attempt:
            time.sleep(attempt)
        start = out.tell()
        headers = {"Accept-Encoding": "identity", "User-Agent": "BridgeChat-Windows"}
        if start:
            headers["Range"] = f"bytes={start}-"
        conn = http.client.HTTPSConnection(target.hostname, timeout=35, context=context)
        try:
            conn.request("GET", target.path, headers=headers)
            res = conn.getresponse()
            if res.status == 200:
                # Servers without Range support send the complete object again.
                if start:
                    out.seek(0)
                    out.truncate()
                size = res.length
            elif res.status == 206 and start:
                match = re.fullmatch(r"bytes (\d{1,10})-(\d{1,10})/(\d{1,10})",
                                     res.getheader("Content-Range", ""))
                if not match:
                    raise _Issue(_INVALID)
                first, last, total = map(int, match.groups())
                if (first != start or last < first or last != total - 1
                        or size not in (None, total) or res.length not in (None, total - start)):
                    raise _Issue(_INVALID)
                size = total
            else:
                raise _Issue(_NETWORK)
            if size is not None and not 0 < size <= ceiling:
                raise _Issue(_INVALID)
            while chunk := res.read(_CHUNK):
                if out.tell() + len(chunk) > (size or ceiling):
                    raise _Issue(_INVALID)
                if time.monotonic() >= deadline:
                    raise _Issue("下载超时。请检查网络后重新安装。")
                try:
                    out.write(chunk)
                except OSError:
                    raise _Issue("无法写入安装包。请检查当前用户权限和可用空间。") from None
            if size is None or out.tell() == size:
                return
        except ssl.SSLCertVerificationError:
            raise _Issue("无法验证官方下载站点的安全连接，请检查网络和系统时间。") from None
        except (OSError, http.client.HTTPException, ValueError):
            pass  # Retry only this fixed public GET. The final hash covers all bytes.
        finally:
            conn.close()
    raise _Issue(_NETWORK)


def _entry_name(name):
    # Permit only plain vendor path components. In particular reject UNC, drive,
    # ADS, device names, backslash aliases, traversal, empty parts and trailing dots.
    parts = name.split("/")
    if len(name) > 180 or len(parts) > 10 or any(
            not re.fullmatch(r"[a-zA-Z0-9_+.-]{1,90}", part)
            or part.endswith(".") or part.startswith(".")
            or re.fullmatch(r"(?:CON|AUX|NUL|PRN|COM\d|LPT\d)", part.split(".")[0], re.I)
            for part in parts):
        raise _Issue(_INVALID)
    return name


def _x64(exe):
    with exe.open("rb") as f:
        if f.read(2) != b"MZ":
            return False
        f.seek(60)
        data = f.read(4)
        if len(data) != 4:
            return False
        f.seek(struct.unpack("<I", data)[0])
        return f.read(6) == b"PE\0\0\x64\x86"


def _unpack(spec, archive, staged):
    archive.seek(0)
    actual = hashlib.file_digest(archive, spec.algo).hexdigest()
    if actual != spec.digest:
        raise _Issue("安装包校验失败，已丢弃。请核对网络后重试，或使用厂商官方安装程序。")
    archive.seek(0)
    seen = set()
    total = 0

    def copy(name, length, source):
        nonlocal total
        name = _entry_name(name)
        total += length
        if (length < 0 or total > _MAX_UNPACKED or name.casefold() in seen
                or len(seen) >= 180):
            raise _Issue(_INVALID)
        seen.add(name.casefold())
        dest = staged / name
        dest.parent.mkdir(exist_ok=True, parents=True)
        with dest.open("xb") as out:
            remaining = length
            while remaining:
                chunk = source.read(min(remaining, _CHUNK))
                if not chunk:
                    raise _Issue(_INVALID)
                out.write(chunk)
                remaining -= len(chunk)
            if source.read(1):
                raise _Issue(_INVALID)

    if spec.entry == "codebuddy.exe":
        with zipfile.ZipFile(archive) as z:
            for item in z.infolist():
                if (item.is_dir() or item.flag_bits & 1 or item.orig_filename != item.filename
                        or stat.S_IFMT(item.external_attr >> 16) not in (0, stat.S_IFREG)
                        or not (item.filename == spec.entry or item.filename.startswith("vendor/"))):
                    raise _Issue(_INVALID)
                with z.open(item) as src:
                    copy(item.filename, item.file_size, src)
    else:
        with tarfile.open(fileobj=archive, mode="r|gz", bufsize=_CHUNK) as tar:
            for item in tar:
                if not item.isfile() or item.issparse():
                    raise _Issue(_INVALID)
                if item.name in ("package/README.md", "package/package.json"):
                    name = item.name.removeprefix("package/")
                elif item.name.startswith(_VENDOR):
                    name = item.name.removeprefix(_VENDOR)
                else:
                    raise _Issue(_INVALID)
                with tar.extractfile(item) as src:
                    copy(name, item.size, src)
    if (not all((staged / name).is_file() for name in (spec.entry, *spec.required))
            or not _x64(staged / spec.entry)):
        raise _Issue(_INVALID)


def install(actor, data_dir):
    """Install a fixed native CLI after explicit user action; never execute it."""
    if not isinstance(actor, str) or actor not in _PACKAGES:
        raise _Issue("请选择支持的命令行工具。")
    spec = _PACKAGES[actor]
    tools = Path(data_dir) / "tools"
    final = tools / actor
    if not _LOCKS[actor].acquire(False):
        raise _Issue("该工具正在安装，请稍等。")
    try:
        _guard(final)
        if final.exists():
            raise _Issue(_ALREADY)
        tools.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="setup-" + actor + "-", dir=tools) as tmp:
            staged = Path(tmp) / "verified"
            staged.mkdir()
            # Hash and unpack the very same open file. No executable is published
            # until the complete extraction (including bundled helpers) succeeds.
            with (Path(tmp) / "archive").open("x+b") as out:
                _download(spec, out)
                _unpack(spec, out, staged)
            _guard(final)
            if final.exists():
                raise _Issue(_ALREADY)
            staged.rename(final)  # same-volume, no replace on Windows
        return spec.name + " 已安装到本机独立目录。请用自己的账号登录后再发送任务。"
    except _Issue:
        raise
    except (zipfile.BadZipFile, tarfile.TarError, EOFError, ValueError, NotImplementedError):
        raise _Issue(_INVALID) from None
    except Exception:
        raise _Issue("独立工具安装未完成。请检查磁盘空间、当前用户权限和软件安装策略。") from None
    finally:
        _LOCKS[actor].release()
