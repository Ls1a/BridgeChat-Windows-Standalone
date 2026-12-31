"""The workspace may expose saved progress, never the underlying desktop ticket."""
import json
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from connections import Manager
from desk import Workspace


class DiscussionProgress(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="discussion-progress-")
        self.addCleanup(temp.cleanup)
        home = Path(temp.name)
        data = home / "data"
        manager = Manager(home, home/"local", home/"roaming", data, home/"program", native=False)
        launch = Mock(side_effect=AssertionError("unexpected desktop launch"))
        self.ws = Workspace(data, manager, apps=lambda: set(), launch=launch)
        self.addCleanup(launch.assert_not_called)
        self.addCleanup(self.ws.studio.close)
        self.ws.studio.desktop_discussion = True
        self.ws.refresh()

    def enqueue(self, db, request, *, desktop=True, **options):
        # Do not start a worker. Simulate specific queue states in the isolated database.
        payload = dict(request_id=request, text="测试讨论", **options)
        return self.ws.studio.send(db, payload, False, desktop_discussion=desktop)["job_id"]

    def test_resume_uses_saved_outputs_and_only_remaining_actors_in_that_room(self):
        rid = self.ws.api("room", dict(action="new", name="另一频道"))["room_id"]
        with self.ws.room._db() as db:
            first = self.enqueue(db, "one", lead="workbuddy", rounds=2)
            last = self.enqueue(db, "two", room_id=rid, lead="codex", rounds=1)
            db.execute("UPDATE jobs SET status='failed',step=2 WHERE id=?", (first,))
            db.execute("UPDATE jobs SET status='cancelled',step=3 WHERE id=?", (last,))
            db.executemany("INSERT INTO outputs(job,ordinal,actor,body,mid) VALUES(?,?,?,?,?)", [
                (first, 0, "workbuddy", "第一份初稿", "m1"),
                (last, 0, "codex", "第二份初稿", "m2"),
                (last, 1, "workbuddy", "复核意见", "m3"),
            ])
        for room, jid, saved, actors in [
            ("local", first, 1, ["codex", "workbuddy"]),
            (rid, last, 2, ["codex"]),
        ]:
            with self.subTest(room=room):
                job, = self.ws.state(room)["jobs"]
                self.assertEqual((job["id"], job["resume"]), (jid, "desktop"))
                self.assertEqual((job["completed"], job["needed"]), (saved, actors))
                self.assertNotIn("delivery", job)
                self.assertNotIn("expires", job)

    def test_live_dispatch_reports_only_phase_and_deadline(self):
        with self.ws.room._db() as db:
            jid = self.enqueue(db, "progress")
        queued, = self.ws.state()["jobs"]
        self.assertEqual((queued["completed"], queued["needed"]), (0, ["codex", "workbuddy"]))
        self.assertNotIn("delivery", queued)
        self.assertNotIn("expires", queued)

        expires = time.time() + 120
        ticket, prompt, sid = "private-ticket", "private-dispatch-text", "private-desktop-session"
        with self.ws.room._db() as db:
            db.execute("UPDATE jobs SET status='running',step=1 WHERE id=?", (jid,))
            db.execute("INSERT INTO dispatch(ticket,job,client,prompt,expires) VALUES(?,?,?,?,?)",
                       (ticket, jid, "codex", prompt, expires))
        for phase in ("waiting", "claimed"):
            if phase == "claimed":
                with self.ws.room._db() as db:
                    db.execute("UPDATE dispatch SET claimed=? WHERE ticket=?", (sid, ticket))
            state = self.ws.state()
            job, = state["jobs"]
            self.assertEqual((job["delivery"], job["expires"]), (phase, expires))
            for secret in (ticket, prompt, sid):
                self.assertNotIn(secret, json.dumps(state))

    def test_stale_retry_cannot_start_a_second_attempt_after_a_fast_failure(self):
        self.ws.studio.start_worker = Mock()
        with self.ws.room._db() as db:
            jid = self.enqueue(db, "retry")
            db.execute("UPDATE jobs SET status='failed' WHERE id=?", (jid,))
        initial, = self.ws.state()["jobs"]
        request = dict(id=jid, attempt=initial["attempt"])
        self.ws.api("retry", request)
        with self.ws.room._db() as db:
            db.execute("UPDATE jobs SET status='failed' WHERE id=?", (jid,))
        with self.assertRaises(ValueError):
            self.ws.api("retry", request)
        current, = self.ws.state()["jobs"]
        self.assertEqual(current["status"], "failed")
        self.assertEqual(current["attempt"], initial["attempt"] + 1)
        self.ws.studio.start_worker.assert_called_once_with()

    def test_legacy_and_peer_failures_are_distinct_from_ordinary_direct_jobs(self):
        with self.ws.room._db() as db:
            old = self.enqueue(db, "old", desktop=False)
            direct = self.enqueue(db, "direct", mode="direct", target="workbuddy")
            peer = self.enqueue(db, "peer", mode="direct", target="workbuddy")
            db.execute("INSERT INTO peer_requests(id,client,job_id,request_id,fingerprint,created) "
                       "VALUES('p1','codex',?,'r1','f1',?)", (peer, time.time()))
            db.execute("UPDATE jobs SET status='failed'")
        jobs = {j["id"]: j for j in self.ws.state()["jobs"]}
        self.assertEqual(jobs[old]["resume"], "legacy")
        self.assertEqual(jobs[peer]["resume"], "peer")
        self.assertNotIn("resume", jobs[direct])
        self.assertNotIn("needed", jobs[direct])


if __name__ == "__main__":
    unittest.main()
