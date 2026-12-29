"""Mock-only tests of the explicit Codex login check."""
import contextlib
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import cli_agents as c


class CodexLoginTests(unittest.TestCase):
    def setUp(self):
        temp = ROOT.parent / "tmp"
        temp.mkdir(exist_ok=True)
        fixture = tempfile.TemporaryDirectory(dir=temp,prefix="mock-codex-status-")
        self.addCleanup(fixture.cleanup)
        home = Path(fixture.name) / "模拟 A & B"
        self.data = home / "data"
        self.cli = c.CliAgents(home,home/"Local",home/"Roaming",self.data,native=False)
        self.exe = self.cli.tools / "codex/bin/codex.exe"
        self.exe.parent.mkdir(parents=True)
        self.exe.write_bytes(b"inert synthetic fixture")
        self.stop = threading.Event()
        env = patch.dict(os.environ,{"BRIDGECHAT_SUBTURN":"0","OPENAI_API_KEY":"placeholder"})
        env.start()
        self.addCleanup(env.stop)
        blocked = patch.object(subprocess,"Popen",side_effect=AssertionError("no actual processes"))
        blocked.start()
        self.addCleanup(blocked.stop)
        run = patch.object(c,"_execute")
        self.execute = run.start()
        self.addCleanup(run.stop)

    def test_explicit_only_and_private_empty_stdin(self):
        self.assertTrue(self.cli.inspect("codex")["available"])
        self.execute.assert_not_called()
        def mock(command,folder,env,payload,cancel,timeout):
            self.assertEqual(command,[str(self.exe),"login","status"])
            self.assertEqual(Path(folder).parent,self.data/"runs")
            self.assertTrue(Path(folder).is_dir())
            self.assertEqual(payload,b"")
            self.assertIs(cancel,self.stop)
            self.assertEqual(timeout,6)
            self.assertNotIn("OPENAI_API_KEY",env)
            self.assertEqual(env["BRIDGECHAT_SUBTURN"],"1")
            return 0,b"synthetic-private",b"API key configured - synthetic-secret"
        self.execute.side_effect = mock
        output = io.StringIO()
        with contextlib.redirect_stderr(output), contextlib.redirect_stdout(output):
            self.assertIs(self.cli.login_status(self.stop),True)
        self.assertEqual(output.getvalue(),"")
        self.assertEqual(list((self.data/"runs").iterdir()),[])
        self.execute.assert_called_once()

    def test_only_explicit_no_credentials_is_false(self):
        for code,out,err,expected in (
            (1,b"",b"Not logged in\r\n",False),
            (1,b"Not logged in\n",b"",False),
            (1,b"",b"Error checking login status: Not logged in",None),
            (1,b"",b"",None),
            (2,b"",b"Not logged in",None),
            (0,b"",b"Logged in using ChatGPT",True)):
            with self.subTest(code=code,err=err):
                self.execute.return_value = (code,out,err)
                self.assertIs(self.cli.login_status(self.stop),expected)

    def test_exceptions_missing_executable_and_cancellation_are_unknown(self):
        for err in (RuntimeError("timeout"),OSError("inaccessible"),subprocess.TimeoutExpired("mock",6)):
            self.execute.side_effect = err
            self.assertIsNone(self.cli.login_status(self.stop))
        def late(*args):
            self.stop.set()
            return 0,b"",b""
        self.execute.side_effect = late
        self.assertIsNone(self.cli.login_status(self.stop))
        self.execute.reset_mock()
        self.assertIsNone(self.cli.login_status(self.stop))
        self.stop.clear()
        self.exe.unlink()
        self.assertIsNone(self.cli.login_status(self.stop))
        self.execute.assert_not_called()


if __name__ == "__main__":
    unittest.main()
