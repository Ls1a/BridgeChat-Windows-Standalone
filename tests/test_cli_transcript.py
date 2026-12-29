"""Verify transcript boundaries and stdin integrity using isolated, synthetic CLI fixtures."""
import hashlib
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import cli_agents as c

MARK = "【BridgeChat 会话记录】"
SCOPE = "19" * 16
OTHER = "83" * 16
FAKE = r'''
import hashlib, json, os, sys, uuid
from pathlib import Path

args = sys.argv[1:]
directory = Path.cwd()
assert directory.name == "workspace"
assert os.environ["BRIDGECHAT_SUBTURN"] == "1"
assert "OPENAI_API_KEY" not in os.environ and "NODE_OPTIONS" not in os.environ
assert not any("会话记录" in a or "参加人员" in a for a in args)
assert not set(args).intersection({"--ephemeral","--last","--no-session-persistence","--continue"})
actor = directory.parents[1].name
if actor == "codex":
    assert args[0] == "exec" and args[-1] == "-"
    assert args[args.index("-C") + 1] == str(directory)
    assert args[args.index("--sandbox") + 1] == "read-only"
    assert {"--skip-git-repo-check","--ignore-user-config","--json","features.shell_tool=false"} <= set(args)
    resume = args[args.index("resume")+1] if "resume" in args else ""
    if resume:
        assert args[-3:] == ["resume", resume, "-"]
else:
    assert actor == "wbcode" and "-p" in args
    assert args[args.index("--output-format")+1] == "json"
    assert args[args.index("--tools")+1] == "" and "--strict-mcp-config" in args
    assert args[args.index("--permission-mode")+1] == "dontAsk"
    resume = args[args.index("--resume")+1] if "--resume" in args else ""

session_file = directory / "stub-session"
if resume:
    assert session_file.read_text() == resume
    session = resume
else:
    assert not session_file.exists()
    session = str(uuid.uuid4())
    session_file.write_text(session)

data = sys.stdin.buffer.read()
start = data.index("【BridgeChat 会话记录】".encode())
record = data[start:]
assert record.decode("utf-8").endswith("参加人员另行确认。")
with (directory/"stub-count").open("a", encoding="ascii") as count:
    count.write("x")
if "模拟错号" in record.decode("utf-8"):
    session = str(uuid.uuid4())
reply = hashlib.sha256(record).hexdigest()

def emit(value):
    print(json.dumps(value), flush=True)

if actor == "codex":
    emit({"type":"thread.started","thread_id":session})
    emit({"type":"turn.started"})
    emit({"type":"item.completed","item":{"type":"agent_message","text":reply}})
    emit({"type":"turn.completed"})
else:
    emit({"type":"result","subtype":"success","session_id":session,"result":reply})
'''


def transcript(n=44000, name="例会"):
    head = MARK + "\n原问题 · 请拟一份" + name + "安排。\n"
    end = "\n讨论结论 · 参加人员另行确认。"
    middle = "第 1 轮 · Codex\n建议下午讨论。\n第 1 轮 · WorkBuddy\n请核对会议室安排。\n"
    size = n - len(head) - len(end)
    return head + (middle * (size // len(middle) + 1))[:size] + end


class TranscriptTests(unittest.TestCase):
    def setUp(self):
        temp = ROOT.parent / "tmp"
        temp.mkdir(exist_ok=True)
        tmp = tempfile.TemporaryDirectory(prefix="long-cli-", dir=temp)
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name) / "李先生 & A"
        self.root = self.home / "AppData/Local/BridgeChatWin/data"
        self.args = (self.home, self.home/"AppData/Local", self.home/"AppData/Roaming", self.root)
        self.cli = c.CliAgents(*self.args, native=False)
        self.stop = threading.Event()
        env = patch.dict(os.environ, {"BRIDGECHAT_SUBTURN":"0","OPENAI_API_KEY":"fixture","NODE_OPTIONS":"fixture"})
        env.start()
        self.addCleanup(env.stop)
        for actor in ("codex","wbcode"):
            exe = self.cli.tools / actor / c._CLIENTS[actor][1]
            exe.parent.mkdir(parents=True,exist_ok=True)
            exe.write_text(f"#!{sys.executable} -I\n"+FAKE, encoding="utf-8")
            exe.chmod(0o700)

    def test_limit_is_only_for_explicit_persistent_transcripts(self):
        record = transcript(20_001)
        with patch.object(c,"_execute") as execute:
            for actor in c._CLIENTS:
                with self.subTest(actor=actor), self.assertRaisesRegex(RuntimeError,"20000"):
                    self.cli.run(actor, record, self.stop)
                for text in ("甲"*20_001, " "+record, record.replace("会话记录","讨论汇总")):
                    with self.assertRaisesRegex(RuntimeError,"20000"):
                        self.cli.run_session(actor,text,self.stop,SCOPE)
            for actor in ("grokbuild","antigravity"):
                with self.assertRaisesRegex(RuntimeError,"20000"):
                    self.cli.run_session(actor,record,self.stop,SCOPE)
            for actor in ("codex","wbcode"):
                with self.assertRaisesRegex(RuntimeError,"44000"):
                    self.cli.run_session(actor,transcript(44_001),self.stop,SCOPE)
                for text in (record+"\ntoken=private", record+"\u200b", record+"\nBRIDGECHAT_SUBTURN=1"):
                    with self.assertRaisesRegex(RuntimeError,"凭据"):
                        self.cli.run_session(actor,text,self.stop,SCOPE)
            execute.assert_not_called()

    @unittest.skipIf(os.name=="nt","Synthetic shebang executables run on POSIX only")
    def test_long_multiround_input_integrity_and_no_resend_on_session_mismatch(self):
        for actor in ("codex","wbcode"):
            with self.subTest(actor=actor):
                session = ""
                for size in (44_000, 20_001, 43_999):
                    text = transcript(size, str(size)+"字例会")
                    self.assertEqual(len(text),size)
                    reply, returned = self.cli.run_session(actor,text,self.stop,SCOPE,session,timeout=10)
                    self.assertEqual(reply,hashlib.sha256(text.encode("utf-8")).hexdigest())
                    if session:
                        self.assertEqual(session,returned)
                    session = returned
                    self.cli = c.CliAgents(*self.args,native=False)
                count = self.root / "native-chats" / actor / SCOPE / "workspace/stub-count"
                self.assertEqual(count.read_text(),"xxx")
                with self.assertRaises(RuntimeError):
                    self.cli.run_session(actor,transcript(),self.stop,OTHER,session,timeout=10)
                self.assertEqual(count.read_text(),"xxx")
                with self.assertRaisesRegex(RuntimeError,"会话编号"):
                    self.cli.run_session(actor,transcript(name="模拟错号"),self.stop,SCOPE,session,timeout=10)
                self.assertEqual(count.read_text(),"xxxx")


if __name__ == "__main__":
    unittest.main()
