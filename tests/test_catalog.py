"""Synthetic expert metadata only. No accounts, CLI or installed WorkBuddy are accessed."""
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import catalog as c

MARK = "do-not-expose-placeholder"
MANIFEST = ".codebuddy-plugin/plugin.json"
FIELDS = {"id", "name", "description", "tags", "connectors", "kind"}


def manifest(**changes):
    value = dict(name="demo-expert", expertType="agent", version="1.0.0",
                 description="internal default", displayName={"en": "Writer", "zh": "公文助手"},
                 displayDescription={"zh": "审核公文，检查用语。", "en": "Review documents"},
                 profession={"zh": "公文编辑"}, agentName="my-writer", agents=["./agents/writer.md"],
                 tags=[{"zh": "通知", "en": "Notice"}, "报告", "报告"],
                 author={"name": MARK, "email": MARK + "@example.test"}, defaultInitPrompt={"zh": MARK},
                 avatar="https://example.test/" + MARK, quickPrompts=[MARK],
                 dependencies={"mcpServers": {"example": {"command": MARK, "args": [MARK]}},
                               "connectors": ["tencent-docs", ["enterprise_teacher-assistant",
                                                                 "teacher-assistant"], "feishu"]})
    value.update(changes)
    return json.dumps(value, ensure_ascii=False).encode()


def package(entries):
    raw = io.BytesIO()
    with zipfile.ZipFile(raw, "w", compression=zipfile.ZIP_DEFLATED) as z:
        for name, payload in entries:
            z.writestr(name, payload)
    return raw.getvalue()


class Package(unittest.TestCase):
    def test_localized_fields_connectors_and_exact_schema(self):
        entry = c.parse_package(manifest())
        self.assertEqual(set(entry), FIELDS)
        self.assertEqual(entry["name"], "公文助手")
        self.assertEqual(entry["kind"], "expert")
        self.assertEqual(entry["description"], "审核公文，检查用语。")
        self.assertEqual(entry["tags"], ["通知", "报告", "公文编辑"])
        self.assertEqual(entry["connectors"], ["tencent-docs",
                         "enterprise_teacher-assistant 或 teacher-assistant", "feishu"])
        self.assertNotIn(MARK, repr(entry))
        self.assertEqual(c.clean(entry), entry)
        self.assertRegex(entry["id"], "^e_[a-f0-9]{24}$")

    def test_zip_is_never_extracted_and_only_manifest_is_read(self):
        for prefix in ("", "demo/"):
            data = package([(prefix + MANIFEST, manifest(expertType="team", teamInfo={"leadAgent": MARK},
                                                        members=[{"name": MARK}])),
                            (prefix + ".mcp.json", MARK), (prefix + "agents/main.md", MARK),
                            (prefix + "hooks/example.ps1", MARK)])
            read = []
            original = zipfile.ZipFile.open

            def record(z, member):
                read.append(member.filename)
                return original(z, member)
            with mock.patch.object(zipfile.ZipFile, "open", record):
                entry = c.parse_package(data)
            self.assertEqual(read, [prefix + MANIFEST])
            self.assertEqual(entry["kind"], "team")
            self.assertNotIn(MARK, str(entry))

    def test_english_fallback_and_stable_id(self):
        entry = c.parse_package(b"\xef\xbb\xbf" + manifest(displayName={"en": "Writer"},
                                   displayDescription={"en": "Reports"}))
        self.assertEqual(entry["description"], "Reports")
        other = c.clean(dict(kind="expert", name="writer", description="修改内容", id=MARK))
        self.assertEqual(entry["id"], other["id"])
        connector = c.clean(dict(kind="connector", name="Writer", token=MARK, args=[MARK]))
        self.assertNotEqual(entry["id"], connector["id"])
        self.assertEqual(set(connector), FIELDS)
        self.assertNotIn(MARK, repr(connector))

    def test_reject_non_expert_invalid_duplicate_and_oversized(self):
        for raw in (manifest(expertType="skill"), manifest(expertType="connector"),
                    b'{"name":"only-plugin"}', b'{"expertType":"team","expertType":"agent","name":"demo"}',
                    b"[]", b"{", b"PK\x03\x04", b"\xff", b" " * (c.MAX_MANIFEST + 1),
                    manifest(displayName="https://example.invalid/" + MARK),
                    package([("demo.json", manifest())]),
                    package([(MANIFEST, b"X" * (c.MAX_MANIFEST + 1))]),
                    package([("a/" + MANIFEST, manifest()), ("b/" + MANIFEST, manifest())]),
                    package([("../" + MANIFEST, manifest())]),
                    package([(MANIFEST, manifest()), ("..\\leak", MARK)])):
            with self.assertRaises(ValueError) as err:
                c.parse_package(raw)
            self.assertNotIn(MARK, str(err.exception))
        link = zipfile.ZipInfo(MANIFEST)
        link.external_attr = 0o120777 << 16
        with self.assertRaises(ValueError):
            c.parse_package(package([(link, manifest())]))
        with mock.patch.object(c, "MAX_PACKAGE", 8), self.assertRaises(ValueError):
            c.parse_package(manifest())

    def test_reject_unsafe_metadata_before_display(self):
        for value in ["https://example.invalid/" + MARK, "powershell -Command " + MARK,
                      "https%3A%2F%2Fexample.test", "命令：执行命令 " + MARK, "Bearer " + MARK,
                      "sk-proj-" + MARK, "token=" + MARK, "C:\\demo\\secret", "x\u202ehidden",
                      "<script>script()</script>", "command: " + MARK, "www.example.test"]:
            with self.subTest(value=value):
                obj = c.clean(dict(kind="team", name="团队", description=value, tags=[value],
                                   connectors=[value], body=MARK, link=MARK))
                self.assertEqual(obj["description"], "")
                self.assertEqual(obj["tags"], [])
                self.assertEqual(obj["connectors"], [])
                self.assertNotIn(MARK, str(obj))
                with self.assertRaises(ValueError):
                    c.clean(dict(kind="expert", name=value))
        for item in (None, {}, {"kind": "agent", "name": "test"}, {"kind": "expert", "name": " "}):
            with self.assertRaises(ValueError):
                c.clean(item)


class Discovery(unittest.TestCase):
    def setUp(self):
        tmp = ROOT.parent / "tmp"
        tmp.mkdir(exist_ok=True)
        temp = tempfile.TemporaryDirectory(dir=tmp, prefix="模拟 专家缓存-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.home = self.root / "模拟用户"
        self.cache = self.home / ".codebuddy/plugins/cache"

    def put(self, name="demo", version="1.0.0", data=None):
        p = self.cache / "market" / name / version / MANIFEST
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data if data is not None else manifest())
        return p

    def test_only_exact_cache_manifests_opened(self):
        target = self.put()
        for path in (self.home / ".codebuddy/settings.json", self.home / ".workbuddy/plugin.json",
                     self.cache.parent / "installed_plugins.json",
                     self.cache.parent / "marketplaces/market/demo/1.0.0" / MANIFEST,
                     target.parent.parent / "agents/secret.md", target.parent / ".mcp.json"):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(manifest(displayName=MARK))
        with mock.patch.object(c.os, "open", wraps=os.open) as opened:
            self.assertEqual(c.discover(self.home), [c.parse_package(manifest())])
            self.assertEqual([call.args[0] for call in opened.call_args_list], [target])

    def test_skip_other_plugins_oversized_and_prefer_newest(self):
        self.put(data=manifest(displayDescription="旧版"))
        self.put(version="1.2.9", data=manifest(displayDescription="旧版二"))
        self.put(version="1.2.10", data=manifest(displayDescription="新版"))
        self.put("other", data=manifest(expertType="tools"))
        self.put("invalid", data=b"{")
        self.put("big", data=b"x" * (c.MAX_MANIFEST + 1))
        entries = c.discover(self.home)
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["description"], "新版")

    def test_optional_listing_can_only_narrow_cache(self):
        self.put()
        self.put("disabled", data=manifest(displayName="已禁用"))
        self.put("unlisted", data=manifest(displayName="未列出"))
        listing = [{"id": "demo@market", "version": "1.0.0", "installPath": "../elsewhere"},
                   {"name": "disabled", "enabled": False}]
        self.assertEqual(c.discover(self.home, json.dumps(listing)), [c.parse_package(manifest())])
        self.assertEqual(c.discover(self.home, {"plugins": []}), [])
        with self.assertRaises(ValueError):
            c.discover(self.home, b"bad data")

    def test_nonlinked_bounded_local_tree(self):
        target = self.put()
        self.put("second", data=manifest(displayName="乙"))
        with mock.patch.object(c, "_MAX_FILES", 1):
            self.assertEqual(len(c.discover(self.home)), 1)
        with mock.patch.object(c, "_MAX_TOTAL", 2):
            self.assertEqual(c.discover(self.home), [])
        self.assertEqual(c.discover(self.home / "../other"), [])
        self.assertEqual(c.discover(Path("relative")), [])
        extra = self.root / "linked"
        try:
            extra.hardlink_to(target)
        except OSError:
            self.skipTest("test user cannot create links")
        self.assertEqual([row["name"] for row in c.discover(self.home)], ["乙"])

    def test_reject_linked_ancestor_and_manifest(self):
        source = self.root / "elsewhere.json"
        source.write_bytes(manifest())
        target = self.put()
        target.unlink()
        try:
            target.symlink_to(source)
            other = self.root / "other"
            other.symlink_to(self.home, target_is_directory=True)
        except OSError:
            self.skipTest("test user cannot create links")
        with mock.patch.object(c.os, "open", wraps=os.open) as opened:
            self.assertEqual(c.discover(self.home), [])
            self.assertEqual(c.discover(other), [])
            opened.assert_not_called()


class Search(unittest.TestCase):
    def test_chinese_english_dependency_matches_and_result_limit(self):
        items = [c.parse_package(manifest()),
                 c.clean(dict(kind="connector", name="腾讯文档", description="在线编辑")),
                 c.clean(dict(kind="team", name="图表组", description="制作通知海报", tags=["Excel"]))]
        self.assertEqual(c.rank(items, "请帮我拟一份开会通知", 1), [items[0]])
        self.assertEqual(c.rank(items, "EXCEL"), [items[2]])
        self.assertEqual(c.rank(items, "tencent-docs"), [items[0]])
        self.assertEqual(c.rank(items, "腾讯文档"), [items[1]])
        self.assertEqual(c.rank(items, "潜水装备"), [])
        self.assertEqual(c.rank(items, "", 0), [])
        self.assertEqual(len(c.rank(items, "", 2)), 2)

    def test_normalize_and_deduplicate_untrusted_results(self):
        entry = {"kind": "expert", "name": "游戏策划", "body": MARK, "id": MARK}
        self.assertEqual(c.rank([entry, entry, {}], "游戏"), [c.clean(entry)])


if __name__ == "__main__":
    unittest.main()
