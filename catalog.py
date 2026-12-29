"""Read only WorkBuddy marketplace display metadata. Never install or execute a plugin.

Schemas: https://open.workbuddy.cn/docs/expert and /docs/expert-team
Cache: https://www.codebuddy.cn/docs/cli/plugins-reference
"""
import hashlib
import html
import io
import json
import os
from pathlib import Path
import re
import stat
import unicodedata
from urllib.parse import unquote
import zipfile

from room import _UNSAFE

MAX_PACKAGE = 8 << 20
MAX_MANIFEST = 128 << 10
_MAX_ENTRIES = 1024
_MAX_FILES = 128
_MAX_TOTAL = 4 << 20
_PATH = ".codebuddy-plugin/plugin.json"
_BAD_PACKAGE = "请选择含 .codebuddy-plugin/plugin.json 的 WorkBuddy 专家或专家团压缩包，或该清单文件。"
_BAD_ENTRY = "专家或连接器的类型、名称不符合要求，请只提供不含隐私的展示信息。"
_BAD_LIST = "插件清单格式无效，未读取其他目录。"
_KINDS = ("expert", "team", "connector")
# Display metadata is untrusted. Drop optional fields that look like operational
# instructions, credentials, file paths, markup or links. No plugin code is read.
_BLOCK = re.compile(
    r"[<>`$|{}\\]|(?:[a-z][a-z0-9+.-]{1,18}:)?//|(?:www|ftp)\.|(?:mailto|data|javascript|file):"
    r"|\b[\w-]+\.(?:com|cn|net|org|io|dev|ai|xyz|top|co|me|app|site|cloud|info|ru|uk|us)\b"
    r"|(?:^|\s)(?:[A-Z]:/|[./~]*/[\w.])|\w+@\w+|(?:\.exe|\.bat|\.cmd|\.ps1|\.sh)\b"
    r"|(?:^|[\s:：,，;；])(?:bash|sh|zsh|cmd|powershell|pwsh|curl|wget|npx|node|python3?|pip3?|npm|uvx|sudo|rm)\s+[-/\w]"
    r"|\b(?:command|args|env|script|prompt|system|developer|tools?)\s*[:=]"
    r"|(?:ignore (?:all |the )?(?:above|previous)|忽略(?:上文|之前|前面|上述)|执行命令)"
    r"|[a-z0-9_+./=-]{44,}|(?:\d[ -]?){11,}|%[0-9a-f]{2}", re.I)
_NAME = re.compile(r"[\w .·+#&()（）,，、-]+")
_CJK = r"\u3400-\u9fff"
_TERM = re.compile(rf"[{_CJK}]+|[a-z0-9]+")
_COMPONENT = re.compile(r"[\w@+.-]{1,120}")


def _display(value, limit):
    if isinstance(value, dict):
        value = next((value[k] for k in ("zh", "zh-CN", "zh_CN", "en")
                      if isinstance(value.get(k), str) and value[k].strip()), "")
    if not isinstance(value, str) or not 0 < len(value) <= 2048:
        return ""
    text = unicodedata.normalize("NFC", value.strip())
    probe = unicodedata.normalize("NFKC", html.unescape(unquote(html.unescape(unquote(text)))))
    for sample in (text, probe):
        if (_UNSAFE.search(sample) or _BLOCK.search(sample)
                or any(unicodedata.category(c).startswith("C") and c not in "\n\r\t" for c in sample)):
            return ""
    return " ".join(text.split())[:limit].strip()


def _labels(values, groups=False):
    if not isinstance(values, list):
        return []
    result = []
    for val in values[:40]:
        if groups and isinstance(val, list):
            # An ordered alternative group is one dependency, not N required ones.
            parts = [_display(x, 64) for x in val[:8]]
            val = " 或 ".join(dict.fromkeys(x for x in parts if x))
        label = _display(val, 128 if groups else 64)
        if label and label not in result:
            result.append(label)
        if len(result) >= 16:
            break
    return result


def clean(entry: dict) -> dict:
    """Validate metadata from a desktop offer. Never trust a supplied ID."""
    if not isinstance(entry, dict) or entry.get("kind") not in _KINDS:
        raise ValueError(_BAD_ENTRY)
    kind = entry["kind"]
    name = _display(entry.get("name"), 97)
    if not name or len(name) > 96 or not _NAME.fullmatch(name) or not re.search(r"\w", name):
        raise ValueError(_BAD_ENTRY)
    digest = hashlib.sha256((kind + "\0" + unicodedata.normalize("NFKC", name).casefold()).encode()).hexdigest()
    return dict(id="e_" + digest[:24], kind=kind, name=name,
                description=_display(entry.get("description"), 360),
                tags=_labels(entry.get("tags")), connectors=_labels(entry.get("connectors"), True))


def _unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError(_BAD_PACKAGE)
    return obj


def _manifest(raw):
    if not 0 < len(raw) <= MAX_MANIFEST:
        raise ValueError(_BAD_PACKAGE)
    obj = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_unique)
    if not isinstance(obj, dict) or obj.get("expertType") not in ("agent", "team"):
        raise ValueError(_BAD_PACKAGE)
    dependencies = obj.get("dependencies")
    tags = obj.get("tags")
    tags = list(tags[:16]) if isinstance(tags, list) else []
    if obj.get("profession"):
        tags.append(obj["profession"])
    return clean(dict(kind="team" if obj["expertType"] == "team" else "expert",
                      name=obj.get("displayName") or obj.get("name") or obj.get("agentName"),
                      description=obj.get("displayDescription") or obj.get("description"),
                      tags=tags, connectors=dependencies.get("connectors") if isinstance(dependencies, dict) else []))


def parse_package(raw: bytes) -> dict:
    """Parse bytes of a selected plugin.json or ZIP without extracting any file."""
    if not isinstance(raw, bytes) or not 0 < len(raw) <= MAX_PACKAGE:
        raise ValueError(_BAD_PACKAGE)
    try:
        if not raw.startswith(b"PK\x03\x04"):
            return _manifest(raw)
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            if len(archive.infolist()) > _MAX_ENTRIES:
                raise ValueError()
            manifests = []
            for info in archive.infolist():
                name = info.filename
                if (info.orig_filename != name or "\\" in name or ":" in name or name.startswith("/")
                        or ".." in name.split("/")):
                    raise ValueError()
                if name == _PATH or (name.count("/") == 2 and name.endswith("/" + _PATH)):
                    manifests.append(info)
            if len(manifests) != 1:
                raise ValueError()
            info = manifests[0]
            if (info.flag_bits & 1 or info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
                    or stat.S_IFMT(info.external_attr >> 16) not in (0, stat.S_IFREG)
                    or not 0 < info.file_size <= MAX_MANIFEST):
                raise ValueError()
            with archive.open(info) as src:
                data = src.read(MAX_MANIFEST + 1)
            if len(data) != info.file_size:
                raise ValueError()
            return _manifest(data)
    except Exception:
        raise ValueError(_BAD_PACKAGE) from None


def _safe_stat(path, directory=True):
    info = path.lstat()
    if (getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            or (not stat.S_ISDIR(info.st_mode) if directory
                else not stat.S_ISREG(info.st_mode) or info.st_nlink != 1)):
        raise ValueError(_BAD_PACKAGE)
    return info


def _listing(value):
    # A pre-obtained 'codebuddy plugin list --json' may narrow a scan, never
    # supply a filesystem location. This module never invokes a process.
    if value is None:
        return None
    try:
        if isinstance(value, (bytes, str)):
            if len(value) > 1 << 20:
                raise ValueError()
            value = json.loads(value)
        if isinstance(value, dict):
            value = value.get("plugins", value.get("installed"))
        if not isinstance(value, list) or len(value) > 2048:
            raise ValueError()
        allowed = set()
        for row in value:
            if not isinstance(row, dict) or row.get("enabled", True) is not True:
                continue
            key = row.get("id") or row.get("name")
            if not isinstance(key, str):
                continue
            name, _, market = key.partition("@")
            allowed.add((row.get("marketplace") or market or "", name, row.get("version") or ""))
        return allowed
    except Exception:
        raise ValueError(_BAD_LIST) from None


def discover(home: Path, listing=None) -> list[dict]:
    """After opt-in, inspect exactly the versioned plugin cache below this home."""
    allowed = _listing(listing)
    home = Path(home)
    if not home.is_absolute() or ".." in home.parts or str(home).startswith(("\\\\", "//")):
        return []
    cache = home / ".codebuddy" / "plugins" / "cache"
    try:
        for parent in (*reversed(cache.parents), cache):
            _safe_stat(parent)
    except (ValueError, OSError):
        return []

    count = files = total = 0
    result = {}

    def folders(parent):
        nonlocal count
        names = []
        try:
            with os.scandir(parent) as children:
                for child in children:
                    count += 1
                    if count > _MAX_ENTRIES:
                        break
                    if not child.name.startswith(".") and _COMPONENT.fullmatch(child.name):
                        names.append(child.name)
        except OSError:
            return
        def order(name):
            match = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", name)
            return (1, *map(int, match.groups())) if match else (0, name)
        for name in sorted(names, key=order, reverse=True):
            path = parent / name
            try:
                _safe_stat(path)
            except (ValueError, OSError):
                continue
            yield path

    for market in folders(cache):
        for plugin in folders(market):
            for version in folders(plugin):
                if files >= _MAX_FILES or total >= _MAX_TOTAL:
                    return list(result.values())
                if allowed is not None and not any(
                        (m, plugin.name, v) in allowed for m in ("", market.name) for v in ("", version.name)):
                    continue
                path = version / _PATH
                try:
                    _safe_stat(path.parent)
                    info = _safe_stat(path, False)
                    if not 0 < info.st_size <= min(MAX_MANIFEST, _MAX_TOTAL - total):
                        continue
                    files += 1
                    total += info.st_size
                    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
                    with os.fdopen(os.open(path, flags), "rb") as src:
                        opened = os.fstat(src.fileno())
                        if not os.path.samestat(info, opened) or not stat.S_ISREG(opened.st_mode):
                            continue
                        data = src.read(info.st_size + 1)
                    if len(data) == info.st_size:
                        entry = _manifest(data)
                        result.setdefault(entry["id"], entry)
                except (ValueError, OSError, RecursionError):
                    continue
    return list(result.values())


def _terms(value, query=False):
    words = set()
    for token in _TERM.findall(value.casefold()):
        if re.match(rf"[{_CJK}]", token):
            for i in range(len(token) - 1):
                words.add(token[i:i+2])
            if not query or len(token) == 1:
                words.update(token)
        else:
            words.add(token)
    return words


def rank(items: list[dict], query: str, limit: int = 5) -> list[dict]:
    """Rank sanitized metadata by localized names, tags, dependencies and description."""
    if type(limit) is not int or limit < 1 or not isinstance(query, str):
        return []
    query = " ".join(unicodedata.normalize("NFKC", query[:2048]).casefold().split())
    words = _terms(query, True)
    results = {}
    for item in items[:1024]:
        try:
            entry = clean(item)
        except ValueError:
            continue
        name = unicodedata.normalize("NFKC", entry["name"]).casefold()
        if entry["id"] in results:
            continue
        score = 0
        if query:
            for value, weight in [(name, 12), (" ".join(entry["tags"]), 8),
                                  (" ".join(entry["connectors"]), 6), (entry["description"], 2)]:
                score += weight * len(words & _terms(value))
                if query in value.casefold():
                    score += 2 * weight
            if name == query:
                score += 500
            elif name in query:
                score += 40
            if not score:
                continue
        results[entry["id"]] = (-score, name, entry["id"], entry)
    return [row[-1] for row in sorted(results.values())[:limit]]
