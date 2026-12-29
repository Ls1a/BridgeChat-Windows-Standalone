"""Exercise the real deployment code and HTTP service in temporary profiles."""
from http.client import HTTPConnection
import json
import ntpath
from pathlib import Path
from queue import Queue
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import bridge
import connections
import desk
import platform_win
import setup


class DesktopTests(unittest.TestCase):
    def setUp(self):
        tmp = ROOT.parent / "tmp"
        tmp.mkdir(exist_ok=True)
        t = tempfile.TemporaryDirectory(dir=tmp, prefix="模拟 安装-")
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)
        self.bundle = self.root / "source"
        self.user = self.root / "Test User"
        local = self.user / "AppData/Local"
        self.install = local / "Programs/BridgeChatWin"
        self.data = local / "BridgeChatWin/data"
        self.mgr = connections.Manager(self.user, local, self.user / "AppData/Roaming",
                                       self.data, self.install, native=False)
        self.wb, self.cx = self.mgr.paths["workbuddy"], self.mgr.paths["codex"]
        self.active, self.launches = set(), []
        self.args = {"apps": lambda: self.active, "launch": lambda *args: self.launches.append(args)}
        entries = {}
        for name in ["runtime/python.exe", "app/bridge.py", "app/static/index.html"]:
            path = self.bundle / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(name.encode())
            entries[name] = setup.digest(path)
        (self.bundle / setup.MANIFEST).write_text(json.dumps(entries))
        self.assertEqual(setup.deploy(self.bundle, self.install), 4)

    def seed(self):
        for p, raw in [(self.wb, b'{"mcpServers":{"example":{"command":"other"}}}'),
                       (self.cx, b'# preserved\r\nmodel="sample"\r\n')]:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(raw)

    def workspace(self):
        return desk.Workspace(self.data, self.mgr, **self.args)

    def test_install_repair_undo_and_retained_settings(self):
        self.seed()
        initial = self.wb.read_bytes(), self.cx.read_bytes()
        with patch.object(connections.os.path, 'normcase', ntpath.normcase):
            a = self.workspace()
            a.refresh(True)
            for info in a.clients.values():
                self.assertTrue(info["registered"], info)
            a.api("post", {"text":"保留本地消息", "request_id":"a"})
            sizes = [p.stat().st_mtime_ns for p in (self.wb, self.cx)]
            self.assertEqual(setup.deploy(self.bundle, self.install), 0)
            b = self.workspace()
            b.refresh(True)
            self.assertEqual(sizes, [p.stat().st_mtime_ns for p in (self.wb, self.cx)])
            self.assertEqual(len(list((self.data / "backups").glob("*.bak"))), 2)
            (self.install / "app/bridge.py").write_bytes(b"damaged")
            self.assertEqual(setup.deploy(self.bundle, self.install), 2)
            self.assertEqual((self.install / "app/bridge.py").read_bytes(), b"app/bridge.py")
            b.api("sync", dict(client="codex", action="disable"))
            setup.detach(self.mgr, self.data)
            self.assertEqual(initial, (self.wb.read_bytes(), self.cx.read_bytes()))
            setup.after_install(self.data)
            c = self.workspace()
            c.refresh(True)
            self.assertTrue(c.clients["codex"]["paused"])
            self.assertTrue(c.clients["workbuddy"]["registered"])
            self.assertEqual(c.state()["messages"][0]["text"], "保留本地消息")

    def test_uninstall_preflights_both_connections(self):
        self.seed()
        self.workspace().refresh(True)
        before = self.wb.read_bytes()
        self.cx.write_bytes(b"model = 'bad")
        with self.assertRaises(RuntimeError):
            setup.detach(self.mgr, self.data)
        self.assertEqual(self.wb.read_bytes(), before)
        self.assertEqual(self.cx.read_bytes(), b"model = 'bad")

    def test_bad_bundle_and_target(self):
        foreign = self.root / "unrelated"
        foreign.mkdir()
        (foreign / "notes").write_text("retain")
        with self.assertRaises(RuntimeError):
            setup.deploy(self.bundle, foreign)
        self.assertEqual((foreign / "notes").read_text(), "retain")
        (self.bundle / "app/bridge.py").write_bytes(b"bad")
        with self.assertRaises(RuntimeError):
            setup.deploy(self.bundle, self.install)
        self.assertEqual((self.install / "app/bridge.py").read_bytes(), b"app/bridge.py")

    def test_deploy_rolls_back_partial_change(self):
        a, b = [self.install / name for name in ("app/bridge.py", "app/static/index.html")]
        a.write_bytes(b"original")
        b.write_bytes(b"old")
        replace = setup.os.replace
        def failure(src, dst):
            if dst == b:
                raise PermissionError
            replace(src, dst)
        with patch("setup.os.replace", side_effect=failure), self.assertRaises(PermissionError):
            setup.deploy(self.bundle, self.install)
        self.assertEqual((a.read_bytes(), b.read_bytes()), (b"original", b"old"))

    def test_reopen_autolaunch_repair_and_pause(self):
        a = self.workspace()
        a.refresh(True)
        self.assertFalse(self.launches or self.wb.exists() or self.cx.exists())
        for name in ("WorkBuddy","Codex"):
            stub = self.install.parent / name / (name + ".exe")
            stub.parent.mkdir()
            stub.touch()
        a.refresh()
        self.assertEqual([c for c, _ in self.launches], list(bridge.CLIENTS))
        a.refresh()
        self.assertEqual(len(self.launches), 2)
        self.cx.write_text('model = "updated"')
        self.active.add("codex.exe")
        a.refresh(True)
        self.assertEqual(len(self.launches), 3)
        self.assertEqual(self.launches[-1][0], "workbuddy")
        self.assertIn('model = "updated"', self.cx.read_text())
        self.assertIn(connections.NAME, self.cx.read_text())
        a.api("autostart", dict(enabled=False))
        b = self.workspace()
        b.refresh(True)
        self.assertEqual(len(self.launches), 3)
        self.assertFalse(b.state()["autostart"])
        b.api("sync", dict(client="codex", action="disable"))
        b.refresh()
        self.assertNotIn(connections.NAME, self.cx.read_text())
        self.assertTrue(platform_win.is_running("codex", "shell:AppsFolder\\OpenAI.Codex!App",
                                                {"chatgpt.exe"}))

    def test_native_start_failure_and_retry(self):
        def failed(*args):
            raise OSError
        a = self.workspace()
        a.launch = failed
        stub = self.install.parent / "WorkBuddy/WorkBuddy.exe"
        stub.parent.mkdir()
        stub.touch()
        a.refresh(True)
        self.assertIn("无法自动启动", a.clients["workbuddy"]["detail"])
        with self.assertRaises(ValueError):
            a.api("open", {"client":"workbuddy"})
        a.launch = self.args["launch"]
        a.api("open", {"client":"workbuddy"})
        self.assertEqual(len(self.launches), 1)

    def test_probe_does_not_claim_real_activity(self):
        a = self.workspace()
        a.refresh(True)
        a.selftest()
        self.assertEqual(a.state()["selftest"], "本机自检通过")
        self.assertFalse(a.state()["messages"])
        for info in a.state()["clients"].values():
            self.assertFalse(info["connected"] or info["last_read"] or info["last_post"])
        self.assertEqual(list((self.data.parent / "checks").iterdir()), [])
        a.check = lambda p: 1/0
        a.selftest()
        self.assertIn("异常", a.test)

    def test_http_and_one_instance(self):
        signals = Queue()
        def entry():
            desk.start(self.data, lambda: self.mgr, show=signals.put,
                       factory=lambda *a: desk.Workspace(*a, **self.args))
        th = threading.Thread(target=entry, daemon=True)
        th.start()
        try:
            url = signals.get(timeout=5)
            entry()
            self.assertEqual(url, signals.get(timeout=5))
            parts = urlsplit(url)
            self.assertEqual(parts.hostname, "127.0.0.1")
            def call(route, data=None, **custom):
                conn = HTTPConnection(parts.hostname, parts.port, timeout=4)
                try:
                    hdr = {"X-Bridge-Key":parts.fragment, "Origin":"http://" + parts.netloc,
                           "Host":parts.netloc, "Content-Type":"application/json"}
                    hdr.update(custom)
                    if data is None:
                        conn.request("GET", route, headers=hdr)
                    else:
                        conn.request("POST", route, body=json.dumps(data).encode(), headers=hdr)
                    resp = conn.getresponse()
                    self.assertEqual(resp.headers["Cache-Control"], "no-store")
                    return resp.status, resp.read()
                finally:
                    conn.close()
            self.assertEqual(call("/")[0], 200)
            self.assertEqual(call("/../bridge.py")[0], 404)
            self.assertEqual(call("/api/state", {}, Origin="https://invalid.example")[0], 403)
            self.assertEqual(call("/api/state", {}, Host="localhost")[0], 403)
            self.assertEqual(call("/api/state", {}, **{"X-Bridge-Key":"wrong"})[0], 403)
            self.assertEqual(call("/api/open", {"client":"other"})[0], 400)
            self.assertEqual(call("/api/post", {"text":"A","request_id":"a","sender":"codex"})[0], 400)
            self.assertEqual(call("/api/post", {"text":"A","request_id":"a"})[0], 200)
            result = call("/api/post", {"text":"A","request_id":"a"})
            self.assertTrue(json.loads(result[1])["deduplicated"])
            state = json.loads(call("/api/state", {})[1])
            self.assertEqual(len(state["messages"]), 1)
            self.assertEqual(call("/api/exit", {})[0], 200)
        finally:
            (self.data / "stop").touch()
            th.join(5)
        self.assertFalse(th.is_alive())
        self.assertEqual(list((self.data.parent / "checks").iterdir()),[])
        with self.assertRaises(OSError):
            HTTPConnection(parts.hostname, parts.port, timeout=1).connect()
        with setup.maintenance(self.data):
            self.assertTrue((self.data / "desk.lock").exists())


if __name__ == "__main__":
    unittest.main()
