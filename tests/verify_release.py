"""Check an actual signed release, either in a directory or via its anonymous public feed."""
import http.client, sys, tempfile
from pathlib import Path
from unittest.mock import patch,Mock
APP=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(APP))
from connections import Manager
from desk import Workspace,LocalHTTP
import updater as u

class Folder:
    def __init__(self,folder):
        self.root=Path(folder)
    def latest(self):
        return dict(tag="v"+u.VERSION,assets={n:n for n in ("manifest.json","manifest.sig",u.UI,u.EXE)})
    def download(self,asset,limit):
        raw=(self.root/asset).read_bytes()
        assert len(raw)<=limit
        return raw

def test(feed):
    local_version=u.VERSION
    meta=feed.latest()
    ids=meta["assets"]
    raw=feed.download(ids["manifest.json"],32768)
    sig=feed.download(ids["manifest.sig"],384)
    obj=u.inspect_manifest(raw,sig,meta["tag"])
    assert obj["version"]==local_version and obj["backend"]==u.fingerprint()
    copies={"manifest.json":raw,"manifest.sig":sig}
    for name in u.LIMITS:
        info=obj["files"][name]
        content=feed.download(ids[name],info["size"])
        u.check(content,info)
        copies[name]=content
    tmp=APP.parent/"tmp"
    tmp.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=tmp,prefix="update-check-") as sample:
        root=Path(sample)
        for name,content in copies.items():
            (root/name).write_bytes(content)
        assert copies[u.EXE][:2]==b"MZ"
        virtual=Mock()
        virtual.latest.return_value=dict(tag=meta["tag"],assets={n:n for n in copies})
        virtual.download.side_effect=lambda name,limit:copies[name]
        for full in (False,True):
            where=root/("full" if full else "ui")
            desk=Workspace(where,Manager(root,root/"local",root/"roaming",where,root/"install",native=False),
                      apps=lambda:set(),launch=lambda *a:None)
            desk.refresh()
            desk.api("send",dict(text="更新前",mode="note",request_id="m"))
            launch=Mock()
            launch.return_value.poll.return_value=None
            current_backend=u.fingerprint()
            with patch.object(u,"VERSION","0.1.0"),patch.object(u,"fingerprint",return_value=("0"*64 if full else current_backend)):
                engine=desk.updates=u.Updater(desk,virtual,launch)
                engine.tick()
                engine.worker.join(8)
                assert engine.status=="ready",engine.snapshot()
                engine.tick()
                if full:
                    assert not launch.called
                    desk.api("update",{"action":"auto_apply"})
                    assert launch.call_count==1
                    assert launch.call_args.args[0].read_bytes()==copies[u.EXE]
                else:
                    assert engine.status=="updated" and not launch.called
                    assert engine.version==u.Updater(desk,virtual,launch).version==local_version
                    assert list(desk.state()["messages"])[0]["text"]=="更新前"
                    with LocalHTTP(desk) as server:
                        request=http.client.HTTPConnection("127.0.0.1",server.server_port,timeout=3)
                        request.request("GET","/app.js")
                        server.handle_request()
                        assert request.getresponse().read()==(APP/"static/app.js").read_bytes()
                        request.close()
            desk.studio.close()
    print("PASS",meta["tag"],"verified signature, asset digests, app.js served from cache, same room, reload, complete installer selected without execution.",u.checksum(copies[u.EXE]))

if __name__=="__main__":
    assert not sys.flags.optimize and len(sys.argv)==2
    test(u.Feed() if sys.argv[1]=="--github" else Folder(sys.argv[1]))
