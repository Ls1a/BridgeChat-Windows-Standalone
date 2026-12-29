"""Desktop pairing regressions with isolated SQLite state and synthetic CLI/UI peers."""
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import desk
import duty
import pairing
from connections import Manager


class PairTests(unittest.TestCase):
    choice = dict(model="test-cdx", effort="medium", wb_model="桌面甲", wb_effort="深度")

    def setUp(self):
        tmp = ROOT.parent / "tmp"
        tmp.mkdir(exist_ok=True)
        area = tempfile.TemporaryDirectory(prefix="pair-options-", dir=tmp)
        self.addCleanup(area.cleanup)
        home = Path(area.name)
        mgr = Manager(home, home/"local", home/"roaming", home/"data", home/"app", native=False)
        self.ws = desk.Workspace(home/"data", mgr, launch=Mock(), apps=lambda:set())
        self.addCleanup(self.ws.studio.close)
        self.ws.refresh()
        self.ws.refresh_apps = float("inf")
        self.wb = self.ws.clients["workbuddy"]
        self.wb.update(launch="fake-desktop.exe", running=True, registered=True)
        p = self.ws.providers
        p.enabled = True
        p.watch = p.watch_codex = Mock()
        p.inspect = Mock(side_effect=lambda: {
            "codex": dict(configured=True),
            "workbuddy": dict(waiting=duty.ready(self.ws.room,"workbuddy"))})
        p.call = p.select = Mock(side_effect=AssertionError("unexpected fallback"))
        self.cli = p.cli = Mock()
        self.cli.run_session.side_effect = lambda *a,**k: ("模拟答复",a[4] or "test-thread")
        self.cli.run.return_value = "模拟答复"
        self.cli.codex_models.return_value = [
            dict(model="test-cdx", name="测试一", default=True, efforts=["medium","high"], default_effort="medium"),
            dict(model="test-cdx-2", name="测试二", default=False, efforts=["low"], default_effort="low")]
        self.native = self.ws.pairs.native = Mock(side_effect=self.desktop)
        self.enable("local")

    @staticmethod
    def desktop(p, permit):
        return dict(ok=True, models=["桌面甲","桌面乙"], current=p["model"] or "桌面甲",
                    efforts=["普通","深度"] if p["model"]=="桌面甲" else [])

    def enable(self, rid):
        self.ws.api("collab", dict(op="set", room_id=rid, field="desktop_pair", value=True))

    def api(self, action, **options):
        # Patch the module reference only, without changing how pathlib handles native paths.
        with patch.object(pairing, "os", SimpleNamespace(name="nt")):
            return self.ws.api("pair", dict(action=action, **options))

    def prefs(self, rid="local"):
        return self.ws.state(rid)["pair_options"]

    def configure(self):
        self.api("codex")
        self.api("workbuddy")
        self.api("efforts",wb_model="桌面甲")
        self.api("save",**self.choice)
        self.native.reset_mock()

    def offer(self, sid, shift=""):
        clock = SimpleNamespace(time=time.time, monotonic=Mock(side_effect=[0,2]))
        with patch.object(duty,"time",clock):
            return duty.standby(self.ws.room,"workbuddy",sid,seconds=1,shift=shift)["state"]

    def start(self):
        self.api("start")
        request = self.native.call_args.args[0]
        self.assertEqual(request["action"],"start")
        self.assertEqual((request["model"],request["effort"]),("桌面甲","深度"))
        return request["shift"]

    def send(self, request="test", **options):
        task = self.ws.api("send",dict(text="请起草通知",request_id=request,**options))
        self.wait()
        return task["job_id"]

    def wait(self):
        worker = self.ws.studio.worker
        if worker:
            worker.join(5)
            self.assertFalse(worker.is_alive())

    def test_catalogue_controls_choices_and_preferences_are_local(self):
        other = self.ws.api("room",dict(action="new",name="频道二"))["room_id"]
        with self.assertRaises(ValueError):
            self.api("efforts",wb_model="桌面甲")
        self.native.assert_not_called()
        self.configure()
        self.assertEqual(self.prefs()["wb_efforts"],{"桌面甲":["普通","深度"]})
        for change in (dict(model="invalid"), dict(model="test-cdx-2"), dict(effort="low"),
                       dict(wb_model="not-in-menu"), dict(wb_model="桌面乙"), dict(wb_effort="未知"),
                       dict(model=123), dict(wb_model="x"*129), dict(unexpected="bad")):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.api("save",**(self.choice|change))
            self.assertEqual(self.prefs()["selection"],self.choice)
        with self.assertRaises(ValueError):
            self.api("save",room_id=other,**self.choice)
        self.enable(other)
        self.assertFalse(any(self.prefs(other)["selection"].values()))
        self.api("save",room_id=other,effort="high")
        self.assertEqual(self.prefs(other)["selection"],
                         dict(model="test-cdx",effort="high",wb_model="",wb_effort=""))
        self.assertEqual(self.prefs()["selection"],self.choice)
        self.native.assert_not_called()

    def test_start_blocks_duplicate_until_exact_shift_is_ready(self):
        self.configure()
        self.wb["running"] = False
        self.offer("manual")
        shift = self.start()
        self.ws.launch.assert_called_once_with("workbuddy","fake-desktop.exe")
        self.assertRegex(shift,r"^[0-9a-f]{16}$")
        self.assertEqual(self.prefs()["shift"]["state"],"pending")
        self.assertNotIn("shift", self.prefs()["shift"])
        self.assertFalse(self.ws.state()["agents"]["workbuddy"]["waiting"])
        for action in ("start","save","workbuddy"):
            with self.assertRaises(ValueError):
                self.api(action)
        other_shift = ("1" if shift[0]=="0" else "0")+shift[1:]
        self.assertEqual(self.offer("stale",other_shift),"end")
        self.assertEqual(self.offer("active",shift),"waiting")
        self.assertTrue(self.ws.state()["agents"]["workbuddy"]["waiting"])
        self.assertEqual(self.prefs()["shift"]["state"],"ready")
        self.api("start")
        self.native.assert_called_once()
        self.ws.launch.assert_called_once()

    def test_pause_unregistered_and_in_flight_do_not_launch(self):
        self.wb.update(running=False, registered=False)
        with self.assertRaises(ValueError):
            self.api("start")
        self.wb["registered"] = True
        with self.ws.pairs.lock, self.assertRaises(ValueError):
            self.api("start")
        (self.ws.room.root/"workbuddy.paused").touch()
        for action in ("workbuddy","start"):
            with self.assertRaises(ValueError):
                self.api(action)
        self.native.assert_not_called()
        self.ws.launch.assert_not_called()
        self.assertEqual(self.prefs()["shift"]["state"],"none")

    def test_confirmed_quota_rejection_releases_pending_shift_without_resending(self):
        self.configure()
        self.native.side_effect = [dict(ok=False,sent=True,rejected=True,error="积分已用完")]
        with self.assertRaisesRegex(ValueError,"积分已用完"):
            self.api("start")
        self.assertEqual(self.prefs()["shift"]["state"],"expired")
        self.assertIn("积分已用完",self.prefs()["notice"])
        self.native.assert_called_once()

    def test_uncertain_send_never_reissues_and_definite_failure_can_be_retried(self):
        self.configure()
        self.native.side_effect = [dict(ok=False,sent=False,error="草稿非空"), OSError("private")]
        with self.assertRaisesRegex(ValueError,"草稿"):
            self.api("start")
        self.assertNotEqual(self.prefs()["shift"]["state"],"pending")
        with self.assertRaises(ValueError) as err:
            self.api("start")
        self.assertNotIn("private",str(err.exception))
        self.assertEqual(self.prefs()["shift"]["state"],"pending")
        with self.assertRaises(ValueError):
            self.api("start")
        self.assertEqual(self.native.call_count,2)

    @patch("duty.submit",return_value="模拟复核")
    def test_each_codex_turn_and_desktop_review_use_the_selected_options(self, submit):
        self.configure()
        self.offer("manual")
        shift = self.start()
        self.offer("selected",shift)
        self.send(rounds=2)
        state = self.ws.state()
        self.assertEqual(state["jobs"][-1]["status"],"done")
        calls = self.cli.run_session.call_args_list
        self.assertEqual([c.args[4] for c in calls],["","test-thread","test-thread"])
        self.assertEqual(len({c.args[3] for c in calls}),1)
        for call in calls:
            self.assertEqual(call.args[0],"codex")
            self.assertEqual(call.kwargs,dict(model="test-cdx",effort="medium"))
        self.assertEqual(submit.call_count,2)
        for call in submit.call_args_list:
            self.assertEqual((call.kwargs["sid"],call.kwargs["shift"]),("selected",shift))
        for post in state["messages"]:
            if post["sender"] in ("workbuddy","codex"):
                model = "桌面甲" if post["sender"]=="workbuddy" else "test-cdx"
                self.assertIn(model,post["stage"])
        self.cli.open_session.assert_not_called()

    @patch("duty.submit",return_value="模拟复核")
    def test_missing_or_mismatched_shift_stops_before_codex(self, submit):
        self.configure()
        self.offer("manual")
        self.send("manual")
        shift = self.start()
        self.offer("selected",shift)
        self.api("save",**(self.choice|dict(wb_effort="普通")))
        self.assertFalse(self.ws.state()["agents"]["workbuddy"]["waiting"])
        self.send("mismatch")
        self.assertEqual([j["status"] for j in self.ws.state()["jobs"]],["failed","failed"])
        self.cli.run_session.assert_not_called()
        submit.assert_not_called()

    @patch("duty.submit",side_effect=[RuntimeError("模拟中断"),"模拟复核"])
    def test_retry_keeps_original_options_then_uses_new_choices_for_new_task(self, submit):
        self.configure()
        self.offer("selected",self.start())
        jid = self.send()
        self.assertEqual(self.ws.state()["jobs"][-1]["status"],"failed")
        self.api("save",**(self.choice|dict(model="test-cdx-2",effort="low")))
        self.ws.api("retry",dict(id=jid))
        self.wait()
        self.assertEqual(self.ws.state()["jobs"][-1]["status"],"done")
        self.assertEqual(self.cli.run_session.call_args.kwargs,dict(model="test-cdx",effort="medium"))
        self.assertEqual(self.cli.run_session.call_args.args[4],"test-thread")
        self.ws.api("collab",dict(op="set",field="keep",value=False))
        submit.side_effect = None
        submit.return_value = "模拟复核"
        self.send("later",mode="relay")
        self.assertEqual(self.ws.state()["jobs"][-1]["status"],"done")
        self.assertEqual(self.cli.run.call_args.kwargs,dict(model="test-cdx-2",effort="low",timeout=180))


if __name__ == "__main__":
    unittest.main()
