"""Isolated desktop discussion tests using the real SQLite duty queues and receipts."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sys
import tempfile
import threading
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

    def poll(self, actor, shift="", seconds=5, sid=""):
        future = self.pool.submit(duty.standby, self.room, actor, sid or "test-"+actor,
                                  seconds=seconds, shift=shift)
        deadline = time.monotonic()+3
        while not duty.ready(self.room, actor):
            if future.done():
                self.fail(f"standby stopped unexpectedly: {future.result()}")
            if time.monotonic() > deadline:
                self.fail("missing desktop heartbeat for "+actor)
            time.sleep(.02)
        return future

    def answer(self, actor, future, reply, expected, sid=""):
        task = future.result(timeout=6)
        self.assertEqual(task["state"], "task", task)
        self.assertIn(expected, task["text"])
        receipt = duty.deliver(self.room, actor, sid or "test-"+actor, task["ticket"], reply)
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

    def test_unclaimed_disconnect_then_retry_preserves_first_draft(self):
        self.assertEqual(self.poll(W, seconds=1).result(timeout=3)["state"], "waiting")
        first = self.poll(C)
        jid = self.send()
        self.answer(C, first, "已保存的初稿", QUESTION)
        deadline = time.monotonic()+3
        while True:
            with self.room._db() as db:
                if db.execute("SELECT 1 FROM dispatch WHERE job=? AND client=? AND claimed=''",
                              (jid, W)).fetchone():
                    break
            self.assertLess(time.monotonic(), deadline)
            time.sleep(.02)
        self.room.disconnect(W, "test-"+W)
        state = self.finish()
        self.assertEqual(state["jobs"][-1]["status"], "failed")
        self.assertIn("WorkBuddy", state["jobs"][-1]["detail"])
        self.assertIn("未领取", state["jobs"][-1]["detail"])
        self.assertEqual([m["text"] for m in state["messages"]], [QUESTION, "已保存的初稿"])
        with self.room._db() as db:
            self.assertFalse(db.execute("SELECT 1 FROM dispatch").fetchone())
        reviewer = self.poll(W, sid="reconnected")
        final = self.poll(C)
        self.ws.api("retry", dict(id=jid))
        self.answer(W, reviewer, "复核意见", "已保存的初稿", sid="reconnected")
        self.answer(C, final, "汇总稿", "复核意见")
        state = self.finish()
        self.assertEqual(state["jobs"][-1]["status"], "done")
        self.assertEqual([m["text"] for m in state["messages"]],
                         [QUESTION, "已保存的初稿", "复核意见", "汇总稿"])

    def test_retry_final_only_needs_lead_with_reviewer_offline(self):
        first, review = self.poll(C), self.poll(W)
        jid = self.send()
        self.answer(C, first, "保留初稿", QUESTION)
        self.answer(W, review, "保留复核", "保留初稿")
        deadline = time.monotonic()+3
        while True:
            job = self.ws.state()["jobs"][-1]
            if job["completed"] == 2 and job.get("delivery") == "waiting":
                break
            self.assertLess(time.monotonic(), deadline, job)
            time.sleep(.04)
        self.room.disconnect(C, "test-"+C)
        self.room.disconnect(W, "test-"+W)
        state = self.finish()
        job = state["jobs"][-1]
        self.assertEqual((job["id"], job["status"], job["completed"], job["needed"]),
                         (jid, "failed", 2, [C]))
        self.assertEqual([m["text"] for m in state["messages"]], [QUESTION, "保留初稿", "保留复核"])
        final = self.poll(C, sid="lead-restored")
        self.assertFalse(duty.ready(self.room, W))
        self.ws.api("retry", dict(id=jid, attempt=job["attempt"]))
        self.answer(C, final, "仅补定稿", "保留复核", sid="lead-restored")
        done = self.finish()
        self.assertFalse(duty.ready(self.room, W))
        self.assertEqual([(j["id"], j["status"], j["step"]) for j in done["jobs"]], [(jid, "done", 3)])
        self.assertEqual(done["messages"][:-1], state["messages"])
        self.assertEqual(done["messages"][-1]["text"], "仅补定稿")
        self.assertTrue(done["messages"][-1]["conclusion"])

    def test_short_standby_gap_can_recover_same_automatic_shift(self):
        shift = "abcd1234abcd1234"
        with self.room._db() as db:
            duty.request_shift(db, shift, "桌面模型", "")
        self.assertEqual(self.poll(W, shift, seconds=1).result(timeout=3)["state"], "waiting")
        first = self.poll(C)
        self.send()
        self.assertEqual(first.result(timeout=4)["state"], "task")
        with self.room._db() as db:
            db.execute("UPDATE sessions SET beat=beat-13 WHERE client=?", (W,))
        gap = threading.Event()
        real_gap = duty._standby_gap
        def observe(*args):
            result = real_gap(*args)
            if result[0] is not None:
                gap.set()
            return result
        with patch.object(duty, "_standby_gap", side_effect=observe):
            self.answer(C, first, "例稿", QUESTION)
            self.assertTrue(gap.wait(3))
            final = self.poll(C)
            reviewer = self.poll(W, shift)
            self.answer(W, reviewer, "恢复后复核", "例稿")
            self.answer(C, final, "定稿", "恢复后复核")
        self.assertEqual(self.finish()["jobs"][-1]["status"], "done")

    def test_claimed_answer_survives_stale_heartbeat(self):
        first, reviewer = self.poll(C), self.poll(W)
        self.send()
        self.answer(C, first, "初稿", QUESTION)
        final = self.poll(C)
        self.assertEqual(reviewer.result(timeout=4)["state"], "task")
        with patch.object(duty, "_RECONNECT_GRACE", 0):
            with self.room._db() as db:
                db.execute("UPDATE duty SET heartbeat=heartbeat-60 WHERE client=?", (W,))
                db.execute("UPDATE sessions SET beat=beat-60 WHERE client=?", (W,))
            self.assertFalse(duty.ready(self.room, W))
            time.sleep(.55)
            self.answer(W, reviewer, "思考后回复", "初稿")
        self.answer(C, final, "定稿", "思考后回复")
        self.assertEqual(self.finish()["jobs"][-1]["status"], "done")

    def test_stale_unclaimed_session_does_not_switch_to_another_desktop(self):
        self.assertEqual(self.poll(C, seconds=1).result(timeout=3)["state"], "waiting")
        first = self.poll(W)
        self.send(lead=W)
        self.assertEqual(first.result(timeout=4)["state"], "task")
        with self.room._db() as db:
            db.execute("UPDATE duty SET heartbeat=heartbeat-60 WHERE client=?", (C,))
        other = self.poll(C, seconds=2, sid="different")
        with patch.object(duty, "_RECONNECT_GRACE", .4):
            self.answer(W, first, "保留原稿", QUESTION)
            state = self.finish()
        self.assertEqual(state["jobs"][-1]["status"], "failed")
        self.assertIn("ChatGPT", state["jobs"][-1]["detail"])
        self.assertIn("未领取", state["jobs"][-1]["detail"])
        self.assertEqual(other.result(timeout=3)["state"], "waiting")
        self.assertEqual([m["text"] for m in state["messages"]], [QUESTION, "保留原稿"])

    def test_timeout_reports_actual_claim_state(self):
        with self.room._db() as db:
            db.execute("INSERT INTO pair_jobs VALUES(?,?)", ("timed", json.dumps({"dual_desktop": True})))
        self.assertEqual(self.poll(C, seconds=1).result(timeout=3)["state"], "waiting")
        with self.assertRaisesRegex(RuntimeError, "ChatGPT.*未领取.*核对"):
            duty.submit(self.room, C, QUESTION, threading.Event(), "timed", timeout=.3, sid="test-"+C)
        first = self.poll(C)
        with self.assertRaisesRegex(RuntimeError, "ChatGPT.*已领取.*核对"):
            duty.submit(self.room, C, QUESTION, threading.Event(), "timed", timeout=1.2, sid="test-"+C)
        self.assertEqual(first.result(timeout=3)["state"], "task")
        with self.room._db() as db:
            self.assertFalse(db.execute("SELECT 1 FROM dispatch").fetchone())


if __name__ == "__main__":
    unittest.main()
