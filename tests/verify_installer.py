"""Extract only. This test never launches Windows applications or looks up real profiles."""
import hashlib
import json
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import zipfile

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))
import build


def machine(path):
    b = path.read_bytes()
    assert b[:2] == b"MZ"
    offset = struct.unpack_from("<I", b, 60)[0]
    assert b[offset:offset + 4] == b"PE\0\0"
    return struct.unpack_from("<H", b, offset + 4)[0]


def main(exe, runtime):
    base = PROJECT.parent / "tmp"
    base.mkdir(exist_ok=True)
    assert sys.flags.optimize == 0 and machine(exe) == 0x14c
    assert build.sha(runtime) == build.SHA256
    assert build.sha(build.WEBVIEW) == build.WEBVIEW_SHA
    with tempfile.TemporaryDirectory(prefix="安装解包-", dir=base) as raw:
        tmp = Path(raw)
        extractor = shutil.which("7zz") or shutil.which("7z")
        if not extractor:
            raise RuntimeError("Install 7-Zip with NSIS support (7zz or 7z).")
        subprocess.run([extractor, "x", "-y", "-o" + str(tmp), str(exe)],
                       check=True, stdout=subprocess.DEVNULL)
        bundle = tmp / "$PLUGINSDIR/bundle"
        manifest = json.loads((bundle / build.MANIFEST).read_bytes())
        files = {p.relative_to(tmp).as_posix() for p in tmp.rglob("*") if p.is_file()}
        expected = {"$PLUGINSDIR/System.dll", "Uninstall.exe", "$PLUGINSDIR/bundle/" + build.MANIFEST}
        if (tmp/"$PLUGINSDIR/clients").exists():
            from provision import DESKTOP, verify
            for spec in DESKTOP.values():
                name = "$PLUGINSDIR/clients/" + spec.filename
                verify(tmp/name,spec)
                expected.add(name)
        expected.add("$PLUGINSDIR/nsDialogs.dll")
        assert files == expected | {"$PLUGINSDIR/bundle/" + k for k in manifest}
        assert machine(tmp / "Uninstall.exe") == 0x14c
        for name, signature in manifest.items():
            path = bundle / name
            assert not path.is_symlink() and build.sha(path) == signature
            if path.suffix in (".dll", ".pyd", ".exe"):
                # Managed interop assemblies have I386 headers.
                assert machine(path) == (0x14c if name in {"app/" + n for n in (*build.MANAGED,"NativeUI.dll")} else 0x8664), name
        with zipfile.ZipFile(runtime) as archive:
            allow = {"runtime/" + n for n in archive.namelist()}
            for n in archive.namelist():
                assert (bundle / "runtime" / n).read_bytes() == archive.read(n)
        with zipfile.ZipFile(build.WEBVIEW) as sdk:
            for name, member in build.WEBVIEW_FILES.items():
                assert (bundle / "app" / name).read_bytes() == sdk.read(member), name
        allow |= {"app/" + n for n in [*build.PAYLOAD, *build.WEBVIEW_FILES, "BridgeChat.exe", "BuddyLink.exe", "NativeUI.dll", "NSIS-LICENSE.txt"]}
        assert set(manifest) == allow
        assert "app/快速开始.html" in manifest
        assert (bundle / "app/version.txt").read_text(encoding="utf-8-sig").strip() == build.VERSION
        for name in build.PAYLOAD:
            src = PROJECT / name
            dest = bundle / "app" / name
            if src.suffix == ".txt":
                assert src.read_text(encoding="utf-8-sig") == dest.read_text(encoding="utf-8-sig")
            else:
                assert src.read_bytes() == dest.read_bytes(), name
        print(f"NSIS archive OK, {len(files)} files, {len(manifest)} manifest hashes. Runtime matches CPython x64.")
        # Only the packaged Python source is imported, using the host interpreter in an empty fixture.
        if sys.platform != "win32":
            code = """
import sys, pathlib, json
root = pathlib.Path(sys.argv[1])
source, dest = root / "$PLUGINSDIR/bundle", root / "用户 甲/Local/Programs/BridgeChatWin"
sys.path.insert(0, str(source / "app"))
import setup, bridge, desk, connections
assert bridge.HERE == source / "app"
assert setup.deploy(source, dest) == 1 + len(json.loads((source / setup.MANIFEST).read_bytes()))
assert setup.deploy(source, dest) == 0
assert setup.BASE == source
user = root / "用户 甲"
data = user / "Local/BridgeChatWin/data"
mgr = connections.Manager(user, user / "Local", user / "Roaming", data, dest, native=False)
for name, file in mgr.paths.items():
    file.parent.mkdir(parents=True)
    file.write_bytes(b'# existing' if name == 'codex' else b'{"mcpServers":{"other":{}}}')
saved = [p.read_bytes() for p in mgr.paths.values()]
a = desk.Workspace(data, mgr, apps=lambda:set(), launch=lambda *unused:None)
a.refresh(True)
assert all(c["registered"] and not c["connected"] for c in a.state()["clients"].values())
a.selftest()
assert a.test == "本机自检通过"
assert not a.state()["messages"]
setup.detach(mgr, data)
assert [p.read_bytes() for p in mgr.paths.values()] == saved
print("Extracted sources passed isolated deployment, reinstall, registration, local self-test and undo.")
"""
            subprocess.run([sys.executable, "-IB", "-c", code, str(tmp)], cwd=tmp, check=True)
            # Re-run all tests with the actual extracted application.
            shutil.copytree(PROJECT / "tests", bundle / "app/tests")
            shutil.copyfile(PROJECT / "sign_release.py", bundle / "app/tests/sign_release.py")
            subprocess.run([sys.executable, "-IB", "-m", "unittest", "discover", "-s", "tests"],
                           cwd=bundle / "app", check=True)
        print("Installer SHA256", build.sha(exe))


if __name__ == "__main__":
    main(*(Path(p).resolve() for p in sys.argv[1:]))
