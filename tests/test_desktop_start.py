"""Fixed deep link, native one-click coordination and no duplicate sends."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import desk, pairing, duty
from connections import Manager


class StartBoth(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root=Path(temp.name)
        data=root/"data"
        self.ws=desk.Workspace(data,Manager(root,root/"local",root/"roaming",data,root/"app",native=False),
                               apps=lambda:set(),launch=Mock())
        self.addCleanup(self.ws.studio.close)
        self.ws.studio.desktop_discussion=True
        self.ws.refresh()
        self.ws.providers.enabled=True
        for actor in ("codex","workbuddy"):
            self.ws.clients[actor].update(registered=True,launch="test",running=True,error=False)
        self.ws.providers.cli=Mock()
        self.ws.providers.cli.codex_models=Mock(side_effect=AssertionError("CLI catalogue should not be read"))
        self.log=[]
        def native(opts,permit):
            self.assertEqual(opts["action"],"start")
            self.log.append("workbuddy")
            return dict(ok=True,models=["A"],current="A")
        self.ws.pairs.native=Mock(side_effect=native)
        self.startfile=Mock(side_effect=lambda url:self.log.append("codex"))
        fake=SimpleNamespace(name="nt",startfile=self.startfile)
        self.patch=patch.object(pairing,"os",fake)
        self.patch.start()
        self.addCleanup(self.patch.stop)

    def start(self):
        return self.ws.api("pair",dict(action="both",room_id="local"))

    def offer(self,actor):
        import time
        clock=SimpleNamespace(time=time.time,monotonic=Mock(side_effect=[0,2]))
        with patch.object(duty,"time",clock):
            duty.standby(self.ws.room,actor,"test-"+actor,seconds=1)

    def test_new_both_in_order_then_suppress_duplicate(self):
        self.start()
        self.start()
        self.assertEqual(self.log,["workbuddy","codex"])
        link=urlsplit(self.startfile.call_args.args[0])
        self.assertEqual((link.scheme,link.netloc,link.path),("codex","threads","/new"))
        self.assertEqual(parse_qs(link.query),{"prompt":[pairing.CODEX_DUTY]})
        self.assertIn("bridgechat_standby",pairing.CODEX_DUTY)
        self.assertIn("bridgechat_deliver",pairing.CODEX_DUTY)
        self.assertTrue(self.ws.state()["pair_options"]["codex_pending"])
        self.offer("codex")
        self.assertFalse(self.ws.state()["pair_options"]["codex_pending"])

    def test_no_reopen_ready_workbuddy(self):
        self.offer("workbuddy")
        self.start()
        self.assertEqual(self.log,["codex"])
        self.offer("codex")
        self.start()
        self.assertEqual(self.log,["codex"])

    def test_resume_chat_alone_skips_missing_or_paused_reviewer(self):
        self.ws.clients["workbuddy"].update(registered=False,launch="",error=True)
        (self.ws.room.root/"workbuddy.paused").touch()
        for _ in range(2):
            self.ws.api("pair",dict(action="chat",room_id="local"))
        self.assertEqual(self.log,["codex"])
        self.ws.pairs.native.assert_not_called()
        self.startfile.assert_called_once_with(pairing.CODEX_URL)
        with self.assertRaises(ValueError):
            self.ws.api("pair",dict(action="chat",room_id="local",prompt="custom"))

    def test_resume_workbuddy_alone_skips_missing_chat(self):
        self.ws.clients["codex"].update(registered=False,launch="",error=True)
        (self.ws.room.root/"codex.paused").touch()
        self.ws.api("pair",dict(action="start",room_id="local"))
        self.assertEqual(self.log,["workbuddy"])
        self.startfile.assert_not_called()

    def test_ready_codex(self):
        self.offer("codex")
        self.start()
        self.assertEqual(self.log,["workbuddy"])

    def test_unregistered_or_untrusted_params_no_launch(self):
        with self.assertRaises(ValueError):
            self.ws.api("pair",dict(action="both",prompt="wrong"))
        self.ws.clients["codex"]["registered"]=False
        with self.assertRaises(ValueError):
            self.start()
        self.assertEqual(self.log,[])

    def test_failed_uri_can_retry_without_duplicate_wb(self):
        self.startfile.side_effect=OSError()
        with self.assertRaisesRegex(ValueError,"ChatGPT"):
            self.start()
        self.startfile.side_effect=None
        self.start()
        self.assertEqual(self.ws.pairs.native.call_count,1)
        self.assertEqual(self.startfile.call_count,2)

    def test_legacy_codex_prefs_do_not_launch_cli_on_save(self):
        prefs=dict(model="old",effort="medium",wb_model="",wb_effort="")
        with self.ws.room._db() as db:
            db.execute("INSERT OR REPLACE INTO pair_preferences VALUES(?,?)",("local",json.dumps(prefs)))
        self.ws.api("pair",dict(action="save",room_id="local",**prefs))
        self.ws.providers.cli.codex_models.assert_not_called()
        self.assertEqual(self.ws.state()["pair_options"]["selection"],prefs)


if __name__=="__main__":
    unittest.main()
