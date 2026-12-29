"""Exercise install/upgrade/reinstall/undo on extracted releases, never launch native code."""
import hashlib, json, os, shutil, subprocess, sys, tempfile
from pathlib import Path
from unittest.mock import patch
base=Path(__file__).resolve().parents[2]/"tmp"
base.mkdir(exist_ok=True)
def verified(exe,folder):
    extractor=shutil.which("7zz") or shutil.which("7z")
    if not extractor:
        raise RuntimeError("Install 7-Zip with NSIS support (7zz or 7z).")
    subprocess.run([extractor,"x","-o"+str(folder),"-y",str(exe)],check=True,stdout=subprocess.DEVNULL)
    bundle=folder/"$PLUGINSDIR/bundle"
    for name,digest in json.loads((bundle/"BridgeChatWin.manifest.json").read_bytes()).items():
        assert hashlib.sha256((bundle/name).read_bytes()).hexdigest()==digest
    return bundle
if __name__=="__main__":
    assert len(sys.argv)==3 and not sys.flags.optimize
    with tempfile.TemporaryDirectory(dir=base,prefix="升级测试-") as folder:
        root=Path(folder)
        old,new=(verified(Path(arg).resolve(),root/str(i)) for i,arg in enumerate(sys.argv[1:]))
        home=root/"临时账户"
        destination=home/"Local/Programs/BridgeChatWin"
        data=home/"Local/BridgeChatWin/data"
        program="""
import sys
from pathlib import Path
from unittest.mock import patch
source,dest,home,data=map(Path,sys.argv[1:])
sys.path.insert(0,str(source/"app"))
import setup, desk, connections
assert setup.deploy(source,dest)>0
mgr=connections.Manager(home,home/"Local",home/"Roaming",data,dest,native=False)
for person,path in mgr.paths.items():
    path.parent.mkdir(parents=True)
    path.write_bytes(b'# retain existing settings' if person=="codex" else b'{"mcpServers":{"other":{"command":"demo"}}}')
    (home/(person+".raw")).write_bytes(path.read_bytes())
w=desk.Workspace(data,mgr,apps=lambda:set(),launch=lambda *args:None)
w.refresh(True)
assert all(c["registered"] for c in w.state()["clients"].values())
w.api("post",dict(text="旧版文字",request_id="legacy"))
for person,path in mgr.paths.items():
    (home/(person+".installed")).write_bytes(path.read_bytes())
"""
        env={"HOME":str(home),"TMPDIR":str(root),"USERPROFILE":str(home)}
        if "SystemRoot" in os.environ:
            env["SystemRoot"]=os.environ["SystemRoot"]
        subprocess.run([sys.executable,"-IB","-c",program,*map(str,(old,destination,home,data))],env=env,cwd=root,check=True)
        sys.path.insert(0,str(new/"app"))
        import setup,desk,connections
        count=setup.deploy(new,destination)
        assert count>0 and setup.deploy(new,destination)==0
        if (new/"app/快速开始.html").is_file():
            assert (destination/"app/快速开始.html").read_bytes()==(new/"app/快速开始.html").read_bytes()
        mgr=connections.Manager(home,home/"Local",home/"Roaming",data,destination,native=False)
        w=desk.Workspace(data,mgr,apps=lambda:set(),launch=lambda *args:None)
        w.refresh(True)
        assert all(c["registered"] for c in w.state()["clients"].values())
        for name,path in mgr.paths.items():
            assert path.read_bytes()==(home/(name+".installed")).read_bytes()
        w.api("send",dict(text="升级后文字",mode="note",request_id="current"))
        assert [m["text"] for m in w.state()["messages"]]==["旧版文字","升级后文字"]
        w.studio.close()
        setup.detach(mgr,data)
        for name,path in mgr.paths.items():
            assert path.read_bytes()==(home/(name+".raw")).read_bytes()
        from edition import VERSION
        print("PASS older release ->",VERSION,"upgrade. Changed files",count,". Reinstall changed 0. Preserved prior text, no duplicate registrations, undo byte-identical.")
