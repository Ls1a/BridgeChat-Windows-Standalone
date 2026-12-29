"""Optional per-user WorkBuddy OAuth through an administrator's HTTPS service.

The administrator registers the WorkBuddy application and requests only
user.localassistant.readable and user.localassistant.invokable. This client
has no application secret. Its save callback must persist only to local DPAPI.
"""
from __future__ import annotations

import hashlib
import http.client
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import socket
import ssl
import stat
import threading
import time


PREFIX = "BCOAUTH1:"
_WAIT = 300
_INTERVAL = 3
_TIMEOUT = 8
_LIMIT = 20_480
_MAX_TTL = 31 * 86400
_CONFIG = "管理员登录地址无效。请使用仅含一行 HTTPS 公网域名的普通配置文件。"
_CHANGED = "管理员登录地址与原授权不一致，请核实配置后重新登录。"
_DISABLED = "尚未配置管理员登录服务，可使用本人已有的开放平台授权。"
_NETWORK = "无法安全连接管理员登录服务，请核对网络、证书与服务状态。"
_INVALID = "WorkBuddy 登录凭据无效或已损坏，请重新登录。"
_DENIED = "管理员登录服务未接受本次授权，请核对权限并重新登录。"
_TIMEOUT_MSG = "本次登录已超时，请重新发起登录。"
_CANCELLED = "本次授权已停止。"
_SAVE = "WorkBuddy 授权已返回，但本机加密保存失败。请检查当前用户的数据目录权限后重新登录。"
_BUSY = "正在处理 WorkBuddy 登录或续期，请稍后重试。"
_TOKEN = re.compile(r"[A-Za-z0-9._~+/\-]+=*")
_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
_LOCAL = frozenset(("localhost", "local", "localdomain", "localnet", "test", "invalid", "example",
                    "private", "internal", "corp", "lan", "intranet", "home", "arpa", "onion", "alt"))


class LoginError(RuntimeError):
    """Only fixed, credential-free messages may leave this module."""


def _host(issuer):
    if not isinstance(issuer, str) or not issuer.startswith("https://"):
        raise LoginError(_CONFIG)
    host = issuer[8:]
    labels = host.split(".")
    if (len(host) > 253 or len(labels) < 2 or not re.fullmatch("[a-z]{2,63}", labels[-1])
            or labels[-1] in _LOCAL or not all(_LABEL.fullmatch(label) for label in labels)):
        raise LoginError(_CONFIG)
    return host


def _issuer(root):
    file = root / "workbuddy-issuer.txt"
    try:
        if root.is_symlink() or root.is_junction():
            raise LoginError(_CONFIG)
        try:
            before = file.lstat()
        except FileNotFoundError:
            return ""
        if (not stat.S_ISREG(before.st_mode) or not 0 < before.st_size <= 280
                or getattr(before, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
            raise LoginError(_CONFIG)
        with file.open("rb") as stream:
            if not os.path.samestat(before, os.fstat(stream.fileno())):
                raise LoginError(_CONFIG)
            line = stream.read(281).decode("utf-8-sig")
        issuer = line.removesuffix("\r\n") if line.endswith("\r\n") else line.removesuffix("\n")
        _host(issuer)
        return issuer
    except (OSError, UnicodeError):
        raise LoginError(_CONFIG) from None


def _addresses(host):
    """Reject mixed public/private answers. Do not re-resolve when opening the TLS socket."""
    try:
        resolved = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM, proto=socket.IPPROTO_TCP)
        result = []
        for family, _, _, _, address in resolved:
            ip = ipaddress.ip_address(address[0])
            if (family not in (socket.AF_INET, socket.AF_INET6) or address[1] != 443
                    or not ip.is_global or ip.is_multicast or ip.is_reserved
                    or ip.is_loopback or ip.is_link_local or ip.is_unspecified
                    or (ip.version == 6 and (ip.ipv4_mapped or ip.sixtofour or ip.teredo))):
                raise LoginError(_CONFIG)
            result.append((family, address))
        if result:
            return result
    except (OSError, ValueError):
        pass
    raise LoginError(_NETWORK)


def _connect(host, deadline):
    addresses = _addresses(host)

    def connect(endpoint, timeout, source_address):
        if endpoint != (host, 443) or source_address is not None:
            raise LoginError(_CONFIG)
        for family, address in addresses:
            left = deadline - time.monotonic()
            if left <= 0:
                break
            sock = socket.socket(family, socket.SOCK_STREAM, socket.IPPROTO_TCP)
            try:
                sock.settimeout(min(left, timeout))
                sock.connect(address)
                return sock
            except OSError:
                sock.close()
        raise LoginError(_NETWORK)

    # HTTPSConnection retains the exact hostname for Host, SNI and certificate verification.
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_default_certs()
    conn = http.client.HTTPSConnection(host, 443, timeout=_TIMEOUT, context=context)
    conn.set_debuglevel(0)
    conn._create_connection = connect
    return conn


def _object(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError()
    return obj


def _decode(raw):
    try:
        if len(raw) <= _LIMIT:
            data = json.loads(raw, object_pairs_hook=_object)
            if type(data) is dict:
                return data
    except (ValueError, TypeError, RecursionError):
        pass
    raise LoginError(_INVALID)


def _post(issuer, path, credential, stop):
    if path not in ("/claim", "/refresh"):
        raise LoginError(_CONFIG)
    key = "verifier" if path == "/claim" else "refresh_token"
    body = json.dumps({key: credential}, separators=(",", ":")).encode()
    try:
        deadline = time.monotonic() + _TIMEOUT
        conn = _connect(_host(issuer), deadline)
        try:
            if stop.is_set():
                raise LoginError(_CANCELLED)
            conn.connect()
            if stop.is_set():
                raise LoginError(_CANCELLED)
            if time.monotonic() >= deadline:
                raise LoginError(_NETWORK)
            conn.request("POST", path, body=body, headers={
                "Content-Type":"application/json", "Accept":"application/json", "Cache-Control":"no-store"})
            response = conn.getresponse()
            if response.status == 202 and path == "/claim":
                return None
            if response.status != 200:
                if 300 <= response.status < 400:
                    raise LoginError("管理员登录服务发生跳转，已拒绝发送到其他地址。")
                raise LoginError(_DENIED if response.status in (400, 401, 403, 404, 410) else _NETWORK)
            data = response.read(_LIMIT + 1)
            if len(data) > _LIMIT:
                raise LoginError(_INVALID)
            return _decode(data.decode("utf-8"))
        finally:
            conn.close()
    except LoginError:
        raise
    except Exception:
        raise LoginError(_NETWORK) from None


def _credential(token):
    if not isinstance(token, str) or not 1 <= len(token) <= 8192 or not _TOKEN.fullmatch(token):
        raise LoginError(_INVALID)
    return token


def _pack(issuer, reply):
    ttl = reply.get("expires_in") if type(reply) is dict else None
    if type(ttl) is not int or not 1 <= ttl <= _MAX_TTL:
        raise LoginError(_INVALID)
    stamp = int(time.time())
    info = dict(issuer=issuer, issued_at=stamp, expires_at=stamp + ttl,
                access_token=_credential(reply.get("access_token")),
                refresh_token=_credential(reply.get("refresh_token")))
    return PREFIX + json.dumps(info, separators=(",", ":"))


def _save(save, raw):
    try:
        save(raw)
    except Exception:
        raise LoginError(_SAVE) from None


class _Refresh:
    def __init__(self, key):
        self.key = key
        self.done = threading.Event()
        self.stop = threading.Event()
        self.result = ""
        self.failure = _CANCELLED


class Login:
    def __init__(self, root: Path, enabled: bool):
        self.root = Path(root)
        self.enabled = enabled
        self._lock = threading.Lock()
        self._worker = None
        self._stop = None
        self._refresh = None
        self._reset()

    def _reset(self):
        self._issuer = ""
        self._status = "ready"
        self._detail = "登录时请核对管理员域名，授权范围仅限读取和调用本地助理。"

    def info(self):
        if not self.enabled or os.name != "nt":
            return dict(issuer="", status="disabled", detail=_DISABLED)
        try:
            issuer = _issuer(self.root)
        except LoginError:
            return dict(issuer="", status="error", detail=_CONFIG)
        if not issuer:
            return dict(issuer="", status="disabled", detail=_DISABLED)
        with self._lock:
            if self._issuer and self._issuer != issuer:
                return dict(issuer=issuer, status="error", detail=_CHANGED)
            return dict(issuer=issuer, status=self._status, detail=self._detail)

    def _check(self, issuer, stop):
        if stop.is_set():
            raise LoginError(_CANCELLED)
        if not self.enabled or os.name != "nt":
            raise LoginError(_DISABLED)
        _host(issuer)
        if _issuer(self.root) != issuer:
            raise LoginError(_CHANGED)

    def start(self, issuer, save):
        if not callable(save):
            raise LoginError(_SAVE)
        stop = threading.Event()
        self._check(issuer, stop)
        verifier = secrets.token_urlsafe(32)
        challenge = hashlib.sha256(verifier.encode("ascii")).hexdigest()
        with self._lock:
            if self._worker or self._refresh:
                raise LoginError(_BUSY)
            self._issuer = issuer
            self._status = "pending"
            self._detail = ("核对码 " + challenge[:8] + "。请在浏览器核对域名和核对码，一致才继续。"
                            "仅授权读取和调用本地助理，不要粘贴密码或令牌。")
            self._stop = stop
            self._worker = threading.Thread(name="BridgeChat-WorkBuddy-Login", daemon=True,
                target=self._authorize, args=(issuer, verifier, challenge, stop, save))
            try:
                self._worker.start()
            except RuntimeError:
                self._worker = self._stop = None
                self._status, self._detail = "error", _NETWORK
                raise LoginError(_NETWORK) from None
        return self.info()

    def _authorize(self, issuer, verifier, challenge, stop, save):
        deadline = time.monotonic() + _WAIT
        status, detail = "error", _NETWORK
        try:
            _addresses(_host(issuer))
            self._check(issuer, stop)
            try:
                os.startfile(issuer + "/start?challenge=" + challenge)
            except (AttributeError, OSError):
                raise LoginError("无法打开浏览器，请检查默认浏览器后重新登录。") from None
            while True:
                self._check(issuer, stop)
                if time.monotonic() >= deadline:
                    raise LoginError(_TIMEOUT_MSG)
                reply = _post(issuer, "/claim", verifier, stop)
                if reply is not None:
                    break
                stop.wait(min(_INTERVAL, max(0, deadline - time.monotonic())))
            self._check(issuer, stop)
            if time.monotonic() >= deadline:
                raise LoginError(_TIMEOUT_MSG)
            _save(save, _pack(issuer, reply))
            status, detail = "success", "WorkBuddy 授权已由本机保存，收发时再核实助理状态。"
        except LoginError as exc:
            detail = str(exc)
        except Exception:
            detail = _NETWORK
        finally:
            with self._lock:
                if not stop.is_set():
                    self._status, self._detail = status, detail
                self._worker = self._stop = None

    def cancel(self):
        with self._lock:
            if self._stop:
                self._stop.set()
            if self._refresh:
                self._refresh.stop.set()
                self._refresh.done.set()
            self._reset()
        return self.info()

    def token(self, raw: str, save) -> str:
        if not isinstance(raw, str):
            raise LoginError(_INVALID)
        if not raw.startswith(PREFIX):
            return _credential(raw)
        if not callable(save) or len(raw) > _LIMIT:
            raise LoginError(_INVALID)
        obj = _decode(raw[len(PREFIX):])
        issuer = obj.get("issuer")
        stop = threading.Event()
        self._check(issuer, stop)
        access = _credential(obj.get("access_token"))
        refresh = _credential(obj.get("refresh_token"))
        now = int(time.time())
        start, end = obj.get("issued_at"), obj.get("expires_at")
        if (type(start) is not int or type(end) is not int or not 0 < start <= now + 60
                or not 1 <= end - start <= _MAX_TTL):
            raise LoginError(_INVALID)
        if end - now > max(1, min(120, (end-start)//5)):
            return access

        # Share an in-flight refresh between online probes and senders. Never
        # serialize a rotating refresh token twice or hold a lock across save().
        key = hashlib.sha256(raw.encode()).digest()
        with self._lock:
            if self._worker:
                raise LoginError(_BUSY)
            flight = self._refresh
            owner = flight is None
            if owner:
                flight = self._refresh = _Refresh(key)
            elif flight.key != key:
                raise LoginError(_BUSY)
        if not owner:
            if not flight.done.wait(_TIMEOUT + 4):
                raise LoginError(_NETWORK)
            if not flight.result:
                raise LoginError(flight.failure)
            return flight.result
        try:
            reply = _post(issuer, "/refresh", refresh, flight.stop)
            self._check(issuer, flight.stop)
            updated = _pack(issuer, reply)
            _save(save, updated)
            if flight.stop.is_set():
                raise LoginError(_CANCELLED)
            flight.result = reply["access_token"]
            return flight.result
        except LoginError as exc:
            flight.failure = str(exc)
            raise
        except Exception:
            flight.failure = _NETWORK
            raise LoginError(_NETWORK) from None
        finally:
            with self._lock:
                self._refresh = None
                flight.done.set()
