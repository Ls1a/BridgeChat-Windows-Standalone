"""Isolated setup scenarios. Never install a desktop client in an automated test."""
import hashlib
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch, Mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import connections, desk, provision as p, setup


class ProvisionTests(unittest.TestCase):
    def setUp(self):
        base=ROOT.parent/"tmp"
        base.mkdir(exist_ok=True)
        area=tempfile.TemporaryDirectory(prefix="测试 安装-",dir=base)
        self.addCleanup(area.cleanup)
        self.root=Path(area.name)
        self.m=connections.Manager(self.root,self.root/"Local",self.root/"Roaming",
                                   self.root/"data",self.root/"应用 目录/BridgeChatWin",native=False)
        self.pack=p.Package("demo.exe","https://invalid.example",4,hashlib.sha256(b"demo").hexdigest())
        custom=patch.dict(p.DESKTOP,workbuddy=self.pack)
        custom.start()
        self.addCleanup(custom.stop)

    def test_fresh_workspace_configures_once_and_respects_pause(self):
        w=desk.Workspace(self.m.data,self.m,apps=lambda:set(),launch=Mock())
        self.addCleanup(w.studio.close)
        w.refresh()
        with patch.object(self.m,'native',True):
            desk.configure_first_start(w,False)
            pause=self.m.data/"workbuddy.paused"
            pause.touch()
            desk.configure_first_start(w,True)
            pause.unlink()
        self.assertFalse(w.state()["collaboration"]["desktop_pair"])
        with patch.object(self.m,'native',True):
            desk.configure_first_start(w,True)
        s=w.state()["collaboration"]
        self.assertTrue(s["desktop_pair"])
        self.assertFalse(s["mirror"] or s["auto_open"])
        w.launch.assert_not_called()

    def test_existing_desktops_skip_both_installers(self):
        for actor,filename in [("workbuddy","WorkBuddy/WorkBuddy.exe"),("codex","Codex/Codex.exe")]:
            gui=self.m.local/"Programs"/filename
            gui.parent.mkdir(parents=True)
            gui.touch()
            with patch.object(p.subprocess,"run") as execute,patch.object(p.dependencies,"_download") as download:
                self.assertEqual(p.install(self.m,actor),0)
                execute.assert_not_called()
                download.assert_not_called()

    def test_settings_and_cli_do_not_count_as_installed_desktop(self):
        for actor in p.DESKTOP:
            self.m.paths[actor].parent.mkdir()
            self.assertFalse(p.present(self.m,actor))
        with patch.object(self.m,"_discover",return_value=(True,"shell:AppsFolder\\"+connections.CHATGPT+"!App","")):
            self.assertFalse(p.present(self.m,"codex"))
        with patch.object(self.m,"_discover",return_value=(True,"shell:AppsFolder\\"+connections.CODEX+"!App","")):
            self.assertTrue(p.present(self.m,"codex"))

    def test_full_and_online_share_verification_and_exact_custom_folder(self):
        for source in (self.root,None):
            (self.root/self.pack.filename).write_bytes(b"demo")
            with patch.object(p,"present",side_effect=[False,False,True]), \
                 patch.object(p.subprocess,"run",return_value=Mock(returncode=0)) as execute, \
                 patch.object(p.dependencies,"_download",side_effect=lambda spec,out,limit:out.write(b"demo")) as download:
                self.assertEqual(p.install(self.m,"workbuddy",source),0)
                options=execute.call_args.kwargs
                self.assertTrue(options["args"].endswith(" /currentuser /S /D="+str(self.m.install.parent/"WorkBuddy")))
                self.assertEqual(Path(options["executable"]).name,self.pack.filename)
                self.assertEqual(download.call_count,int(source is None))

    def test_corruption_stops_before_execution(self):
        for bad in (b"dem",b"xxxx"):
            (self.root/self.pack.filename).write_bytes(bad)
            with patch.object(p.subprocess,"run") as execute,self.assertRaises(RuntimeError):
                p.install(self.m,"workbuddy",self.root)
            execute.assert_not_called()

    def test_cancellation_and_no_false_success(self):
        (self.root/self.pack.filename).write_bytes(b"demo")
        with patch.object(p.subprocess,"run",return_value=Mock(returncode=1)) as execute:
            self.assertEqual(p.install(self.m,"workbuddy",self.root),3)
            execute.assert_called_once()
        with patch.object(p.subprocess,"run",return_value=Mock(returncode=0)),patch.object(p.time,"sleep"):
            self.assertEqual(p.install(self.m,"workbuddy",self.root),4)

    def test_preserve_existing_contents(self):
        dest=self.m.install.parent/"WorkBuddy"
        dest.mkdir(parents=True)
        (dest/"user.txt").write_bytes(b"keep")
        with self.assertRaises(RuntimeError):
            p.vendor_command("workbuddy",self.root/"demo.exe",self.m.install)
        self.assertEqual((dest/"user.txt").read_bytes(),b"keep")

    def test_codex_windows_registration_uses_fixed_command(self):
        path=self.root/"中文 & 空格"/"CodexDesktop.msix"
        with patch.object(p.bridge,"folder",return_value=self.root):
            options=p.vendor_command("codex",path,self.m.install)
        self.assertEqual(options["env"]["BRIDGECHAT_MSIX"],str(path))
        self.assertNotIn(str(path),options["args"][-1])
        self.assertIn("Add-AppxPackage",options["args"][-1])

    @unittest.skipUnless(sys.platform=="win32","Requires a local Windows fixed drive")
    def test_location(self):
        self.assertEqual(setup.install_location(self.m.install),self.m.install)
        for bad in (self.root,self.root/".."/"BridgeChatWin",Path("X:BridgeChatWin"),
                    self.root/"CON"/"BridgeChatWin",Path(r"\\server\share\BridgeChatWin")):
            with self.assertRaises(RuntimeError):
                setup.install_location(bad)


if __name__=="__main__":
    unittest.main()
