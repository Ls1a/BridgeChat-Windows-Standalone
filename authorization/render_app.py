"""Single-process Render entry point. Only deploy behind Render's TLS proxy.

The private network of this service must belong to the same trust boundary.
Do not expose the Waitress socket directly or reuse this adapter off Render.
"""
from collections import deque
from http import HTTPStatus
import json
import logging
import os
from pathlib import Path
import re
import sys
import threading
import time

if __name__ == "__main__":
    # Isolated mode (-I) omits the script directory. Trust only the shipped modules.
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    logging.disable(logging.CRITICAL)

import redis
from redis.backoff import NoBackoff
from redis.retry import Retry
import waitress

import pages
import server
import vault


_HOST = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.onrender\.com")
_INTERNAL = re.compile(r"redis://red-[a-z0-9]{1,59}:6379")
_PUBLIC = {"/", "/privacy", "/healthz"}
_AUTH = {"GET": {"/start", "/confirm", "/callback"},
         "POST": {"/claim", "/refresh", "/revoke"}}
_LIMIT = 240
_HEADERS = [
    ("Cache-Control", "no-store"),
    ("Referrer-Policy", "no-referrer"),
    ("X-Content-Type-Options", "nosniff"),
    ("X-Frame-Options", "DENY"),
    ("Cross-Origin-Resource-Policy", "same-origin"),
    ("Content-Security-Policy", pages.CSP),
]


def _reply(env, start, code, body=None):
    if body is None:
        body = {"error": "服务尚未就绪。" if code == 503 else "请求未通过。"}
    mime = "text/html"
    if isinstance(body, dict):
        mime = "application/json"
        body = json.dumps(body, ensure_ascii=False, separators=(",", ":"))
    data = body.encode("utf-8")
    headers = _HEADERS + [("Content-Type", mime + "; charset=utf-8"),
                          ("Content-Length", str(len(data)))]
    if code == 429:
        headers.append(("Retry-After", "60"))
    start(f"{code} {HTTPStatus(code).phrase}", headers)
    return [b"" if env.get("REQUEST_METHOD") == "HEAD" else data]


class RenderApp:
    def __init__(self, host, backend=None, store=None):
        self.host = host
        self.backend = backend
        self.store = store
        self._calls = deque()
        self._lock = threading.Lock()

    def _admit(self):
        # One rolling budget across all paths and peers. Never trust client IP headers.
        with self._lock:
            now = time.monotonic()
            while self._calls and now - self._calls[0] >= 60:
                self._calls.popleft()
            if len(self._calls) >= _LIMIT:
                return False
            self._calls.append(now)
            return True

    def _ready(self):
        if self.backend is None:
            return False
        try:
            return self.store.ping() is True
        except Exception:
            return False

    def __call__(self, env, start):
        if not self._admit():
            return _reply(env, start, 429)
        path = env.get("PATH_INFO", "")
        method = env.get("REQUEST_METHOD")
        proto = env.get("HTTP_X_FORWARDED_PROTO")
        if (env.get("HTTP_HOST") != self.host or env.get("SCRIPT_NAME")
                or not (proto == "https" or (path == "/healthz" and proto is None))):
            return _reply(env, start, 403)
        if "HTTP_TRANSFER_ENCODING" in env or env.get("HTTP_CONTENT_ENCODING"):
            return _reply(env, start, 400)
        length = env.get("CONTENT_LENGTH") or "0"
        if not re.fullmatch(r"0|[1-9][0-9]{0,4}", length) or int(length) > server.MAX_BODY:
            return _reply(env, start, 413)
        query = env.get("QUERY_STRING", "")
        if len(query) > 4096:
            return _reply(env, start, 414)
        if (method in {"GET", "HEAD"} and length != "0") or (method == "POST" and query):
            return _reply(env, start, 400)
        if method in {"GET", "HEAD"} and path in _PUBLIC:
            if query:
                return _reply(env, start, 400)
            ready = self._ready()
            if path == "/healthz":
                return _reply(env, start, 200, {"status": "ready" if ready else "setup"})
            return _reply(env, start, 200, pages.landing(ready, path == "/privacy"))
        if path not in _AUTH.get(method, ()):
            return _reply(env, start, 404)
        if "HTTP_ORIGIN" in env:
            return _reply(env, start, 403)
        if not self._ready():
            return _reply(env, start, 503)
        # Adapt the checked Render proxy boundary to server.Application's
        # loopback reverse-proxy contract. Discard all other forwarded fields.
        local = {k: v for k, v in env.items() if not k.startswith("HTTP_X_FORWARDED_")
                 and k not in {"HTTP_FORWARDED", "HTTP_X_REAL_IP"}}
        local.update(REMOTE_ADDR="127.0.0.1", HTTP_X_FORWARDED_PROTO="https",
                     SERVER_NAME=self.host, SERVER_PORT="443")
        local["wsgi.url_scheme"] = "https"
        return self.backend(local, start)


def create_app(environ=None):
    config = os.environ if environ is None else environ
    host = config.get("RENDER_EXTERNAL_HOSTNAME", "")
    if not _HOST.fullmatch(host):
        raise ValueError("Render 服务域名无效。")
    url = config.get("BRIDGECHAT_REDIS_URL", "")
    key = config.get("BRIDGECHAT_SEALING_KEY", "")
    client = config.get("WORKBUDDY_CLIENT_ID", "")
    secret = config.get("WORKBUDDY_CLIENT_SECRET", "")
    if not (config.get("BRIDGECHAT_ENABLED") == "yes" and client and secret
            and key and _INTERNAL.fullmatch(url)):
        return RenderApp(host)
    try:
        store = redis.Redis.from_url(
            url, decode_responses=False, socket_connect_timeout=1.5, socket_timeout=1.5,
            max_connections=10, retry=Retry(NoBackoff(), 0))
        backend = server.Application("https://" + host, client, secret,
                                     vault=vault.Vault(store, key))
    except (ValueError, vault.VaultError):
        return RenderApp(host)
    return RenderApp(host, backend, store)


def main():
    port = os.environ.get("PORT", "10000")
    if not re.fullmatch(r"[1-9][0-9]{0,4}", port) or int(port) > 65535:
        raise ValueError("Render 监听端口无效。")
    app = create_app()
    stop = threading.Event()

    def clean():
        while not stop.wait(15):
            app.backend.purge()

    if app.backend is not None:
        threading.Thread(target=clean, daemon=True).start()
    try:
        # Preserve the raw X-Forwarded-Proto for the exact check above.
        # Waitress must not rewrite Host, scheme or peer from proxy headers.
        waitress.serve(app, host="0.0.0.0", port=int(port), threads=6, ident="",
                       clear_untrusted_proxy_headers=False, expose_tracebacks=False,
                       log_socket_errors=False, connection_limit=64, channel_timeout=20,
                       max_request_header_size=16384, max_request_body_size=server.MAX_BODY + 1)
    finally:
        stop.set()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
    except Exception:
        raise SystemExit("服务未启动，请检查 Render 服务配置。") from None
