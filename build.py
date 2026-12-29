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
from edition import VERSION,EXE,STATIC,PY_FILES,RUNTIME_SHA

ROOT = Path(__file__).resolve().parent
DIST = "python-3.14.11-embed-amd64.zip"
SHA256 = RUNTIME_SHA
MANIFEST = "BridgeChatWin.manifest.json"
PAYLOAD = PY_FILES + ["static/" + s for s in STATIC] + ["使用说明.txt","version.txt"]


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def prepare(build, archive, license):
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
    entries = {p.relative_to(bundle).as_posix(): sha(p) for p in sorted(bundle.rglob("*")) if p.is_file()}
    (bundle / MANIFEST).write_text(json.dumps(entries, indent=2, sort_keys=True), encoding="ascii")
    (build/"windows.nsi").write_text((ROOT/"windows.nsi").read_text().replace("@VERSION@",VERSION))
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
    a = cli.parse_args()
    a.out.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(prefix="build-", dir=a.out.resolve()) as tmp:
        stage = Path(tmp)
        count = prepare(stage, a.runtime, a.nsis_license)
        subprocess.run(["makensis", "-INPUTCHARSET", "UTF8", "-V3", "windows.nsi"], cwd=stage, check=True)
        os.replace(stage / EXE, a.out / EXE)
        print("Files verified:", count, "SHA256:", sha(a.out / EXE))
