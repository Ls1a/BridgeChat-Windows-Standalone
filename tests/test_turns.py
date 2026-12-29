"""Integration tests using isolated profiles, the actual local HTTP service and stdio tools."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from http.client import HTTPConnection
import json, os, sys, tempfile, threading, time, unittest
sys.path[:0]=[str(Path(__file__).resolve().parents[1]),str(Path(__file__).resolve().parent)]
import desk, duty, turns
from providers import Providers
from connections import Manager
from test_mcp import Wire
from unittest.mock import patch

class Robots(Providers):
    def __init__(self,*args):
        super().__init__(*args)
        self.calls=[]
        self.fail=0
        self.hold=0
        self.waiting=threading.Event()

    def select(self,actors):
        return {a:(a,"模拟测试") for a in actors}

    def call(self,actor,route,prompt,cancel,jid):
        self.calls.append((actor,prompt))
        num=len(self.calls)
        if num==self.fail:
            raise RuntimeError("模拟断网")
        if num==self.hold:
            self.waiting.set()
            cancel.wait(4)
            return "已取消的迟到回复"
        return f"答复第{num}步"

class Queue(unittest.TestCase):
    def setUp(self):
        tmp=Path(__file__).resolve().parents[2]/"tmp"
        tmp.mkdir(exist_ok=True)
        t=tempfile.TemporaryDirectory(dir=tmp,prefix="自动接单-")
        self.addCleanup(t.cleanup)
        r=Path(t.name)
        self.d=r/"data"
        self.manager=Manager(r,r/"l",r/"r",self.d,r/"program",native=False)
        self.ws=self.create(Robots)
        self.prov=self.ws.providers

    def create(self,provider):
        w=desk.Workspace(self.d,self.manager,launch=lambda *args:None,apps=lambda:set(),provider_factory=provider)
        w.refresh()
        self.addCleanup(w.studio.close)
        return w

    def wait(self,w=None,timeout=6):
        w=w or self.ws
        worker=w.studio.worker
        if worker:
            worker.join(timeout)
            self.assertFalse(worker.is_alive(),"queue did not finish")
        return w.state()

    def wire(self,actor,sub=False):
        peer=Wire(self.d,actor,subturn=sub)
        self.addCleanup(peer.close)
        peer.start()
        return peer

    def test_rounds_flip_context_and_duplicate(self):
        packet=dict(request_id="request",text="讨论什么",lead="workbuddy",rounds=3)
        with ThreadPoolExecutor(max_workers=6) as pool:
            results=list(pool.map(lambda _: self.ws.api("send",packet),range(6)))
        self.assertEqual(len(set(a["job_id"] for a in results)),1)
        self.assertRaises(ValueError,self.ws.api,"send",dict(packet,text="另一任务"))
        state=self.wait()
        self.assertEqual([x["sender"] for x in state["messages"]],["user"]+["workbuddy","codex"]*3+["workbuddy"])
        self.assertEqual(state["jobs"][0]["status"],"done")
        self.assertEqual(state["jobs"][0]["steps"],7)
        self.assertEqual([x["conclusion"] for x in state["messages"]],[False]*7+[True])
        for index,(speaker,prompt) in enumerate(self.prov.calls):
            for j in range(1,index+1):
                self.assertIn(f"答复第{j}步",prompt)

    def test_custom_twenty_rounds(self):
        self.ws.api("send",dict(request_id="twenty",text="核实",rounds=20))
        state=self.wait()
        self.assertEqual((len(self.prov.calls),state["jobs"][0]["steps"]),(41,41))
        self.assertEqual(state["jobs"][0]["status"],"done")
        self.assertEqual(sum(m["conclusion"] for m in state["messages"]),1)

    def test_retry_only_remaining_step(self):
        self.prov.fail=2
        jid=self.ws.api("send",dict(request_id="once",text="试一下"))["job_id"]
        state=self.wait()
        self.assertEqual(state["jobs"][0]["status"],"failed")
        self.assertEqual(len(state["messages"]),2)
        self.ws.api("retry",dict(id=jid))
        state=self.wait()
        self.assertEqual([x[0] for x in self.prov.calls],["codex","workbuddy","workbuddy","codex"])
        self.assertEqual([m["text"] for m in state["messages"]],["试一下","答复第1步","答复第3步","答复第4步"])
        self.assertRaises(ValueError,self.ws.api,"retry",dict(id=jid))

    def test_stop_queue_and_restart(self):
        self.prov.hold=2
        jid=self.ws.api("send",dict(request_id="stop",text="工作"))["job_id"]
        self.assertTrue(self.prov.waiting.wait(2))
        second=self.ws.api("send",dict(request_id="new",text="新问题"))["job_id"]
        self.ws.api("stop",dict(id=second))
        self.ws.studio.close()
        resumed=self.create(Robots)
        state=self.wait(resumed)
        self.assertEqual([j["status"] for j in state["jobs"]],["failed","cancelled"])
        self.assertFalse(resumed.providers.calls)
        resumed.api("retry",dict(id=jid))
        state=self.wait(resumed)
        self.assertEqual([a for a,_ in resumed.providers.calls],["workbuddy","codex"])
        self.assertNotIn("已取消的迟到回复",str(state))

    def test_pause_cancels_active_job_and_late_result(self):
        self.prov.hold=1
        self.ws.api("send",dict(request_id="pause",text="复核"))
        self.assertTrue(self.prov.waiting.wait(2))
        self.ws.api("sync",dict(action="disable",client="workbuddy"))
        state=self.wait()
        self.assertEqual(state["jobs"][0]["status"],"cancelled")
        self.assertEqual(len(state["messages"]),1)

    def test_group_separation_and_explicit_quote(self):
        self.ws.api("note",dict(text="便签独享"))
        self.ws.api("send",dict(text="双人旧问题",mode="relay",request_id="a"))
        state=self.wait()
        self.assertEqual([m["sender"] for m in state["messages"]],["user","codex","workbuddy"])
        ref=self.ws.api("import",dict(actor="grokbot",text="网页手动录入",request_id="b"))["id"]
        self.ws.api("send",dict(text="改一稿",request_id="c"))
        self.wait()
        self.assertIn("双人旧问题",self.prov.calls[2][1])
        self.ws.api("send",dict(text="单问",mode="direct",target="deepseek",request_id="d"))
        self.wait()
        self.assertNotIn("双人旧问题",self.prov.calls[-1][1])
        self.assertNotIn("网页手动录入",str(self.prov.calls))
        self.assertNotIn("便签独享",str(self.prov.calls))
        self.ws.api("send",dict(text="请复核",mode="direct",target="codex",reply_to=ref,request_id="e"))
        self.wait()
        self.assertIn("网页手动录入",self.prov.calls[-1][1])
        self.ws.api("conclusion",dict(id=ref,enabled=True))
        self.assertTrue(next(m["conclusion"] for m in self.ws.state()["messages"] if m["id"]==ref))

    def test_channels_archive_and_no_mcp_leak(self):
        rid=self.ws.api("room",dict(action="new",name="示例频道"))["room_id"]
        msg=self.ws.api("send",dict(room_id=rid,text="独立专用",request_id="a"))
        self.wait()
        self.assertRaises(ValueError,self.ws.api,"send",dict(text="试图引用",reply_to=msg["id"],request_id="b"))
        self.assertRaises(ValueError,self.ws.api,"room",dict(action="archive",room_id="local"))
        self.ws.api("room",dict(action="archive",room_id=rid))
        self.assertRaises(ValueError,self.ws.api,"send",dict(text="已归档",room_id=rid,request_id="c"))
        self.ws.api("room",dict(action="restore",room_id=rid))
        self.assertEqual(len(self.ws.api("state",{"room_id":rid})["messages"]),4)
        peer=self.wire("workbuddy")
        self.assertEqual(peer.tool("read_room")["recent_messages"],[])
        self.assertTrue(peer.tool("post",message="请继续讨论")["ok"])
        self.assertFalse(self.wait()["jobs"])
        self.assertEqual(len(self.prov.calls),3)

    def test_rejects_invalid_or_forged_actions(self):
        for p in [dict(mode="invalid"),dict(rounds=True),dict(lead="muse"),dict(rounds=21),dict(rounds=0),dict(rounds=2.5),
                  dict(mode="direct",target="chatgpt"),dict(mode="direct",target="user")]:
            self.assertRaises(ValueError,self.ws.api,"send",dict(request_id="v",text="问题",**p))
        self.assertRaises(ValueError,self.ws.api,"import",dict(request_id="v",actor="codex",text="伪造"))
        self.assertFalse(self.ws.state()["messages"])

    def test_subturn_no_duty(self):
        w=self.wire("codex",True)
        self.assertFalse(w.tool("standby",seconds=1)["ok"])
        self.assertFalse(w.tool("deliver",ticket="t_"+"1"*32,result="非法")["ok"])

    def test_standby_http_to_two_real_stdio_transports(self):
        self.ws.studio.close()
        w=self.create(Providers)
        cx=self.wire("codex")
        wb=self.wire("workbuddy")
        other=self.wire("codex")
        with desk.LocalHTTP(w) as http, ThreadPoolExecutor(3) as pool:
            first=pool.submit(cx.tool,"standby",seconds=5)
            second=pool.submit(wb.tool,"standby",seconds=5)
            limit=time.monotonic()+3
            while not all(duty.ready(w.room,a) for a in ("codex","workbuddy")):
                if time.monotonic()>limit: self.fail("missing duty")
                time.sleep(.03)
            def post(name,p):
                req=HTTPConnection("127.0.0.1",http.server_port,timeout=4)
                req.request("POST","/api/"+name,json.dumps(p),{"Content-Type":"application/json",
                             "Origin":http.origin,"X-Bridge-Key":w.key})
                http.handle_request()
                data=json.loads(req.getresponse().read())
                req.close()
                self.assertTrue(data["ok"],data)
                return data
            job=post("send",dict(request_id="realstdio",text="写通知"))
            task1=first.result(timeout=6)
            self.assertEqual(task1.get("state"),"task",task1)
            self.assertIn("写通知",task1["text"])
            self.assertFalse(other.tool("deliver",ticket=task1["ticket"],result="冒领")["ok"])
            self.assertTrue(cx.tool("deliver",ticket=task1["ticket"],result="第一步拟稿")["ok"])
            third=pool.submit(cx.tool,"standby",seconds=5)
            task2=second.result(timeout=6)
            self.assertIn("第一步拟稿",task2["text"])
            self.assertTrue(wb.tool("deliver",ticket=task2["ticket"],result="第二步指出问题")["ok"])
            task3=third.result(timeout=6)
            self.assertIn("第二步指出问题",task3["text"])
            self.assertTrue(cx.tool("deliver",ticket=task3["ticket"],result="第三步交稿")["ok"])
            self.wait(w)
            st=post("state",dict(room_id="local"))
            self.assertEqual(st["jobs"][0]["id"],job["job_id"])
            self.assertEqual(st["jobs"][0]["status"],"done")
            self.assertEqual([m["text"] for m in st["messages"]],["写通知","第一步拟稿","第二步指出问题","第三步交稿"])
            self.assertTrue(st["messages"][-1]["conclusion"])
            for actor in ("codex","workbuddy"):
                self.assertTrue(st["clients"][actor]["last_read"] and st["clients"][actor]["last_post"])
            self.assertFalse(wb.tool("deliver",ticket=task2["ticket"],result="迟到")["ok"])
            self.assertEqual(post("exit",{}),{"ok":True})

    @unittest.skipIf(os.name=="nt", "synthetic POSIX executable stubs")
    def test_native_cli_path_through_real_engine(self):
        from cli_agents import CliAgents
        from test_cli_agents import FAKE
        self.ws.studio.close()
        profile=self.d/"张某某"
        cli=CliAgents(profile,profile/"Local",profile/"Roaming",self.d,native=False)
        factory=lambda mgr,room:Providers(mgr,room,cli=cli)
        for name in ["codex/bin/codex.exe","wbcode/codebuddy.exe"]:
            path=cli.tools/name
            path.parent.mkdir(parents=True)
            path.write_text("#!"+sys.executable+" -I"+chr(10)+FAKE)
            path.chmod(0o700)
        with patch.dict(os.environ,{"BRIDGECHAT_SUBTURN":"0"}):
            for seq in range(2):
                w=self.create(factory)
                w.api("send",dict(text="private-question 是吗",request_id="again"+str(seq)))
                st=self.wait(w)
                self.assertEqual(st["jobs"][-1]["status"],"done",st["jobs"][-1])
                self.assertEqual(len(st["messages"]),4*(seq+1))
                self.assertEqual([i["sender"] for i in st["messages"][-3:]],["codex","workbuddy","codex"])
                self.assertEqual([i["text"] for i in st["messages"][-3:]],["本人确认后再发送。"]*3)
                self.assertIn("WorkBuddy Code CLI",st["messages"][-2]["stage"])
                w.studio.close()
    def test_missing_routes_no_phantom_reply(self):
        self.ws.studio.close()
        w=self.create(Providers)
        w.api("send",dict(request_id="x",text="请查收"))
        s=self.wait(w)
        self.assertEqual(len(s["messages"]),1)
        self.assertEqual(s["jobs"][0]["status"],"failed")
        self.assertIn("Codex",s["jobs"][0]["detail"])
        self.assertIn("WorkBuddy",s["jobs"][0]["detail"])
