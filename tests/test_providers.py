"""Offline provider tests with synthetic credentials, client status and HTTP responses."""
import base64
import json
import os
from pathlib import Path
import ssl
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import dependencies
import providers as p
import wb_direct

KEY = "simulated-credential-only"
PRIVATE = "untrusted-upstream-data"
TEXT = "起草社区读书会邀请函，使用中文。"
JOB = "job_demo"


class Isolated(unittest.TestCase):
    def substitute(self, obj, name, *args, **kwargs):
        patcher = mock.patch.object(obj, name, *args, **kwargs)
        value = patcher.start()
        self.addCleanup(patcher.stop)
        return value

    def setUp(self):
        self.cancel = threading.Event()
        self.net = self.substitute(p.http.client, "HTTPSConnection")
        self.substitute(ssl.SSLContext, "load_default_certs", return_value=None)


class Routing(Isolated):
    def setUp(self):
        super().setUp()
        tmp = ROOT.parent / "tmp"
        tmp.mkdir(exist_ok=True)
        profile = tempfile.TemporaryDirectory(dir=tmp, prefix="模拟用户-")
        self.addCleanup(profile.cleanup)
        self.root = Path(profile.name) / "独立 工具/数据"
        self.root.mkdir(parents=True)
        self.manager = SimpleNamespace(native=True, local=self.root.parent / "Local")
        self.room = SimpleNamespace(root=self.root)
        self.desktop, self.tools = set(), set()
        self.cli = mock.Mock(spec=["inspect", "login", "run"])
        self.cli.inspect.side_effect = lambda actor: {"available": actor in self.tools}
        self.cli.run.return_value = "命令行已答复"
        # Only this module sees the simulated Windows profile. Never enumerate host programs.
        self.substitute(p, "os", SimpleNamespace(name="nt", environ={}, replace=os.replace, fsync=os.fsync))
        self.substitute(p.duty, "ready", side_effect=lambda room, actor: actor in self.desktop)
        self.submit = self.substitute(p.duty, "submit", return_value="桌面已答复")
        self.remote = self.substitute(wb_direct, "WorkBuddy")
        self.remote.return_value.run.return_value = "本地助理已答复"
        self.api = self.substitute(p, "completion", return_value="API 已答复")
        self.installer = self.substitute(dependencies, "install")
        self.vault = {}

        def fake_protect(raw, decrypt=False):
            if decrypt:
                return self.vault[raw]
            handle = f"fake-vault-entry-{len(self.vault)}".encode()
            self.vault[handle] = raw
            return handle

        self.protect = self.substitute(p, "protect", side_effect=fake_protect)
        self.providers = p.Providers(self.manager, self.room, self.cli)

    def save(self, actor, **settings):
        return self.providers.manage("configure", dict(actor=actor, **settings))

    def route(self, actor):
        self.providers.next = 0
        return self.providers.select({actor})[actor][0]

    def call(self, actor, route):
        return self.providers.call(actor, route, TEXT, self.cancel, JOB)

    def test_auto_workbuddy_prefers_desktop_then_local_assistant_then_cli(self):
        self.tools.add("wbcode")
        self.desktop.add("workbuddy")
        self.save("workbuddy", route="auto", secret=KEY)
        self.assertEqual(self.route("workbuddy"), "desktop")
        self.assertEqual(self.call("workbuddy", "desktop"), "桌面已答复")
        self.submit.assert_called_once_with(self.room, "workbuddy", TEXT, self.cancel, JOB)
        self.protect.assert_called_once_with(KEY.encode())
        self.remote.assert_not_called()
        self.cli.run.assert_not_called()
        self.desktop.clear()
        self.assertEqual(self.route("workbuddy"), "openapi")
        self.assertEqual(self.call("workbuddy", "openapi"), "本地助理已答复")
        self.remote.assert_called_once_with(KEY)
        self.remote.return_value.run.assert_called_once_with(TEXT, self.cancel)
        self.save("workbuddy", clear=True)
        self.assertEqual(self.route("workbuddy"), "wbcode")
        self.assertEqual(self.call("workbuddy", "wbcode"), "命令行已答复")
        self.cli.run.assert_called_once_with("wbcode", TEXT, self.cancel, timeout=180)
        self.net.assert_not_called()

    def test_pinned_route_cannot_silently_fall_back(self):
        self.tools.add("wbcode")
        self.save("workbuddy", route="desktop", secret=KEY)
        with self.assertRaises(RuntimeError):
            self.route("workbuddy")
        self.desktop.add("workbuddy")
        for route in ("wbcode", "openapi", "desktop"):
            self.save("workbuddy", route=route)
            self.assertEqual(self.route("workbuddy"), route)
        self.tools.clear()
        self.save("workbuddy", route="wbcode")
        with self.assertRaises(RuntimeError):
            self.route("workbuddy")
        self.cli.run.assert_not_called()
        self.submit.assert_not_called()
        self.remote.assert_not_called()

    def test_no_second_dispatch_after_ambiguous_receipt(self):
        self.tools.add("wbcode")
        self.save("workbuddy", route="auto", secret=KEY)
        self.remote.return_value.run.side_effect = RuntimeError("发送状态未知")
        with self.assertRaisesRegex(RuntimeError, "状态未知"):
            self.call("workbuddy", self.route("workbuddy"))
        self.remote.return_value.run.assert_called_once()
        self.cli.run.assert_not_called()
        self.submit.assert_not_called()
        self.api.assert_not_called()

    def test_pair_selection_and_codex_desktop_when_cli_absent(self):
        self.desktop.add("codex")
        with self.assertRaisesRegex(RuntimeError, "WorkBuddy"):
            self.providers.select({"codex", "workbuddy"})
        self.submit.assert_not_called()
        self.desktop.add("workbuddy")
        routes = self.providers.select({"codex", "workbuddy"})
        self.assertEqual({k: v[0] for k, v in routes.items()},
                         {"codex": "desktop", "workbuddy": "desktop"})
        self.assertEqual(self.call("codex", "desktop"), "桌面已答复")
        self.desktop.clear()
        self.tools.update(("codex", "antigravity", "grokbuild"))
        for tool in self.tools:
            self.assertEqual(self.route(tool), tool)
        for peer in p.PEERS:
            self.assertEqual(self.providers.inspect()[peer]["kind"], "web")
            with self.assertRaises(RuntimeError):
                self.route(peer)
        self.cli.run.assert_not_called()

    def test_pause_and_cancel_rechecked_after_selection(self):
        self.tools.update(("codex", "wbcode"))
        self.save("workbuddy", route="openapi", secret=KEY)
        selected = self.providers.select({"codex", "workbuddy"})
        for actor, (route, _) in selected.items():
            marker = self.root / (actor + ".paused")
            marker.touch()
            self.assertFalse(self.providers.inspect()[actor]["available"])
            with self.assertRaises(RuntimeError):
                self.providers.select({actor})
            with self.assertRaises(RuntimeError):
                self.call(actor, route)
            marker.unlink()
        self.cancel.set()
        for actor, route in (("codex", "desktop"), ("workbuddy", "wbcode"), ("openai", "api")):
            with self.assertRaises(RuntimeError):
                self.call(actor, route)
        self.remote.assert_not_called()
        self.api.assert_not_called()
        self.submit.assert_not_called()
        self.cli.run.assert_not_called()

    def test_detection_failure_cannot_dispatch_or_leak(self):
        self.cli.inspect.side_effect = RuntimeError(PRIVATE)
        with self.assertRaises(RuntimeError) as error:
            self.providers.select({"codex", "workbuddy"})
        self.assertNotIn(PRIVATE, str(error.exception))
        self.assertNotIn(PRIVATE, str(self.providers.inspect()))
        self.cli.run.assert_not_called()

    def test_save_restart_reuse_and_clear_one_credential(self):
        for actor in ("openai", "deepseek"):
            key = KEY + "-" + actor
            saved = self.save(actor, secret=" " + key + " ")
            path = self.root / (actor + ".provider")
            serialized = path.read_text()
            self.assertNotIn(KEY, serialized)
            entry = json.loads(serialized)
            self.assertEqual(self.vault[base64.b64decode(entry["sealed"])], key.encode())
            self.assertEqual(entry["model"], p.MODELS[actor])
            self.providers = p.Providers(self.manager, self.room, self.cli)
            self.save(actor, model="test.model-1")
            updated = json.loads(path.read_text())
            self.assertEqual(updated["sealed"], entry["sealed"])
            self.assertEqual(self.providers.select({actor})[actor], ("api", "test.model-1"))
            visible = str((saved, self.providers.inspect()))
            self.assertNotIn(KEY, visible)
            self.assertNotIn(entry["sealed"], visible)
            self.assertEqual(self.call(actor, "api"), "API 已答复")
            self.api.assert_called_with(actor, "test.model-1", key, TEXT, self.cancel)
        for _ in range(2):
            self.save("openai", clear=True)
        self.assertFalse((self.root / "openai.provider").exists())
        self.assertFalse(self.providers.inspect()["openai"]["configured"])
        self.assertEqual(self.route("deepseek"), "api")
        with self.assertRaises(RuntimeError):
            self.call("openai", "api")
        self.assertEqual(self.api.call_count, 2)
        self.assertEqual(list(self.root.glob("*.tmp")), [])

    def test_invalid_settings_missing_or_unreadable_credentials(self):
        for actor, params in (("../other", {"clear": True}), ("workbuddy", {"route": "openapi"}),
                              ("workbuddy", {"route": "invalid"}), ("openai", {"model": "bad model"}),
                              ("openai", {"secret": "invalid key"}), ("deepseek", {"secret": KEY+"\r\nx"}),
                              ("deepseek", {"clear": 1}), ("openai", {"secret": []}), ("openai", {"secret":KEY,"model":KEY}),
                              ("deepseek", {"secret":KEY, "model":"sk-example-test-value"})):
            with self.assertRaises(ValueError):
                self.save(actor, **params)
        self.assertEqual(list(self.root.iterdir()), [])
        self.save("deepseek", secret=KEY)
        self.protect.side_effect = ValueError(KEY)
        with self.assertRaises(RuntimeError) as error:
            self.call("deepseek", "api")
        self.assertNotIn(KEY, str(error.exception))
        (self.root / "deepseek.provider").write_bytes(b"{broken")
        with self.assertRaises(RuntimeError):
            self.route("deepseek")
        self.api.assert_not_called()

    def test_failed_replacement_preserves_previous_settings(self):
        self.save("openai", secret=KEY)
        path = self.root / "openai.provider"
        original = path.read_bytes()
        self.substitute(p.os, "replace", side_effect=PermissionError())
        with self.assertRaises((OSError, ValueError, RuntimeError)):
            self.save("openai", secret=KEY + "-next")
        self.assertEqual(path.read_bytes(), original)
        self.assertFalse(list(self.root.glob("*.tmp")))

    def test_preview_cannot_install_login_or_save(self):
        self.providers.preview = True
        for name in ("install", "login", "configure"):
            with self.assertRaises(ValueError):
                self.providers.manage(name, dict(actor="workbuddy", secret=KEY))
        self.providers.preview = False
        self.providers.enabled = False
        with self.assertRaises(ValueError):
            self.providers.configure(dict(actor="openai", secret=KEY))
        self.assertFalse(list(self.root.iterdir()))
        self.installer.assert_not_called()
        self.protect.assert_not_called()
        self.cli.login.assert_not_called()

    def test_explicit_install_only_once_until_it_finishes(self):
        started, release = threading.Event(), threading.Event()

        def simulate_download(tool, root):
            started.set()
            release.wait(5)
            return "模拟完成"

        self.installer.side_effect = simulate_download
        self.assertTrue(self.providers.inspect()["workbuddy"]["installable"])
        self.installer.assert_not_called()
        self.providers.manage("install", {"actor": "workbuddy"})
        worker = self.providers.downloads["wbcode"]
        try:
            self.assertTrue(started.wait(2))
            self.assertFalse(self.providers.inspect()["workbuddy"]["installable"])
            with self.assertRaises(ValueError):
                self.providers.manage("install", {"actor": "workbuddy"})
        finally:
            release.set()
            worker.join(2)
        self.assertFalse(worker.is_alive())
        self.installer.assert_called_once_with("wbcode", self.root)
        self.assertIn("模拟完成", self.providers.inspect()["workbuddy"]["detail"])
        self.assertFalse(self.providers.downloads)
        self.cli.login.assert_not_called()
        self.cli.run.assert_not_called()
        self.net.assert_not_called()


class Completions(Isolated):
    def setUp(self):
        super().setUp()
        self.client = self.net.return_value
        self.response = self.client.getresponse.return_value
        self.response.status = 200

    @staticmethod
    def envelope(actor, text, incomplete=False):
        if actor == "openai":
            return {"status": "incomplete" if incomplete else "completed", "output": [
                {"type": "reasoning", "content": [{"type": "output_text", "text": PRIVATE}]},
                {"type": "message", "content": [{"type": "output_text", "text": text}]}]}
        return {"choices": [{"finish_reason": "length" if incomplete else "stop",
                             "message": {"content": text, "reasoning_content": PRIVATE}}]}

    def request(self, actor):
        return p.completion(actor, "model-test", KEY, TEXT, self.cancel)

    def test_https_success_bodies_and_private_fields(self):
        for actor, host, path in (("openai", "api.openai.com", "/v1/responses"),
                                  ("deepseek", "api.deepseek.com", "/chat/completions")):
            self.net.reset_mock()
            self.response.read.return_value = json.dumps(self.envelope(actor, "答复一")).encode()
            self.assertEqual(self.request(actor), "答复一")
            self.net.assert_called_once()
            self.assertEqual(self.net.call_args.args[0], host)
            tls = self.net.call_args.kwargs["context"]
            self.assertTrue(tls.check_hostname)
            self.assertEqual(tls.verify_mode, ssl.CERT_REQUIRED)
            self.client.request.assert_called_once()
            sent = self.client.request.call_args
            self.assertEqual(sent.args, ("POST", path))
            self.assertEqual(sent.kwargs["headers"]["Authorization"], "Bearer " + KEY)
            payload = json.loads(sent.kwargs["body"])
            self.assertNotIn(KEY, str(payload))
            self.assertEqual(payload["model"], "model-test")
            if actor == "openai":
                self.assertFalse(payload["store"])
                self.assertEqual(payload["input"], TEXT)
            else:
                self.assertFalse(payload["stream"])
                self.assertEqual(payload["messages"], [{"role": "user", "content": TEXT}])
            self.client.close.assert_called_once()

    def test_constructor_failure_does_not_leak(self):
        self.net.side_effect=OSError(PRIVATE+KEY)
        with self.assertRaises(RuntimeError) as error:
            self.request("openai")
        self.assertNotIn(KEY,str(error.exception))
        self.client.request.assert_not_called()

    def test_http_errors_never_follow_redirects_or_retry(self):
        for actor in p.MODELS:
            for status in (301, 307, 400, 401, 403, 429, 500, 503):
                self.net.reset_mock()
                self.response.status = status
                self.response.read.return_value = (PRIVATE + KEY).encode()
                with self.assertRaisesRegex(RuntimeError, str(status)) as exc:
                    self.request(actor)
                self.assertNotIn(KEY, str(exc.exception))
                self.assertNotIn(PRIVATE, str(exc.exception))
                self.net.assert_called_once()
                self.client.request.assert_called_once()
                self.client.close.assert_called_once()

    def test_timeout_malformed_incomplete_or_echoed_secret(self):
        for actor in p.MODELS:
            for value in (TimeoutError(KEY + PRIVATE), b"not-json", b"{}",
                          json.dumps(self.envelope(actor, PRIVATE, True)).encode(),
                          json.dumps(self.envelope(actor, KEY)).encode()):
                self.net.reset_mock()
                self.response.read.side_effect = [value]
                with self.assertRaises(RuntimeError) as exc:
                    self.request(actor)
                self.assertNotIn(KEY, str(exc.exception))
                self.assertNotIn(PRIVATE, str(exc.exception))
                self.net.assert_called_once()
                self.client.request.assert_called_once()
                self.client.close.assert_called_once()

    def test_invalid_actor_credentials_prompt_and_cancel_never_sent(self):
        for actor, secret, prompt in (("other", KEY, TEXT), ("openai", "", TEXT),
                                      ("deepseek", KEY, TEXT + KEY)):
            with self.assertRaises(RuntimeError):
                p.completion(actor, "model-test", secret, prompt, self.cancel)
        self.cancel.set()
        for actor in p.MODELS:
            with self.assertRaises(RuntimeError):
                self.request(actor)
        self.client.request.assert_not_called()


if __name__ == "__main__":
    unittest.main()
