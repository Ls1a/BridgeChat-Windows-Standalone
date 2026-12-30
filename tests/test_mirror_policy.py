"""Offline tests for consent, channel isolation, bounded receipts and synthetic provider renewals."""
from pathlib import Path
import base64
import json
import threading
import sys
import tempfile
import unittest
from unittest.mock import Mock,patch
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import desk,providers
from connections import Manager


class Policies(unittest.TestCase):
    def setUp(self):
        temp=ROOT.parent/"tmp"
        temp.mkdir(exist_ok=True)
        area=tempfile.TemporaryDirectory(dir=temp,prefix="mirror-rules-")
        self.addCleanup(area.cleanup)
        root=self.home=Path(area.name)
        self.manager=Manager(root,root/"local",root/"roaming",root/"data",root/"program",native=False)
        self.ws=desk.Workspace(root/"data",self.manager,launch=lambda *_:self.fail("live UI"),apps=lambda:set())
        self.addCleanup(self.ws.studio.close)
        self.ws.refresh()
        self.p=self.ws.providers
        self.p.select=Mock(return_value={"workbuddy":("openapi","本地助理")})
        self.p.call=Mock(return_value="已核对模拟数据。\nBC_USE 0 1")
        self.num=0

    def opts(self,op,**data):
        return self.ws.api("collab",dict(op=op,**data))

    def switch(self,key,enabled=True):
        return self.opts("set",field=key,value=enabled)

    def record(self):
        return self.ws.state()["collaboration"]

    def add(self,name,kind="connector",tags=None,allow=True):
        self.opts("add",entry=dict(kind=kind,name=name,tags=tags or []))
        key=next(c["id"] for c in self.record()["cards"] if c["name"]==name)
        if allow and kind=="connector":
            self.opts("allow",id=key,value=True)
        return key

    def send(self,text="请查询明天的日程",dual=False,**opts):
        self.num+=1
        data=dict(request_id="issue"+str(self.num),text=text)
        if not dual:
            data.update(mode="direct",target="workbuddy")
        data.update(opts)
        out=self.ws.api("send",data)
        self.wait()
        return out

    def wait(self):
        worker=self.ws.studio.worker
        if worker:
            worker.join(5)
            self.assertFalse(worker.is_alive())

    def fake_pair(self):
        self.p.enabled=True
        self.p.preview=False
        self.p.watch=Mock()
        self.p.watch_codex=Mock()
        self.p.inspect=Mock(return_value={
            "codex":dict(configured=True,waiting=True),
            "workbuddy":dict(wbcode=True,waiting=True,configured=True,route="openapi")})
        self.p.cli=Mock()
        self.p.cli.run_session.side_effect=lambda tool,msg,cancel,scope,sid: ("模拟回复 "+tool,sid or "test-"+tool)
        return self.p.cli

    def test_desktop_pair_channel_consent_keep_and_exclusive_modes(self):
        other=self.ws.api("room",dict(action="new",name="另一个频道"))["room_id"]
        self.assertFalse(self.record()["desktop_pair"])
        self.switch("mirror")
        self.switch("auto_open")
        self.switch("desktop_pair")
        opt=self.record()
        self.assertTrue(opt["desktop_pair"] and opt["keep"])
        self.assertFalse(opt["auto_open"] or opt["mirror"])
        self.assertFalse(self.ws.state(other)["collaboration"]["desktop_pair"])
        self.switch("native_only")
        with self.assertRaisesRegex(ValueError,"保留"):
            self.switch("keep",False)
        self.switch("mirror")
        self.assertFalse(self.record()["desktop_pair"])
        self.switch("keep",False)
        self.switch("native_only")
        with self.assertRaisesRegex(ValueError,"仅原生会话"):
            self.switch("desktop_pair")
        self.assertFalse(self.record()["desktop_pair"])
        self.assertTrue(self.record()["native_only"])
        self.switch("native_only",False)
        self.switch("desktop_pair")
        self.assertFalse(self.record()["keep"])

        with self.assertRaisesRegex(ValueError,"保留"):
            self.switch("native_only")

    @patch("partners.duty.offers",return_value=[dict(sid="standby",cards=[])])
    @patch("partners.duty.submit",return_value="桌面已复核")
    def test_desktop_pair_uses_workbuddy_only_without_changing_other_routes(self,submit,offers):
        cli=self.fake_pair()
        before=self.p.settings("workbuddy")
        other=self.ws.api("room",dict(action="new",name="普通频道"))["room_id"]
        self.switch("desktop_pair")
        self.switch("native_only")
        self.send(dual=True)
        self.assertEqual(self.ws.state()["jobs"][-1]["status"],"done")
        self.assertTrue(offers.called)
        submit.assert_called_once()
        self.assertEqual(submit.call_args.args[1],"workbuddy")
        self.assertEqual(submit.call_args.kwargs["sid"],"standby")
        self.switch("native_only",False)
        runs=cli.run_session.call_args_list
        self.assertEqual([r.args[0] for r in runs],["codex","codex"])
        self.assertEqual(runs[-1].args[3:],(runs[0].args[3],"test-codex"))
        self.assertFalse(self.record()["transcripts"])
        cli.open_session.assert_not_called()
        self.p.select.assert_not_called()
        self.p.call.assert_not_called()
        self.assertEqual(self.p.settings("workbuddy"),before)
        self.send()
        self.assertEqual(self.p.call.call_args.args[:2],("workbuddy","openapi"))
        self.p.select.return_value={"codex":("api","模拟"),"workbuddy":("openapi","模拟")}
        self.send(dual=True,room_id=other)
        self.assertEqual(self.ws.state(other)["jobs"][-1]["status"],"done")
        self.assertEqual(self.p.select.call_count,2)
        self.assertEqual(cli.run_session.call_count,2)

    @patch("partners.duty.offers",return_value=[dict(sid="standby",cards=[])])
    @patch("partners.duty.submit",return_value="桌面起草")
    def test_desktop_pair_ephemeral_relay_when_history_disabled(self,submit,offers):
        cli=self.fake_pair()
        self.switch("keep",False)
        self.switch("desktop_pair")
        self.send(dual=True,mode="relay",lead="workbuddy")
        self.assertEqual(self.ws.state()["jobs"][-1]["status"],"done")
        submit.assert_called_once()
        self.assertEqual(submit.call_args.args[1],"workbuddy")
        self.assertEqual([r.args[1] for r in self.p.call.call_args_list],["codex"])
        cli.run_session.assert_not_called()
        self.p.select.assert_not_called()

    def test_desktop_pair_blocks_connectors_missing_tools_and_paused_clients_before_dispatch(self):
        cli=self.fake_pair()
        self.switch("desktop_pair")
        key=self.add("时间安排")
        self.send(dual=True)
        self.assertEqual("WorkBuddy 尚未值班。请在「双人设置」里开启 WorkBuddy 值班。",self.ws.state()["jobs"][-1]["detail"])
        with patch("partners.duty.offers",return_value=[dict(sid="standby",cards=[])]):
            self.send(dual=True,connector_ids=[key])
        self.assertIn("连接器",self.ws.state()["jobs"][-1]["detail"])
        for actor,field,label in (("codex","configured","Codex CLI"),("workbuddy","waiting","双人设置")):
            with self.subTest(actor=actor):
                info=self.p.inspect.return_value[actor]
                info[field]=False
                self.send(dual=True)
                self.assertIn(label,self.ws.state()["jobs"][-1]["detail"])
                info[field]=True
        (self.ws.room.root/"workbuddy.paused").touch()
        self.send(dual=True)
        self.assertIn("暂停",self.ws.state()["jobs"][-1]["detail"])
        self.assertTrue(all(j["status"]=="failed" for j in self.ws.state()["jobs"]))
        cli.run_session.assert_not_called()
        self.p.select.assert_not_called()
        self.p.call.assert_not_called()

    @patch("partners.duty.offers",return_value=[dict(sid="standby",cards=[])])
    @patch("partners.duty.submit",side_effect=[RuntimeError("模拟中断"),"复核"])
    def test_desktop_pair_retry_stays_on_original_route_and_resumes_only_missing_steps(self,submit,offers):
        cli=self.fake_pair()
        cli.run_session.side_effect=[("初稿","draft"),("结论","draft")]
        self.switch("desktop_pair")
        sent=self.send(dual=True)
        self.assertEqual(self.ws.state()["jobs"][-1]["status"],"failed")
        self.switch("mirror")
        self.ws.api("retry",dict(id=sent["job_id"]))
        self.wait()
        failed=self.ws.state()["jobs"][-1]
        self.assertEqual(failed["status"],"failed")
        self.assertIn("WorkBuddy 桌面值班",failed["detail"])
        self.assertEqual(cli.run_session.call_count,1)
        submit.assert_called_once()
        self.switch("desktop_pair")
        self.ws.api("retry",dict(id=sent["job_id"]))
        self.wait()
        self.assertEqual(self.ws.state()["jobs"][-1]["status"],"done")
        self.assertEqual([r.args[0] for r in cli.run_session.call_args_list],["codex","codex"])
        self.assertEqual(submit.call_count,2)
        self.assertEqual(cli.run_session.call_args.args[4],"draft")
        self.p.select.assert_not_called()
        self.p.call.assert_not_called()

    def test_per_channel_consent_and_no_fallback(self):
        self.assertFalse(self.record()["intent"] or self.record()["mirror"])
        self.switch("keep",False)
        self.switch("mirror")
        self.assertTrue(all(self.record()[k] for k in ("mirror","keep")))
        self.assertFalse(self.record()["auto_open"])
        other=self.ws.api("room",dict(action="new",name="材料起草"))["room_id"]
        self.assertFalse(self.ws.state(other)["collaboration"]["mirror"])
        sent=self.send(dual=True)
        self.p.call.assert_not_called()
        self.p.select.assert_not_called()
        self.assertEqual(self.ws.state()["jobs"][-1]["status"],"failed")
        self.assertFalse(self.record()["transcripts"][0]["complete"])
        with self.assertRaises(ValueError):
            self.opts("transcript",id=sent["job_id"],room_id=other)
        self.switch("keep",False)
        self.assertFalse(self.record()["mirror"])
        self.ws.api("retry",dict(id=sent["job_id"]))
        w=self.ws.studio.worker
        if w: w.join(4)
        self.p.call.assert_not_called()

    def test_tag_consent_not_derived_from_previous_text_or_expert(self):
        self.add("资料索引",tags=["档案"],allow=False)
        self.add("时间安排",tags=["日程"])
        self.add("日程规划师",kind="expert",tags=["日程"])
        self.send()
        self.assertFalse(self.p.call.call_args.kwargs)
        self.switch("intent")
        self.p.call.return_value="示例结果\nBC_USE 1 1"
        self.send()
        self.assertEqual(self.p.call.call_args.kwargs,dict(connectors=["时间安排"]))
        self.assertIn("日程规划师",self.p.call.call_args.args[2])
        self.assertNotIn("BC_USE",self.ws.state()["messages"][-1]["text"])
        detail=self.record()["recent"][0]["detail"]
        self.assertIn("自报已用专家 日程规划师",detail)
        self.assertIn("自报已用 时间安排",detail)
        for text in ("不要查询日程","日程如何安排","帮我查一下档案","再看看","请删除并查询日程"):
            self.send(text)
            self.assertFalse(self.p.call.call_args.kwargs,text)
        self.switch("match",False)
        self.send()
        self.assertFalse(self.p.call.call_args.kwargs)
        self.assertNotIn("专家匹配",self.p.call.call_args.args[2])

    def test_ambiguous_matches_require_selection_and_receipt_cannot_add_scope(self):
        one=self.add("读书活动",tags=["讲座"])
        self.add("日历工具",tags=["讲座"])
        self.switch("intent")
        with self.assertRaisesRegex(ValueError,"多个连接器"):
            self.send("查讲座")
        self.p.call.assert_not_called()
        self.p.call.return_value="未使用\nBC_USE 0 2"
        self.send("查讲座",connector_ids=[one])
        self.assertEqual(self.p.call.call_args.kwargs["connectors"],["读书活动"])
        self.assertIn("未确认使用 读书活动",self.record()["recent"][0]["detail"])
        self.assertNotIn("自报已用",self.record()["recent"][0]["detail"])

    def test_no_pretending_that_an_overlong_round_was_mirrored(self):
        self.p.preview=True
        self.p.select.reset_mock()
        bodies=["甲"*15500,"乙"*15500,"丙"*15500]
        self.p.call.side_effect=bodies
        self.switch("mirror")
        first=self.send("逐字核对",dual=True)
        self.assertEqual(self.p.call.call_count,3)
        self.assertFalse(self.record()["transcripts"][0]["complete"])
        response=self.opts("transcript",id=first["job_id"])
        self.assertIn("超过",response["detail"])
        for block in bodies: self.assertIn(block,response["text"])
        self.assertEqual(self.ws.state()["jobs"][-1]["status"],"done")
        self.assertTrue(self.ws.state()["messages"][-1]["conclusion"])

    def test_grants_never_applied_to_ack_and_only_one_supplement(self):
        self.p.preview=True
        self.p.call.side_effect=["第一步","第二步","第三步","未给出正确回执"]
        self.switch("mirror")
        connector=self.add("时间安排")
        self.send("查明天的时间安排",dual=True,connector_ids=[connector])
        self.assertEqual(self.p.call.call_count,4)
        last=self.p.call.call_args
        self.assertFalse(last.kwargs)
        self.assertNotIn("本人允许尝试的只读连接器",last.args[2])
        self.assertIn("BC_ACK_",last.args[2])
        self.assertEqual(len(self.ws.state()["messages"]),4)
        self.assertFalse(self.record()["transcripts"][0]["complete"])
        self.assertNotIn("BC_ACK_",str(self.ws.state()))

    def test_login_race_manual_revoke_and_renewal(self):
        p=self.p
        p.enabled=True
        fake=p.login_service=Mock()
        fake.info.return_value=dict(status="ready",issuer="https://issuer.example.org",detail="模拟")
        callbacks=[]
        def start(issuer,fn):
            callbacks.append(fn)
            return dict(detail="查看授权页")
        fake.start.side_effect=start
        with patch.object(providers,"protect",side_effect=lambda data,decrypt=False:data[::-1]),patch.object(p,"watch"):
            self.opts("authorize",issuer=fake.info()["issuer"])
            self.opts("cancel_login")
            with self.assertRaises(RuntimeError): callbacks[0]("BCOAUTH1:synthetic")
            self.assertFalse(p.settings("workbuddy"))
            self.opts("authorize",issuer=fake.info()["issuer"])
            callbacks[1]("BCOAUTH1:initial")
            auth=p.settings("workbuddy")
            self.assertNotIn("initial",repr(auth))
            self.assertEqual(auth["route"],"openapi")
            def renew(raw,save):
                self.assertEqual(raw,"BCOAUTH1:initial")
                save("BCOAUTH1:rotated")
                return "current"
            fake.token.side_effect=renew
            self.assertEqual(p._assistant_key(auth["sealed"],threading.Event()),"current")
            changed=p.settings("workbuddy")["sealed"]
            self.assertNotEqual(changed,auth["sealed"])
            self.assertEqual(base64.b64decode(changed)[::-1],b"BCOAUTH1:rotated")
            with self.assertRaises(ValueError):
                p.configure(dict(actor="workbuddy",secret="BCOAUTH1:untrusted"))
            def delayed(raw,save):
                p.configure(dict(actor="workbuddy",clear=True))
                save("BCOAUTH1:stale")
                return "stale"
            fake.token.side_effect=delayed
            with self.assertRaises(RuntimeError): p._assistant_key(changed,threading.Event())
            self.assertFalse(p.settings("workbuddy"))
