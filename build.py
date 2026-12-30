"""Build with Python 3.13+ and NSIS 3.13. The inputs and payload are allow-listed."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import zipfile
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
from edition import VERSION,EXE,STATIC,PY_FILES,RUNTIME_SHA,NATIVE_SHA

ROOT = Path(__file__).resolve().parent
DIST = "python-3.14.11-embed-amd64.zip"
SHA256 = RUNTIME_SHA
MANIFEST = "BridgeChatWin.manifest.json"
PAYLOAD = PY_FILES + ["static/" + s for s in STATIC] + ["使用说明.txt", "快速开始.html", "version.txt"]
WEBVIEW = ROOT.parent / "deps/webview.zip"
WEBVIEW_SHA = "ef128016dd1e51c59178c827ed5b8aa3322c57afa8675d930f8109505542ad74"
MANAGED = ("Microsoft.Web.WebView2.Core.dll", "Microsoft.Web.WebView2.WinForms.dll")
WEBVIEW_FILES = {name: "lib/net462/" + name for name in MANAGED}
WEBVIEW_FILES.update({"WebView2Loader.dll": "runtimes/win-x64/native/WebView2Loader.dll",
                      "WebView2-LICENSE.txt": "LICENSE.txt"})


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def desktop(app):
    if sha(WEBVIEW) != WEBVIEW_SHA:
        raise RuntimeError("WebView2 SDK checksum mismatch")
    with zipfile.ZipFile(WEBVIEW) as sdk:
        for name, member in WEBVIEW_FILES.items():
            (app / name).write_bytes(sdk.read(member))
    subprocess.run([r"C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe",
                    "/nologo", "/target:winexe", "/platform:x64", "/codepage:65001",
                    "/reference:System.Windows.Forms.dll", "/reference:System.Drawing.dll",
                    *("/reference:" + name for name in MANAGED),
                    "/win32icon:static/bridgechat.ico", "/out:BridgeChat.exe", str(ROOT / "Desktop.cs")],
                   cwd=app, check=True)
    framework=Path(os.environ["SystemRoot"])/"Microsoft.NET/Framework64/v4.0.30319"
    with tempfile.TemporaryDirectory(dir=app.parent.parent) as temp:
        builder=Path(temp).resolve()/"InteropBuilder.exe"
        subprocess.run([str(framework/"csc.exe"),"/nologo","/platform:x64","/codepage:65001",
                        "/out:"+str(builder),str(ROOT/"InteropBuilder.cs")],cwd=app,check=True)
        subprocess.run([str(builder)],cwd=app,check=True)
    subprocess.run([str(framework/"csc.exe"),"/nologo","/platform:x64","/codepage:65001",
                    "/reference:System.Web.Extensions.dll","/reference:NativeUI.dll",
                    "/out:BuddyLink.exe",str(ROOT/"BuddyLink.cs")],cwd=app,check=True)


def check_native():
    # Include desktop, embedded dependencies and installation logic in the live-update boundary.
    digest=hashlib.sha256()
    for source in ["Desktop.cs","BuddyLink.cs","InteropBuilder.cs","windows.nsi","build.py"]:
        digest.update((ROOT/source).read_bytes())
    if digest.hexdigest()!=NATIVE_SHA:
        raise RuntimeError("Native inputs changed. Set edition.NATIVE_SHA to "+digest.hexdigest())


def prepare(build, archive, license):
    check_native()
    if sha(archive) != SHA256:
        raise RuntimeError("Runtime checksum mismatch")
    bundle = build / "bundle"
    app = bundle / "app"
    (app / "static").mkdir(parents=True)
    with zipfile.ZipFile(archive) as z:
        z.extractall(bundle / "runtime")
    for name in PAYLOAD:
        src = ROOT / name
        if src.is_symlink():
            raise RuntimeError("Linked source file")
        if name.endswith((".py", ".js", ".html", ".css", ".txt")):
            text = src.read_text(encoding="utf-8-sig")
            if any(token.casefold() in text.casefold() for token in (
                    "/Users/", "Library/Application Support/", "BridgeChat/Relay")):
                raise RuntimeError(f"Unexpected original environment in {name}")
        if name.endswith(".py"):
            compile(src.read_bytes(), name, "exec")
        if name.endswith(".txt"):
            (app / name).write_text(text, encoding="utf-8-sig", newline="\r\n")
        else:
            shutil.copyfile(src, app / name)
    shutil.copyfile(license, app / "NSIS-LICENSE.txt")
    desktop(app)
    entries = {p.relative_to(bundle).as_posix(): sha(p) for p in sorted(bundle.rglob("*")) if p.is_file()}
    (bundle / MANIFEST).write_text(json.dumps(entries, indent=2, sort_keys=True), encoding="ascii")
    script = (ROOT / "windows.nsi").read_text(encoding="utf-8").replace("@VERSION@", VERSION)
    (build / "windows.nsi").write_text(script, encoding="utf-8")
    with (build / "remove-files.nsh").open("w", encoding="utf-8-sig") as f:
        for name in [*entries, MANIFEST]:
            rel = name.replace("/", "\\")
            print(f'Delete "$INSTDIR\\{rel}"', file=f)
        for folder in ["app\\static", "app", "runtime"]:
            print(f'RMDir "$INSTDIR\\{folder}"', file=f)
    return len(entries)


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("runtime", type=Path)
    cli.add_argument("nsis_license", type=Path)
    cli.add_argument("out", type=Path)
    cli.add_argument("--clients",type=Path,help="Include both verified original client installers for local deployment")
    a = cli.parse_args()
    defines = []
    if a.clients:
        from provision import DESKTOP, verify
        for spec in DESKTOP.values():
            verify(a.clients / spec.filename,spec)
        defines.append("-DCLIENTS_DIR="+str(a.clients.resolve()))
    a.out.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(prefix="build-", dir=a.out.resolve()) as tmp:
        stage = Path(tmp)
        count = prepare(stage, a.runtime, a.nsis_license)
        subprocess.run(["makensis", "-INPUTCHARSET", "UTF8", "-V3", *defines, "windows.nsi"], cwd=stage, check=True)
        os.replace(stage / EXE, a.out / EXE)
        print("Files verified:", count, "SHA256:", sha(a.out / EXE))
