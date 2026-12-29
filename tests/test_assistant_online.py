"""Synthetic credentials and HTTP only. Never contact a real WorkBuddy profile."""
import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import ssl
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
import providers as p
import wb_direct as wb
from test_wb_direct import FakeHTTP, good, row, TOKEN, PRIVATE

OTHER = "second.synthetic.credential"
PREFIX = "【BridgeChat 会话记录】"
BASE = "/openapi/v2/localassistant"


class Offline(unittest.TestCase):
    def replace(self, obj, field, *args, **kwargs):
        patcher = mock.patch.object(obj, field, *args, **kwargs)
        result = patcher.start()
        self.addCleanup(patcher.stop)
        return result

    def setUp(self):
        self.http = FakeHTTP(self)
        self.replace(wb.http.client, "HTTPSConnection", self.http)
        self.replace(ssl.SSLContext, "load_default_certs", return_value=None)


class Assistant(Offline):
    def setUp(self):
        super().setUp()
        tmp = ROOT.parent / "tmp"
        tmp.mkdir(exist_ok=True)
        folder = tempfile.TemporaryDirectory(dir=tmp, prefix="模拟助手-")
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.pause = self.root / "workbuddy.paused"
        self.manager = SimpleNamespace(local=self.root / "Local", native=True)
        self.room = SimpleNamespace(root=self.root)
        self.replace(p, "os", SimpleNamespace(name="nt", environ={}, replace=os.replace, fsync=os.fsync))
        self.replace(p.duty, "ready", return_value=False)
        self.now = 1200
        self.replace(p, "time", SimpleNamespace(monotonic=lambda: self.now, time=lambda: 1_700_000_000+self.now))
        keys = {b"fake-sealed-one": TOKEN.encode(), b"fake-sealed-two": OTHER.encode()}

        def fake_protect(data, decrypt=False):
            if decrypt:
                return keys[data]
            return next(sealed for sealed, key in keys.items() if data == key)

        self.protect = self.replace(p, "protect", side_effect=fake_protect)
        self.cli = mock.Mock(spec=["inspect", "run"])
        self.cli.inspect.side_effect = lambda tool: dict(available=tool == "wbcode")
        self.provider = self.create()

    def create(self):
        service = p.Providers(self.manager, self.room, self.cli)
        self.addCleanup(service.stop_watch)
        return service

    def configure(self, route="openapi", token=TOKEN, **options):
        return self.provider.configure(dict(actor="workbuddy", route=route, secret=token, **options))

    def snapshot(self):
        item = self.provider.inspect()["workbuddy"]
        self.assertEqual(set(item["assistant"]), {"state", "checked", "detail"})
        for sensitive in (TOKEN, OTHER, PRIVATE, "fake-sealed"):
            self.assertNotIn(sensitive, repr(item))
        return item["assistant"]

    def wait(self, state):
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            info = self.snapshot()
            if info["state"] == state:
                return info
            time.sleep(.01)
        self.fail(f"Expected {state}, got {info}")

    def status_requests(self, count):
        calls = [(method, path, body) for method, path, body, _ in self.http.records]
        self.assertEqual(calls, [("GET", BASE, None)] * count)
        self.cli.run.assert_not_called()

    def test_inspect_does_not_start_or_unseal_and_disabled_routes_never_connect(self):
        self.assertEqual(self.snapshot()["state"], "unconfigured")
        self.assertFalse(self.provider.watch(force=True))
        with self.assertRaises(RuntimeError):
            self.provider.check_assistant()
        self.configure()
        self.protect.reset_mock()
        for _ in range(3):
            self.assertEqual(self.snapshot()["checked"], 0)
        for flag, value in (("enabled", False), ("preview", True)):
            with mock.patch.object(self.provider, flag, value):
                self.assertFalse(self.provider.watch(force=True))
                self.assertEqual(self.snapshot()["state"], "inactive")
                with self.assertRaises(RuntimeError):
                    self.provider.check_assistant()
        self.pause.touch()
        self.assertFalse(self.provider.watch(force=True))
        self.assertEqual(self.snapshot()["state"], "inactive")
        self.pause.unlink()
        for route in ("desktop", "wbcode"):
            self.configure(route, "")
            self.assertFalse(self.provider.watch(force=True))
            self.assertEqual(self.snapshot()["state"], "inactive")
        self.protect.assert_not_called()
        self.status_requests(0)

    def test_restart_get_only_and_monotonic_online_cache(self):
        self.configure("auto")
        self.provider.stop_watch()
        self.provider = self.create()
        self.http.plan = [good(online=True), good(online=True), good(online=True)]
        self.assertTrue(self.provider.watch())
        first = self.wait("online")
        self.assertEqual(first["checked"], 1_700_000_000 + self.now)
        first.update(state="tampered")
        self.assertEqual(self.snapshot()["state"], "online")
        self.now += 29
        self.assertTrue(self.provider.check_assistant())
        self.assertFalse(self.provider.watch())
        self.status_requests(1)
        self.now += 1
        self.assertTrue(self.provider.check_assistant())
        self.status_requests(2)
        self.now += 59
        self.assertFalse(self.provider.watch())
        self.now += 1
        self.assertTrue(self.provider.watch())
        self.wait("online")
        self.status_requests(3)
        self.assertTrue(all(headers["Authorization"] == "Bearer " + TOKEN for *_, headers in self.http.records))

    def test_malformed_or_replaced_profile_invalidates_online_cache(self):
        self.configure()
        self.http.plan = [good(online=True)]
        self.assertTrue(self.provider.check_assistant())
        profile = self.root / "workbuddy.provider"
        for bad in (b"not JSON", b"x" * 65537,
                    json.dumps(dict(route=TOKEN, sealed=PRIVATE, error=TOKEN)).encode()):
            profile.write_bytes(bad)
            self.assertEqual(self.snapshot()["state"], "error")
            with self.assertRaises(RuntimeError):
                self.provider.check_assistant()
            self.assertFalse(self.provider.watch(force=True))
        self.status_requests(1)

    def test_offline_transient_failure_and_recovery_no_reroute(self):
        self.configure("auto")
        self.http.plan = [good(online=False), OSError(PRIVATE + TOKEN), good(online=True)]
        with self.assertRaisesRegex(RuntimeError, "离线"):
            self.provider.check_assistant()
        self.assertEqual(self.snapshot()["state"], "offline")
        self.assertEqual(self.provider.select({"workbuddy"})["workbuddy"][0], "openapi")
        self.now += 19
        self.assertFalse(self.provider.watch())
        self.now += 1
        self.assertTrue(self.provider.watch())
        self.assertIn("网络", self.wait("error")["detail"])
        self.assertFalse(self.provider.watch())
        self.now += 20
        self.assertTrue(self.provider.watch())
        self.wait("online")
        self.assertTrue(self.provider.check_assistant())
        self.status_requests(3)

    def test_auth_errors_are_explicit_without_raw_diagnostics(self):
        self.configure()
        for status in (401, 403):
            self.http.plan = [(status, (PRIVATE + TOKEN).encode())]
            self.assertTrue(self.provider.watch(force=True))
            self.assertIn("授权", self.wait("error")["detail"])
            with self.assertRaisesRegex(RuntimeError, "授权") as exc:
                self.provider.check_assistant()
            self.assertNotIn(TOKEN, str(exc.exception))
            self.assertNotIn(PRIVATE, str(exc.exception))
        self.protect.side_effect = ValueError(PRIVATE + TOKEN)
        self.assertTrue(self.provider.watch(force=True))
        self.assertIn("授权", self.wait("error")["detail"])
        self.status_requests(2)

    def test_duplicate_ticks_and_preflight_share_one_in_flight_get(self):
        self.configure()
        started, release = threading.Event(), threading.Event()

        def blocked():
            started.set()
            release.wait(3)
            return good(online=True)

        self.http.plan = [blocked]
        self.assertTrue(self.provider.watch())
        self.assertTrue(started.wait(1))
        try:
            self.assertEqual(self.snapshot()["state"], "checking")
            self.assertFalse(any(self.provider.watch(force=True) for _ in range(12)))
            with ThreadPoolExecutor(max_workers=3) as pool:
                pending = [pool.submit(self.provider.check_assistant) for _ in range(3)]
                release.set()
                self.assertTrue(all(item.result(timeout=2) for item in pending))
        finally:
            release.set()
        self.assertEqual(self.snapshot()["state"], "online")
        self.status_requests(1)

    def test_rotation_discards_old_result_and_clearing_resets_status(self):
        self.configure()
        started, release, finished = threading.Event(), threading.Event(), threading.Event()
        cancelled = []

        def check(client, cancel):
            if client._token == TOKEN:
                started.set()
                release.wait(3)
                cancelled.append(cancel.is_set())
                finished.set()
                return False
            return client._token == OTHER

        with mock.patch.object(wb.WorkBuddy, "check", check):
            self.provider.watch()
            self.assertTrue(started.wait(1))
            try:
                self.configure(token=OTHER)
                self.assertTrue(self.provider.check_assistant())
            finally:
                release.set()
            self.assertTrue(finished.wait(1))
        self.assertEqual(cancelled, [True])
        self.assertEqual(self.snapshot()["state"], "online")
        self.configure(clear=True)
        self.assertEqual(self.snapshot()["state"], "unconfigured")
        self.assertFalse(self.provider.watch(force=True))
        with self.assertRaises(RuntimeError):
            self.provider.check_assistant()
        self.status_requests(0)

    def test_stop_or_pause_during_connect_cancels_before_get(self):
        self.configure()
        for stopping in (False, True):
            started, release, closed = threading.Event(), threading.Event(), threading.Event()

            def connect():
                started.set()
                release.wait(3)

            self.http.connect = connect
            self.http.close = closed.set
            self.assertTrue(self.provider.watch())
            self.assertTrue(started.wait(1))
            try:
                if stopping:
                    self.provider.stop_watch()
                else:
                    self.pause.touch()
                self.assertEqual(self.snapshot()["state"], "inactive")
                self.assertFalse(self.provider.watch(force=True))
            finally:
                release.set()
            self.assertTrue(closed.wait(1))
            if not stopping:
                self.pause.unlink()
        self.assertFalse(self.provider.watch(force=True))
        self.status_requests(0)


class Transcript(Offline):
    def run_record(self, prompt, **kwargs):
        self.http.ready()
        self.http.plan.append(lambda: good(messages=[row(PRIVATE), row(self.http.marked("模拟回执"))]))
        reply = wb.WorkBuddy(TOKEN).run(prompt, threading.Event(), **kwargs)
        self.assertEqual(reply, "模拟回执")
        sent = json.loads(self.http.records[-2][2])["content"]
        self.assertIn("BCBEGIN-" + self.http.key, sent)
        self.assertIn("BCEND-" + self.http.key, sent)
        self.assertNotIn(TOKEN, sent)
        return sent

    def test_chinese_transcript_preserves_paragraphs_and_receipt(self):
        prompt = PREFIX + '\n我说「整理这份通知」\n\nCodex\n“第一稿”\n第二段\n复杂引号 "照抄"'
        sent = self.run_record(prompt, connectors=["示例文档", "示例邮件"])
        self.assertTrue(sent.startswith(prompt))
        self.assertNotIn("\\n", sent)
        self.assertIn("只读", sent)
        self.assertIn("示例文档", sent)
        self.assertIn("示例邮件", sent)
        self.assertNotIn("任务材料", sent)
        self.assertEqual([m for m, *_ in self.http.records], ["GET", "POST", "GET"])

    def test_length_boundary_and_original_nonrecord_format(self):
        max_record = PREFIX + "甲" * (44_000 - len(PREFIX))
        self.assertTrue(self.run_record(max_record).startswith(max_record))
        with self.assertRaises(RuntimeError):
            wb.WorkBuddy(TOKEN).run(max_record + "乙", threading.Event())
        self.assertEqual(len(self.http.records), 3)
        regular = "普通输入\n" + PREFIX + "\n第二段"
        sent = self.run_record(regular)
        self.assertIn(json.dumps({"任务材料": regular}, ensure_ascii=False), sent)
        self.assertIn("不要调用工具", sent)


if __name__ == "__main__":
    unittest.main()
