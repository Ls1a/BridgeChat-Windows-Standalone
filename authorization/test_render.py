"""Render adapter tests with synthetic settings, loopback and no external services."""
import http.client
import io
import json
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import render_app as adapter


HOST = "bridgechat-fixture.onrender.com"
SETTINGS = dict(RENDER_EXTERNAL_HOSTNAME=HOST, BRIDGECHAT_ENABLED="yes",
                BRIDGECHAT_REDIS_URL="redis://red-fake123:6379", BRIDGECHAT_SEALING_KEY="A"*64,
                WORKBUDDY_CLIENT_ID="app_synthetic", WORKBUDDY_CLIENT_SECRET="synthetic-secret")


def call(app, path="/healthz", method="GET", body=b"", **overrides):
    env = {"HTTP_HOST": HOST, "HTTP_X_FORWARDED_PROTO": "https", "PATH_INFO": path,
           "REQUEST_METHOD": method, "REMOTE_ADDR": "192.0.2.3", "QUERY_STRING": "",
           "wsgi.input": io.BytesIO(body), "CONTENT_TYPE": "application/json",
           "CONTENT_LENGTH": str(len(body))}
    env.update(overrides)
    status = []

    def start(code, headers):
        status.extend((int(code.split()[0]), dict(headers)))

    data = b"".join(app({k: v for k, v in env.items() if v is not None}, start))
    return *status, data


class RenderTests(unittest.TestCase):
    def setUp(self):
        self.connect = self.enterContext(patch.object(adapter.redis.Redis, "from_url"))
        self.store = self.connect.return_value
        self.store.ping.return_value = True

    def test_host_must_be_one_render_service(self):
        for host in ("", "onrender.com", "-bad.onrender.com", "bad-.onrender.com",
                     "a.b.onrender.com", HOST + ".example", HOST + ":443", HOST + "\n"):
            with self.subTest(host=host), self.assertRaises(ValueError):
                adapter.create_app(dict(SETTINGS, RENDER_EXTERNAL_HOSTNAME=host))
        self.connect.assert_not_called()

    def test_setup_has_no_authorization_surface(self):
        for field, value in (("BRIDGECHAT_ENABLED", "true"), ("WORKBUDDY_CLIENT_ID", ""),
                             ("WORKBUDDY_CLIENT_SECRET", ""), ("WORKBUDDY_CLIENT_ID", "@"),
                             ("WORKBUDDY_CLIENT_SECRET", "short"), ("BRIDGECHAT_SEALING_KEY", "bad"),
                             ("BRIDGECHAT_REDIS_URL", "")):
            with self.subTest(field=field):
                app = adapter.create_app({**SETTINGS, field: value})
                self.assertEqual(json.loads(call(app)[2]), {"status": "setup"})
                for method, paths in adapter._AUTH.items():
                    for path in paths:
                        self.assertEqual(call(app, path, method)[0], 503)
        self.store.ping.assert_not_called()

    def test_no_external_redis(self):
        for url in ("rediss://red-example:6379", "redis://red-example.com:6379",
                    "redis://example@red-abc:6379", "redis://red-abc:6379/0?db=1",
                    "redis://red-abc:6379" "@external.example", "redis://red-abc:6380",
                    "redis://127.0.0.1:6379", "redis://red-abc%2eexample:6379"):
            with self.subTest(url=url):
                app = adapter.create_app(dict(SETTINGS, BRIDGECHAT_REDIS_URL=url))
                self.assertIsNone(app.backend)
        self.connect.assert_not_called()

    def test_setup_and_ready_pages(self):
        for enabled in (False, True):
            app = adapter.create_app(SETTINGS if enabled else {"RENDER_EXTERNAL_HOSTNAME": HOST})
            for path in ("/", "/privacy"):
                status, headers, body = call(app, path)
                self.assertEqual(status, 200)
                self.assertEqual(headers["Content-Security-Policy"], adapter.pages.CSP)
                self.assertEqual(headers["Cache-Control"], "no-store")
                self.assertEqual(body.decode(), adapter.pages.landing(enabled, path == "/privacy"))
                for name in ("WORKBUDDY_CLIENT_SECRET", "BRIDGECHAT_SEALING_KEY", "BRIDGECHAT_REDIS_URL"):
                    self.assertNotIn(SETTINGS[name].encode(), body)
                self.assertEqual(call(app, path, "HEAD")[2], b"")
            self.assertEqual(json.loads(call(app, HTTP_X_FORWARDED_PROTO=None)[2]),
                             {"status": "ready" if enabled else "setup"})

    def test_store_failure_blocks_auth_then_recovers(self):
        app = adapter.create_app(SETTINGS)
        self.assertEqual(self.connect.call_args.args, (SETTINGS["BRIDGECHAT_REDIS_URL"],))
        self.store.ping.side_effect = RuntimeError("do not expose")
        self.assertEqual(json.loads(call(app)[2]), {"status": "setup"})
        code, _, body = call(app, "/start")
        self.assertEqual(code, 503)
        self.assertNotIn(b"do not expose", body)
        self.store.ping.side_effect = None
        self.assertEqual(json.loads(call(app)[2]), {"status": "ready"})

    def test_transport_and_path_constraints(self):
        app = adapter.create_app(SETTINGS)
        for proto in (None, "http", "https,http", "https, https", "HTTPS"):
            self.assertEqual(call(app, "/start", HTTP_X_FORWARDED_PROTO=proto)[0], 403)
        self.assertEqual(call(app, HTTP_HOST="other.onrender.com", HTTP_X_FORWARDED_HOST=HOST)[0], 403)
        self.assertEqual(call(app, HTTP_X_FORWARDED_PROTO="http")[0], 403)
        for method, path in (("POST", "/start"), ("GET", "/claim"), ("HEAD", "/confirm"),
                             ("GET", "/callback/"), ("GET", "//privacy"), ("GET", "/.env")):
            self.assertEqual(call(app, path, method)[0], 404)
        self.assertEqual(call(app, "/start", QUERY_STRING="x"*4097)[0], 414)
        self.assertEqual(call(app, "/start", HTTP_ORIGIN="https://" + HOST)[0], 403)
        self.assertEqual(call(app, "/start", HTTP_TRANSFER_ENCODING="chunked")[0], 400)
        self.assertEqual(call(app, "/start", HTTP_CONTENT_ENCODING="gzip")[0], 400)
        self.assertEqual(call(app, "/claim", "POST", body=b"x"*12289)[0], 413)
        self.assertEqual(call(app, "/claim", "POST", QUERY_STRING="extra")[0], 400)
        self.assertEqual(call(app, "/privacy", body=b"x")[0], 400)
        self.store.ping.assert_not_called()

    def test_real_routes_with_render_proxy(self):
        app = adapter.create_app(SETTINGS)
        query = "challenge=" + "a"*64
        code, headers, _ = call(app, "/start", QUERY_STRING=query, HTTP_X_FORWARDED_HOST="ignored")
        self.assertEqual(code, 200)
        cookie = headers["Set-Cookie"].split(";")[0]
        code, headers, _ = call(app, "/confirm", HTTP_COOKIE=cookie)
        self.assertEqual(code, 302)
        self.assertIn("redirect_uri=https%3A%2F%2F" + HOST + "%2Fcallback", headers["Location"])
        self.assertEqual(call(app, "/callback")[0], 403)
        body = json.dumps({"verifier": "C"*43}).encode()
        self.assertEqual(call(app, "/claim", "POST", body)[0], 202)
        self.assertEqual(call(app, "/claim", "POST", body, HTTP_COOKIE=cookie)[0], 403)
        for path in ("/refresh", "/revoke"):
            self.assertEqual(call(app, path, "POST", b"{}")[0], 400)

    def test_budget_is_shared_and_expires(self):
        app = adapter.create_app({"RENDER_EXTERNAL_HOSTNAME": HOST})
        with patch.object(adapter, "_LIMIT", 2), patch.object(adapter.time, "monotonic") as clock:
            clock.return_value = 100
            self.assertEqual(call(app)[0], 200)
            self.assertEqual(call(app, "/start")[0], 503)
            self.assertEqual(call(app, "/", HTTP_X_FORWARDED_FOR="192.0.2.100")[0], 429)
            clock.return_value = 160
            self.assertEqual(call(app, "/")[0], 200)

    def test_waitress_on_private_ephemeral_port(self):
        config = {"RENDER_EXTERNAL_HOSTNAME": HOST, "PORT": "18009"}
        with patch.object(adapter, "os", SimpleNamespace(environ=config)), \
                patch.object(adapter.waitress, "serve") as serve:
            adapter.main()
        args, opts = serve.call_args
        self.assertEqual((opts["host"], opts["port"]), ("0.0.0.0", 18009))
        self.assertFalse(opts["expose_tracebacks"])
        opts.update(host="127.0.0.1", port=0, map={}, asyncore_loop_timeout=0.05)
        service = adapter.waitress.create_server(*args, **opts)
        thread = threading.Thread(target=service.run, daemon=True)
        thread.start()
        try:
            for proto, expected in (("https", 200), ("http", 403), ("https, http", 403)):
                conn = http.client.HTTPConnection("127.0.0.1", int(service.effective_port), timeout=3)
                try:
                    conn.request("GET", "/", headers={"Host": HOST, "X-Forwarded-Proto": proto,
                                                       "Connection": "close"})
                    response = conn.getresponse()
                    self.assertEqual(response.status, expected)
                    response.read()
                finally:
                    conn.close()
        finally:
            service.close()
            service.task_dispatcher.shutdown()
            thread.join(2)
        self.assertFalse(thread.is_alive())


if __name__ == "__main__":
    unittest.main()
