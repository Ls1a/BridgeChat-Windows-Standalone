"""Synthetic persistent conversations only, never a host CLI, profile or desktop."""
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import cli_agents as c

SCOPE = "1" * 32
OTHER = "2" * 32
A = "01853333-d710-70aa-bbbb-111111111111"
B = "42864734-cb12-4027-83db-222222222222"


def output(actor, sid, result="已完成"):
    if actor == "codex":
        records = [{"type":"thread.started", "thread_id":sid}, {"type":"turn.started"},
                   {"type":"item.completed", "item":{"type":"agent_message", "text":result}},
                   {"type":"turn.completed"}]
    else:
        records = [{"type":"result", "subtype":"success", "session_id":sid, "result":result}]
    return b"\n".join(json.dumps(it).encode() for it in records)


FAKE = r'''
import json, os, sys, pathlib, time, uuid

def emit(obj):
    print(json.dumps(obj), flush=True)

args = sys.argv[1:]
cwd = pathlib.Path.cwd()
assert cwd.name == "workspace" and len(cwd.parent.name) == 32
assert cwd.parents[2].name == "native-chats"
assert os.environ["BRIDGECHAT_SUBTURN"] == "1"
assert all(t not in args for t in ("--last", "--continue", "--ephemeral", "--no-session-persistence"))
assert all("private-text" not in a for a in args)
assert not any("history.persistence" in a for a in args)
prompt = sys.stdin.buffer.read().decode("utf-8")
assert "private-text" in prompt
actor = cwd.parents[1].name
if actor == "codex":
    assert args[0] == "exec" and args[-1] == "-"
    assert args[args.index("-C")+1] == str(cwd)
    assert {"features.shell_tool=false","features.multi_agent=false","--json","--ignore-user-config","read-only"}.issubset(args)
    resume = args[args.index("resume")+1] if "resume" in args else ""
    if resume:
        assert args[-3:] == ["resume",resume,"-"]
else:
    assert actor == "wbcode"
    assert args[args.index("--tools")+1] == ""
    assert {"--strict-mcp-config","--permission-mode","dontAsk","-p"}.issubset(args)
    resume = args[args.index("--resume")+1] if "--resume" in args else ""
state = cwd / "synthetic-client"
if resume:
    assert state.is_file() and state.read_text() == resume
    sid = resume
elif not state.exists():
    sid = str(uuid.uuid4())
    state.write_text(sid)
else:
    raise AssertionError("duplicate create")
if "interrupt" in prompt:
    time.sleep(20)
if "expired" in prompt:
    print("Session not found: HIDDEN-DIAGNOSTIC", file=sys.stderr)
    sys.exit(1)
if "wrong-result" in prompt:
    sid = str(uuid.uuid4())
text = "second" if resume else "first"
if actor == "codex":
    emit({"type":"thread.started","thread_id":sid})
    emit({"type":"turn.started"})
    emit({"type":"item.completed","item":{"type":"agent_message","text":text}})
    emit({"type":"turn.completed"})
else:
    emit({"type":"result","subtype":"success","result":text,"session_id":sid})
'''


class SessionTests(unittest.TestCase):
    def setUp(self):
        temp = ROOT.parent / "tmp"
        temp.mkdir(exist_ok=True)
        tmp = tempfile.TemporaryDirectory(prefix="native-chat-", dir=temp)
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name) / "王 & A"
        self.root = self.home / "AppData/Local/BridgeChatWin/data"
        self.args = (self.home, self.home/"AppData/Local", self.home/"AppData/Roaming", self.root)
        self.m = self.reopen()
        self.cancel = threading.Event()
        env = patch.dict(os.environ, {"BRIDGECHAT_SUBTURN":"0"})
        env.start()
        self.addCleanup(env.stop)
        for actor in ("codex","wbcode"):
            exe = self.m.tools / actor / c._CLIENTS[actor][1]
            exe.parent.mkdir(parents=True, exist_ok=True)
            exe.write_text(f"#!{sys.executable} -I\n" + FAKE, encoding="utf-8")
            exe.chmod(0o700)

    def reopen(self):
        return c.CliAgents(*self.args, native=False)

    def run_turn(self, actor, sid="", scope=SCOPE, text="", timeout=5):
        return self.m.run_session(actor, 'private-text 中文 & --last "x" '+text, self.cancel, scope, sid, timeout)

    @unittest.skipIf(os.name == "nt", "POSIX fake executables only")
    def test_cli_restart_continue_and_two_channels(self):
        ids = set()
        for actor in ("codex","wbcode"):
            with self.subTest(actor=actor):
                first, sid = self.run_turn(actor)
                self.assertEqual(first, "first")
                ids.add(sid)
                _, other = self.run_turn(actor, scope=OTHER)
                ids.add(other)
                self.m = self.reopen()
                self.assertEqual(self.run_turn(actor, sid), ("second", sid))
                self.assertEqual(self.run_turn(actor, other, OTHER), ("second", other))
                with self.assertRaises(RuntimeError):
                    self.run_turn(actor, other)
        self.assertEqual(len(ids), 4)
        owners = (self.root / "native-chats/owners.db").read_bytes()
        for value in [*ids, "private-text"]:
            self.assertNotIn(value.encode(), owners)

    @unittest.skipIf(os.name == "nt", "POSIX fake executables only")
    def test_timeout_expired_or_wrong_session_never_auto_retry(self):
        for actor in ("codex","wbcode"):
            _, sid = self.run_turn(actor)
            with self.assertRaisesRegex(RuntimeError, "超时"):
                self.run_turn(actor, sid, text="interrupt", timeout=.25)
            with self.assertRaisesRegex(RuntimeError, "未找到") as ctx:
                self.run_turn(actor, sid, text="expired")
            self.assertNotIn("HIDDEN-DIAGNOSTIC", str(ctx.exception))
            with self.assertRaisesRegex(RuntimeError, "原会话编号"):
                self.run_turn(actor, sid, text="wrong-result")
            self.m = self.reopen()
            self.assertEqual(self.run_turn(actor, sid), ("second", sid))

    def test_invalid_or_foreign_id_and_prompt_rejected_before_launch(self):
        with patch.object(c,"_execute") as execute:
            for actor, scope, sid in (("codex", "../bad", ""), ("codex", "a"*33, ""),
                                     ("wbcode", SCOPE, "--continue"), ("wbcode", SCOPE, None),
                                     ("codex", SCOPE, A+"?evil"), ("antigravity", SCOPE, ""),
                                     ("codex", SCOPE, A), ("wbcode", SCOPE, B)):
                with self.subTest(scope=scope, sid=sid), self.assertRaises(RuntimeError):
                    self.run_turn(actor, sid, scope)
            with self.assertRaises(RuntimeError):
                self.run_turn("codex", text="token=unsafe")
            self.cancel.set()
            with self.assertRaisesRegex(RuntimeError, "停止"):
                self.run_turn("codex")
            execute.assert_not_called()

    def test_duplicate_or_missing_id_and_failed_result_do_not_register(self):
        for actor in ("codex", "wbcode"):
            cases = [output(actor, sid) for sid in ("", None, "bad-id", "0"*8+"-0000-0000-0000-"+"0"*12)]
            cases += [output(actor, A, "Bearer PRIVATE_MARKER"), b"{}"]
            if actor == "codex":
                cases.extend([output(actor,A)+b"\n"+output(actor,B), output(actor,A).split(b"\n",1)[1],
                              output(actor,A).rsplit(b"\n",1)[0]])
            for raw in cases:
                with patch.object(c, "_execute", return_value=(0,raw,b"")), self.assertRaises(RuntimeError):
                    self.run_turn(actor)
            with patch.object(c,"_execute",return_value=(0,output(actor,A),b"")) as execute:
                self.assertEqual(self.run_turn(actor), ("已完成",A))
                with self.assertRaises(RuntimeError):
                    self.run_turn(actor, B)
                with self.assertRaises(RuntimeError):
                    self.run_turn(actor)
                self.assertEqual(execute.call_count, 1)
                with self.assertRaises(RuntimeError):
                    self.run_turn(actor, scope=OTHER)

    def test_inflight_guard_and_failure_release(self):
        def attempt(*args):
            with self.assertRaisesRegex(RuntimeError, "正在处理"):
                self.run_turn("codex")
            return 1, b"", b"unauthorized secret diagnostics"
        with patch.object(c, "_execute", side_effect=attempt) as execute, self.assertRaisesRegex(RuntimeError,"登录"):
            self.run_turn("codex")
        self.assertEqual(execute.call_count, 1)
        with patch.object(c,"_execute",return_value=(0,output("codex",A),b"")):
            self.assertEqual(self.run_turn("codex")[1], A)

    def test_explicit_open_only_local_deeplink_and_cli_console(self):
        for actor,sid in (("codex", A), ("wbcode", B)):
            with patch.object(c, "_execute", return_value=(0,output(actor,sid),b"")):
                self.run_turn(actor)
            with self.assertRaisesRegex(RuntimeError, "Windows"):
                self.m.open_session(actor,SCOPE,sid)
        win = SimpleNamespace(name="nt", environ={"SystemRoot":str(self.home/"Windows")},
                              pathsep=";", get_exec_path=lambda: [], startfile=Mock())
        self.m.native=True
        with patch.object(c,"os",win), patch.object(c.subprocess,"Popen") as popen, \
                patch.object(c.subprocess,"CREATE_NEW_CONSOLE",16,create=True):
            for actor,scope,sid in (("codex",SCOPE,B),("wbcode",SCOPE,A),("codex",OTHER,A),
                                    ("codex",SCOPE,""),("codex",SCOPE,A+"?q=1")):
                with self.assertRaises(RuntimeError):
                    self.m.open_session(actor,scope,sid)
            win.startfile.assert_not_called()
            popen.assert_not_called()
            self.assertIn("指定",self.m.open_session("codex",SCOPE,A))
            win.startfile.assert_called_once_with("codex://threads/"+A)
            popen.assert_not_called()
            win.startfile.side_effect=OSError()
            with self.assertRaisesRegex(RuntimeError,"桌面版"):
                self.m.open_session("codex",SCOPE,A)
            popen.return_value.poll.return_value=None
            self.assertIn("CLI",self.m.open_session("wbcode",SCOPE,B))
            command = popen.call_args.args[0]
            self.assertEqual(command[1:3], ["--resume",B])
            self.assertIn("--strict-mcp-config",command)
            self.assertNotIn("-p",command)
            self.assertEqual(popen.call_args.kwargs["creationflags"],16)
            self.assertEqual(popen.call_args.kwargs["cwd"],self.root/"native-chats"/"wbcode"/SCOPE/"workspace")
            with self.assertRaisesRegex(RuntimeError,"先退出"):
                self.run_turn("wbcode",B)
            popen.assert_called_once()


if __name__ == "__main__":
    unittest.main()
