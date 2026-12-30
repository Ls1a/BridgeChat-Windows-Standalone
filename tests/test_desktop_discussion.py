"""Isolated desktop discussion tests using the real SQLite duty queues and receipts."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from connections import Manager
from desk import Workspace
import duty

C, W = "codex", "workbuddy"
QUESTION = "请拟一条午间换书预告。"


class DesktopDiscussion(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="desktop-discussion-")
        self.addCleanup(tmp.cleanup)
        home = Path(tmp.name)
        data = home / "data"
        manager = Manager(home, home/"local", home/"roaming", data, home/"program", native=False)
        self.ws = Workspace(data, manager, apps=lambda: set(), launch=Mock())
        self.pool = ThreadPoolExecutor(max_workers=3)
        self.addCleanup(self.pool.shutdown)
        self.addCleanup(self.ws.studio.close)
        self.ws.studio.desktop_discussion = True
        self.ws.refresh()
        self.room = self.ws.room

        # Even an existing CLI or local-assistant configuration must never supply a reply.
        provider = self.ws.providers
        self.forbidden = Mock(side_effect=AssertionError("unexpected non-desktop request"))
        self.addCleanup(self.forbidden.assert_not_called)
        provider.call = provider.select = self.forbidden
        provider.cli = Mock(native=False)
        for name in ("run", "run_session", "open_session", "login_status", "codex_models"):
            setattr(provider.cli, name, self.forbidden)
        provider.cli.inspect.return_value = {"available": True}
        provider.next = 0
        provider.enabled = True

    def poll(self, actor, shift="", seconds=5):
        future = self.pool.submit(duty.standby, self.room, actor, "test-"+actor,
                                  seconds=seconds, shift=shift)
        deadline = time.monotonic()+3
        while not duty.ready(self.room, actor):
            if future.done():
                self.fail(f"standby stopped unexpectedly: {future.result()}")
            if time.monotonic() > deadline:
                self.fail("missing desktop heartbeat for "+actor)
            time.sleep(.02)
        return future

    def answer(self, actor, future, reply, expected):
        task = future.result(timeout=6)
        self.assertEqual(task["state"], "task", task)
        self.assertIn(expected, task["text"])
        receipt = duty.deliver(self.room, actor, "test-"+actor, task["ticket"], reply)
        self.assertEqual(receipt["state"], "received")

    def send(self, lead=C):
        return self.ws.api("send", dict(request_id="first", mode="discuss", text=QUESTION,
                                        lead=lead, rounds=1))["job_id"]

    def finish(self):
        worker = self.ws.studio.worker
        if worker:
            worker.join(timeout=4)
            self.assertFalse(worker.is_alive(), "desktop worker did not stop")
        return self.ws.state()

    def check_round(self, lead, shift=""):
        reviewer = W if lead == C else C
        polls = {C: self.poll(C), W: self.poll(W, shift)}
        jid = self.send(lead)
        self.answer(lead, polls[lead], "换书初稿", QUESTION)
        final = self.poll(lead, shift if lead == W else "")
        self.answer(reviewer, polls[reviewer], "换书修改意见", "换书初稿")
        self.answer(lead, final, "换书定稿", "换书修改意见")
        state = self.finish()
        job = state["jobs"][-1]
        self.assertEqual((job["id"], job["status"], job["step"], job["steps"]),
                         (jid, "done", 3, 3), job)
        messages = state["messages"]
        self.assertEqual([m["sender"] for m in messages], ["user", lead, reviewer, lead])
        self.assertEqual([m["text"] for m in messages], [QUESTION, "换书初稿", "换书修改意见", "换书定稿"])
        self.assertEqual([m["conclusion"] for m in messages], [False, False, False, True])
        for m in messages[1:]:
            self.assertIn("桌面", m["stage"])
            for label in ("CLI", "old-cli-model", "old-cli-effort"):
                self.assertNotIn(label, m["stage"])
        with self.room._db() as db:
            self.assertEqual(dict(db.execute("SELECT actor,tool FROM native_threads")),
                             {C: "desktop", W: "desktop"})
            self.assertEqual(db.execute("SELECT COUNT(*) FROM copies").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM dispatch").fetchone()[0], 0)

    def test_existing_mirror_channel_uses_desktops(self):
        self.ws.api("collab", dict(op="set", field="mirror", value=True))
        self.check_round(C)
        with self.room._db() as db:
            self.assertEqual(db.execute("SELECT value FROM options WHERE room='local' AND field='mirror'").fetchone()[0], 1)

    def test_workbuddy_can_lead_without_cli_and_old_cli_choices_are_not_receipts(self):
        self.ws.providers.cli.inspect.return_value = {"available": False}
        self.ws.api("collab", dict(op="set", field="desktop_pair", value=True))
        prefs = dict(model="old-cli-model", effort="old-cli-effort",
                     wb_model="桌面模型", wb_effort="高")
        shift = "abcdef0123456789"
        with self.room._db() as db:
            db.execute("INSERT INTO pair_preferences VALUES('local',?)", (json.dumps(prefs),))
            duty.request_shift(db, shift, prefs["wb_model"], prefs["wb_effort"])
        self.check_round(W, shift)

    def check_missing(self, available):
        other = self.poll(available, seconds=1)
        with patch.object(duty, "submit", side_effect=AssertionError("partial dispatch")) as dispatched:
            self.send(available)
            job = self.finish()["jobs"][-1]
            self.assertEqual(job["status"], "failed", job)
            self.assertIn("值班", job["detail"])
            dispatched.assert_not_called()
        self.assertEqual(other.result(timeout=3)["state"], "waiting")

    def test_missing_codex_stops_before_workbuddy(self):
        self.check_missing(W)

    def test_missing_workbuddy_stops_before_codex(self):
        self.check_missing(C)

    def test_retry_of_legacy_cli_discussion_is_not_resubmitted(self):
        self.ws.api("collab", dict(op="set", field="desktop_pair", value=True))
        with self.room._db() as db:
            old = self.ws.studio.send(db, dict(request_id="legacy", mode="discuss", text=QUESTION),
                                      False, desktop_discussion=False)
            db.execute("UPDATE jobs SET status='failed' WHERE id=?", (old["job_id"],))
        with patch.object(duty, "submit", side_effect=AssertionError("legacy replay")) as dispatched:
            self.ws.api("retry", dict(id=old["job_id"]))
            job = self.finish()["jobs"][-1]
            self.assertEqual(job["status"], "failed")
            self.assertIn("旧版", job["detail"])
            dispatched.assert_not_called()

    def test_mismatched_workbuddy_model_stops_before_codex(self):
        shift = "1234567890abcdef"
        prefs = dict(model="", effort="", wb_model="选定模型甲", wb_effort="高")
        with self.room._db() as db:
            db.execute("INSERT INTO pair_preferences VALUES('local',?)", (json.dumps(prefs),))
            duty.request_shift(db, shift, "当前模型乙", "高")
        first = self.poll(C, seconds=1)
        review = self.poll(W, shift, seconds=1)
        with patch.object(duty, "submit", side_effect=AssertionError("model mismatch")) as dispatched:
            self.send()
            job = self.finish()["jobs"][-1]
            self.assertEqual(job["status"], "failed", job)
            self.assertIn("值班", job["detail"])
            dispatched.assert_not_called()
        for pending in (first, review):
            self.assertEqual(pending.result(timeout=3)["state"], "waiting")

    def test_stopping_during_review_rejects_late_delivery(self):
        first, review = self.poll(C), self.poll(W)
        jid = self.send()
        self.answer(C, first, "第一版", QUESTION)
        task = review.result(timeout=6)
        self.assertEqual(task["state"], "task")
        self.assertIn("第一版", task["text"])
        self.ws.api("stop", dict(id=jid))
        state = self.finish()
        self.assertEqual(state["jobs"][-1]["status"], "cancelled")
        with self.assertRaises(ValueError):
            duty.deliver(self.room, W, "test-"+W, task["ticket"], "迟到回复")
        self.assertEqual([m["text"] for m in self.ws.state()["messages"]], [QUESTION, "第一版"])
        self.assertFalse(any(m["conclusion"] for m in state["messages"]))


if __name__ == "__main__":
    unittest.main()
