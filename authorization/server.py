"""BridgeChat WorkBuddy OAuth broker. Never send the provider refresh token to a client.

Use behind a trusted HTTPS reverse proxy. See 部署说明.md.
"""
from collections import deque
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))
from vault import Vault, VaultError
from pages import shell, CSP
from dataclasses import dataclass, field
import hashlib
from http import HTTPStatus
import http.client
import json
import os
import re
import secrets
from socketserver import ThreadingMixIn
import ssl
import threading
import time
from urllib.parse import parse_qsl, urlencode, urlsplit
from wsgiref.simple_server import WSGIRequestHandler, WSGIServer, make_server


HOST = "www.workbuddy.cn"
AUTHORIZE = "https://" + HOST + "/openapi/v2/authorize"
TOKEN_PATH = "/openapi/v2/token"
SCOPES = ("user.localassistant.readable", "user.localassistant.invokable")
COOKIE = "__Host-BridgeChat-WB"
START_TTL = 600
CLAIM_TTL = 300
MAX_BODY = 12288
MAX_REPLY = 65536
MAX_SESSIONS = 64
MAX_EXCHANGES = 4
_RANDOM = re.compile(r"[A-Za-z0-9_-]{43}")
_SECRET = re.compile(r"[A-Za-z0-9._~+/-]+=*")
_ERRORS = {
    400: "请求格式无效。",
    401: "本地助理授权已失效，请从本机工作台重新授权。",
    403: "请求来源或授权校验未通过。",
    404: "未找到服务。",
    409: "授权已发起，请返回本机工作台查看。",
    410: "授权已结束或已过期，请返回本机工作台重新开始。",
    429: "授权服务暂时繁忙，请稍后重试。",
    502: "暂时无法完成官方授权，请返回本机工作台检查。",
    500: "授权未完成，请返回本机工作台检查。",
}


class Refused(Exception):
    def __init__(self, status=400):
        self.status = status
        super().__init__(_ERRORS[status])


def _require(condition, status=400):
    if not condition:
        raise Refused(status)


def _digest(text):
    return hashlib.sha256(text.encode("ascii")).hexdigest()


def _credential(value):
    return isinstance(value, str) and 0 < len(value) <= 8192 and _SECRET.fullmatch(value)


def _json(raw):
    def no_duplicates(pairs):
        data = dict(pairs)
        _require(len(data) == len(pairs))
        return data

    obj = json.loads(raw.decode("utf-8"), object_pairs_hook=no_duplicates)
    _require(type(obj) is dict)
    return obj


def _token_request(form):
    # No ambient proxy, cookies, client authentication headers or redirect handling.
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.load_default_certs()
    conn = http.client.HTTPSConnection(HOST, timeout=5, context=ctx)
    conn.set_debuglevel(0)
    try:
        conn.request("POST", TOKEN_PATH, body=urlencode(form).encode("ascii"), headers={
            "Accept": "application/json", "Content-Type": "application/x-www-form-urlencoded",
            "Accept-Encoding": "identity", "User-Agent": "BridgeChat-Authorization"})
        response = conn.getresponse()
        if response.status in (400, 401, 403):
            raise Refused(401)
        if response.status == 429:
            raise Refused(429)
        _require(response.status == 200, 502)
        _require(response.getheader("Content-Type", "").split(";")[0].lower().strip()
                 == "application/json", 502)
        payload = response.read(MAX_REPLY + 1)
        _require(len(payload) <= MAX_REPLY, 502)
        return _json(payload)
    finally:
        conn.close()


def _credentials(data, previous=None):
    scope = data.get("scope")
    _require(isinstance(scope, str) and sorted(scope.split()) == sorted(SCOPES), 401)
    _require(data.get("token_type") == "Bearer", 502)
    access = data.get("access_token")
    refresh = data.get("refresh_token", previous)
    ttl = data.get("expires_in")
    _require(_credential(access) and _credential(refresh) and access != refresh, 502)
    _require(type(ttl) is int and 0 < ttl <= 31 * 86400, 502)
    return dict(access_token=access, refresh_token=refresh, expires_in=ttl)


def _read_native(env, key):
    _require(not env.get("QUERY_STRING") and not env.get("HTTP_COOKIE")
             and not env.get("HTTP_REFERER") and not env.get("HTTP_AUTHORIZATION")
             and not any(k.startswith("HTTP_SEC_FETCH_") for k in env), 403)
    _require(re.fullmatch(r"application/json(?:;\s*charset=utf-8)?",
                          env.get("CONTENT_TYPE", ""), re.I))
    n = env.get("CONTENT_LENGTH", "")
    _require(re.fullmatch(r"[1-9][0-9]{0,4}", n) and int(n) <= MAX_BODY)
    try:
        raw = env["wsgi.input"].read(int(n))
        _require(len(raw) == int(n))
        obj = _json(raw)
        _require(set(obj) == {key})
        return obj[key]
    except Exception:
        raise Refused() from None


def _cookie(env):
    raw = env.get("HTTP_COOKIE", "")
    _require(len(raw) <= 4096, 403)
    values = [part.strip().partition("=")[2] for part in raw.split(";")
              if part.strip().partition("=")[0] == COOKIE]
    _require(len(values) == 1 and _RANDOM.fullmatch(values[0]), 403)
    return _digest(values[0])


def _set_cookie(value="", age=0):
    return ("Set-Cookie", f"{COOKIE}={value}; Path=/; Max-Age={age}; Secure; HttpOnly; SameSite=Lax")


def _page(message):
    return shell("本地助理授权", message)


@dataclass(repr=False)
class _Transaction:
    until: float
    cookie: str
    state: str = field(default_factory=lambda: secrets.token_urlsafe(32))
    phase: str = "new"
    tokens: dict | None = None
    issued: float = 0


class Application:
    """Zero persistent state. Run exactly one process for a given origin."""
    def __init__(self, origin, client_id, client_secret, *, vault=None, clock=time.monotonic):
        try:
            parsed = urlsplit(origin)
            labels = (parsed.hostname or "").split(".")
            if not (parsed.scheme == "https" and origin == "https://" + parsed.netloc
                    and len(parsed.netloc) <= 253 and len(labels) > 1 and re.fullmatch("[a-z]{2,63}", labels[-1])
                    and labels[-1] not in ("localhost", "local", "localdomain", "localnet", "test", "invalid",
                                           "example", "private", "internal", "corp", "lan", "intranet",
                                           "home", "arpa", "onion", "alt")
                    and all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", s)
                            for s in labels)
                    and parsed.netloc == parsed.hostname
                    and re.fullmatch(r"[A-Za-z0-9_.-]{1,160}", client_id)
                    and re.fullmatch(r"[!-~]{8,2048}", client_secret)):
                raise ValueError()
        except Exception:
            raise ValueError("请检查授权服务的 HTTPS 域名、应用编号和服务端密钥。") from None
        if vault is None:
            raise ValueError("未配置授权存储。")
        self.vault = vault
        self.authority = parsed.netloc
        self.callback = origin + "/callback"
        self._client_id = client_id
        self._secret = client_secret
        self._clock = clock
        self._lock = threading.Lock()
        self._sessions = {}
        self._spent = {}
        self._active = set()
        self._calls = deque()

    def _finish(self, key):
        current = self._sessions.pop(key, None)
        if current:
            current.tokens = None
            current.cookie = current.state = ""
            self._spent[key] = self._clock() + START_TTL

    def purge(self):
        with self._lock:
            now = self._clock()
            for key in [k for k, v in self._sessions.items() if now >= v.until]:
                self._finish(key)
            for key in [k for k, end in self._spent.items() if now >= end]:
                del self._spent[key]
            while self._calls and now - self._calls[0] >= 60:
                self._calls.popleft()

    def _exchange(self, *, code="", refresh=""):
        key = _digest(refresh or code)
        with self._lock:
            _require(len(self._active) < MAX_EXCHANGES and key not in self._active
                     and len(self._calls) < 30, 429)
            self._calls.append(self._clock())
            self._active.add(key)
        try:
            form = dict(client_id=self._client_id, client_secret=self._secret)
            if code:
                form.update(grant_type="authorization_code", code=code, redirect_uri=self.callback)
            else:
                form.update(grant_type="refresh_token", refresh_token=refresh)
            try:
                return _credentials(_token_request(form), refresh or None)
            except Refused as exc:
                raise Refused(exc.status if exc.status in (401, 429) else 502) from None
            except Exception:
                raise Refused(502) from None
        finally:
            with self._lock:
                self._active.discard(key)

    def _start(self, env, query):
        _require(env.get("HTTP_SEC_FETCH_SITE", "none") in ("none", "same-origin")
                 and not env.get("HTTP_REFERER"), 403)
        match = re.fullmatch(r"challenge=([a-f0-9]{64})", query)
        _require(match)
        key, cookie = match[1], secrets.token_urlsafe(32)
        with self._lock:
            _require(key not in self._sessions and key not in self._spent, 409)
            _require(len(self._sessions) < MAX_SESSIONS and len(self._spent) < 256, 429)
            self._sessions[key] = _Transaction(self._clock() + START_TTL, _digest(cookie))
        page = _page("<p>请先核对本机 BridgeChat 窗口显示的八位核对码。</p>"
                     f"<h2><code>{key[:8]}</code></h2>"
                     "<p>只在你刚从本机发起登录、核对码一致且确认是本人账号时继续。"
                     "如果链接来自陌生人或其他设备，请直接关闭本页，切勿代他人授权。</p>"
                     "<p>授权范围包括读取本地助理的在线状态和消息历史，以及发送消息。"
                     "本服务在服务器端加密保管续期令牌，Windows 保存设备凭证和短期访问令牌。仅在信任该服务时继续。</p>"
                     "<p><a href='/confirm' rel='noreferrer'>核对一致，前往 WorkBuddy 登录并授权</a></p><p><a href='/privacy' rel='noreferrer' target='_blank'>了解授权与数据处理</a></p>")
        return 200, page, [_set_cookie(cookie, START_TTL)]

    def _lookup(self, cookie, phase):
        for key, item in self._sessions.items():
            if item.phase == phase and secrets.compare_digest(item.cookie, cookie):
                return key, item
        raise Refused(403)

    def _confirm(self, env, query):
        _require(not query and env.get("HTTP_SEC_FETCH_SITE", "same-origin") in ("none", "same-origin"), 403)
        cookie = _cookie(env)
        with self._lock:
            _, current = self._lookup(cookie, "new")
            current.phase = "consent"
            args = dict(response_type="code", client_id=self._client_id, redirect_uri=self.callback,
                        state=current.state, scope=" ".join(SCOPES), prompt="consent")
        return 302, "", [("Location", AUTHORIZE + "?" + urlencode(args))]

    def _callback(self, env, query):
        cookie = _cookie(env)
        try:
            pairs = parse_qsl(query, keep_blank_values=True, strict_parsing=True,
                              errors="strict", max_num_fields=4)
        except ValueError:
            raise Refused() from None
        fields = dict(pairs)
        _require(len(fields) == len(pairs) and _RANDOM.fullmatch(fields.get("state", "")), 403)
        with self._lock:
            key, current = self._lookup(cookie, "consent")
            _require(secrets.compare_digest(fields["state"], current.state), 403)
            # Consume both state and cookie before any network operation.
            current.phase = "exchanging"
            current.cookie = current.state = ""
        try:
            code = fields.get("code")
            _require(set(fields) == {"code", "state"} and _credential(code) and len(code) <= 2048, 403)
            tokens = self._exchange(code=code)
            with self._lock:
                now = self._clock()
                _require(self._sessions.get(key) is current and now < current.until, 410)
                current.phase, current.tokens, current.issued = "ready", tokens, now
                current.until = now + min(CLAIM_TTL, tokens["expires_in"])
        except Exception:
            with self._lock:
                self._finish(key)
            raise
        return 200, _page("<p>授权成功。请回到刚才发起授权的本机 BridgeChat 核对登录状态。"
                          "如果不是你本人操作，请立即撤销本次授权。</p>"), [_set_cookie()]

    def _claim(self, env):
        proof = _read_native(env, "verifier")
        _require(isinstance(proof, str) and _RANDOM.fullmatch(proof))
        key = _digest(proof)
        with self._lock:
            _require(key not in self._spent, 410)
            current = self._sessions.get(key)
            if not current or current.phase != "ready":
                return 202, {"status": "pending"}, []
            remaining = current.tokens["expires_in"] - int(self._clock() - current.issued)
            tokens = current.tokens
            self._finish(key)
            _require(remaining > 0, 410)
        # The refresh_token field in the Windows protocol is an opaque device
        # handle for 2.3 interoperability. It never contains an upstream credential.
        handle = self.vault.issue(tokens["refresh_token"])
        return 200, dict(access_token=tokens["access_token"], refresh_token=handle,
                         expires_in=remaining), []

    def _route(self, env):
        self.purge()
        _require(env.get("REMOTE_ADDR") in ("127.0.0.1", "::1") and env.get("HTTP_HOST") == self.authority
                 and env.get("HTTP_X_FORWARDED_PROTO") == "https", 403)
        _require("HTTP_ORIGIN" not in env and "HTTP_TRANSFER_ENCODING" not in env
                 and not env.get("HTTP_CONTENT_ENCODING"), 403)
        method, path = env.get("REQUEST_METHOD"), env.get("PATH_INFO")
        query = env.get("QUERY_STRING", "")
        _require(len(query) <= 4096)
        if method == "GET":
            if path == "/privacy" and not query:
                from pages import landing
                return 200, landing(True, True), []
            _require(env.get("CONTENT_LENGTH", "") in ("", "0"))
            if path == "/start":
                return self._start(env, query)
            if path == "/confirm":
                return self._confirm(env, query)
            if path == "/callback":
                return self._callback(env, query)
        if method == "POST":
            if path == "/claim":
                return self._claim(env)
            if path in ("/refresh", "/revoke"):
                handle = _read_native(env, "refresh_token")
                _require(isinstance(handle, str) and re.fullmatch(r"bc2_[A-Za-z0-9_-]{43}", handle))
                if path == "/revoke":
                    self.vault.revoke(handle)
                    return 200, {"status": "removed"}, []
                return 200, self.vault.renew(handle, lambda token: self._exchange(refresh=token)), []
        raise Refused(404)

    def __call__(self, env, start_response):
        try:
            code, body, extra = self._route(env)
        except Exception as error:
            code = error.status if isinstance(error, (Refused, VaultError)) and error.status in _ERRORS else 500
            extra = []
            if env.get("REQUEST_METHOD") == "GET":
                body = _page("<p>" + _ERRORS[code] + "</p><p>仅接受本人从本机工作台发起的授权。</p>")
            else:
                body = {"error": _ERRORS[code]}
        native = isinstance(body, dict)
        if native:
            body = json.dumps(body, ensure_ascii=False, separators=(",", ":"))
        data = body.encode("utf-8")
        headers = [("Content-Type", ("application/json" if native else "text/html") + "; charset=utf-8"),
                   ("Content-Length", str(len(data))), ("Cache-Control", "no-store"),
                   ("Referrer-Policy", "no-referrer"), ("X-Content-Type-Options", "nosniff"),
                   ("X-Frame-Options", "DENY"), ("Cross-Origin-Resource-Policy", "same-origin"),
                   ("Content-Security-Policy", CSP)]
        start_response(f"{code} {HTTPStatus(code).phrase}", headers + extra)
        return [data]


class _Discard:
    def write(self, text):
        return len(text)

    def flush(self):
        pass


class _PrivateHandler(WSGIRequestHandler):
    def log_message(self, *args):
        pass

    def get_stderr(self):
        return _Discard()

    def send_error(self, code, *args, **kwargs):
        super().send_error(code, "Request refused", "Request refused")


class _LocalServer(ThreadingMixIn, WSGIServer):
    daemon_threads = True
    request_queue_size = 8

    def __init__(self, *args, **kwargs):
        self._slots = threading.BoundedSemaphore(8)
        super().__init__(*args, **kwargs)

    def get_request(self):
        sock, addr = super().get_request()
        sock.settimeout(12)
        return sock, addr

    def process_request(self, request, client_address):
        if not self._slots.acquire(False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except Exception:
            self._slots.release()
            self.shutdown_request(request)

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._slots.release()

    def handle_error(self, *args):
        pass

    def service_actions(self):
        self.get_app().purge()


def create_app():
    import redis
    store = redis.Redis.from_url(os.environ["BRIDGECHAT_REDIS_URL"], socket_timeout=3,
                                 socket_connect_timeout=3)
    store.ping()
    return Application(os.environ.get("BRIDGECHAT_ORIGIN", ""),
                       os.environ.get("WORKBUDDY_CLIENT_ID", ""),
                       os.environ.get("WORKBUDDY_CLIENT_SECRET", ""),
                       vault=Vault(store, os.environ["BRIDGECHAT_SEALING_KEY"]))


if __name__ == "__main__":
    try:
        app = create_app()
        with make_server("127.0.0.1", 8769, app, _LocalServer, _PrivateHandler) as local:
            local.serve_forever()
    except KeyboardInterrupt:
        pass
    except Exception:
        raise SystemExit("服务未启动。请检查授权配置、反向代理和本机监听端口。") from None
