"""Offline state-machine tests. All releases, signatures, clients and installers are synthetic."""
import base64
import hashlib
import io
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import updater as u


BASE = "2.0.0"
NEXT = "2.0.1"
BACKEND = "a" * 64
EXE_DATA = b"MZ test data only, not a PE file"


def archive(files):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, content in files.items():
            z.writestr(name, content)
    return buf.getvalue()


def record(data):
    return {"size": len(data), "sha256": hashlib.sha256(data).hexdigest()}


class FixtureFeed:
    def __init__(self):
        self.trusted = set()
        self.requests = []
        self.checks = 0
        self.assets = {name:(name + " 测试内容").encode("utf-8") for name in u.STATIC}
        self.publish()

    def publish(self, version=NEXT, full=False, assets=None, exe=EXE_DATA, **overrides):
        ui = archive(self.assets if assets is None else assets)
        manifest = dict(project=u.REPO, schema=1, platform="win-x64", version=version,
                        backend=("b" * 64 if full else BACKEND),
                        files={u.UI:record(ui), u.EXE:record(exe)})
        manifest.update(overrides)
        raw = json.dumps(manifest, sort_keys=True).encode("utf-8")
        fake = b"x" * 384
        self.trusted.add((raw, fake))
        self.tag = "v" + version
        self.files = {"manifest.json":raw, "manifest.sig":fake, u.UI:ui, u.EXE:exe}
        self.ids = {name:i for i, name in enumerate(self.files, start=101)}
        self.requests.clear()

    def latest(self):
        self.checks += 1
        return {"tag":self.tag, "assets":self.ids}

    def download(self, asset_id, limit):
        name = next(k for k, i in self.ids.items() if i == asset_id)
        self.requests.append(name)
        data = self.files[name]
        if len(data) > limit:
            raise RuntimeError("超过模拟下载上限")
        return data


class UpdateTests(unittest.TestCase):
    def setUp(self):
        temp = ROOT.parent / "tmp"
        temp.mkdir(exist_ok=True)
        folder = tempfile.TemporaryDirectory(dir=temp, prefix="updater-mock-")
        self.addCleanup(folder.cleanup)
        self.data = Path(folder.name) / "工作间 数据"
        self.feed = FixtureFeed()
        self.install = Mock(name="mock_launcher")
        self.install.return_value.poll.return_value = None
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.execute("CREATE TABLE jobs(status TEXT)")
        self.desk = SimpleNamespace(
            data=self.data, stopped=threading.Event(), studio=SimpleNamespace(lock=threading.RLock()),
            room=SimpleNamespace(_db=lambda: self.db), manager=SimpleNamespace(native=False),
            check_lock=threading.Lock(), providers=SimpleNamespace(downloads={}, preview=False))
        self.workers = []
        self.start_patch(u, "VERSION", BASE)
        self.start_patch(u, "fingerprint", return_value=BACKEND)
        self.start_patch(u, "verify", side_effect=lambda raw,sig:(raw, sig) in self.feed.trusted)
        self.real_feed = self.start_patch(u, "Feed")
        self.real_launch = self.start_patch(u.subprocess, "Popen", side_effect=AssertionError("unexpected process"))
        self.addCleanup(self.cleanup_workers)
        self.m = self.reopen()

    def start_patch(self, obj, name, *args, **kwargs):
        p = patch.object(obj, name, *args, **kwargs)
        self.addCleanup(p.stop)
        return p.start()

    def cleanup_workers(self):
        self.desk.stopped.set()
        for m in self.workers:
            if m.worker:
                m.worker.join(3)
                self.assertFalse(m.worker.is_alive())
        self.real_launch.assert_not_called()
        self.real_feed.return_value.latest.assert_not_called()

    def reopen(self):
        m = u.Updater(self.desk, self.feed, self.install)
        self.workers.append(m)
        return m

    def finish(self, expected):
        self.assertIsNotNone(self.m.worker)
        self.m.worker.join(3)
        self.assertFalse(self.m.worker.is_alive())
        self.assertEqual(self.m.snapshot()["status"], expected, self.m.detail)

    def check(self, expected="ready"):
        self.m.handle("check")
        self.finish(expected)

    def test_preview_does_nothing(self):
        self.desk.providers.preview = True
        m = u.Updater(self.desk)
        m.tick()
        self.assertFalse(m.supported)
        self.assertIsNone(m.worker)
        with self.assertRaises(ValueError):
            m.handle("check")

    def test_background_checks_throttled_manual_check_even_when_disabled(self):
        self.feed.publish(BASE)
        self.m.tick()
        self.finish("current")
        self.assertFalse(self.m.manual)
        self.m.tick()
        self.assertEqual(self.feed.checks, 1)
        self.m.handle("disable")
        self.m = self.reopen()
        self.m.tick()
        self.assertFalse(self.m.enabled)
        self.assertIsNone(self.m.worker)
        self.feed.publish()
        self.check()
        self.assertTrue(self.m.manual)
        self.m.tick()
        self.assertEqual(self.m.version, BASE)
        with self.assertRaisesRegex(ValueError, "自动更新已关闭"):
            self.m.handle("auto_apply")
        self.m.handle("enable")
        self.assertTrue(self.reopen().enabled)

    def test_cancel_background_fetch_and_coalesce_duplicate_checks(self):
        entered, release = threading.Event(), threading.Event()
        latest = self.feed.latest
        def wait_for_release():
            entered.set()
            if not release.wait(3):
                raise RuntimeError("fixture timeout")
            return latest()
        self.feed.latest = wait_for_release
        try:
            self.m.tick()
            self.assertTrue(entered.wait(2))
            first = self.m.worker
            self.m.tick()
            self.assertIs(first, self.m.worker)
            self.m.handle("disable")
        finally:
            release.set()
        self.finish("idle")
        self.assertIsNone(self.m.pending)
        self.assertNotIn(u.UI, self.feed.requests)
        self.assertFalse(self.m.cache.exists())

    def test_hot_switch_then_reverify_cache_on_restart(self):
        self.m.tick()
        self.finish("ready")
        self.assertEqual(self.m.kind, "ui")
        self.assertEqual(self.feed.requests, ["manifest.json", "manifest.sig", u.UI])
        self.m.tick()
        self.assertEqual(self.m.status, "updated")
        self.assertEqual(self.m.version, NEXT)
        self.assertEqual(self.m.assets, self.feed.assets)
        self.assertIsNone(self.m.pending)
        restored = self.reopen()
        self.assertEqual(restored.assets, self.feed.assets)
        self.assertEqual(restored.snapshot()["revision"], NEXT)
        self.assertEqual(restored.snapshot()["base"], BASE)
        self.assertEqual(self.feed.checks, 1)
        self.install.assert_not_called()

    def test_corrupt_or_incompatible_cached_assets_never_run(self):
        self.check()
        self.m.handle("apply")
        original = self.m.cache.read_bytes()
        for index in range(3):
            with self.subTest(part=index):
                parts = json.loads(original)
                part = base64.b64decode(parts[index])
                parts[index] = base64.b64encode(part[:-1] + bytes([part[-1] ^ 1])).decode()
                self.m.cache.write_bytes(json.dumps(parts).encode())
                clean = self.reopen()
                self.assertEqual(clean.status, "error")
                self.assertEqual(clean.version, BASE)
                self.assertFalse(clean.assets)
        self.m.cache.write_bytes(original)
        with patch.object(u, "fingerprint", return_value="f" * 64):
            self.assertFalse(self.reopen().assets)
        self.assertFalse(self.m.cache.exists())
        self.m.cache.write_bytes(original)
        with patch.object(u, "VERSION", "2.1.0"):
            newer = self.reopen()
            self.assertEqual(newer.version, "2.1.0")
            self.assertFalse(newer.assets)
            self.assertFalse(self.m.cache.exists())

    def test_pause_auto_install_persists_and_allows_manual_apply(self):
        self.m.handle("auto_off")
        self.m = self.reopen()
        self.assertTrue(self.m.enabled)
        self.assertFalse(self.m.automatic)
        self.check()
        self.m.tick()
        self.assertFalse(self.m.cache.exists())
        with self.assertRaises(ValueError):
            self.m.handle("auto_apply")
        self.m.handle("apply")
        self.assertEqual(self.m.version, NEXT)
        self.m.handle("auto_on")
        self.assertTrue(self.reopen().automatic)

    def test_hot_apply_waits_for_queued_task(self):
        self.check()
        self.db.execute("INSERT INTO jobs VALUES ('queued')")
        self.m.tick()
        self.assertEqual(self.m.status, "waiting")
        self.assertFalse(self.m.assets)
        self.db.execute("UPDATE jobs SET status='completed'")
        self.m.tick()
        self.assertEqual(self.m.status, "updated")
        self.assertEqual(self.m.version, NEXT)

    def test_reject_bad_signature_or_same_length_payload_change(self):
        for target in ("manifest.json", "manifest.sig", u.UI, u.EXE):
            with self.subTest(target=target):
                self.feed.publish(full=target == u.EXE)
                data = self.feed.files[target]
                self.feed.files[target] = data[:-1] + bytes([data[-1] ^ 1])
                self.check("error")
                self.assertEqual(self.m.detail, u.BAD)
                self.assertIsNone(self.m.pending)
                self.assertEqual(self.m.version, BASE)
                self.assertFalse(self.m.cache.exists())
                if target.startswith("manifest"):
                    self.assertNotIn(u.UI, self.feed.requests)
                    self.assertNotIn(u.EXE, self.feed.requests)
        self.install.assert_not_called()

    def test_reject_incorrect_release_scope_and_non_installer(self):
        for kwargs in ({"project":"other/project"}, {"platform":"other"}, {"schema":2},
                       {"backend":"invalid"}, {"full":True, "exe":b"not an installer"}):
            with self.subTest(kwargs=kwargs):
                self.feed.publish(**kwargs)
                self.check("error")
                self.assertIsNone(self.m.pending)
        self.feed.publish()
        self.feed.tag = "v2.0.2"
        self.check("error")
        self.assertNotIn(u.UI, self.feed.requests)
        self.install.assert_not_called()

    def test_ui_archive_must_match_exact_allowlist_and_utf8(self):
        for change in ("extra", "missing", "empty", "bad-text"):
            with self.subTest(change=change):
                files = self.feed.assets.copy()
                if change == "extra":
                    files["../unwanted"] = b"unexpected"
                elif change == "missing":
                    files.pop("style.css")
                else:
                    files["app.js"] = b"" if change == "empty" else b"\xff"
                self.feed.publish(assets=files)
                self.check("error")
                self.assertFalse(self.m.assets)
                self.assertFalse(self.m.cache.exists())
                self.assertFalse((self.data/"unwanted").exists())

    def test_full_update_requires_idle_and_locks_during_install(self):
        self.feed.publish(full=True)
        self.check()
        self.assertEqual(self.m.kind, "full")
        self.assertEqual(self.feed.requests, ["manifest.json", "manifest.sig", u.EXE])
        self.desk.providers.downloads["codex"] = True
        with self.assertRaisesRegex(ValueError, "空闲"):
            self.m.handle("auto_apply")
        self.desk.providers.downloads.clear()
        with self.desk.check_lock, self.assertRaisesRegex(ValueError, "空闲"):
            self.m.handle("apply")
        self.db.execute("INSERT INTO jobs VALUES ('running')")
        self.m.tick()
        self.assertEqual(self.m.status, "waiting")
        self.install.assert_not_called()
        self.db.execute("DELETE FROM jobs")
        self.m.tick()
        self.assertEqual(self.m.status, "ready")
        self.m.handle("auto_apply")
        self.assertEqual(self.m.status, "applying")
        self.assertTrue(self.m.blocked)
        self.assertEqual(self.m.marker.read_text(), NEXT)
        self.install.assert_called_once()
        path = self.install.call_args.args[0]
        self.assertEqual(path.parent, self.m.folder)
        self.assertEqual(path.read_bytes(), EXE_DATA)
        self.m.tick()
        with self.assertRaisesRegex(ValueError, "正在安装"):
            self.m.handle("check")
        self.install.return_value.poll.return_value = 1
        self.m.tick()
        self.assertFalse(self.m.blocked)
        self.assertFalse(self.m.marker.exists())
        self.assertEqual(self.m.status, "error")
        self.assertEqual(self.m.version, BASE)

    def test_recheck_signature_and_hash_immediately_before_application(self):
        for index in (1, 2):
            with self.subTest(index=index):
                self.feed.publish(full=True)
                self.check()
                parts = list(self.m.pending)
                parts[index] = b"z" * len(parts[index])
                self.m.pending = tuple(parts)
                with self.assertRaises(ValueError):
                    self.m.handle("apply")
                self.assertEqual(self.m.status, "error")
                self.assertFalse(self.m.marker.exists())
                self.install.assert_not_called()

    def test_launch_failed_or_restart_did_not_install(self):
        self.feed.publish(full=True)
        self.check()
        self.install.side_effect = OSError("synthetic marker")
        with self.assertRaises(ValueError):
            self.m.handle("apply")
        self.assertNotIn("synthetic marker", self.m.detail)
        self.assertFalse(self.m.blocked)
        self.assertFalse(self.m.marker.exists())
        self.install.side_effect = None
        self.check()
        self.m.handle("apply")
        failed = self.reopen()
        self.assertEqual(failed.status, "error")
        self.assertEqual(failed.version, BASE)
        self.assertFalse(failed.automatic)
        self.assertTrue(failed.auto_flag.exists())
        self.assertFalse(failed.marker.exists())
        failed.tick()
        self.assertIsNone(failed.worker)
        failed.handle("auto_on")
        failed.marker.write_text(NEXT, encoding="ascii")
        with patch.object(u, "VERSION", NEXT):
            upgraded = self.reopen()
            self.assertTrue(upgraded.automatic)
            self.assertFalse(upgraded.marker.exists())
            self.assertEqual(upgraded.version, NEXT)

    def test_minute_hint_and_manual_fallback(self):
        self.assertEqual(u.PERIOD,60)
        with patch.object(FixtureFeed,"latest_tag",return_value="v"+BASE,create=True):
            self.m.tick()
            self.finish("current")
            self.assertEqual(self.feed.checks,0)
            self.check()
            self.assertEqual(self.feed.checks,1)

    def test_recovery_and_desktop_pair_lock(self):
        self.desk.pairs=SimpleNamespace(lock=threading.Lock())
        self.check()
        with self.desk.pairs.lock:
            self.m.tick()
            self.assertEqual(self.m.status,"waiting")
        self.m.tick()
        self.assertEqual(self.m.version,NEXT)
        self.feed.publish("2.0.2")
        self.check()
        self.m.tick()
        self.m.cache.write_bytes(b"corrupt")
        recovered=self.reopen()
        self.assertEqual(recovered.version,NEXT)
        self.assertEqual(recovered.status,"error")
        self.assertEqual(self.reopen().assets,self.feed.assets)

    def test_no_downgrade_including_live_ui_revision(self):
        for older in ("1.99.99", BASE):
            self.feed.publish(older, full=True)
            self.check("current")
            self.assertFalse(self.feed.requests)
        self.feed.publish("2.0.11")
        self.check()
        self.m.handle("apply")
        self.feed.publish("2.0.9", full=True)
        self.check("current")
        self.assertEqual(self.m.version, "2.0.11")
        self.assertFalse(self.feed.requests)
        with self.assertRaises(ValueError):
            self.m.handle("apply")
        self.install.assert_not_called()


if __name__ == "__main__":
    unittest.main()
