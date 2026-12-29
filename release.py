"""Produce a signed GitHub release from a freshly built and verified Windows installer."""
import argparse
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
import json,zipfile
from sign_release import sign
from edition import VERSION, APP, STATIC, UI, EXE, fingerprint
from updater import REPO, checksum, inspect_manifest, load_ui

def publish_files(directory,key):
    exe=directory/EXE
    if not exe.is_file() or exe.read_bytes()[:2]!=b"MZ":
        raise ValueError("请先构建 Windows 安装包。")
    with zipfile.ZipFile(directory/UI,"w",compression=zipfile.ZIP_DEFLATED,compresslevel=9) as package:
        for name in STATIC:
            package.writestr(name,(APP/"static"/name).read_bytes())
    assets={name:dict(sha256=checksum((directory/name).read_bytes()),size=(directory/name).stat().st_size) for name in [EXE,UI]}
    doc=dict(project=REPO,platform="win-x64",version=VERSION,schema=1,backend=fingerprint(),files=assets)
    manifest=directory/"manifest.json"
    manifest.write_bytes((json.dumps(doc,sort_keys=True,indent=2)+"\n").encode("ascii"))
    sig=sign(key,manifest)
    inspect_manifest(manifest.read_bytes(),sig.read_bytes(),"v"+VERSION)
    load_ui((directory/UI).read_bytes(),assets[UI])
    print("Verified release v"+VERSION,assets[EXE]["sha256"])

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("artifacts",type=Path)
    parser.add_argument("signing_key",type=Path)
    args=parser.parse_args()
    publish_files(args.artifacts,args.signing_key)
