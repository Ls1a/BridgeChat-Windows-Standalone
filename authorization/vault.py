"""WorkBuddy device grants. The only persistent state is encrypted in Valkey."""
import base64
from functools import wraps
import hashlib
import json
import re
import secrets
import time

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from redis.exceptions import WatchError


_LIFETIME = 60 * 86400
_CACHE = 30
_PENDING = 60
_HANDLE = re.compile(r"bc2_[A-Za-z0-9_-]{43}")
_TOKEN = re.compile(r"[A-Za-z0-9._~+/-]+=*")


class VaultError(Exception):
    def __init__(self, status):
        self.status = status
        super().__init__("WorkBuddy 授权操作未完成。")


def _private(fn):
    @wraps(fn)
    def guarded(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except VaultError:
            raise
        except WatchError:
            raise VaultError(429) from None
        except Exception:
            raise VaultError(502) from None
    return guarded


def _valid(token):
    return isinstance(token, str) and 1 <= len(token) <= 8192 and _TOKEN.fullmatch(token)


def _name(handle):
    if not isinstance(handle, str) or not _HANDLE.fullmatch(handle):
        raise VaultError(401)
    digest = hashlib.sha256(handle.encode("ascii")).hexdigest()
    return "bridgechat:wb:v2:{" + digest + "}"


def _bytes(value):
    return value.encode("ascii") if isinstance(value, str) else value


class Vault:
    @_private
    def __init__(self, store, key):
        if store is None or not isinstance(key, str) or len(key.strip()) < 32:
            raise VaultError(502)
        derived = HKDF(algorithm=hashes.SHA256(), length=32, salt=None,
                       info=b"BridgeChat/WorkBuddy/v2").derive(key.encode("utf-8"))
        self._cipher = AESGCM(derived)
        self._store = store

    def _seal(self, name, obj):
        nonce = secrets.token_bytes(12)
        raw = json.dumps(obj, separators=(",", ":")).encode("ascii")
        return base64.b64encode(nonce + self._cipher.encrypt(nonce, raw, name.encode("ascii")))

    def _open(self, name, value):
        if not value or len(value) > 32768:
            raise VaultError(502)
        raw = base64.b64decode(value, validate=True)
        return json.loads(self._cipher.decrypt(raw[:12], raw[12:], name.encode("ascii")))

    @_private
    def issue(self, refresh: str) -> str:
        if not _valid(refresh):
            raise VaultError(502)
        for _ in range(3):
            handle = "bc2_" + secrets.token_urlsafe(32)
            name = _name(handle)
            grant = self._seal(name, {"refresh": refresh})
            if self._store.set(name, grant, nx=True, ex=_LIFETIME):
                return handle
        raise VaultError(502)

    @_private
    def revoke(self, handle: str):
        name = _name(handle)
        self._store.delete(name, name + ":reply")

    @_private
    def renew(self, handle: str, exchange) -> dict:
        name = _name(handle)
        cache = name + ":reply"
        # Use a short WATCH transaction to consume the old grant before the
        # upstream call. A crash cannot replay a possibly rotated token.
        with self._store.pipeline() as pipe:
            pipe.watch(name)
            value = _bytes(pipe.get(name))
            if value is None:
                raise VaultError(401)
            grant = self._open(name, value)
            now = int(time.time())
            if "pending" in grant:
                raise VaultError(429 if now - grant["pending"] < _PENDING else 401)
            refresh = grant["refresh"]
            if not _valid(refresh):
                raise VaultError(502)
            cached = pipe.get(cache)
            if cached is not None:
                reply = self._open(cache, cached)
                age = now - reply["issued"]
                if (reply["grant"] == hashlib.sha256(value).hexdigest()
                        and 0 <= age < min(_CACHE, reply["ttl"])):
                    return dict(access_token=reply["access"], refresh_token=handle,
                                expires_in=reply["ttl"] - age)
            marker = self._seal(name, {"pending": now})
            pipe.multi()
            pipe.set(name, marker, xx=True, keepttl=True)
            if not pipe.execute()[0]:
                raise VaultError(401)

        # No pooled connection is held while waiting for WorkBuddy.
        try:
            reply = exchange(refresh)
        except Exception as error:
            status = getattr(error, "status", None)
            if type(status) is not int or not 400 <= status <= 599:
                status = 502
            if status == 401:
                self.revoke(handle)
            else:
                self._finish(name, marker, value, False)
            raise VaultError(status) from None

        access, new, ttl = reply["access_token"], reply["refresh_token"], reply["expires_in"]
        if not (_valid(access) and _valid(new) and access not in (refresh, new, handle)
                and type(ttl) is int and 0 < ttl <= 31 * 86400):
            raise VaultError(502)
        rotated = new != refresh
        updated = self._seal(name, {"refresh": new}) if rotated else value
        result = self._seal(cache, dict(grant=hashlib.sha256(updated).hexdigest(),
                                        issued=int(time.time()), access=access, ttl=ttl))
        self._finish(name, marker, updated, rotated, result, min(_CACHE, ttl))
        return dict(access_token=access, refresh_token=handle, expires_in=ttl)

    def _finish(self, name, marker, value, rotated, result=None, lifetime=0):
        # A concurrent revoke or expiry always wins. An unchanged token keeps
        # its original server-side deadline, including on a failed exchange.
        with self._store.pipeline() as pipe:
            pipe.watch(name)
            if _bytes(pipe.get(name)) != marker:
                raise VaultError(401)
            pipe.multi()
            expiry = {"ex": _LIFETIME} if rotated else {"keepttl": True}
            pipe.set(name, value, xx=True, **expiry)
            if result is not None:
                pipe.set(name + ":reply", result, ex=lifetime)
            if not pipe.execute()[0]:
                raise VaultError(401)
