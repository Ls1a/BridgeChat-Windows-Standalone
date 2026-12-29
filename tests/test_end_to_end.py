"""Real desk, two stdio hosts and synthetic CLI programs in a temporary profile."""
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/"tests")]
from cli_agents import CliAgents, _CLIENTS
from connections import Manager
from desk import Workspace
from providers import Providers
from test_native_cli import FAKE
from test_mcp import Wire
import duty


class EndToEnd(unittest.TestCase):
    def setUp(self):
        tmp=ROOT.parent/"tmp"
        tmp.mkdir(exist_ok=True)
        temp=tempfile.TemporaryDirectory(dir=tmp,prefix="end-to-end-")
        self.addCleanup(temp.cleanup)
        self.home=Path(temp.name)
        self.data=self.home/"data"
        self.manager=Manager(self.home,self.home/"Local",self.home/"Roaming",self.data,self.home/"app",native=False)
        self.env=patch.dict(os.environ,{"BRIDGECHAT_SUBTURN":"0"})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.start()

    def start(self):
        self.app=Workspace(self.data,self.manager,apps=lambda:set(),launch=lambda *args:self.fail("real app"),provider_factory=Providers)
        self.addCleanup(self.app.studio.close)
        self.app.refresh()

    def wire(self,actor):
        host=Wire(self.data,actor)
        self.addCleanup(host.close)
        host.start()
        return host

    def toggle(self,key,flag=True):
        self.app.api("collab",dict(op="set",field=key,value=flag))

    def wait(self):
        worker=self.app.studio.worker
        if worker:
            worker.join(8)
            self.assertFalse(worker.is_alive())
        return self.app.state()

    def test_real_mcp_roundtrip_both_ways(self):
        self.toggle("duplex")
        self.toggle("native_only")
        clients={a:self.wire(a) for a in ("workbuddy","codex")}
        with ThreadPoolExecutor(2) as pool:
            for a,b in [("codex","workbuddy"),("workbuddy","codex")]:
                pending=pool.submit(clients[b].tool,"standby",seconds=5)
                end=time.monotonic()+3
                while not duty.ready(self.app.room,b):
                    self.assertLess(time.monotonic(),end)
                    time.sleep(.02)
                request=dict(message="请核对本周的安排"+a,request_id="task1")
                task=clients[a].tool("ask_peer",**request)
                self.assertEqual(task.get("state"),"queued",task)
                self.assertEqual(clients[a].tool("ask_peer",**request)["id"],task["id"])
                self.assertFalse(clients[a].tool("ask_peer",message="新内容",request_id="task1")["ok"])
                self.app.studio.next_tick=0
                self.assertTrue(self.app.studio.tick())
                delivery=pending.result(6)
                self.assertEqual(delivery.get("state"),"task",delivery)
                self.assertIn(request["message"],delivery["text"])
                self.assertNotIn("同组上次问题",delivery["text"])
                self.assertFalse(clients[b].tool("ask_peer",request_id="nested",message="再委派")["ok"])
                self.assertFalse(clients[b].tool("peer_result",id=task["id"])["ok"])
                reply=pool.submit(clients[a].tool,"peer_result",id=task["id"],wait_seconds=3)
                self.assertTrue(clients[b].tool("deliver",ticket=delivery["ticket"],result="模拟核对"+b)["ok"])
                self.assertEqual(reply.result(4)["result"],"模拟核对"+b)
                self.assertEqual(clients[a].tool("ask_peer",**request)["state"],"done")
                state=self.wait()
                self.assertEqual([m["sender"] for m in state["messages"][-2:]],[a,b])
            self.assertEqual(len(state["jobs"]),2)

    def test_close_pause_and_revoke(self):
        cx=self.wire("codex")
        self.toggle("duplex")
        first=cx.tool("ask_peer",request_id="one",message="停止测试")["id"]
        self.toggle("duplex",False)
        self.assertEqual(cx.tool("peer_result",id=first)["state"],"cancelled")
        self.toggle("duplex")
        second=cx.tool("ask_peer",request_id="two",message="暂停测试")["id"]
        self.app.studio.pause("codex")
        self.assertEqual(cx.tool("peer_result",id=second)["state"],"cancelled")
        self.app.studio.close()
        self.assertFalse(cx.tool("ask_peer",request_id="three",message="关闭测试")["ok"])

    def fake_cli(self):
        impl=CliAgents(self.home,self.home/"Local",self.home/"Roaming",self.data,native=False)
        for actor in ("codex","wbcode"):
            exe=impl.tools/actor/_CLIENTS[actor][1]
            exe.parent.mkdir(exist_ok=True,parents=True)
            exe.write_text(f"#!{sys.executable} -I\n"+FAKE)
            exe.chmod(0o700)
        self.app.providers.cli=impl
        self.app.providers.enabled=True
        self.app.providers.next=0
        return impl

    @unittest.skipIf(os.name=="nt","POSIX test doubles")
    def test_channel_persistence_restart_reset_and_new_context(self):
        cli=self.fake_cli()
        self.toggle("auto_open")
        def run(n,target=""):
            packet=dict(request_id="q"+str(n),text="private-text "+str(n))
            if target:
                packet.update(mode="direct",target=target)
            self.app.api("send",packet)
            state=self.wait()
            self.assertEqual(state["jobs"][-1]["status"],"done",state["jobs"][-1])
            return [m["text"] for m in state["messages"][-(1 if target else 3):]]
        with patch.object(cli,"open_session",return_value="模拟请求打开") as opened:
            self.assertEqual(run(1),["first","first","second"])
            self.assertEqual(opened.call_count,1)
            self.assertEqual(run(2,"codex"),["first"])
            self.assertEqual(opened.call_count,2)
            self.assertEqual(run(3),["second","second","second"])
            self.assertEqual(opened.call_count,2)
        self.app.studio.close()
        self.start()
        cli=self.fake_cli()
        with patch.object(cli,"open_session",return_value="模拟请求打开") as opened:
            self.assertEqual(run(4),["second","second","second"])
            self.assertEqual(opened.call_count,0)
            for actor in ("codex","workbuddy"):
                self.app.api("collab",dict(op="open",actor=actor))
                self.assertTrue(self.app.state()["collaboration"]["threads"][actor]["can_open"])
                self.app.api("collab",dict(op="reset",actor=actor))
            self.assertEqual(run(5),["first","first","second"])
            with self.app.room._db() as db:
                row=db.execute("SELECT previous FROM jobs ORDER BY created DESC LIMIT 1").fetchone()
                self.assertEqual(row[0],"")
            self.toggle("keep",False)
            self.assertFalse(self.app.state()["collaboration"]["threads"]["codex"]["can_open"])

    def test_codex_selects_a_match_once_without_granting_tools(self):
        import json
        self.app.providers.select=lambda actors:{a:("demo","示例") for a in actors}
        seen=[]
        def exchange(actor,route,prompt,cancel,jid):
            payload=json.loads(prompt.split("\n",1)[1])
            seen.append(payload)
            return "候选筛选完成\nBC_PICK 2" if len(seen)==1 else "已复核"
        self.app.providers.call=exchange
        for kind,name in [("team","材料审核"),("expert","会议整理"),("connector","示例文件")]:
            self.app.api("collab",dict(op="add",entry=dict(kind=kind,name=name,tags=["总结"],connectors=["示例文件"])))
        self.app.api("send",dict(request_id="pick",text="请帮我审阅总结"))
        state=self.wait()
        self.assertEqual(state["jobs"][0]["status"],"done",state["jobs"][0])
        second=seen[0]["专家候选"][1]["名称"]
        self.assertEqual(seen[1]["专家匹配"]["名称"],second)
        self.assertNotIn("本人允许尝试的只读连接器",seen[1])
        self.assertNotIn("专家候选",seen[2])
        self.assertEqual(state["messages"][1]["text"],"候选筛选完成")
        self.assertIn(second,state["messages"][2]["stage"])
        self.assertIn("未召唤",state["messages"][2]["stage"])
        self.assertNotIn("BC_PICK",str(state))

    def test_openapi_requires_explicit_grant_and_records_uncertainty(self):
        from unittest.mock import Mock
        self.app.providers.select=lambda actors:{"workbuddy":("openapi","WorkBuddy 本地助理")}
        self.app.providers.call=Mock(return_value="未查到这条日程")
        self.app.api("collab",dict(op="add",entry=dict(kind="connector",name="示例日历")))
        key=self.app.state()["collaboration"]["cards"][0]["id"]
        self.app.api("collab",dict(op="allow",id=key,value=True))
        self.app.api("send",dict(mode="direct",target="workbuddy",text="请查询示例日历中下周的会议",request_id="check"))
        state=self.wait()
        self.assertEqual(state["jobs"][0]["status"],"done")
        self.assertEqual(self.app.providers.call.call_args.kwargs,dict(connectors=["示例日历"]))
        self.assertIn("未确认使用",state["messages"][-1]["stage"])
        self.assertIn("本地助理",state["collaboration"]["threads"]["workbuddy"]["label"])
        self.assertFalse(state["collaboration"]["threads"]["workbuddy"]["can_open"])
