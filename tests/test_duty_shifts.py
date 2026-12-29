"""Isolated WorkBuddy shift tests. No native clients or model calls."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/"tests")]
import duty
from room import Room
from test_mcp import Wire

WB="workbuddy"
FIRST="0123456789abcdef"
NEXT="0123456789abcdea"


class Shifts(unittest.TestCase):
    def setUp(self):
        tmp=ROOT.parent/"tmp"
        tmp.mkdir(exist_ok=True)
        area=tempfile.TemporaryDirectory(dir=tmp,prefix="wb-duty-")
        self.addCleanup(area.cleanup)
        self.room=Room(Path(area.name))

    def request(self,shift):
        with self.room._db() as db:
            self.assertEqual(duty.request_shift(db,shift,"model-A","high"),
                             dict(shift=shift,model="model-A",effort="high",state="pending"))

    def state(self):
        with self.room._db() as db:
            return duty.shift_state(db)["state"]

    def wire(self):
        client=Wire(self.room.root,WB)
        self.addCleanup(client.close)
        client.start()
        return client

    def wait_ready(self):
        deadline=time.monotonic()+3
        while self.state()!="ready":
            self.assertLess(time.monotonic(),deadline)
            time.sleep(.02)

    def test_format_client_expiry_cancel_and_no_resurrection(self):
        self.assertEqual(self.state(),"none")
        for invalid in ("",FIRST.upper(),FIRST+"x",None,99):
            with self.room._db() as db,self.assertRaises(ValueError):
                duty.request_shift(db,invalid,"auto","")
        self.request(FIRST)
        with self.assertRaises(ValueError):
            duty.standby(self.room,"codex","wrong",shift=FIRST)
        with self.room._db() as db:
            db.execute("UPDATE wb_shifts SET requested=requested-121")
        self.assertEqual(self.state(),"expired")
        self.assertEqual(duty.standby(self.room,WB,"late",shift=FIRST)["state"],"end")
        self.request(NEXT)
        with self.room._db() as db:
            self.assertFalse(duty.cancel_shift(db,FIRST))
            self.assertTrue(duty.cancel_shift(db,NEXT))
            self.assertFalse(duty.cancel_shift(db,NEXT))
            with self.assertRaises(ValueError):
                duty.request_shift(db,FIRST,"model","")
        self.assertEqual(self.state(),"expired")
        self.assertEqual(duty.standby(self.room,WB,"late",shift=NEXT)["state"],"end")

    def test_same_mcp_fresh_budget_heartbeat_and_end(self):
        self.request(FIRST)
        with ThreadPoolExecutor(2) as pool:
            old=pool.submit(duty.standby,self.room,WB,"same",2,shift=FIRST)
            self.wait_ready()
            with self.room._db() as db:
                db.execute("UPDATE duty SET polls=60,heartbeat=heartbeat-49")
                self.assertEqual(duty.shift_state(db)["state"],"expired")
            self.request(NEXT)
            new=pool.submit(duty.standby,self.room,WB,"same",1,shift=NEXT)
            self.wait_ready()
            self.assertEqual(old.result()["state"],"end")
            with self.room._db() as db:
                self.assertEqual(db.execute("SELECT polls FROM duty").fetchone()[0],1)
                self.assertEqual(duty.offers(db,WB),[dict(sid="same",cards=[],shift=NEXT)])
                db.execute("UPDATE sessions SET beat=beat-13")
                self.assertEqual(duty.shift_state(db)["state"],"expired")
            self.assertEqual(new.result()["state"],"waiting")
        self.room.disconnect(WB,"same")
        self.assertEqual(self.state(),"expired")
        self.assertEqual(duty.standby(self.room,WB,"same",shift=NEXT)["state"],"end")

    def test_real_stdio_isolation_replacement_and_delivery(self):
        old,owner,other=self.wire(),self.wire(),self.wire()
        self.request(FIRST)
        with ThreadPoolExecutor(4) as pool:
            manual=pool.submit(old.tool,"standby",seconds=2)
            auto=pool.submit(owner.tool,"standby",seconds=4,shift=FIRST)
            self.wait_ready()
            self.assertFalse(other.tool("standby",shift=FIRST,seconds=1)["ok"])
            with self.room._db() as db:
                self.assertFalse(duty.cancel_shift(db,FIRST))
            with self.assertRaises(RuntimeError):
                duty.submit(self.room,WB,"错配",threading.Event(),"j",sid="wrong",shift=FIRST)
            result=pool.submit(duty.submit,self.room,WB,"指定班次",threading.Event(),"j",5,shift=FIRST)
            task=auto.result(5)
            self.assertEqual(task["text"],"指定班次")
            self.assertFalse(owner.tool("standby",seconds=1)["ok"])
            self.request(NEXT)
            self.assertFalse(other.tool("deliver",ticket=task["ticket"],result="错误")["ok"])
            self.assertTrue(owner.tool("deliver",ticket=task["ticket"],result="正确")["ok"])
            self.assertEqual(result.result(5),"正确")
            self.assertEqual(owner.tool("standby",seconds=1,shift=FIRST)["state"],"end")
            self.assertEqual(self.state(),"pending")
            self.assertEqual(manual.result()["state"],"waiting")
            with self.room._db() as db:
                self.assertEqual([o["shift"] for o in duty.offers(db,WB)],[""])
                self.assertEqual(db.execute("SELECT count(*) FROM wb_tickets").fetchone()[0],0)
