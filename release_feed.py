"""Anonymous GitHub Releases read access for one public repository.

Only release asset IDs cross the interface. Never open caller-supplied URLs or
persist CDN redirect URLs. The updater must verify signatures before applying.
"""
import http.client
import json
import re
import ssl
import threading
import time


REPO = "Ls1a/BridgeChat-Windows-Standalone"
_API = "api.github.com"
_BASE = f"/repos/{REPO}/releases/"
_METADATA_LIMIT = 1 << 20
_ASSET_LIMIT = 256 << 20
_INFO_TIME = 20
_ASSET_TIME = 180
_INVALID = "GitHub 正式版信息不完整或格式异常，已停止更新。"
_LIMIT = "GitHub 版本信息或安装包超出允许大小，已停止下载。"
_REDIRECT = "GitHub 下载地址与预期不符，已停止更新。"
_TIMEOUT = "访问 GitHub 超时，请稍后重试。"
_NETWORK = "无法连接 GitHub，请检查网络，稍后重试。"
_RATE = "GitHub 暂时限制匿名访问，请稍后再检查更新。"
_TAG = re.compile(r"v(?:0|[1-9][0-9]{0,8})(?:\.(?:0|[1-9][0-9]{0,8})){2}")


class _Issue(RuntimeError):
    """Only fixed Chinese messages can be returned to the caller."""


def _asset_id(value):
    return type(value) is int and 0 < value < 1 << 63


def _release(raw):
    try:
        obj = json.loads(raw.decode("utf-8"))
    except (ValueError, RecursionError):
        raise _Issue(_INVALID) from None
    if (not isinstance(obj, dict) or obj.get("draft") is not False
            or obj.get("prerelease") is not False or not isinstance(obj.get("tag_name"), str)
            or not _TAG.fullmatch(obj["tag_name"]) or not isinstance(obj.get("assets"), list)
            or len(obj["assets"]) > 256):
        raise _Issue(_INVALID)
    assets, names, ids = {}, set(), set()
    for item in obj["assets"]:
        if not isinstance(item, dict):
            raise _Issue(_INVALID)
        if item.get("state") != "uploaded":
            continue
        name, number = item.get("name"), item.get("id")
        if (not isinstance(name, str) or not 1 <= len(name) <= 200
                or not re.fullmatch(r"[\w.()+ -]+", name)
                or name.startswith((".", " ")) or name.endswith((".", " "))
                or name.casefold() in names or not _asset_id(number) or number in ids):
            raise _Issue(_INVALID)
        assets[name] = number
        names.add(name.casefold())
        ids.add(number)
    return {"tag": obj["tag_name"], "assets": assets}


def _cdn(location):
    # Keep the expiring query out of URL parser caches, logs and return values.
    if (not isinstance(location, str) or not re.fullmatch(r"[!-~]{1,16384}", location)
            or "\\" in location or "#" in location):
        raise _Issue(_REDIRECT)
    parsed = re.fullmatch(r"https://((?:release-assets|objects)\.githubusercontent\.com)"
                          r"(/[^/?].*)", location)
    if not parsed:
        raise _Issue(_REDIRECT)
    return parsed.groups()


def _left(deadline):
    left = deadline - time.monotonic()
    if left <= 0:
        raise _Issue(_TIMEOUT)
    return left


def _content(response, limit, deadline):
    encoding = response.getheader("Content-Encoding", "identity")
    raw_size = response.getheader("Content-Length")
    if encoding.lower() != "identity":
        raise _Issue(_INVALID)
    size = None
    if raw_size is not None:
        if (not re.fullmatch(r"[0-9]{1,12}", raw_size)
                or response.getheader("Transfer-Encoding") is not None):
            raise _Issue(_INVALID)
        size = int(raw_size)
        if size > limit:
            raise _Issue(_LIMIT)
    data = bytearray()
    while True:
        _left(deadline)
        block = response.read(min(256 << 10, limit + 1 - len(data)))
        if not block:
            break
        if len(data) + len(block) > limit:
            raise _Issue(_LIMIT)
        data.extend(block)
    if not data or (size is not None and size != len(data)):
        raise _Issue("从 GitHub 下载的内容不完整，请稍后重试。")
    return bytes(data)


def _fetch(path, asset, limit, deadline):
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_default_certs()
    probe = asset is None
    host = "github.com" if probe else _API
    for hop in range(2):
        headers = {"User-Agent": "BridgeChat-Windows-Standalone",
                   "Accept": "application/octet-stream" if asset else "application/vnd.github+json",
                   "Accept-Encoding": "identity"}
        if host == _API:
            headers["X-GitHub-Api-Version"] = "2026-03-10"
        connection = http.client.HTTPSConnection(host, timeout=min(20, _left(deadline)), context=context)
        connection.set_debuglevel(0)
        try:
            if probe:
                headers.update({"Accept":"text/html","Cache-Control":"no-cache"})
            connection.request("HEAD" if probe else "GET", path, headers=headers)
            res = connection.getresponse()
            if probe:
                prefix = f"https://github.com/{REPO}/releases/tag/"
                location = res.getheader("Location") or ""
                if res.status == 429:
                    raise _Issue(_RATE)
                if res.status != 302 or not location.startswith(prefix) or not _TAG.fullmatch(location[len(prefix):]):
                    raise _Issue(_REDIRECT)
                return location[len(prefix):].encode("ascii")
            if res.status == 200:
                return _content(res, limit, deadline)
            if res.status == 302 and asset and hop == 0:
                host, path = _cdn(res.getheader("Location"))
                continue
            if 300 <= res.status < 400:
                raise _Issue(_REDIRECT)
            if res.status == 429 or (res.status == 403 and host == _API):
                raise _Issue(_RATE)
            if res.status == 404:
                if not asset:
                    raise _Issue("GitHub 仓库暂未提供可访问的正式版。")
                raise _Issue("该版本的更新文件已不可用，请重新检查更新。")
            raise _Issue(_NETWORK)
        finally:
            connection.close()
    raise _Issue(_REDIRECT)


def _request(path, asset, limit, timeout):
    # Socket timeouts alone cannot bound DNS lookup or a very slow response.
    deadline = time.monotonic() + timeout
    done, outcome = threading.Event(), []

    def worker():
        try:
            outcome.append(_fetch(path, asset, limit, deadline))
        except _Issue as exc:
            outcome.append(str(exc))
        except ssl.SSLCertVerificationError:
            outcome.append("无法验证 GitHub 的安全连接，请检查系统时间与网络。")
        except TimeoutError:
            outcome.append(_TIMEOUT)
        except Exception:
            outcome.append(_NETWORK)
        finally:
            done.set()

    try:
        threading.Thread(target=worker, name="BridgeChat-Release", daemon=True).start()
    except RuntimeError:
        raise _Issue(_NETWORK) from None
    if not done.wait(_left(deadline)):
        raise _Issue(_TIMEOUT)
    if not outcome or not isinstance(outcome[0], bytes):
        raise _Issue(outcome[0] if outcome else _NETWORK)
    return outcome[0]


class Feed:
    def latest_tag(self):
        """Only a hint. Fetch release metadata and verify a signed manifest before installing."""
        return _request(f"/{REPO}/releases/latest", None, 0, _INFO_TIME).decode("ascii")

    def latest(self):
        return _release(_request(_BASE + "latest", False, _METADATA_LIMIT, _INFO_TIME))

    def download(self, asset_id, limit):
        if not _asset_id(asset_id) or type(limit) is not int or not 0 < limit <= _ASSET_LIMIT:
            raise _Issue("请核对更新文件编号和允许下载的大小。")
        return _request(_BASE + "assets/" + str(asset_id), True, limit, _ASSET_TIME)
