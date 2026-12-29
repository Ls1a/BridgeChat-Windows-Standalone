"""Isolated executables only. Do not use a real client, shell or user profile."""
from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import cli_agents as c

FAKE = r'''
import json, os, pathlib, sys, time, subprocess
def send(d):
    print(json.dumps(d, ensure_ascii=True), flush=True)
argv = sys.argv[1:]
name = pathlib.Path(sys.argv[0]).stem
assert not set(("CODEX_API_KEY", "OPENAI_API_KEY", "NODE_OPTIONS", "WB_AUTH", "XAI_API_KEY")) & set(os.environ)
assert os.environ["BRIDGECHAT_SUBTURN"] == "1"
assert not any("private-question" in a for a in argv)
assert "runs" == pathlib.Path.cwd().parent.name
assert pathlib.Path(os.environ["HOME"]).name.startswith("张")
assert "bypassPermissions" not in argv and "--yolo" not in argv
raw = sys.stdin.buffer.read()
if name == "grok":
    assert not raw and argv[argv.index("--tools") + 1] == ""
    assert "--no-memory" in argv and "MCPTool" in argv
    prompt = pathlib.Path(argv[argv.index("--prompt-file") + 1]).read_text(encoding="utf-8")
elif name == "agy":
    assert "--no-server" in argv and "--disable-slash-commands" in argv
    assert json.loads(argv[argv.index("--settings") + 1])["toolPermission"] == "strict"
    prompt = json.loads(raw)["message"]["content"]
elif name == "codebuddy":
    assert "-p" in argv and "--strict-mcp-config" in argv
    assert argv[argv.index("--tools") + 1] == "" and "dontAsk" in argv
    assert "--no-session-persistence" in argv
    prompt = raw.decode()
else:
    assert name == "codex"
    assert argv[0] == "exec" and argv[-1] == "-"
    assert {"--ephemeral", "--ignore-user-config", "--json", "--skip-git-repo-check",
            "read-only", "features.shell_tool=false", "features.multi_agent=false"}.issubset(argv)
    prompt = raw.decode()

if "never-finish" in prompt:
    code = "import time,pathlib,sys;time.sleep(1.5);pathlib.Path(sys.argv[1]).touch()"
    subprocess.Popen([sys.executable, "-I", "-c", code, os.environ["HOME"] + "/orphan"])
    pathlib.Path(os.environ["HOME"] + "/ready").touch()
    time.sleep(10)
if "broken" in prompt:
    print("please log in, PRIVATE-DIAGNOSTIC", file=sys.stderr)
    sys.exit(5)
if "large" in prompt:
    print("X"*4400000)
    sys.exit(1)

reply = "本人确认后再发送。"
if "secret-reply" in prompt:
    reply = "Bearer FAKE_TEST_VALUE"
else:
    assert "private-question" in prompt and "是吗" in prompt

if name == "codex":
    send({"type":"thread.started","thread_id":"omit-me"})
    send({"type":"turn.started"})
    send({"type":"item.completed","item":{"type":"reasoning","text":"internal"}})
    send({"type":"item.completed","item":{"type":"agent_message","phase":"commentary","text":"progress"}})
    send({"type":"item.completed","item":{"type":"agent_message","text":reply}})
    if "incomplete" not in prompt:
        send({"type":"turn.completed"})
elif name == "codebuddy":
    send({"type":"result","subtype":"success","is_error":False,"result":reply})
elif name == "grok":
    send({"text":reply,"stopReason":"end_turn","thought":"internal"})
else:
    send({"event":"init","session":"omit-me"})
    send({"event":"result","result":{"status":"SUCCESS","response":reply}})
'''


class CliTests(unittest.TestCase):
    def test_codex_model_list_is_duplex_paginated_and_uses_no_turn(self):
        server = r"""
import sys,json
def read(method):
    obj = json.loads(input())
    assert obj["method"] == method
    return obj
def send(request, result):
    print(json.dumps({"id": request["id"], "result":result}), flush=True)
assert sys.argv[1:] == ["app-server","--stdio"]
send(read("initialize"), {})
read("initialized")
a = read("model/list")
assert a["params"]["includeHidden"] is False
print(json.dumps({"method":"notice","params":{"message":"PRIVATE"}}),flush=True)
send(a, {"data":[{"model":"sample-1","displayName":"Example","isDefault":True,"hidden":False,
                   "supportedReasoningEfforts":[{"reasoningEffort":"high"},{"reasoningEffort":"extra"}],
                   "defaultReasoningEffort":"high","description":"PRIVATE"},
                  {"model":"invisible","hidden":True}],
         "nextCursor":"test-page"})
b = read("model/list")
assert b["params"]["cursor"] == "test-page"
send(b, {"data":[{"model":"sample-2"},{"model":"sample-2"},{"model":"--bad"}],"nextCursor":None})
assert not sys.stdin.buffer.read()
"""
        with patch.object(self.m, "_resolve", return_value=[sys.executable, "-I", "-c", server]):
            items = self.m.codex_models()
        self.assertEqual(items, [
            dict(model="sample-1", name="Example", default=True, efforts=["high","extra"], default_effort="high"),
            dict(model="sample-2", name="sample-2", default=False, efforts=[], default_effort="")])
        self.assertFalse(list((self.data / "runs").iterdir()))

    def test_catalog_selection_reaches_exec_and_resume_without_changing_guardrails(self):
        self.fake("codex")
        scope = "0" * 32
        sid = "01853333-d710-70aa-bbbb-111111111111"
        data = b'[{"model":"test","supportedReasoningEfforts":[{"reasoningEffort":"medium"}]}]'
        events = (b'{"type":"thread.started","thread_id":"' + sid.encode() + b'"}\n'
                  b'{"type":"turn.started"}\n'
                  b'{"type":"item.completed","item":{"type":"agent_message","text":"ok"}}\n'
                  b'{"type":"turn.completed"}')
        options = dict(model="test", effort="medium")
        with patch.object(c, "_execute", side_effect=[(0,data,b"")] + [(0,events,b"")]*3) as launch:
            self.assertEqual(self.m.run("codex", self.prompt, self.stop, **options), "ok")
            self.assertEqual(self.m.run_session("codex", self.prompt, self.stop, scope, **options), ("ok",sid))
            self.assertEqual(self.m.run_session("codex", self.prompt, self.stop, scope, sid, **options), ("ok",sid))
        self.assertEqual(launch.call_count, 4)
        self.assertEqual(launch.call_args_list[0].args[0][-2:], ["app-server","--stdio"])
        for call in launch.call_args_list[1:]:
            args = call.args[0]
            self.assertEqual(args[args.index("--model")+1], "test")
            self.assertEqual(args[args.index("--effort")+1], "medium")
            self.assertTrue({"--ignore-user-config","read-only","features.shell_tool=false","--json"} <= set(args))
            self.assertNotIn("private-question"," ".join(args))
        self.assertEqual(launch.call_args.args[0][-3:], ["resume",sid,"-"])
        with patch.object(c, "_execute") as execute:
            for model, effort in (("no-such","medium"),("test","unknown"),("test","--help"),("","medium")):
                with self.assertRaises(RuntimeError):
                    self.m.run("codex", self.prompt, self.stop, model=model, effort=effort)
            execute.assert_not_called()

    def test_catalog_failure_is_safe_and_does_not_reuse_stale_choices(self):
        self.fake("codex")
        with patch.object(c, "_execute", return_value=(0,b'[{"model":"old"}]',b"")):
            self.m.codex_models()
        with patch.object(c, "_execute", return_value=(0,b'PRIVATE',b'PRIVATE')) as execute:
            with self.assertRaisesRegex(RuntimeError, "Codex") as exc:
                self.m.codex_models()
            self.assertNotIn("PRIVATE", str(exc.exception))
            with self.assertRaises(RuntimeError):
                self.m.run("codex", self.prompt, self.stop, model="old")
            self.assertTrue(all(a.args[0][-2:] == ["app-server","--stdio"] for a in execute.call_args_list))

    def test_cancel_catalog_cleans_process_and_workspace(self):
        with patch.object(self.m, "_resolve", return_value=[sys.executable,"-I","-c","import time;time.sleep(30)"]):
            timer = threading.Timer(0.15, self.stop.set)
            timer.start()
            with self.assertRaisesRegex(RuntimeError,"已停止"):
                self.m.codex_models(self.stop)
            timer.join()
        self.assertFalse(list((self.data / "runs").iterdir()))

    def test_codex_memory_flag_uses_current_name_only(self):
        # The legacy alias produces a diagnostic event before the model's first turn.
        for session in (None, "", "example-session"):
            args, _ = c._request("codex", "hello", ROOT, session_id=session)
            self.assertIn("features.memories=false", args)
            self.assertNotIn("features.memory_tool=false", args)

    def setUp(self):
        temp = ROOT.parent / "tmp"
        temp.mkdir(exist_ok=True)
        d = tempfile.TemporaryDirectory(prefix="fake-cli-", dir=temp)
        self.addCleanup(d.cleanup)
        self.home = Path(d.name) / "张某某 (A&B)"
        self.local = self.home / "AppData/Local"
        self.roaming = self.home / "AppData/Roaming"
        self.data = self.local / "BridgeChatWin/data"
        self.m = c.CliAgents(self.home, self.local, self.roaming, self.data, native=False)
        self.stop = threading.Event()
        self.prompt = 'private-question 是吗？\n/login & del "a" --yolo $(echo SECRET)'
        self.env = patch.dict(os.environ, {"BRIDGECHAT_SUBTURN":"0", "CODEX_API_KEY":"dummy",
                                          "OPENAI_API_KEY":"dummy", "NODE_OPTIONS":"bad-option",
                                          "WB_AUTH":"dummy", "XAI_API_KEY":"dummy"})
        self.env.start()
        self.addCleanup(self.env.stop)

    def fake(self, actor, body=FAKE):
        base = self.m.tools / actor
        if actor == "codex":
            base /= "bin"
        path = base / c._CLIENTS[actor][1]
        self.write(path, f"#!{sys.executable} -I\n" + body)
        path.chmod(0o700)
        return path

    @staticmethod
    def write(path, data="fixture"):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(data, encoding="utf-8")

    def test_git_bash_explicit_path_wins_and_is_only_passed_to_native_workbuddy(self):
        key = "CODEBUDDY_CODE_GIT_BASH_PATH"
        explicit = self.home / "Portable Git/bin/bash.exe"
        git = self.home / "Git"
        for file in (explicit, git/"cmd/git.exe", git/"bin/bash.exe"):
            self.write(file)
        env = {key:str(explicit), "PATH":str(git/"cmd"), "SystemRoot":str(self.home/"Windows")}
        with patch.dict(os.environ,env,clear=True), patch.object(subprocess,"Popen") as popen:
            self.assertEqual(c._git_bash(),explicit)
            exe = self.data / "cli" / "codebuddy.exe"
            self.assertNotIn(key,self.m._env("wbcode",exe))
            self.m.native = True
            child = self.m._env("wbcode",exe)
            self.assertEqual(child[key],str(explicit))
            self.assertNotIn(str(git/"cmd"),child["PATH"])
            self.assertNotIn(key,self.m._env("codex",self.data/"codex.exe"))
            popen.assert_not_called()

    def test_git_bash_search_requires_git_and_bash_with_valid_locations(self):
        key = "CODEBUDDY_CODE_GIT_BASH_PATH"
        unrelated = self.home/"Other/bin"
        self.write(unrelated/"bash.exe")
        self.write(unrelated/"other.exe")
        with patch.dict(os.environ,{key:str(unrelated/"other.exe"),"PATH":str(unrelated)},clear=True):
            self.assertIsNone(c._git_bash())
            os.environ[key] = "relative/bash.exe"
            for folder in ("cmd","bin"):
                git = self.home/("Git "+folder)
                bash = git/"bin/bash.exe"
                self.write(git/folder/"git.exe")
                os.environ["PATH"] = os.pathsep.join([str(unrelated),'"'+str(git/folder)+'"'])
                self.assertIsNone(c._git_bash())
                self.write(bash)
                self.assertEqual(c._git_bash(),bash)

    def test_inspect_never_executes_or_reads_host_path(self):
        self.write(self.roaming / "npm/codex.cmd")
        self.write(self.home / "Windows/exe/codex.exe")
        self.write(self.local / "Programs/Codex/Codex.exe")
        with patch.dict(os.environ, {"PATH":str(self.home / "Windows/exe")}), patch.object(subprocess, "Popen") as p:
            self.assertFalse(self.m.inspect("codex")["available"])
            self.write(self.roaming / "npm/node_modules/@openai/codex/bin/codex.js")
            self.assertFalse(self.m.inspect("codex")["available"])
            self.write(self.m.tools / "node/node.exe")
            self.assertEqual(len(self.m._resolve("codex")), 2)
            self.write(self.local / "Programs/Codex/resources/codex.exe")
            self.assertEqual(len(self.m._resolve("codex")), 1)
            path = self.fake("codex")
            self.assertEqual(self.m._resolve("codex"), [str(path)])
            self.assertNotIn(str(self.home), str(self.m.inspect("codex")))
            self.write(self.local / "codebuddy/bin/codebuddy.exe")
            self.assertTrue(self.m.inspect("wbcode")["available"])
            with self.assertRaises(RuntimeError):
                self.m.login("wbcode")
            p.assert_not_called()

    def test_reject_invalid_or_sensitive_input(self):
        self.fake("codex")
        with patch.object(subprocess, "Popen") as p:
            for msg in ("", " "*200, "a"*20001, "token=demo", "Hi\u200bthere", "123456"):
                with self.assertRaises(RuntimeError):
                    self.m.run("codex", msg, self.stop)
            with self.assertRaises(RuntimeError):
                self.m.run("../../codex", "test", self.stop)
            with self.assertRaisesRegex(RuntimeError, "安装"):
                self.m.run("grokbuild", "test", self.stop)
            with patch.dict(os.environ, {"BRIDGECHAT_SUBTURN":"1"}), self.assertRaisesRegex(RuntimeError, "派单"):
                self.m.run("codex", "test", self.stop)
            self.stop.set()
            with self.assertRaisesRegex(RuntimeError, "停止"):
                self.m.run("codex", "test", self.stop)
            p.assert_not_called()

    def test_codex_occupied_resume_reports_safe_next_step_without_resending(self):
        self.fake("codex")
        scope, sid = "a"*32, "11111111-1111-4111-8111-111111111111"
        completed = ('{"type":"thread.started","thread_id":"' + sid + '"}\n'
                     '{"type":"item.completed","item":{"type":"agent_message","text":"ready"}}\n'
                     '{"type":"turn.completed"}').encode()
        with patch.object(c,"_execute",return_value=(0,completed,b"")):
            self.assertEqual(self.m.run_session("codex",self.prompt,self.stop,scope),("ready",sid))
        err = f"ERROR thread-store conflict: thread {sid} already has an active writer PRIVATE-DIAGNOSTIC".encode()
        with patch.object(c,"_execute",return_value=(1,b"",err)) as execute:
            with self.assertRaisesRegex(RuntimeError,"原对话正被占用.*尚未开始.*重试") as caught:
                self.m.run_session("codex",self.prompt,self.stop,scope,sid)
            execute.assert_called_once()
            self.assertEqual(execute.call_args.args[0][-3:],["resume",sid,"-"])
        for private in (sid,"PRIVATE-DIAGNOSTIC","thread-store",self.prompt):
            self.assertNotIn(private,str(caught.exception))

    def test_writer_hint_requires_failed_codex_resume_without_output(self):
        sid = "11111111-1111-4111-8111-111111111111"
        err = b"thread-store conflict: thread PRIVATE-DIAGNOSTIC already has an active writer"
        for actor,session,code,out,diagnostic in (
            ("codex",None,1,b"",err), ("codex","",1,b"",err), ("wbcode",sid,1,b"",err),
            ("codex",sid,0,b"",err), ("codex",sid,1,b'{"type":"turn.started"}',err),
            ("codex",sid,1,b"",b"already has an active writer"), ("codex",sid,1,b"",b"thread-store conflict: other")
        ):
            with self.subTest(actor=actor,session=session,code=code,out=out,diagnostic=diagnostic):
                with patch.object(c,"_execute",return_value=(code,out,diagnostic)) as execute:
                    with self.assertRaises(RuntimeError) as caught:
                        self.m._exchange(actor,["synthetic"],self.prompt,self.stop,10,self.data,session)
                    execute.assert_called_once()
                self.assertNotIn("尚未开始",str(caught.exception))
                self.assertNotIn("PRIVATE-DIAGNOSTIC",str(caught.exception))

    def test_refuse_partial_results(self):
        records = [
            ("codex", '{"type":"item.completed","item":{"type":"command_execution"}}\n{"type":"turn.completed"}'),
            ("codex", '{"type":"turn.failed"}'),
            ("wbcode", '{"type":"result","subtype":"success","is_error":true,"result":"oops"}'),
            ("antigravity", '{"event":"result","result":{"status":"FAIL","response":"oops"}}'),
            ("antigravity", '{"event":"step_update","step_update":{"step_type":"tool"}}'),
            ("grokbuild", '{"stopReason":"max_tokens","text":"oops"}')]
        for actor, raw in records:
            with self.subTest(actor=actor), self.assertRaises(ValueError):
                c._read_result(actor, raw.encode())

    def test_windows_job_handles_with_mock_kernel(self):
        kernel = Mock()
        kernel.CreateJobObjectW.return_value = 101
        with patch.object(c.ctypes, "WinDLL", return_value=kernel, create=True):
            job = c._WindowsJob()
            job.assign(SimpleNamespace(_handle=202))
            handle, level, struct, size = kernel.SetInformationJobObject.call_args.args
            self.assertEqual((handle.value, level, struct._obj.flags, size), (101, 9, 0x2000, 144))
            self.assertEqual(kernel.AssignProcessToJobObject.call_args.args[1].value, 202)
            job.close()
            job.close()
            kernel.CloseHandle.assert_called_once()
            kernel.SetInformationJobObject.return_value = 0
            with self.assertRaises(OSError):
                c._WindowsJob()
            self.assertEqual(kernel.CloseHandle.call_count, 2)

    def test_explicit_login_uses_new_console_without_piped_credentials(self):
        environ = {"SystemRoot":str(self.home / "Windows"), "OPENAI_API_KEY":"dummy"}
        fake_windows = SimpleNamespace(name="nt", environ=environ, pathsep=";", get_exec_path=lambda: [])
        self.m.native = True
        with patch.object(c, "os", fake_windows), patch.object(c.subprocess, "Popen") as popen, \
                patch.object(c.subprocess, "CREATE_NEW_CONSOLE", 16, create=True):
            for actor in c._CLIENTS:
                exe = self.fake(actor)
                self.assertTrue(self.m.inspect(actor)["can_login"])
                self.assertIn("本人", self.m.login(actor))
                args, options = popen.call_args
                self.assertEqual(args[0], [str(exe)] + ([] if actor == "wbcode" else ["login"]))
                self.assertEqual(options["creationflags"], 16)
                self.assertNotIn("stdin", options)
                self.assertNotIn("OPENAI_API_KEY", options["env"])
                self.assertEqual(options["env"]["USERPROFILE"], str(self.home))

    @unittest.skipIf(os.name == "nt", "Synthetic shebang executables run on POSIX only")
    def test_each_protocol_and_no_leftover_prompt(self):
        for actor in c._CLIENTS:
            with self.subTest(actor=actor):
                self.fake(actor)
                self.assertTrue(self.m.inspect(actor)["available"])
                for _ in range(2):
                    self.assertEqual(self.m.run(actor, self.prompt, self.stop), "本人确认后再发送。")
                self.assertFalse(list((self.data / "runs").iterdir()))

    @unittest.skipIf(os.name == "nt", "Synthetic shebang executables run on POSIX only")
    def test_errors_never_return_diagnostics_or_thoughts(self):
        self.fake("codex")
        for reason, hint in (("broken", "登录"), ("secret-reply", "拦截"), ("incomplete", "完整答复"),
                             ("large", "输出过长")):
            with self.subTest(reason=reason), self.assertRaisesRegex(RuntimeError, hint) as ctx:
                self.m.run("codex", self.prompt + reason, self.stop)
            self.assertNotIn("PRIVATE-DIAGNOSTIC", str(ctx.exception))
            self.assertNotIn("FAKE_TEST_VALUE", str(ctx.exception))
            self.assertNotIn(str(self.home), str(ctx.exception))
            self.assertFalse(list((self.data / "runs").iterdir()))

    @unittest.skipIf(os.name == "nt", "Synthetic shebang executables run on POSIX only")
    def test_timeout_even_when_child_ignores_stdin(self):
        self.fake("codex", "import time;time.sleep(30)")
        started = time.monotonic()
        with self.assertRaisesRegex(RuntimeError, "超时"):
            self.m.run("codex", "文"*20000, self.stop, timeout=.2)
        self.assertLess(time.monotonic()-started, 4)

    @unittest.skipIf(os.name == "nt", "Synthetic shebang executables run on POSIX only")
    def test_termination_kills_only_own_tree_and_cleans_file(self):
        self.fake("grokbuild")
        def stop_when_ready():
            for _ in range(200):
                if (self.home / "ready").exists():
                    break
                time.sleep(.01)
            self.stop.set()
        timer = threading.Thread(target=stop_when_ready)
        timer.start()
        with self.assertRaisesRegex(RuntimeError, "停止"):
            self.m.run("grokbuild", "never-finish", self.stop, timeout=5)
        timer.join()
        self.assertTrue((self.home / "ready").exists())
        self.assertFalse(list((self.data / "runs").iterdir()))
        time.sleep(1.65)
        self.assertFalse((self.home / "orphan").exists())


if __name__ == "__main__":
    unittest.main()
