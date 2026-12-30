"""Offline GitHub Releases protocol checks. No repository, login, or network access."""
import io
import json
from pathlib import Path
import ssl
import sys
import threading
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import release_feed as feed


REPO = "Ls1a/BridgeChat-Windows-Standalone"
BASE = "/repos/" + REPO + "/releases/"
PRIVATE = "synthetic-cdn-query-do-not-display"
CDN = "release-assets.githubusercontent.com"
PATH = "/github-production-release-asset/10/abc?sp=r&sig=" + PRIVATE + "%2B%2F"
URL = "https://" + CDN + PATH
FILE = "BridgeChat-Windows-2.1.0-x64.zip"


def asset(**changes):
    info = dict(name=FILE, id=123, state="uploaded", url="https://example.invalid/" + PRIVATE,
                browser_download_url="https://example.invalid/release")
    info.update(changes)
    return info


def release(**changes):
    doc = dict(tag_name="v2.1.0", draft=False, prerelease=False, body=PRIVATE,
               assets=[asset(), asset(name="版本清单.json", id=456), asset(id=789, state="starter")])
    doc.update(changes)
    return json.dumps(doc, ensure_ascii=False).encode()


def response(status=200, data=b"", headers=None):
    res = Mock(status=status)
    res.getheader.side_effect = (headers or {}).get
    res.read.side_effect = io.BytesIO(data).read
    return res


class TestFeed(unittest.TestCase):
    def setUp(self):
        for item in (patch.object(ssl.SSLContext, "load_default_certs", return_value=None),
                     patch.object(feed.http.client, "HTTPSConnection")):
            self.transport = item.start()
            self.addCleanup(item.stop)
        self.feed = feed.Feed()

    def plan(self, *responses):
        self.transport.reset_mock()
        self.connections = []
        for res in responses:
            conn = Mock()
            if isinstance(res, BaseException):
                conn.getresponse.side_effect = res
            else:
                conn.getresponse.return_value = res
            self.connections.append(conn)
        self.transport.side_effect = self.connections

    def assert_sent(self, index, host, path, content_type):
        call = self.transport.call_args_list[index]
        self.assertEqual(call.args[0], host)
        self.assertGreater(call.kwargs["timeout"], 0)
        self.assertLessEqual(call.kwargs["timeout"], 20)
        ctx = call.kwargs["context"]
        self.assertTrue(ctx.check_hostname)
        self.assertEqual(ctx.verify_mode, ssl.CERT_REQUIRED)
        conn = self.connections[index]
        conn.set_debuglevel.assert_called_once_with(0)
        conn.close.assert_called_once()
        conn.request.assert_called_once()
        request = conn.request.call_args
        self.assertEqual(request.args, ("GET", path))
        headers = request.kwargs["headers"]
        self.assertEqual(headers["Accept"], content_type)
        self.assertTrue(headers["User-Agent"])
        self.assertEqual(headers["Accept-Encoding"], "identity")
        allowed = {"Accept", "User-Agent", "Accept-Encoding"}
        if host == "api.github.com":
            allowed.add("X-GitHub-Api-Version")
        self.assertEqual(set(headers), allowed)
        self.assertNotIn(PRIVATE, repr(headers))

    def test_head_hint_never_follows_a_redirect(self):
        base="https://github.com/"+REPO+"/releases/tag/"
        self.plan(response(302,headers={"Location":base+"v2.4.0"}))
        self.assertEqual(self.feed.latest_tag(),"v2.4.0")
        self.assertEqual(self.transport.call_args.args[0],"github.com")
        self.assertEqual(self.connections[0].request.call_args.args,("HEAD","/"+REPO+"/releases/latest"))
        for bad in ("https://other.invalid/v2.4.0",base+"v2.4.0?a",base+"v2.4.0-beta",base+"v02.4.1"):
            self.plan(response(302,headers={"Location":bad}))
            with self.assertRaises(RuntimeError):
                self.feed.latest_tag()
            self.assertEqual(self.transport.call_count,1)

    def test_public_formal_latest_only(self):
        self.assertEqual(feed.REPO, REPO)
        self.plan(response(data=release()))
        self.assertEqual(self.feed.latest(), {"tag": "v2.1.0", "assets": {FILE: 123, "版本清单.json": 456}})
        self.assert_sent(0, "api.github.com", BASE + "latest", "application/vnd.github+json")
        self.assertEqual(self.transport.call_count, 1)

    def test_no_draft_prerelease_invalid_tag_or_duplicate_asset(self):
        for patch_data in ({"draft": True}, {"draft": 0}, {"prerelease": True},
                           {"prerelease": None}, {"tag_name": "v2.1.1-rc1"},
                           {"tag_name": "v2.1.1/../"}, {"tag_name": "v2.1.1\n"},
                           {"tag_name": "v02.1.1"}, {"assets": {}},
                           {"assets": [asset(), asset(name=FILE.lower(), id=789)]},
                           {"assets": [asset(), asset(name="other.exe")]},
                           {"assets": [asset(name="../file")]}, {"assets": [asset(id=True)]},
                           {"assets": [asset(id="123")]}, {"assets": [asset(id=-1)]}):
            with self.subTest(patch_data=patch_data):
                self.plan(response(data=release(**patch_data)))
                with self.assertRaises(RuntimeError) as err:
                    self.feed.latest()
                self.assertNotIn(PRIVATE, str(err.exception))
                self.assertEqual(self.transport.call_count, 1)
        for data in (b"[]", b"{", b"{}", b"\xff", b"x" * ((1 << 20) + 1)):
            self.plan(response(data=data))
            with self.assertRaises(RuntimeError):
                self.feed.latest()

    def test_binary_200_exact_limit(self):
        data = bytes(range(256)) * 1200
        self.plan(response(data=data, headers={"Content-Length": str(len(data))}))
        self.assertEqual(self.feed.download(123, len(data)), data)
        self.assert_sent(0, "api.github.com", BASE + "assets/123", "application/octet-stream")

    def test_single_github_cdn_redirect_keeps_query_only_in_path(self):
        for host in (CDN, "objects.githubusercontent.com"):
            redirect = response(302, headers={"Location": "https://" + host + PATH})
            self.plan(redirect, response(data=b"abc"))
            self.assertEqual(self.feed.download(123, 4), b"abc")
            redirect.read.assert_not_called()
            self.assert_sent(0, "api.github.com", BASE + "assets/123", "application/octet-stream")
            self.assert_sent(1, host, PATH, "application/octet-stream")
            self.assertEqual(self.transport.call_count, 2)

    def test_no_user_controlled_redirect_or_second_hop(self):
        for location in (None, "http://" + CDN + PATH, "//" + CDN + PATH, "file:///x",
                         "https://127.0.0.1" + PATH, "https://github.com" + PATH,
                         "https://" + CDN + ".example.invalid" + PATH, URL + "#fragment",
                         "https://bad@" + CDN + PATH, "https://" + CDN + "@example.invalid" + PATH,
                         "https://" + CDN + ":999" + PATH, "https://" + CDN + "//example.invalid",
                         URL + "\r\nx-test: wrong", URL + "\\foo", "https://[" + PRIVATE):
            self.plan(response(302, headers={"Location": location}))
            with self.assertRaises(RuntimeError) as err:
                self.feed.download(123, 5)
            self.assertNotIn(PRIVATE, str(err.exception))
            self.assertEqual(self.transport.call_count, 1)
        self.plan(response(302, headers={"Location": URL}))
        with self.assertRaises(RuntimeError):
            self.feed.latest()
        self.assertEqual(self.transport.call_count, 1)
        self.plan(*[response(302, headers={"Location": URL}) for _ in range(2)])
        with self.assertRaises(RuntimeError):
            self.feed.download(123, 10)
        self.assertEqual(self.transport.call_count, 2)

    def test_input_limits_before_connect(self):
        for number in (True, 1.5, -5, 0, 1 << 63, "123", "../../other", None):
            with self.assertRaises(RuntimeError):
                self.feed.download(number, 10)
        for size in (True, 1.5, -5, 0, (256 << 20) + 1, "100", None):
            with self.assertRaises(RuntimeError):
                self.feed.download(123, size)
        self.transport.assert_not_called()

    def test_bad_lengths_unknown_size_and_encoded_payloads(self):
        for headers in ({"Content-Length": "6"}, {"Content-Length": "xyz"},
                        {"Content-Encoding": "gzip"},
                        {"Content-Length": "5", "Transfer-Encoding": "chunked"}):
            res = response(data=b"abcde", headers=headers)
            self.plan(res)
            with self.assertRaises(RuntimeError):
                self.feed.download(123, 5)
            res.read.assert_not_called()
        for res in (response(data=b"123456"), response(data=b""),
                    response(data=b"abc", headers={"Content-Length": "5"})):
            self.plan(res)
            with self.assertRaises(RuntimeError):
                self.feed.download(123, 5)
            self.connections[0].close.assert_called_once()

    def test_http_error_rate_limit_and_no_diagnostics(self):
        for status in (301, 307, 401, 403, 404, 429, 503):
            res = response(status, data=PRIVATE.encode(), headers={"Location": URL})
            self.plan(res)
            with self.assertRaises(RuntimeError) as err:
                self.feed.latest()
            if status in (403, 429):
                self.assertIn("匿名", str(err.exception))
            if status == 404:
                self.assertIn("正式版", str(err.exception))
            self.assertNotIn(PRIVATE, str(err.exception))
            self.assertEqual(self.transport.call_count, 1)
            res.read.assert_not_called()
        for fault in (TimeoutError(URL), ssl.SSLCertVerificationError(URL), OSError(URL)):
            self.plan(response(302, headers={"Location": URL}), fault)
            with self.assertRaises(RuntimeError) as err:
                self.feed.download(123, 32)
            self.assertNotIn(PRIVATE, str(err.exception))
            self.connections[1].close.assert_called_once()

    def test_total_wait_is_bounded_even_if_transport_stalls(self):
        release_worker = threading.Event()
        closed = threading.Event()
        self.plan(response(data=release()))
        self.connections[0].getresponse.side_effect = lambda: release_worker.wait(2) and response(data=release())
        self.connections[0].close.side_effect = closed.set
        try:
            with patch.object(feed, "_INFO_TIME", 0.15), self.assertRaisesRegex(RuntimeError, "超时"):
                self.feed.latest()
        finally:
            release_worker.set()
        self.assertTrue(closed.wait(1))


if __name__ == "__main__":
    unittest.main()
