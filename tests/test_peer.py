"""Real isolated room transactions. No client launches, logins or live job workers."""
import concurrent.futures
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import partners
import peer
from room import Room
import turns

C, W = "codex", "workbuddy"
ASK = "bridgechat_ask_peer"
POLL = "bridgechat_peer_result"
EXPERT = "e_" + "a" * 24
CONNECTORS = ["e_" + c * 24 for c in "bcde"]
TEXT = "请帮我复核邀请函中时间与地点的表述。"


class PeerTests(unittest.TestCase):
    def setUp(self):
        temp = ROOT.parent / "tmp"
        temp.mkdir(exist_ok=True)
        folder = tempfile.TemporaryDirectory(dir=temp, prefix="peer-mock-")
        self.addCleanup(folder.cleanup)
        self.room = Room(Path(folder.name) / "模拟 用户")
        with self.room._db() as db:
            db.executescript(turns.TABLES + partners.DDL + peer.DDL)
        self.calls = []
        env = patch.dict(os.environ, {"BRIDGECHAT_SUBTURN":"0"})
        env.start()
        self.addCleanup(env.stop)
        self.send_patch = patch.object(turns.Studio, "send", staticmethod(self.stub_send))
        self.send_patch.start()
        self.addCleanup(self.send_patch.stop)

    def stub_send(self, db, p, external, origin):
        self.assertFalse(external)
        self.assertEqual(p["target"], W if origin == C else C)
        self.assertEqual(p["mode"], "direct")
        self.assertRegex(p["request_id"], r"^peer\.p_[a-f0-9]{24}$")
        self.calls.append((origin, p))
        jid, mid = turns.ident("j"), turns.ident("m")
        db.execute("INSERT INTO jobs(id,room_id,message_id,mode,target,status,created,original) "
                   "VALUES(?,'local',?,'direct',?,'queued',?,?)", (jid,mid,p["target"],time.time(),p["text"]))
        return dict(id=mid, job_id=jid)

    def enable(self):
        with self.room._db() as db:
            peer.heartbeat(db)
            db.execute("INSERT OR REPLACE INTO options VALUES('*','duplex',1)")

    def ask(self, request="test.1", client=C, text=TEXT, **settings):
        return peer.tool(self.room, client, client+"-session", ASK,
                         dict(message=text, request_id=request, **settings))

    def status(self, ident, client=C, wait=0):
        return peer.tool(self.room, client, client+"-other-session", POLL, dict(id=ident, wait_seconds=wait))

    def change(self, ident, status="done", text="已复核。"):
        with self.room._db() as db:
            row = db.execute("SELECT j.id,j.target FROM jobs j JOIN peer_requests p ON p.job_id=j.id "
                             "WHERE p.id=?", (ident,)).fetchone()
            db.execute("UPDATE jobs SET status=?,detail='private diagnostic' WHERE id=?", (status,row[0]))
            if status == "done":
                db.execute("INSERT OR REPLACE INTO outputs VALUES(?,1,?,?,?)",
                           (row[0],row[1],text,turns.ident("m")))

    def test_live_opt_in_and_heartbeat_expiration(self):
        with self.assertRaisesRegex(ValueError,"工作台"):
            self.ask()
        with self.room._db() as db:
            peer.heartbeat(db)
        with self.assertRaisesRegex(ValueError,"开启"):
            self.ask()
        self.enable()
        for beat in (time.time()-16, time.time()+60):
            with self.room._db() as db:
                db.execute("UPDATE peer_runtime SET beat=?", (beat,))
            with self.assertRaisesRegex(ValueError,"工作台"):
                self.ask()
        with self.room._db() as db:
            peer.heartbeat(db, False)
        with self.assertRaisesRegex(ValueError,"工作台"):
            self.ask()
        self.assertEqual(self.calls, [])
        self.enable()
        self.assertEqual(self.ask()["state"],"queued")

    def test_duplex_route_state_and_private_poll(self):
        self.enable()
        first = self.ask(expert_id=EXPERT,connector_ids=", ".join(CONNECTORS[:3]))
        self.assertTrue(first["ok"])
        self.assertEqual(first["state"], "queued")
        origin, data = self.calls[0]
        self.assertEqual(origin, C)
        self.assertEqual(data,dict(mode="direct",target=W,request_id="peer."+first["id"],text=TEXT,
                                   expert_id=EXPERT,connector_ids=CONNECTORS[:3]))
        self.change(first["id"], "running")
        self.assertEqual(self.status(first["id"])["state"],"running")
        with self.assertRaisesRegex(ValueError,"未找到"):
            self.status(first["id"], W)
        self.change(first["id"])
        self.assertEqual(self.status(first["id"]),dict(ok=True,id=first["id"],state="done",result="已复核。"))
        second = self.ask(client=W)
        self.assertNotEqual(second["id"],first["id"])
        self.assertEqual(self.calls[-1][1]["target"],C)
        for state in ("failed","cancelled"):
            self.change(second["id"],state)
            result = self.status(second["id"],W)
            self.assertEqual(result["state"],state)
            self.assertNotIn("private diagnostic",str(result))
            self.assertNotIn("result",result)

    def test_exact_retry_and_conflict_survive_restart(self):
        self.enable()
        first = self.ask()
        self.assertEqual(self.ask(),first)
        for kwargs in (dict(text="不同问题"), dict(expert_id=EXPERT), dict(connector_ids=CONNECTORS[0])):
            with self.assertRaisesRegex(ValueError,"不同"):
                self.ask(**kwargs)
        self.change(first["id"])
        with self.room._db() as db:
            peer.heartbeat(db, False)
            db.execute("DELETE FROM options")
        self.room = Room(self.room.root)
        self.assertEqual(self.ask()["result"],"已复核。")
        self.assertEqual(len(self.calls),1)

    def test_single_hop_active_and_subturn_guards(self):
        self.enable()
        first = self.ask()
        for client in (C,W):
            with self.assertRaisesRegex(ValueError,"禁止"):
                self.ask("other",client)
        with patch.dict(os.environ, {"BRIDGECHAT_SUBTURN":"1"}):
            with self.assertRaisesRegex(ValueError,"子轮"):
                self.ask("other")
            with self.assertRaisesRegex(ValueError,"子轮"):
                self.status(first["id"])
        self.assertEqual(len(self.calls),1)

    def test_claimed_dispatch_or_manual_task_cannot_reenter(self):
        self.enable()
        with self.room._db() as db:
            db.execute("INSERT INTO dispatch(ticket,client,claimed,expires) VALUES('t',?,'other-session',?)",
                       (C,time.time()+60))
        with self.assertRaisesRegex(ValueError,"领取"):
            self.ask()
        with self.room._db() as db:
            db.execute("UPDATE dispatch SET expires=?", (time.time()-1,))
        mid = self.room.post_user("待处理任务","ordinary",target=C)["id"]
        with self.room._db() as db:
            self.room._claim(db,C,"other-session",time.time(),mid)
        with self.assertRaisesRegex(ValueError,"领取"):
            self.ask()
        self.room.cancel(mid)
        self.assertEqual(self.ask()["state"],"queued")

    def test_pause_either_client_and_abort_mid_transaction(self):
        self.enable()
        for client in (C,W):
            flag = self.room.root / (client+".paused")
            flag.touch()
            with self.assertRaisesRegex(ValueError,"暂停"):
                self.ask()
            flag.unlink()
        def stop_during_send(*args,**kwargs):
            result = self.stub_send(*args,**kwargs)
            (self.room.root/"workbuddy.paused").touch()
            return result
        with patch.object(turns.Studio,"send",staticmethod(stop_during_send)), self.assertRaisesRegex(ValueError,"暂停"):
            self.ask()
        with self.room._db() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM jobs").fetchone()[0],0)
            self.assertEqual(db.execute("SELECT count(*) FROM peer_requests").fetchone()[0],0)

    def test_rate_limit_is_per_client_and_rolling(self):
        self.enable()
        for n in range(12):
            self.change(self.ask(str(n))["id"])
        self.assertEqual(self.ask("11")["state"],"done")
        with self.assertRaisesRegex(ValueError,"12"):
            self.ask("overflow")
        self.change(self.ask("overflow",W)["id"])
        with self.room._db() as db:
            db.execute("UPDATE peer_requests SET created=? WHERE client=? AND request_id='0'",(time.time()-3601,C))
        self.assertEqual(self.ask("overflow")["state"],"queued")

    def test_parallel_retries_are_one_queue_insertion(self):
        self.enable()
        with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
            results = list(pool.map(lambda _:self.ask(), range(12)))
        self.assertEqual(len({r["id"] for r in results}),1)
        self.assertEqual(len(self.calls),1)

    def test_poll_releases_db_between_checks(self):
        self.enable()
        ident = self.ask()["id"]
        sleep = time.sleep
        waiting = threading.Event()
        def mark_wait(n):
            waiting.set()
            sleep(n)
        with patch.object(peer.time,"sleep",side_effect=mark_wait), concurrent.futures.ThreadPoolExecutor(1) as pool:
            result = pool.submit(self.status,ident,C,2)
            self.assertTrue(waiting.wait(1))
            self.change(ident)
            self.assertEqual(result.result(timeout=3)["result"], "已复核。")

    def test_argument_validation_and_no_credential_result(self):
        self.enable()
        for request in ("", "x"*97, "--run & del", "请求", False):
            with self.assertRaises(ValueError):
                self.ask(request)
        for kwargs in (dict(expert_id="--help"),dict(expert_id=EXPERT,client=W),
                       dict(connector_ids="a;b"),dict(connector_ids=CONNECTORS[0],client=W),
                       dict(connector_ids=",".join(CONNECTORS)),dict(connector_ids=[CONNECTORS[0]]),
                       dict(connector_ids=",".join([CONNECTORS[0]]*2)),dict(text="token=private"),
                       dict(text="x"*4001),dict(origin="user")):
            with self.assertRaises(ValueError):
                self.ask(**kwargs)
        self.assertFalse(self.calls)
        ident = self.ask()["id"]
        for wait in (-1,True,21,"5",1.5):
            with self.assertRaises(ValueError):
                self.status(ident,wait=wait)
        for bad in (None,"' OR 1=1", "p_"+"1"*24):
            with self.assertRaises(ValueError):
                self.status(bad)
        self.change(ident,text="token=PRIVATE-MARKER")
        result = self.status(ident)
        self.assertEqual(result["state"],"failed")
        self.assertNotIn("PRIVATE-MARKER",str(result))


if __name__ == "__main__":
    unittest.main()
