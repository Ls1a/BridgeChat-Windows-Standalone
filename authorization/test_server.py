"""Offline WSGI contract tests. All credentials, browsers and WorkBuddy replies are fake."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stderr, redirect_stdout
import hashlib
import io
import json
from pathlib import Path
import ssl
import sys
import threading
import unittest
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlencode, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
import server as s
from test_vault import Store

DOMAIN = "login.example.org"
ORIGIN = "https://" + DOMAIN
APP = "demo-only"
SECRET = "synthetic-client-secret-!"
ACCESS = "synthetic-access-only"
REFRESH = "synthetic-refresh-only"
CODE = "fake-authorization-code"
PROOF = "A" * 43
CHALLENGE = hashlib.sha256(PROOF.encode()).hexdigest()
SCOPES = "user.localassistant.readable user.localassistant.invokable"
FAKE = "untrusted-upstream-message"


def token(**options):
    data = dict(token_type="Bearer", access_token=ACCESS, refresh_token=REFRESH, expires_in=3600,
                scope=SCOPES, open_id=FAKE, untrusted_extra=FAKE)
    data.update(options)
    return data


class Authorization(unittest.TestCase):
    def setUp(self):
        self.now = 1000
        self.vault = s.Vault(Store(), "s"*32)
        self.handle = self.vault.issue(REFRESH)
        self.other = self.vault.issue(OTHER)
        self.app = s.Application(ORIGIN, APP, SECRET, vault=self.vault, clock=lambda: self.now)
        transport = patch.object(s.http.client, "HTTPSConnection")
        self.net = transport.start()
        self.addCleanup(transport.stop)
        certs = patch.object(ssl.SSLContext, "load_default_certs", return_value=None)
        certs.start()
        self.addCleanup(certs.stop)
        self.connection = self.net.return_value
        self.reply = self.connection.getresponse.return_value
        self.reply.status = 200
        self.reply.getheader.return_value = "application/json; charset=utf-8"
        self.reply.read.return_value = json.dumps(token()).encode()

    def request(self, path, payload=None, query="", cookie="", extra=None, method=None):
        body = b"" if payload is None else payload if isinstance(payload, bytes) else json.dumps(payload).encode()
        env = {"REMOTE_ADDR": "127.0.0.1", "HTTP_HOST": DOMAIN, "HTTP_X_FORWARDED_PROTO": "https",
               "PATH_INFO": path, "QUERY_STRING": query,
               "REQUEST_METHOD": method or ("POST" if payload is not None else "GET"),
               "CONTENT_TYPE": "application/json; charset=utf-8", "CONTENT_LENGTH": str(len(body)),
               "wsgi.input": io.BytesIO(body)}
        if cookie:
            env["HTTP_COOKIE"] = cookie
        env.update(extra or {})
        result = {}
        data = b"".join(self.app(env, lambda status, headers:
                                 result.update(status=int(status[:3]), headers=dict(headers))))
        headers = result["headers"]
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertEqual(headers["Referrer-Policy"], "no-referrer")
        self.assertEqual(headers["X-Frame-Options"], "DENY")
        self.assertFalse(any(name.lower().startswith("access-control") for name in headers))
        self.assertEqual(int(headers["Content-Length"]), len(data))
        text = data.decode()
        if env["REQUEST_METHOD"] == "GET" or result["status"] != 200:
            for secret in (SECRET, ACCESS, REFRESH, PROOF, CODE, FAKE):
                self.assertNotIn(secret, text + str(headers))
        return result["status"], headers, text

    def start(self, proof=PROOF):
        key = hashlib.sha256(proof.encode()).hexdigest()
        status, headers, html = self.request("/start", query="challenge=" + key)
        self.assertEqual(status, 200)
        self.assertIn(key[:8], html)
        self.assertNotIn(key, html)
        self.assertIn("陌生人", html)
        cookie = headers["Set-Cookie"]
        for part in ("__Host-", "Path=/", "Secure", "HttpOnly", "SameSite=Lax"):
            self.assertIn(part, cookie)
        self.assertNotIn("Domain=", cookie)
        return cookie.split(";")[0]

    def authorize(self, proof=PROOF):
        cookie = self.start(proof)
        status, headers, _ = self.request("/confirm", cookie=cookie,
                                           extra={"HTTP_SEC_FETCH_SITE": "same-origin"})
        self.assertEqual(status, 302)
        url = urlsplit(headers["Location"])
        self.assertEqual((url.scheme, url.netloc, url.path),
                         ("https", "www.workbuddy.cn", "/openapi/v2/authorize"))
        fields = parse_qs(url.query)
        state = fields.pop("state")[0]
        self.assertRegex(state, r"^[A-Za-z0-9_-]{43}$")
        self.assertNotIn(state, cookie)
        self.assertEqual(fields, dict(response_type=["code"], redirect_uri=[ORIGIN + "/callback"],
                                      scope=[SCOPES], client_id=[APP], prompt=["consent"]))
        return cookie, state

    def callback(self, cookie, state):
        return self.request("/callback", query=urlencode(dict(state=state, code=CODE)), cookie=cookie)

    def claim(self, verifier=PROOF):
        return self.request("/claim", {"verifier": verifier})

    def test_browser_confirmation_issuer_and_one_time_native_claim(self):
        self.assertEqual(self.claim()[0], 202)
        cookie, state = self.authorize()
        self.assertEqual(self.claim()[0], 202)
        status, headers, page = self.callback(cookie, state)
        self.assertEqual(status, 200)
        self.assertIn("Max-Age=0", headers["Set-Cookie"])
        self.assertIn("本机", page)
        self.assertEqual(self.claim("B" * 43)[0], 202)
        self.now += 20
        status, _, data = self.claim()
        self.assertEqual(status, 200)
        result = json.loads(data)
        handle = result.pop("refresh_token")
        self.assertRegex(handle, r"^bc2_[A-Za-z0-9_-]{43}$")
        self.assertNotIn(REFRESH, data)
        self.assertEqual(result, dict(access_token=ACCESS, expires_in=3580))
        self.assertEqual(self.claim()[0], 410)
        self.assertFalse(self.app._sessions)
        self.assertEqual(self.callback(cookie, state)[0], 403)
        self.net.assert_called_once()
        call = self.net.call_args
        self.assertEqual(call.args[0], "www.workbuddy.cn")
        self.assertTrue(call.kwargs["context"].check_hostname)
        self.assertEqual(call.kwargs["context"].verify_mode, ssl.CERT_REQUIRED)
        self.assertLessEqual(call.kwargs["timeout"], 8)
        self.connection.set_debuglevel.assert_called_once_with(0)
        self.connection.request.assert_called_once()
        request = self.connection.request.call_args
        self.assertEqual(request.args, ("POST", "/openapi/v2/token"))
        self.assertEqual(request.kwargs["headers"]["Content-Type"], "application/x-www-form-urlencoded")
        self.assertNotIn(SECRET, repr(request.kwargs["headers"]))
        self.assertEqual(parse_qs(request.kwargs["body"].decode()),
                         dict(code=[CODE], client_id=[APP], client_secret=[SECRET],
                              grant_type=["authorization_code"], redirect_uri=[ORIGIN + "/callback"]))
        self.connection.close.assert_called_once()

    def test_requires_matching_cookie_and_state_before_exchange(self):
        a, first = self.authorize()
        b, second = self.authorize("C" * 43)
        self.assertNotEqual(first, second)
        for cookie, state in (("", first), (a, second), (b, first), (a+"; "+a, first), (a, "Z"*43)):
            self.assertEqual(self.callback(cookie, state)[0], 403)
        self.assertEqual(self.request("/confirm", cookie=a)[0], 403)
        self.assertEqual(self.request("/start", query="challenge="+CHALLENGE)[0], 409)
        self.assertEqual(self.request("/callback", cookie=a,
                                      query="state="+first+"&state="+first+"&code=demo")[0], 403)
        self.net.assert_not_called()
        self.assertEqual(self.callback(a, first)[0], 200)
        self.assertEqual(self.callback(a, first)[0], 403)
        self.assertEqual(self.callback(b, second)[0], 200)
        self.assertEqual(self.net.call_count, 2)

    def test_callback_denial_consumed_and_transactions_expire_without_requests(self):
        cookie, state = self.authorize()
        self.assertEqual(self.request("/callback", cookie=cookie, query="state="+state+"&error=denied")[0], 403)
        self.assertEqual(self.claim()[0], 410)
        self.assertEqual(self.callback(cookie, state)[0], 403)
        self.net.assert_not_called()
        other = "X"*43
        cookie, state = self.authorize(other)
        self.now += s.START_TTL
        self.app.purge()
        self.assertEqual(self.callback(cookie, state)[0], 403)
        self.assertEqual(self.claim(other)[0], 410)
        third = "Y"*43
        cookie, state = self.authorize(third)
        self.assertEqual(self.callback(cookie, state)[0], 200)
        self.now += s.CLAIM_TTL
        self.app.purge()
        self.assertFalse(self.app._sessions)
        self.assertEqual(self.claim(third)[0], 410)

    def test_parallel_callback_and_claim_are_single_use(self):
        cookie, state = self.authorize()
        with ThreadPoolExecutor(max_workers=6) as pool:
            statuses = list(pool.map(lambda _: self.callback(cookie, state)[0], range(8)))
            self.assertEqual(sorted(statuses), [200]+[403]*7)
            answers = list(pool.map(lambda _: self.claim()[0], range(12)))
            self.assertEqual(sorted(answers), [200]+[410]*11)
        self.net.assert_called_once()

    def test_refresh_rotation_or_original_only_and_no_storage(self):
        for rotate in (True, False):
            response = token(scope=" ".join(reversed(SCOPES.split())))
            if not rotate:
                del response["refresh_token"]
            self.reply.read.return_value = json.dumps(response).encode()
            previous = "synthetic-previous-token"
            handle = self.vault.issue(previous)
            status, _, data = self.request("/refresh", {"refresh_token": handle})
            self.assertEqual(status, 200)
            self.assertEqual(json.loads(data), dict(access_token=ACCESS, refresh_token=handle, expires_in=3600))
            self.assertEqual(parse_qs(self.connection.request.call_args.kwargs["body"].decode()),
                             dict(grant_type=["refresh_token"], refresh_token=[previous], client_id=[APP],
                                  client_secret=[SECRET]))
            self.assertFalse(self.app._active or self.app._sessions)
            self.assertNotIn(REFRESH, str(vars(self.app)))

    def test_reject_origin_browser_headers_nonlocal_clients_or_wrong_proxy(self):
        for extra in ({"HTTP_ORIGIN": "null"}, {"HTTP_ORIGIN": ORIGIN}, {"HTTP_SEC_FETCH_SITE": "same-origin"},
                      {"HTTP_REFERER": ORIGIN}, {"HTTP_COOKIE": "session=example"},
                      {"HTTP_X_FORWARDED_PROTO": "http"}, {"HTTP_HOST": "other.example.org"},
                      {"REMOTE_ADDR": "192.0.2.1"}, {"HTTP_TRANSFER_ENCODING": "chunked"},
                      {"HTTP_CONTENT_ENCODING": "gzip"}):
            self.assertEqual(self.request("/refresh", {"refresh_token": REFRESH}, extra=extra)[0], 403)
        self.assertEqual(self.request("/start", query="challenge=" + CHALLENGE,
                                      extra={"HTTP_SEC_FETCH_SITE": "cross-site"})[0], 403)
        self.assertEqual(self.request("/claim", method="OPTIONS")[0], 404)
        self.net.assert_not_called()

    def test_bad_body_content_type_lengths_and_names(self):
        for payload in [dict(refresh_token=REFRESH, url="https://example.test"),
                        dict(refresh_token=[]), dict(refresh_token="x"*8193),
                        dict(refresh_token="bad\r\nheader"), b"{", b"[]", b"x"*(s.MAX_BODY+1),
                        b'{"refresh_token":"first","refresh_token":"second"}']:
            self.assertEqual(self.request("/refresh", payload)[0], 400)
        for extra in ({"CONTENT_TYPE": "text/plain"}, {"CONTENT_LENGTH": "0"},
                      {"CONTENT_LENGTH": "10240"}, {"CONTENT_LENGTH": "-3"}):
            self.assertEqual(self.request("/claim", {"verifier": PROOF}, extra=extra)[0], 400)
        for verifier in ("", True, "A"*44, "!"*43, "X"*42):
            self.assertEqual(self.claim(verifier)[0], 400)
        for value in (CHALLENGE.upper(), CHALLENGE+"&next=https://example.test", CHALLENGE[:-1]):
            self.assertEqual(self.request("/start", query="challenge="+value)[0], 400)
        self.net.assert_not_called()

    def test_never_follow_redirects_or_log_diagnostics(self):
        stream = io.StringIO()
        with redirect_stdout(stream), redirect_stderr(stream):
            for index, status in enumerate((301, 302, 307, 401, 403, 429, 503), 1):
                self.reply.status = status
                self.reply.read.return_value = (FAKE + SECRET).encode()
                code, _, _ = self.request("/refresh", dict(refresh_token=self.vault.issue(REFRESH)))
                self.assertEqual(code, {401:401, 403:401, 429:429}.get(status, 502))
                self.assertEqual(self.net.call_count, index)
            self.reply.read.assert_not_called()
            self.connection.getresponse.side_effect = TimeoutError(SECRET + FAKE)
            self.assertEqual(self.request("/refresh", dict(refresh_token=self.vault.issue(REFRESH)))[0], 502)
            self.assertEqual(self.net.call_count, 8)
        self.assertEqual(stream.getvalue(), "")

    def test_scope_downgrade_or_additional_permissions_rejected(self):
        for scope in (None, "", SCOPES.split()[0], SCOPES+" user.task.readable", SCOPES+" "+SCOPES):
            self.reply.read.return_value = json.dumps(token(scope=scope)).encode()
            self.assertEqual(self.request("/refresh", dict(refresh_token=self.vault.issue(REFRESH)))[0], 401)
        cookie, state = self.authorize()
        self.assertEqual(self.callback(cookie, state)[0], 401)
        self.assertEqual(self.claim()[0], 410)

    def test_invalid_upstream_reply_cannot_reach_native_client(self):
        for change in ({"token_type": "Basic"}, {"access_token": REFRESH}, {"expires_in": 0},
                       {"expires_in": True}, {"expires_in": 32*86400}, {"access_token": "invalid token"},
                       {"refresh_token": "x"*8193}):
            self.reply.read.return_value = json.dumps(token(**change)).encode()
            self.assertEqual(self.request("/refresh", dict(refresh_token=self.vault.issue(REFRESH)))[0], 502)
        for raw in (b"x"*(s.MAX_REPLY+1), b"{", b"not json", b"[]"):
            self.reply.read.return_value = raw
            self.assertEqual(self.request("/refresh", dict(refresh_token=self.vault.issue(REFRESH)))[0], 502)
        self.reply.getheader.return_value = "text/plain"
        self.assertEqual(self.request("/refresh", dict(refresh_token=self.vault.issue(REFRESH)))[0], 502)

    def test_concurrent_refresh_and_request_budgets(self):
        started, release = threading.Event(), threading.Event()

        def block(_form):
            started.set()
            release.wait(3)
            return token()

        with patch.object(s, "_token_request", side_effect=block) as exchange, ThreadPoolExecutor(1) as pool:
            pending = pool.submit(self.request, "/refresh", dict(refresh_token=self.handle))
            try:
                self.assertTrue(started.wait(1))
                self.assertEqual(self.request("/refresh", dict(refresh_token=self.handle))[0], 429)
                with patch.object(s, "MAX_EXCHANGES", 1):
                    self.assertEqual(self.request("/refresh", dict(refresh_token=self.other))[0], 429)
            finally:
                release.set()
            self.assertEqual(pending.result(timeout=2)[0], 200)
            exchange.assert_called_once()
        with patch.object(s, "MAX_SESSIONS", 1):
            self.start()
            self.assertEqual(self.request("/start", query="challenge="+"0"*64)[0], 429)

    def test_revoke_handle_and_reject_upstream_tokens(self):
        self.assertEqual(self.request("/refresh", dict(refresh_token=REFRESH))[0],400)
        self.assertEqual(self.request("/revoke", dict(refresh_token=self.handle))[0],200)
        self.assertEqual(self.request("/refresh", dict(refresh_token=self.handle))[0],401)
        self.assertEqual(self.request("/refresh", dict(refresh_token=self.other))[0],200)
        self.net.assert_called_once()

    def test_bad_origin_or_missing_admin_credentials(self):
        for issuer in ("http://"+DOMAIN, ORIGIN+"/callback", ORIGIN+":443", "https://127.0.0.1",
                       "https://login.example.local", ORIGIN+"?test", "https://user:pass@"+DOMAIN,
                       ORIGIN+"\n", "", "https://localhost"):
            with self.assertRaises(ValueError) as error:
                s.Application(issuer, APP, SECRET)
            self.assertNotIn(SECRET, str(error.exception))
        with self.assertRaises(ValueError):
            s.Application(ORIGIN, APP, "")


OTHER = "another-synthetic-token"

if __name__ == "__main__":
    unittest.main()
