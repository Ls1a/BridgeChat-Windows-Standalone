"""Offline end-to-end transcript tests with a real Workspace, Providers and CLI session store.

Only the process exchange, local-assistant transport and DPAPI are replaced.
Never launch an app, discover host clients, access an account or open a socket.
"""
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import cli_agents
from connections import Manager
from desk import Workspace
import providers
import wb_direct


C, W = "codex", "workbuddy"
LABELS = {C:"Codex", W:"WorkBuddy"}
TEXT = "请商量图书角开放日的安排，最后给出完整建议。"
TOKEN = "synthetic-assistant-only-655"
SEALED = b"opaque-fixture-only"
TITLE = "【BridgeChat 会话记录】"
ACK = re.compile(r"^BC_ACK_[0-9a-f]{16}$", re.M)
GUARD = "仅依据下文进行一次文字回复。禁止调用工具、读取文件、运行命令或发起其他任务。\n"


class DualSession(unittest.TestCase):
    def setUp(self):
        temp = ROOT.parent / "tmp"
        temp.mkdir(exist_ok=True)
        fixture = tempfile.TemporaryDirectory(dir=temp, prefix="dual-session-")
        self.addCleanup(fixture.cleanup)
        self.home = Path(fixture.name) / "合成用户 张"
        self.data = self.home / "workspace"
        self.manager = Manager(self.home, self.home/"Local", self.home/"Roaming", self.data,
                               self.home/"Application", native=False)
        self.env = patch.dict(os.environ, {"BRIDGECHAT_SUBTURN":"0", "HOME":str(self.home),
                                          "USERPROFILE":str(self.home), "TMPDIR":str(temp)}, clear=True)
        self.env.start()
        self.addCleanup(self.env.stop)
        self.stubs = []
        for obj, name in ((subprocess,"Popen"), (socket,"create_connection"), (os,"startfile")):
            self.stubs.append(self.substitute(obj, name, create=True, side_effect=AssertionError(name)))
        self.addCleanup(self.check_isolation)
        self.vault = self.substitute(providers, "protect", side_effect=self.protect)
        self.substitute(cli_agents, "_execute", side_effect=self.execute)
        self.substitute(wb_direct.WorkBuddy, "_exchange", autospec=True, side_effect=self.exchange)
        self.calls, self.posts, self.reads, self.cli_calls = [], {}, [], []
        self.online_checks = 0
        self.wrong_id = self.bad_ack = self.block_conclusion = False
        self.in_conclusion = threading.Event()
        self.hold_ack = False
        self.in_ack = threading.Event()
        self.online = True
        self.long_answer = False
        self.start()
        self.configure("auto")

    def substitute(self, obj, key, **kwargs):
        p = patch.object(obj, key, **kwargs)
        result = p.start()
        self.addCleanup(p.stop)
        return result

    def check_isolation(self):
        for stub in self.stubs:
            stub.assert_not_called()

    def protect(self, raw, decrypt=False):
        self.assertEqual(raw, SEALED if decrypt else TOKEN.encode())
        return TOKEN.encode() if decrypt else SEALED

    def start(self):
        self.ws = Workspace(self.data, self.manager, apps=lambda:set(), launch=lambda *_:self.fail("launch"),
                            provider_factory=providers.Providers)
        self.addCleanup(self.close, self.ws)
        cli = cli_agents.CliAgents(self.home,self.home/"Local",self.home/"Roaming",self.data,native=False)
        self.exe = cli.tools / C / "bin/codex.exe"
        self.exe.parent.mkdir(parents=True,exist_ok=True)
        self.exe.write_bytes(b"inert, not an executable")
        self.ws.providers.cli = cli
        self.ws.providers.enabled = True
        self.ws.providers.next = 0
        self.ws.refresh()
        self.assertFalse(self.ws.manager.native)
        self.assertFalse(self.ws.providers.cli.native)

    @staticmethod
    def close(ws):
        if not ws.studio.closed:
            ws.studio.close()
        ws.providers.stop_watch()

    def restart(self):
        self.close(self.ws)
        self.start()
        self.ws.studio.tick()

    def configure(self, route):
        self.ws.api("configure", dict(actor=W,route=route,secret=TOKEN))
        setting = self.ws.providers.settings(W)
        self.assertEqual(setting["route"],route)
        self.assertTrue(setting["sealed"])
        self.assertNotIn(TOKEN, str(setting))

    def toggle(self, field, value=True, rid="local"):
        self.ws.api("collab",dict(op="set",field=field,value=value,room_id=rid))

    def reply(self, actor, prompt):
        ack = ACK.findall(prompt)
        self.assertLessEqual(len(ack),1)
        if ack:
            text = "未核实，不能确认。" if self.bad_ack else ack[0]
        else:
            n = 1 + len(self.calls)
            body = ("建议保留备选场地和无障碍通道。" * 230) if self.long_answer else "建议提前开放。"
            text = f"发言第{n}份 · {actor}\n" + body + f"\n第{n}份结束。"
        self.calls.append(dict(actor=actor,prompt=prompt,reply=text,ack=bool(ack)))
        return text

    def execute(self, command, directory, env, payload, cancel, timeout):
        self.assertEqual(command[0],str(self.exe))
        self.assertTrue(Path(directory).is_relative_to(self.data))
        self.assertEqual(command[command.index("-C")+1],str(directory))
        self.assertEqual(command[-1],"-")
        self.assertNotIn("--ephemeral",command)
        self.assertNotIn("--last",command)
        self.assertEqual(env["BRIDGECHAT_SUBTURN"],"1")
        self.assertNotIn(TOKEN, str(command))
        self.assertNotIn(TEXT, str(command))
        restored = command[command.index("resume")+1] if "resume" in command else ""
        prompt = payload.decode("utf-8").removeprefix(GUARD)
        text = self.reply(C,prompt)
        sid = restored or str(uuid.uuid4())
        if self.wrong_id and ACK.search(prompt):
            sid = str(uuid.uuid4())
        self.cli_calls.append((directory,restored,sid))
        if self.block_conclusion and len(self.calls)==3:
            self.in_conclusion.set()
            if not cancel.wait(6):
                raise RuntimeError("未收到合成测试的退出信号。")
        events = [{"type":"thread.started","thread_id":sid}, {"type":"turn.started"},
                  {"type":"item.completed","item":{"type":"agent_message","text":text}},
                  {"type":"turn.completed"}]
        return 0,b"\n".join(json.dumps(event,ensure_ascii=False).encode() for event in events),b""

    def exchange(self, client, path, body, deadline, cancel):
        self.assertEqual(client._token,TOKEN)
        if path == wb_direct._BASE and body is None:
            self.online_checks += 1
            return {"online":self.online}
        if path == wb_direct._MESSAGE and body is not None:
            packet = json.loads(body)
            self.assertEqual(packet["msg_type"],"text")
            prompt = packet["content"]
            marker = re.search(r"BCBEGIN-([a-f0-9]{32})",prompt)[1]
            self.assertIn("BCEND-"+marker,prompt)
            mid = f"post-{len(self.posts)+1}"
            self.posts[mid] = (marker,self.reply(W,prompt))
            if self.hold_ack and ACK.search(prompt):
                self.in_ack.set()
                cancel.wait(6)
            return {"message_id":mid}
        self.assertIsNone(body)
        prefix = wb_direct._MESSAGE + "?message_id="
        self.assertTrue(path.startswith(prefix))
        mid = path[len(prefix):]
        self.assertIn(mid,self.posts)
        self.reads.append(mid)
        key, content = self.posts[mid]
        return {"messages":[
            {"role":"assistant","message_id":"unrelated","msg_type":"text","content":["其他会话不应进入讨论"]},
            {"role":"assistant","message_id":"reply-"+mid,"msg_type":"text",
             "content":["BCBEGIN-"+key, content, "BCEND-"+key]}]}

    def wait(self,rid="local"):
        worker = self.ws.studio.worker
        if worker:
            worker.join(8)
            self.assertFalse(worker.is_alive())
        return self.ws.state(rid)

    def send(self, req, text=TEXT, lead=C, rid="local", rounds=1):
        packet = dict(request_id=req,text=text,room_id=rid,lead=lead,mode="discuss",rounds=rounds)
        return self.ws.api("send",packet)["job_id"]

    def verify(self, job, text, lead, at, rid="local", rounds=1):
        state = self.wait(rid)
        self.assertEqual(state["jobs"][-1]["status"],"done",state["jobs"][-1])
        collab = state["collaboration"]
        self.assertTrue(collab["mirror"])
        self.assertTrue(collab["keep"])
        self.assertFalse(collab["auto_open"])
        self.assertTrue(collab["transcripts"][0]["complete"],collab["transcripts"][0])
        transcript = self.ws.api("collab",dict(op="transcript",id=job,room_id=rid))
        self.assertTrue(transcript["detail"])
        self.assertIn(text, transcript["text"])
        calls = self.calls[at:]
        peer = W if lead==C else C
        self.assertEqual([c["actor"] for c in calls],[lead,peer]*(rounds+1))
        self.assertFalse(any(c["ack"] for c in calls[:-1]))
        self.assertTrue(calls[-1]["ack"])
        visible = [m for m in state["messages"] if m["job_id"]==job]
        self.assertEqual([m["sender"] for m in visible],["user"]+[c["actor"] for c in calls[:-1]])
        self.assertEqual([m["text"] for m in visible],[text]+[c["reply"] for c in calls[:-1]])
        self.assertTrue(visible[-1]["conclusion"])
        stages = ["主张","复核"] + ["修订","复核"]*(rounds-1) + ["讨论结论"]
        for pos,call in enumerate(calls):
            prompt = call["prompt"]
            self.assertTrue(prompt.startswith(TITLE))
            self.assertIn(text,prompt)
            self.assertNotIn("其他会话不应进入讨论",prompt)
            for earlier, stage in zip(calls[:pos], stages):
                for content in (LABELS[earlier["actor"]], stage, earlier["reply"]):
                    self.assertIn(content,prompt)
                    self.assertIn(content,transcript["text"])
        for actor in (C,W):
            view = [x for x in calls if x["actor"]==actor][-1]
            complete = view["prompt"] + "\n" + view["reply"]
            for item in calls[:-1]:
                self.assertIn(item["reply"],complete)
        for hidden in ("BC_ACK_", "BCBEGIN-", "BCEND-", TOKEN, "其他会话不应进入讨论"):
            self.assertNotIn(hidden,str(state))
            self.assertNotIn(hidden,transcript["text"])
        self.assertEqual(self.reads,list(self.posts))
        self.assertGreaterEqual(self.online_checks,len(self.posts))
        self.assertTrue(collab["threads"][C]["can_open"])
        self.assertTrue(self.vault.called)
        return transcript["text"]

    def test_auto_then_explicit_openapi_same_conversation_after_restart(self):
        opened = self.substitute(self.ws.providers.cli,"open_session",return_value="已请求打开")
        self.toggle("keep",False)
        self.toggle("mirror")
        job = self.send("first")
        report = self.verify(job,TEXT,C,0)
        self.assertEqual(len(self.calls),4)
        folder, empty, sid = self.cli_calls[0]
        self.assertFalse(empty)
        self.assertEqual(self.cli_calls[1],(folder,sid,sid))
        opened.assert_not_called()
        self.ws.api("collab",dict(op="open",actor=C))
        opened.assert_called_once()
        self.assertEqual(opened.call_args.args[2],sid)
        self.restart()
        restored = self.ws.api("collab",dict(op="transcript",id=job))
        self.assertEqual(restored["text"],report)
        self.assertTrue(self.ws.state()["collaboration"]["transcripts"][0]["complete"])
        self.configure("openapi")
        second = "换由 WorkBuddy 主持，讨论第二天活动。"
        job2 = self.send("second",text=second,lead=W)
        self.verify(job2,second,W,4)
        self.assertEqual(self.cli_calls[2:],[(folder,sid,sid)]*2)
        self.assertEqual(len(self.posts),4)

    def test_open_only_after_verified_transcript_with_either_lead(self):
        observations = []
        def observe(actor,scope,sid):
            state = self.ws.state(rid)
            observations.append((actor,sid,len(self.calls),self.calls[-1]["actor"],self.calls[-1]["ack"],
                                 state["jobs"][-1]["status"],state["collaboration"]["transcripts"][0]["complete"]))

        self.substitute(self.ws.providers.cli,"open_session",side_effect=observe)
        for lead,other in ((C,W),(W,C)):
            rid = self.ws.api("room",dict(action="new",name="主持人 "+lead))["room_id"]
            self.toggle("auto_open",rid=rid)
            self.toggle("mirror",rid=rid)
            self.assertTrue(self.ws.state(rid)["collaboration"]["auto_open"])
            self.send("lead-"+lead,lead=lead,rid=rid)
            state = self.wait(rid)
            self.assertEqual(state["jobs"][-1]["status"],"done",state["jobs"][-1])
            self.assertEqual(observations[-1],(C,self.cli_calls[-1][-1],len(self.calls),other,True,"done",True))
        self.assertEqual([o[2] for o in observations],[4,8])

    def test_same_room_queue_defers_single_open_and_launch_failure_is_harmless(self):
        observed = []
        def fail_launch(actor,scope,sid):
            observed.append((actor,sid,len(self.calls)))
            raise OSError("合成的桌面启动失败")

        self.substitute(self.ws.providers.cli,"open_session",side_effect=fail_launch)
        self.toggle("mirror")
        self.toggle("auto_open")
        with self.ws.studio.lock:
            self.send("queued-first")
            self.send("queued-second",lead=W)
        state = self.wait()
        self.assertEqual([j["status"] for j in state["jobs"]],["done","done"])
        self.assertEqual(observed,[(C,self.cli_calls[0][-1],8)])
        self.assertEqual(len(self.calls),8)
        self.assertTrue(all(t["complete"] for t in state["collaboration"]["transcripts"]))

    def test_regular_discussion_opens_only_after_conclusion_and_never_on_resume(self):
        opened = []
        self.substitute(self.ws.providers.cli,"open_session",side_effect=lambda *_:opened.append(len(self.calls)))
        self.substitute(self.ws.providers,"select",return_value={C:(C,C),W:("openapi",W)})
        self.toggle("auto_open")
        for req in ("ordinary","ordinary-next"):
            self.send(req)
            state = self.wait()
            self.assertEqual(state["jobs"][-1]["status"],"done",state["jobs"][-1])
            self.assertEqual(opened,[3])
        self.assertEqual(len(self.calls),6)

    def test_failed_queued_continuation_discards_deferred_open(self):
        opened = self.substitute(self.ws.providers.cli,"open_session")
        self.substitute(self.ws.providers,"select",return_value={C:(C,C),W:("openapi",W)})
        partner = self.substitute(self.ws.providers,"call",
                                  side_effect=["第一轮建议。",RuntimeError("合成的接单失败。"),"第三轮建议。"])
        self.toggle("auto_open")
        with self.ws.studio.lock:
            self.send("before-failure")
            self.send("fails")
            self.send("after-failure")
        state = self.wait()
        self.assertEqual([j["status"] for j in state["jobs"]],["done","failed","done"])
        opened.assert_not_called()
        self.assertEqual(partner.call_count,3)
        self.assertEqual(len(self.cli_calls),5)

    def test_full_prior_turns_and_separate_channel(self):
        rid = self.ws.api("room",dict(action="new",name="独立讨论"))["room_id"]
        self.toggle("mirror",rid=rid)
        self.assertFalse(self.ws.state()["collaboration"]["mirror"])
        self.long_answer = True
        job = self.send("long",rid=rid,rounds=2)
        report = self.verify(job,TEXT,C,0,rid,rounds=2)
        self.assertGreater(len(report),12000)
        self.assertNotIn("中段省略",report)
        self.assertFalse(self.ws.state()["collaboration"]["transcripts"])
        with self.assertRaises(ValueError):
            self.ws.api("collab",dict(op="transcript",id=job,room_id="local"))

    def verify_no_resend(self,job,req,lead):
        state = self.wait()
        self.assertEqual(len(self.calls),4,state["jobs"][-1])
        self.assertTrue(self.calls[-1]["ack"])
        self.assertFalse(state["collaboration"]["transcripts"][0]["complete"])
        self.assertEqual([m["text"] for m in state["messages"]],[TEXT]+[c["reply"] for c in self.calls[:3]])
        self.assertEqual(self.send(req,lead=lead),job)
        self.wait()
        self.restart()
        self.wait()
        self.assertEqual(len(self.calls),4)
        self.assertEqual(len(self.posts),2)
        self.assertEqual(len(self.cli_calls),2)
        self.assertFalse(self.ws.state()["collaboration"]["transcripts"][0]["complete"])

    def test_wrong_codex_thread_receipt_not_replayed(self):
        opened = self.substitute(self.ws.providers.cli,"open_session")
        self.toggle("auto_open")
        self.toggle("mirror")
        self.wrong_id = True
        job = self.send("wrong-thread",lead=W)
        self.verify_no_resend(job,"wrong-thread",W)
        opened.assert_not_called()
        self.assertNotEqual(self.cli_calls[-1][1],self.cli_calls[-1][2])

    def test_incorrect_workbuddy_ack_does_not_become_a_message(self):
        opened = self.substitute(self.ws.providers.cli,"open_session")
        self.toggle("auto_open")
        self.toggle("mirror")
        self.bad_ack = True
        job = self.send("wrong-ack")
        self.verify_no_resend(job,"wrong-ack",C)
        opened.assert_not_called()

    def test_offline_preflight_preserves_question_without_starting_other_client(self):
        # A fresh start cannot reuse the short-lived positive probe from configuration.
        self.online = False
        self.restart()
        self.toggle("mirror")
        self.send("offline")
        state = self.wait()
        self.assertGreater(self.online_checks,0)
        self.assertEqual(state["jobs"][-1]["status"],"failed")
        self.assertEqual([m["text"] for m in state["messages"]],[TEXT])
        self.assertFalse(self.calls)
        self.assertFalse(self.posts)
        self.assertFalse(self.cli_calls)

    def test_lost_ack_on_shutdown_keeps_conclusion_without_replay(self):
        self.toggle("mirror")
        self.hold_ack = True
        job = self.send("interrupted")
        self.assertTrue(self.in_ack.wait(4))
        self.close(self.ws)
        self.restart()
        state = self.wait()
        self.assertEqual(state["jobs"][-1]["status"],"done")
        self.assertFalse(state["collaboration"]["transcripts"][0]["complete"])
        self.assertEqual([m["text"] for m in state["messages"]],[TEXT]+[c["reply"] for c in self.calls[:3]])
        self.assertEqual(self.send("interrupted"),job)
        self.wait()
        self.assertEqual(len(self.calls),4)
        self.assertTrue(self.calls[-1]["ack"])
        self.assertEqual(len(self.posts),2)
        self.assertEqual(len(self.cli_calls),2)

    def test_close_during_final_turn_never_sends_tail(self):
        opened = self.substitute(self.ws.providers.cli,"open_session")
        self.toggle("auto_open")
        self.toggle("mirror")
        self.block_conclusion = True
        self.send("stop")
        self.assertTrue(self.in_conclusion.wait(4))
        self.close(self.ws)
        opened.assert_not_called()
        self.assertEqual(len(self.calls),3)
        self.assertFalse(any(c["ack"] for c in self.calls))
        self.restart()
        state = self.wait()
        self.assertNotIn(state["jobs"][-1]["status"],("running","queued"))
        self.assertEqual(len(self.calls),3)
        self.assertEqual(len(self.posts),1)


if __name__ == "__main__":
    unittest.main()
