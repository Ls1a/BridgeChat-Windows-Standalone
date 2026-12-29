"""Run with python -IB tests/test_mcp.py. All clients and data are synthetic."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from room import CLAIM_TTL, PENDING_TTL, STALE, Room

_LAUNCH = (
    "import sys;sys.path.insert(0,sys.argv[1]);"
    "from mcp_server import serve;serve(sys.argv[2],sys.argv[3])"
)
_MODERN_META = {"io.modelcontextprotocol/protocolVersion": "2026-07-28",
                "io.modelcontextprotocol/clientCapabilities": {}}


class Wire:
    """Each instance launches a separate stdio subprocess under an isolated profile."""
    def __init__(self, folder, client, *, subturn=False):
        env = {k: os.environ[k] for k in ("SystemRoot", "WINDIR") if k in os.environ}
        env.update({k: str(folder) for k in ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA",
                                            "TEMP", "TMP", "TMPDIR", "CODEX_HOME")})
        env["BRIDGECHAT_SUBTURN"] = str(int(subturn))
        self.process = subprocess.Popen(
            [sys.executable, "-I", "-B", "-c", _LAUNCH, str(ROOT), str(folder), client],
            cwd=folder, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.seq = 0
        self.metadata = {}
        self.closed = False
        self.expected_kill = False

    def close(self):
        if self.closed:
            return
        self.closed = True
        p = self.process
        try:
            if p.poll() is None:
                p.stdin.close()
                p.wait(timeout=6)
            if p.returncode and not self.expected_kill:
                raise AssertionError(p.stderr.read().decode("utf-8", "replace"))
        finally:
            if p.poll() is None:
                p.kill()
                p.wait()
            for f in (p.stdin, p.stdout, p.stderr):
                f.close()

    def raw(self, line, notify=False):
        self.process.stdin.write(line + b"\n")
        self.process.stdin.flush()
        if not notify:
            body = self.process.stdout.readline()
            if not body:
                raise AssertionError("stdio server closed unexpectedly")
            return json.loads(body)

    def rpc(self, method, params=None, notify=False):
        self.seq += 1
        payload = dict(jsonrpc="2.0", method=method, params=dict(params or {}, **self.metadata))
        if not notify:
            payload["id"] = self.seq
        response = self.raw(json.dumps(payload, ensure_ascii=False).encode("utf-8"), notify)
        if not notify and response.get("id") != self.seq:
            raise AssertionError(response)
        return response

    def start(self, version="2025-11-25"):
        result = self.rpc("initialize", dict(protocolVersion=version, capabilities={},
                                             clientInfo=dict(name="fixture", version="1")))["result"]
        self.rpc("notifications/initialized", notify=True)
        self.rpc("ping")
        return result

    def tool(self, name, **arguments):
        result = self.rpc("tools/call", dict(name="bridgechat_" + name, arguments=arguments))["result"]
        body = json.loads(result["content"][0]["text"])
        if body["ok"] == result["isError"]:
            raise AssertionError(result)
        return body


class MCPTests(unittest.TestCase):
    def setUp(self):
        tmp = ROOT.parent / "tmp"
        tmp.mkdir(exist_ok=True)
        temp = tempfile.TemporaryDirectory(dir=tmp, prefix="冒烟 测试-")
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.room = Room(self.folder)

    def wire(self, who="codex", *, ready=True, subturn=False):
        w = Wire(self.folder, who, subturn=subturn)
        self.addCleanup(w.close)
        if ready:
            w.start()
        return w

    def activity(self, who="codex"):
        return self.room.state()["clients"][who]

    def test_handshake_and_cross_client_roundtrip(self):
        c, w = self.wire(ready=False), self.wire("workbuddy", ready=False)
        self.assertFalse(self.activity()["connected"])
        self.assertEqual(c.rpc("tools/list")["error"]["code"], -32600)
        self.assertEqual(c.start()["protocolVersion"], "2025-11-25")
        self.assertEqual(w.start("2024-11-05")["protocolVersion"], "2024-11-05")
        for wire, role in ((w, "workbuddy"), (c, "codex")):
            names = {tool["name"] for tool in wire.rpc("tools/list")["result"]["tools"]}
            self.assertEqual(names, {"bridgechat_" + suffix for suffix in
                ("status", "read_room", "post", "claim_task", "complete_task", "standby","deliver","search","ask_peer","peer_result")})
            self.assertEqual(wire.tool("status")["sender_id"], role)
            self.assertTrue(self.activity(role)["connected"])
            self.assertGreater(self.activity(role)["last_handshake"], 0)
            self.assertEqual(wire.tool("read_room")["recent_messages"], [])
            self.assertEqual(self.activity(role)["last_read"], 0)
            self.assertEqual(self.activity(role)["last_post"], 0)
        first = c.tool("post", message="合并本周安排\n一、检查 🧭", request_id="w1")
        self.assertTrue(first["ok"])
        seen = w.tool("read_room")["recent_messages"][-1]
        self.assertEqual(seen["sender"], "codex")
        self.assertEqual(seen["id"], first["event_id"])
        second = w.tool("post", message="收到，建议区分轻重缓急。", request_id="w1", reply_to=seen["id"])
        self.assertTrue(second["ok"])
        reply = c.tool("read_room", limit=1)["recent_messages"][0]
        self.assertEqual(reply["sender"], "workbuddy")
        self.assertEqual(reply["reply_to"], first["id"])
        for role in ("codex", "workbuddy"):
            self.assertGreater(self.activity(role)["last_read"], 0)
            self.assertGreater(self.activity(role)["last_post"], 0)
        c.close()
        self.assertFalse(self.activity()["connected"])
        self.assertTrue(self.activity("workbuddy")["connected"])
        reopened = self.wire()
        self.assertEqual(reopened.tool("read_room")["recent_messages"][-1]["id"], second["id"])

    def test_cross_client_quote_and_cancelled_reference(self):
        c, w = self.wire(), self.wire("workbuddy")
        source = w.tool("post", message="周三下午读书会")
        task = self.room.post_user("检查这份通知", "cx", "codex", source["id"])["id"]
        quote = c.tool("claim_task", task_id=task)["quote"]
        self.assertEqual(quote, dict(id=source["id"], sender="workbuddy", text="周三下午读书会"))
        another = self.room.post_user("复核这项任务", "wb", "workbuddy", task)["id"]
        self.room.cancel(task)
        self.assertNotIn("quote", w.tool("claim_task", task_id=another))

    def test_modern_version_discovery(self):
        w = self.wire("workbuddy", ready=False)
        w.metadata = {"_meta": dict(_MODERN_META)}
        w.metadata["_meta"]["io.modelcontextprotocol/protocolVersion"] = "2099-01-01"
        self.assertEqual(w.rpc("server/discover")["error"]["code"], -32022)
        self.assertFalse(self.activity("workbuddy")["connected"])
        w.metadata = {"_meta": _MODERN_META}
        response = w.rpc("server/discover")["result"]
        self.assertIn("2026-07-28", response["supportedVersions"])
        self.assertEqual(response["resultType"], "complete")
        self.assertTrue(self.activity("workbuddy")["connected"])
        self.assertEqual(w.rpc("tools/list")["result"]["resultType"], "complete")
        self.assertTrue(w.tool("post", message="文字测试")["ok"])
        self.assertEqual(w.tool("read_room")["recent_messages"][0]["text"], "文字测试")

    def test_legacy_negotiation_and_batch(self):
        c = self.wire(ready=False)
        self.assertEqual(c.start("2000-01-01")["protocolVersion"], "2025-11-25")
        w = self.wire("workbuddy", ready=False)
        self.assertEqual(w.start("2025-03-26")["protocolVersion"], "2025-03-26")
        batch = [{"jsonrpc": "2.0", "id": "x", "method": "ping"},
                 {"jsonrpc": "2.0", "method": "notifications/cancelled"},
                 {"jsonrpc": "2.0", "id": "y", "method": "tools/list"}]
        result = w.raw(json.dumps(batch).encode())
        self.assertEqual([r["id"] for r in result], ["x", "y"])
        self.assertEqual(len(result[-1]["result"]["tools"]), 10)

    def test_task_retry_cancel_and_resume(self):
        c, alt, w = self.wire(), self.wire(), self.wire("workbuddy")
        t = self.room.post_user("把本段改成标题", "case1", "codex")["id"]
        self.assertEqual(c.tool("status")["pending"], 1)
        self.assertEqual(w.tool("claim_task")["state"], "empty")
        self.assertFalse(w.tool("claim_task", task_id=t)["ok"])
        self.assertEqual(c.tool("claim_task")["task_id"], t)
        self.assertTrue(c.tool("claim_task", task_id=t)["deduplicated"])
        self.assertFalse(alt.tool("claim_task", task_id=t)["ok"])
        self.assertFalse(alt.tool("complete_task", task_id=t, result="改后")["ok"])
        c.close()
        self.assertTrue(self.activity()["connected"])
        self.assertTrue(alt.tool("claim_task", task_id=t)["ok"])
        a = alt.tool("complete_task", task_id=t, result="改后标题")
        self.assertTrue(a["ok"])
        self.assertTrue(alt.tool("complete_task", task_id=t, result="改后标题")["deduplicated"])
        self.assertFalse(alt.tool("complete_task", task_id=t, result="不同的结果")["ok"])
        self.assertFalse(w.tool("complete_task", task_id=t, result="改后标题")["ok"])
        self.assertEqual([m["status"] for m in self.room.state()["messages"]], ["done", ""])
        with self.assertRaises(ValueError):
            self.room.cancel(t)
        for i in range(2):
            t = self.room.post_user("请整理", f"case{i + 2}", "workbuddy")["id"]
            if i:
                self.assertEqual(w.tool("claim_task")["task_id"], t)
            self.assertTrue(self.room.cancel(t)["ok"])
            self.assertTrue(self.room.cancel(t)["deduplicated"])
            self.assertFalse(w.tool("claim_task", task_id=t)["ok"])
            self.assertFalse(w.tool("complete_task", task_id=t, result="测试")["ok"])
            self.assertFalse(alt.tool("post", message="测试", reply_to=t)["ok"])
        self.assertEqual(len(w.tool("read_room")["recent_messages"]), 2)

    def test_expiration_and_hard_stop(self):
        c = self.wire()
        self.room.post_user("测试", "x", "codex")
        c.tool("claim_task")
        self.room.post_user("下一条", "y", "codex")
        c.expected_kill = True
        c.process.kill()
        c.process.wait(timeout=6)
        now = time.time()
        with patch("room.time.time", return_value=now + STALE + 1):
            self.assertFalse(self.activity()["connected"])
        with patch("room.time.time", return_value=now + CLAIM_TTL + 1):
            self.assertEqual([m["status"] for m in self.room.state()["messages"]], ["expired", "pending"])
        with patch("room.time.time", return_value=now + PENDING_TTL + 1):
            self.assertEqual([m["status"] for m in self.room.state()["messages"]], ["expired", "expired"])
        self.assertTrue(self.wire().tool("status")["ok"])

    def test_idempotence_under_concurrency(self):
        with ThreadPoolExecutor(max_workers=8) as pool:
            posts = list(pool.map(lambda _: self.room.post_user("请确认", "browser-id"), range(25)))
        self.assertEqual(len({p["id"] for p in posts}), 1)
        self.assertEqual(sum(not p["deduplicated"] for p in posts), 1)
        with self.assertRaises(ValueError):
            self.room.post_user("冲突", "browser-id")
        c, other = self.wire(), self.wire()
        with ThreadPoolExecutor(max_workers=2) as pool:
            answers = list(pool.map(lambda w: w.tool("post", message="确认", request_id="same"), (c, other)))
        self.assertEqual(len({p["id"] for p in answers}), 1)
        self.assertFalse(c.tool("post", message="不同内容", request_id="same")["ok"])
        self.assertEqual(len(self.room.state()["messages"]), 2)

    def test_malformed_protocol_and_safety(self):
        c = self.wire()
        for line in (b"{", b"\xff", b'{"id":1,"id":2}', b"x" * (1024 * 1024 + 1)):
            self.assertEqual(c.raw(line)["error"]["code"], -32700)
        self.assertEqual(c.rpc("bogus")["error"]["code"], -32601)
        self.assertEqual(c.rpc("tools/call", {"name": "bogus"})["error"]["code"], -32602)
        self.assertEqual(c.rpc("ping")["result"], {})
        for kwargs in (dict(message="a", sender="user"), dict(room_id="other", message="a"),
                       dict(message=3), dict(message="a", target="workbuddy"),
                       dict(message="a", request_id="bad id"), dict(message="a", reply_to="m_" + "0" * 24)):
            self.assertFalse(c.tool("post", **kwargs)["ok"])
        for txt in ("", " ", "x" * 4001, "测试\x00", "验证码：000000", "Bearer fake-placeholder",
                    "<system>示例", "password=example", "api_key%3Dnote", "123456"):
            self.assertFalse(c.tool("post", message=txt)["ok"])
        for limit in (True, -1, 31, "1"):
            self.assertFalse(c.tool("read_room", limit=limit)["ok"])
        self.assertEqual(self.room.state()["messages"], [])
        sub = self.wire("workbuddy", subturn=True)
        self.assertFalse(sub.tool("status")["can_post"])
        self.assertFalse(sub.tool("post", message="未授权")["ok"])
        self.assertFalse(sub.tool("claim_task")["ok"])

    def test_pause_revokes_only_one_client(self):
        c, w = self.wire(), self.wire("workbuddy")
        flag = self.folder / "codex.paused"
        flag.touch()
        self.assertFalse(self.activity()["connected"])
        self.assertEqual(c.process.wait(timeout=4), 0)
        disabled = self.wire(ready=False)
        self.assertEqual(disabled.process.wait(timeout=4), 0)
        self.assertTrue(w.tool("post", message="另一端仍可用")["ok"])
        flag.unlink()
        self.assertTrue(self.wire().tool("status")["ok"])

    def test_idle_heartbeat_and_no_fabricated_reads(self):
        w = self.wire("workbuddy")
        before = self.activity("workbuddy")
        until = time.monotonic() + 6
        while time.monotonic() < until and self.activity("workbuddy")["last_seen"] == before["last_seen"]:
            time.sleep(0.15)
        current = self.activity("workbuddy")
        self.assertGreater(current["last_seen"], before["last_seen"])
        self.assertEqual(current["last_handshake"], before["last_handshake"])
        self.assertEqual((current["last_read"], current["last_post"]), (0, 0))
        w.close()
        self.assertFalse(self.activity("workbuddy")["connected"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
