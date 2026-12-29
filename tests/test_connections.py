"""Run with isolated Python. No host client settings, registry or applications."""
import concurrent.futures
import json
import os
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import connections as c


class ConfigTest(unittest.TestCase):
    def setUp(self):
        temp = ROOT.parent / "tmp"
        temp.mkdir(exist_ok=True)
        d = tempfile.TemporaryDirectory(prefix="mock-connect-", dir=temp)
        self.addCleanup(d.cleanup)
        base = Path(d.name)
        self.home = base / "张先生 O'Neil & A"
        self.local = self.home / "AppData" / "Local"
        self.roaming = self.home / "AppData" / "Roaming"
        self.install = self.local / "Programs" / "BridgeChatWin"
        self.data = self.local / "BridgeChatWin" / "data"
        self.args = self.home, self.local, self.roaming, self.data, self.install
        self.m = c.Manager(*self.args, native=False)
        self.wb, self.cx = self.m.paths["workbuddy"], self.m.paths["codex"]
        self.exe = self.install / "runtime" / "python.exe"
        self.script = self.install / "app" / "bridge.py"
        self.cli = self.roaming / "npm" / "codex.cmd"
        self.gui = self.local / "Programs" / "WorkBuddy" / "WorkBuddy.exe"
        self.make(self.exe)
        self.make(self.script)

    @staticmethod
    def make(path, raw=b""):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(raw)

    def sync(self, client, action="auto", **expected):
        out = self.m.sync(client, action)
        for k, v in {"error": False, **expected}.items():
            self.assertEqual(out[k], v, out)
        return out

    def test_absent_and_forced(self):
        for client, path in self.m.paths.items():
            self.sync(client, "check", detected=False, registered=False)
            self.sync(client, "auto", detected=False, registered=False)
            self.assertFalse(path.exists())
            self.sync(client, "enable", detected=False, registered=True)
            self.sync(client, "disable", paused=True, registered=False)
            self.sync(client, "auto", paused=True, registered=False)
            self.assertFalse(c.NAME in path.read_text())

    def test_registration_shape(self):
        self.make(self.gui)
        self.make(self.cli)
        self.sync("workbuddy", launch=str(self.gui), detected=True, registered=True)
        self.sync("codex", launch="", detected=True, registered=True)
        for client, servers in (("workbuddy", json.loads(self.wb.read_text())["mcpServers"]),
                                ("codex", tomllib.loads(self.cx.read_text())["mcp_servers"])):
            self.assertEqual(servers, {"bridgechat_win": {
                "command": str(self.exe), "args": ["-I", "-B", "-X", "utf8", str(self.script), "mcp", client]}})

    def test_codex_home_and_chatgpt(self):
        custom = self.home / "Other"
        self.m = c.Manager(*self.args, custom, native=True)
        expected = custom / "config.toml"
        uri = "shell:AppsFolder\\" + c.CHATGPT + "!ChatGPT"
        with mock.patch("connections._packaged_gui", side_effect=lambda f: uri if f == c.CHATGPT else ""), \
                mock.patch.dict(os.environ, {}, clear=True):
            self.sync("codex", detected=False, registered=False, launch="")
            self.make(expected, b"model='demo'\n")
            self.sync("codex", detected=True, registered=True, launch=uri, path=str(expected))
            self.assertFalse(self.cx.exists())
            self.assertIn("bridgechat_win", expected.read_text())
        with mock.patch("connections._packaged_gui", return_value="shell:AppsFolder\\" + c.CODEX + "!App"), \
                mock.patch.dict(os.environ, {}, clear=True):
            self.sync("codex", detected=True, registered=True, launch="shell:AppsFolder\\" + c.CODEX + "!App")

    def test_check_has_no_side_effects(self):
        self.make(self.gui)
        self.sync("workbuddy", "check", detected=True, registered=False)
        self.assertFalse(self.wb.exists())
        self.assertFalse(self.data.exists())

    def test_codex_home_change_preserves_old_receipt(self):
        self.make(self.cx, b'# original\n')
        self.sync("codex", registered=True)
        old = self.m
        current = self.cx.read_bytes()
        state = self.data / "codex.registration.json"
        record = state.read_bytes()
        custom = self.home / "alternate"
        target = custom / "config.toml"
        self.make(target, b'# alternate\n')
        self.m = c.Manager(*self.args, custom, native=False)
        for action in ("auto", "enable", "check", "disable"):
            status = self.sync("codex", action, registered=False, error=True)
            self.assertIn("CODEX_HOME", status["detail"])
            self.assertEqual(state.read_bytes(), record)
            self.assertEqual(target.read_bytes(), b'# alternate\n')
            self.assertEqual(self.cx.read_bytes(), current)
        self.assertFalse(old.sync("codex", "disable")["error"])
        self.assertEqual(self.cx.read_bytes(), b'# original\n')
        self.assertFalse(state.exists())
        self.sync("codex", "enable", registered=True, paused=False)
        self.assertIn(c.NAME, target.read_text())

    def test_change_home_after_old_registration_removed_by_client(self):
        self.make(self.cli)
        self.sync("codex", registered=True)
        self.cx.unlink()
        self.sync("codex", "disable", registered=False, paused=True)
        self.m = c.Manager(*self.args, self.home / "alternate", native=False)
        self.sync("codex", "enable", registered=True, paused=False)

    def test_bom_comments_and_undo(self):
        for client, config in (("codex", '# 测试\r\n[mcp_servers.abc]\r\ncommand = "测试"'),
                               ("workbuddy", '{ /* // 其他 */ "hidden":",}", "mcpServers":{\r\n'
                                ' "old":{"command":"https://demo","args":["//x"]}, // 请保留\r\n},}')):
            path = self.m.paths[client]
            before = c.BOM + config.encode()
            self.make(path, before)
            first = self.sync(client, registered=True)
            self.assertEqual(Path(first["backup"]).read_bytes(), before)
            wrote = path.read_bytes()
            self.assertTrue(wrote.startswith(c.BOM))
            self.assertIn("测试" if client == "codex" else "// 请保留", wrote.decode())
            self.m = c.Manager(*self.args, native=False)
            self.sync(client, registered=True, backup=first["backup"])
            self.assertEqual(wrote, path.read_bytes())
            status = self.sync(client, "disable", registered=False, paused=True)
            self.assertEqual(Path(status["backup"]).read_bytes(), wrote)
            self.assertEqual(path.read_bytes(), before)
            self.m = c.Manager(*self.args, native=False)
            self.sync(client, paused=True, registered=False)
            self.assertEqual(path.read_bytes(), before)
            self.sync(client, "enable", paused=False, registered=True)
            self.assertEqual(wrote, path.read_bytes())

    def test_preserve_user_changes_and_foreign_servers(self):
        self.make(self.wb, b'{"mcpServers":{"old":{"command":"old"}}}')
        self.make(self.cx, b'[mcp_servers.old]\ncommand="old"')
        self.sync("workbuddy", registered=True)
        self.sync("codex", registered=True)
        extra = json.loads(self.wb.read_text())
        extra["mcpServers"]["next"] = dict(command="new")
        extra["other"] = ["bar"]
        self.wb.write_text(json.dumps(extra, indent=2))
        self.cx.write_bytes(self.cx.read_bytes() + b'\n# optional\n[mcp_servers.next]\ncommand="new"\n')
        self.sync("workbuddy", "disable", registered=False)
        self.sync("codex", "disable", registered=False)
        del extra["mcpServers"][c.NAME]
        self.assertEqual(json.loads(self.wb.read_text()), extra)
        self.assertEqual(tomllib.loads(self.cx.read_text())["mcp_servers"], extra["mcpServers"])
        self.assertIn("# optional", self.cx.read_text())

    def test_inline_codex(self):
        for source in [b'mcp_servers = {}', b'mcp_servers = {abc={command="abc"}}']:
            self.make(self.cx, source)
            self.sync("codex", "enable", registered=True)
            self.cx.write_bytes(self.cx.read_bytes() + b'\nmodel = "custom"')
            self.sync("codex", "disable", registered=False)
            self.assertEqual(self.cx.read_bytes(), source + b'\nmodel = "custom"')

    def test_damaged_duplicate_and_name_conflicts(self):
        for client, cases in [("codex", ['[oops', 'key=1\nkey=1', 'mcp_servers=1',
                                       '[mcp_servers.bridgechat_win]\ncommand="other"']),
                               ("workbuddy", ['', '{bad', '[]', '{,}', '{"a":[,]}', '{"mcpServers": []}', '{"a":1,"a":2}',
                                            '{"mcpServers":{"bridgechat_win":null}}', '{"n": NaN}'])]:
            for src in cases + ["\udcff"]:
                path = self.m.paths[client]
                raw = src.encode("utf-8", "surrogateescape")
                self.make(path, raw)
                out = self.sync(client, "enable", registered=False, error=True)
                self.assertEqual(path.read_bytes(), raw, out)

    def test_unowned_registration_retained(self):
        self.make(self.wb, json.dumps({"mcpServers": {c.NAME: self.m.spec("workbuddy")}}).encode())
        old = self.wb.read_bytes()
        self.sync("workbuddy", registered=True)
        self.sync("workbuddy", "disable", error=True, paused=True, registered=True)
        self.assertEqual(old, self.wb.read_bytes())

    def test_equivalent_other_name_retained(self):
        spec = self.m.spec("workbuddy")
        spec["command"] = spec["command"].upper().replace("/", "\\")
        self.make(self.wb, json.dumps({"mcpServers": {"alias": spec}}).encode())
        old = self.wb.read_bytes()
        self.sync("workbuddy", registered=False, error=True)
        self.assertEqual(old, self.wb.read_bytes())

    def test_respect_manual_deactivation(self):
        self.make(self.cli)
        self.sync("codex", registered=True)
        raw = self.cx.read_bytes() + b"enabled = false\n"
        self.cx.write_bytes(raw)
        self.sync("codex", error=True, registered=False)
        self.assertEqual(raw, self.cx.read_bytes())
        self.sync("codex", "disable", error=True, paused=True)
        self.assertEqual(raw, self.cx.read_bytes())

    def test_client_normalization(self):
        self.sync("codex", "enable", registered=True)
        self.sync("workbuddy", "enable", registered=True)
        obj = json.loads(self.wb.read_text())
        obj["mcpServers"][c.NAME].update(disabled=False, type="stdio", env={})
        self.wb.write_text(json.dumps(obj))
        current = self.cx.read_text().replace("[mcp_servers.bridgechat_win]", '[mcp_servers."bridgechat_win"]')
        self.cx.write_bytes((current + 'enabled = true\n# new\n[other]\ntest = 1\n').encode())
        for client in self.m.paths:
            self.sync(client, registered=True)
            self.sync(client, "disable", paused=True, registered=False)
        self.assertEqual(json.loads(self.wb.read_text()), {"mcpServers": {}})
        self.assertEqual(tomllib.loads(self.cx.read_text()), {"other": {"test": 1}})
        self.assertIn("# new", self.cx.read_text())

    def test_simulated_msix_api(self):
        k = mock.Mock()
        def packages(family, count, names, size, buf):
            count._obj.value = 1
            size._obj.value = 128
            if names is None:
                return 122
            names[0] = family
            return 0
        def get_ids(handle, size, raw, count):
            count._obj.value = 2
            result = b"H" * 16 + ("Other!App\0" + c.CODEX + "!App\0").encode("utf-16-le")
            size._obj.value = len(result)
            if raw is None:
                return 122
            raw.raw = result
            return 0
        k.GetPackagesByPackageFamily.side_effect = packages
        k.OpenPackageInfoByFullName.return_value = 0
        k.GetPackageApplicationIds.side_effect = get_ids
        with mock.patch("ctypes.WinDLL", create=True, return_value=k):
            self.assertEqual(c._packaged_gui(c.CODEX), "shell:AppsFolder\\" + c.CODEX + "!App")
            self.assertEqual(c._packaged_gui(c.CHATGPT), "")
        self.assertEqual(k.ClosePackageInfo.call_count, 2)

    def test_repair_missing_registration(self):
        self.make(self.wb, b'{"mcpServers":{}}')
        self.sync("workbuddy", registered=True)
        new = b'{"mcpServers": {"other": {}}}'
        self.wb.write_bytes(new)
        self.sync("workbuddy", registered=True)
        self.sync("workbuddy", "disable", paused=True)
        self.assertEqual(self.wb.read_bytes(), new)

    def test_backup_corruption_does_not_replace_config(self):
        self.make(self.cx, b'# other\nmodel = "demo"\n')
        backup = Path(self.sync("codex", registered=True)["backup"])
        backup.write_bytes(b'model = "unexpected"')
        self.sync("codex", "disable", registered=False)
        self.assertEqual(tomllib.loads(self.cx.read_text()), {"model": "demo"})

    def test_file_lock_and_idempotency(self):
        self.make(self.wb, b'{"test":true}')
        with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
            results = list(pool.map(lambda _: c.Manager(*self.args, native=False).sync("workbuddy"), range(12)))
        self.assertTrue(all(out["registered"] for out in results), results)
        self.assertEqual(len(list((self.data / "backups").glob("*.bak"))), 1)
        self.assertEqual(self.wb.read_text().count(c.NAME), 1)

    def test_external_edit_before_commit(self):
        self.make(self.cx, b'# safe')
        original = c._save
        def compete(path, raw, before):
            if path == self.cx:
                path.write_bytes(b'# external')
            return original(path, raw, before)
        with mock.patch("connections._save", side_effect=compete):
            self.sync("codex", registered=False, error=True)
        self.assertEqual(self.cx.read_bytes(), b'# external')
        self.sync("codex", registered=True)
        self.sync("codex", "disable", registered=False)
        self.assertEqual(self.cx.read_bytes(), b'# external')

    def test_invalid_runtime_and_backup_failure(self):
        self.make(self.wb, b'{"test":true}')
        with mock.patch.object(self.m, "_backup", side_effect=PermissionError("do not expose")):
            out = self.sync("workbuddy", error=True)
            self.assertNotIn("do not expose", out["detail"])
        self.assertEqual(self.wb.read_bytes(), b'{"test":true}')
        self.exe.unlink()
        self.sync("workbuddy", error=True, registered=False)
        self.assertEqual(self.wb.read_bytes(), b'{"test":true}')

    def test_symlink_guard(self):
        target = self.home / "other"
        self.make(target, b"{}")
        self.wb.parent.mkdir()
        try:
            self.wb.symlink_to(target)
        except OSError:
            self.skipTest("当前测试目录无法创建软链接")
        self.sync("workbuddy", registered=False, error=True)
        self.assertEqual(target.read_bytes(), b"{}")

    def test_invalid_request(self):
        with self.assertRaises(ValueError):
            self.m.sync("../other")
        with self.assertRaises(ValueError):
            self.m.sync("codex", "overwrite")


if __name__ == "__main__":
    unittest.main()
