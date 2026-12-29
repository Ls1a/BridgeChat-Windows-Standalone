"""CLI installation tests. All downloads are in-memory synthetic archives."""
from dataclasses import replace
import hashlib
import io
from pathlib import Path
import ssl
import sys
import tarfile
import tempfile
from unittest import TestCase, main, mock
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import dependencies as d


def synthetic(actor, *, extra=None, symlink=False, missing=False, wrong_machine=False):
    # Deliberately incomplete inert header. Never launch any installer in a test.
    header = b"MZ" + b"\x00" * 58 + b"\x40\0\0\0PE\0\0"
    header += b"\x64\x86" if not wrong_machine else b"\x4c\x01"
    spec = d._PACKAGES[actor]
    names = [(spec.entry, header)] + [(k, b"vendor") for k in spec.required]
    if missing:
        names.pop()
    out = io.BytesIO()
    if actor == "wbcode":
        with zipfile.ZipFile(out, 'w') as z:
            for name, body in names:
                z.writestr(name, body)
            if extra is not None:
                info = zipfile.ZipInfo(extra)
                # Preserve the malformed member even on Windows where ZipInfo normalises backslashes.
                info.filename = extra
                if symlink:
                    info.external_attr = 0o120777 << 16
                z.writestr(info,b"outside")
    else:
        with tarfile.open(mode="w:gz",fileobj=out) as tar:
            names.append(("codex-resources/voice/licenses/PCRE2.md",b"test-notice"))
            for name, body in names:
                member = tarfile.TarInfo(d._VENDOR + name)
                member.size = len(body)
                tar.addfile(member, io.BytesIO(body))
            if extra is not None:
                member = tarfile.TarInfo(extra)
                if symlink:
                    member.type = tarfile.SYMTYPE
                    member.linkname = "../outside"
                tar.addfile(member)
    return out.getvalue()


class Packages(TestCase):
    def setUp(self):
        tmp = ROOT.parent / "tmp"
        tmp.mkdir(exist_ok=True)
        temp = tempfile.TemporaryDirectory(dir=tmp,prefix="模拟 下载-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.data = self.root / "账户 甲/数据"
        self.tools = self.data / "tools"
        self.net = mock.patch.object(d.http.client,"HTTPSConnection").start()
        self.addCleanup(mock.patch.stopall)

    def fake(self,actor, **changes):
        source = synthetic(actor, **changes)
        original = d._PACKAGES[actor]
        pinned = replace(original, digest=hashlib.new(original.algo,source).hexdigest())
        with mock.patch.dict(d._PACKAGES, {actor:pinned}), mock.patch.object(
                d, "_download", side_effect=lambda spec, out: out.write(source)):
            return d.install(actor,self.data)

    def test_native_layout_retained_and_no_launch(self):
        for actor in ("wbcode","codex"):
            spec = d._PACKAGES[actor]
            self.assertIn(spec.name, self.fake(actor))
            root = self.tools / actor
            self.assertTrue((root/spec.entry).read_bytes().startswith(b"MZ"))
            self.assertTrue(all((root/k).is_file() for k in spec.required))
        self.assertEqual(sorted(p.name for p in self.tools.iterdir()),["codex","wbcode"])
        self.net.assert_not_called()

    def test_unsupported_actor_and_parallel_install(self):
        for actor in ("../codex", "other", 7, None, []):
            with self.assertRaises(RuntimeError):
                d.install(actor,self.data)
        with d._LOCKS["wbcode"], self.assertRaisesRegex(RuntimeError,"正在安装"):
            d.install("wbcode",self.data)
        self.net.assert_not_called()
        self.assertFalse(self.tools.exists())

    def test_no_overwrite_or_network(self):
        self.fake("codex")
        target = self.tools / "codex/bin/codex.exe"
        target.write_bytes(b"do not replace")
        with self.assertRaisesRegex(RuntimeError,"已保留"):
            d.install("codex",self.data)
        self.assertEqual(target.read_bytes(),b"do not replace")
        self.net.assert_not_called()

    def test_symlink_guard(self):
        elsewhere = self.root / "others"
        elsewhere.mkdir()
        self.data.mkdir(parents=True)
        try:
            self.tools.symlink_to(elsewhere,target_is_directory=True)
        except OSError:
            self.skipTest("creating test links not permitted")
        with self.assertRaisesRegex(RuntimeError,"链接"):
            self.fake("wbcode")
        self.assertFalse(list(elsewhere.iterdir()))

    def test_archive_hash_before_extraction(self):
        for actor in d._PACKAGES:
            with mock.patch.object(d, "_download", side_effect=lambda s,out: out.write(b"corrupt")), \
                    self.assertRaisesRegex(RuntimeError,"校验失败"):
                d.install(actor,self.data)
        self.assertFalse(list(self.tools.iterdir()))

    def test_reject_traversal_devices_links_duplicates_and_partial_archives(self):
        for actor, prefix in [("wbcode","vendor/"), ("codex",d._VENDOR)]:
            for name in ("../foreign", "/escape", "file:alternate", "AUX.log", "CON", "bad\\file", "trail."):
                with self.subTest(actor=actor, name=name), self.assertRaises(RuntimeError):
                    self.fake(actor,extra=prefix + name)
            duplicate = ("CODEBUDDY.EXE" if actor=="wbcode" else prefix + "BIN/CODEX.EXE")
            for change in [{"extra":prefix+"link","symlink":True}, {"missing":True},
                           {"wrong_machine":True}, {"extra":duplicate}]:
                with self.subTest(actor=actor, change=change), self.assertRaises(RuntimeError):
                    self.fake(actor,**change)
            self.assertFalse(list(self.tools.iterdir()))

    def test_decompressed_limit(self):
        with mock.patch.object(d,"_MAX_UNPACKED",20), self.assertRaises(RuntimeError):
            self.fake("codex")
        self.assertFalse(list(self.tools.iterdir()))

    def test_does_not_replace_directory_appearing_mid_download(self):
        actor = "wbcode"
        source = synthetic(actor)
        spec = replace(d._PACKAGES[actor], digest=hashlib.sha256(source).hexdigest())
        def competing_install(spec,out):
            (self.tools / actor).mkdir()
            (self.tools / actor / "other").write_bytes(b"keep")
            out.write(source)
        with mock.patch.dict(d._PACKAGES,{actor:spec}), mock.patch.object(d, "_download",
                side_effect=competing_install), self.assertRaisesRegex(RuntimeError,"保留"):
            d.install(actor,self.data)
        self.assertEqual((self.tools / actor / "other").read_bytes(), b"keep")
        self.assertFalse((self.tools / actor / spec.entry).exists())

    def test_fixed_https_no_redirects_or_account_headers(self):
        with mock.patch.object(d.sys, "platform", "win32"), \
             mock.patch.object(ssl.SSLContext, "load_default_certs",return_value=None):
            for actor in d._PACKAGES:
                self.net.reset_mock()
                spec = d._PACKAGES[actor]
                res = self.net.return_value.getresponse.return_value
                res.status = 302
                with self.assertRaises(RuntimeError):
                    d._download(spec,io.BytesIO())
                self.net.assert_called_once()
                args = self.net.call_args
                self.assertIn(args.args[0], ["registry.npmjs.org","acc-1258344699.cos.accelerate.myqcloud.com"])
                self.assertTrue(args.kwargs["context"].check_hostname)
                self.assertEqual(args.kwargs["context"].verify_mode, ssl.CERT_REQUIRED)
                sent = self.net.return_value.request
                sent.assert_called_once()
                self.assertEqual(sent.call_args.args[0],"GET")
                self.assertEqual(set(sent.call_args.kwargs["headers"]),{"Accept-Encoding","User-Agent"})
                self.net.return_value.close.assert_called_once()
                res.status = 200
                res.length = d._MAX_DOWNLOAD+1
                with self.assertRaises(RuntimeError):
                    d._download(spec,io.BytesIO())
                res.length = None
                res.read.side_effect = [b"12",b"34", b""]
                with mock.patch.object(d, "_MAX_DOWNLOAD",3), self.assertRaises(RuntimeError):
                    d._download(spec,io.BytesIO())

    @mock.patch.object(d.time, "sleep", return_value=None)
    def test_interrupted_download_and_range_fallback(self, _sleep):
        spec = d._PACKAGES["codex"]
        with mock.patch.object(d.sys, "platform", "win32"), \
             mock.patch.object(ssl.SSLContext, "load_default_certs", return_value=None):
            for response in (200, 206):
                self.net.reset_mock()
                res = mock.Mock(status=200, length=6)
                res.read.side_effect = [b"abc", TimeoutError()]
                resumed = mock.Mock(status=response, length=3 if response == 206 else 6)
                resumed.getheader.return_value = "bytes 3-5/6"
                resumed.read.side_effect = [b"def" if response == 206 else b"abcdef", b""]
                self.net.return_value.getresponse.side_effect = [res, resumed]
                out = io.BytesIO()
                d._download(spec, out)
                self.assertEqual(out.getvalue(),b"abcdef")
                self.assertEqual(self.net.return_value.request.call_args.kwargs["headers"]["Range"], "bytes=3-")
                self.assertEqual(self.net.return_value.close.call_count,2)

    @mock.patch.object(d.time, "sleep", return_value=None)
    def test_never_appends_inconsistent_ranges_and_limits_retries(self, _sleep):
        spec = d._PACKAGES["wbcode"]
        with mock.patch.object(d.sys, "platform", "win32"), \
             mock.patch.object(ssl.SSLContext, "load_default_certs", return_value=None):
            res = mock.Mock(status=200, length=6)
            res.read.side_effect = [b"abc", b""]
            wrong = mock.Mock(status=206, length=4)
            wrong.getheader.return_value = "bytes 2-5/6"
            self.net.return_value.getresponse.side_effect = [res, wrong]
            out = io.BytesIO()
            with self.assertRaises(RuntimeError):
                d._download(spec,out)
            self.assertEqual(out.getvalue(), b"abc")
            wrong.read.assert_not_called()
            self.net.reset_mock()
            self.net.return_value.getresponse.side_effect = TimeoutError("do not display")
            with self.assertRaises(RuntimeError) as error:
                d._download(spec, io.BytesIO())
            self.assertNotIn("do not display",str(error.exception))
            self.assertEqual(self.net.return_value.request.call_count,3)
            self.assertEqual(self.net.return_value.close.call_count,3)

if __name__ == "__main__":
    main()
