"""Channel collaboration policy through the UI backend and isolated stdio MCP processes."""
import base64
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
import catalog
import desk
import duty
from connections import Manager
from providers import Providers
from test_mcp import Wire


OFFICER = "公文编辑"
DOCS = "示例文档"
MAIL = "示例邮箱"
PRIVATE = "private-metadata-should-be-dropped"


class Collaboration(unittest.TestCase):
    def setUp(self):
        tmp = ROOT.parent / "tmp"
        tmp.mkdir(exist_ok=True)
        temp = tempfile.TemporaryDirectory(dir=tmp, prefix="模拟 协作目录-")
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.data = self.home / "data"
        self.manager = Manager(self.home, self.home / "local", self.home / "roaming", self.data,
                               self.home / "program", native=False)
        self.wires = []
        self.pool = ThreadPoolExecutor(max_workers=4)
        self.ws = self.create()
        self.addCleanup(self.shutdown)

    def create(self):
        ws = desk.Workspace(self.data, self.manager, apps=lambda: set(),
                            launch=lambda *_: self.fail("native launch in isolated test"),
                            provider_factory=Providers)
        ws.refresh()
        return ws

    def shutdown(self):
        self.ws.studio.close()
        self.pool.shutdown(wait=True)
        for peer in self.wires:
            peer.close()

    def wire(self, actor="workbuddy"):
        peer = Wire(self.data, actor)
        self.wires.append(peer)
        peer.start()
        return peer

    def state(self, rid="local"):
        return self.ws.state(rid)["collaboration"]

    def action(self, op, room_id="local", **props):
        return self.ws.api("collab", dict(op=op, room_id=room_id, **props))

    def toggle(self, field, value, rid="local"):
        return self.action("set", room_id=rid, field=field, value=value)

    def card(self, name, kind=None):
        hits = [item for item in self.state()["cards"]
                if item["name"] == name and (not kind or item["kind"] == kind)]
        self.assertEqual(len(hits), 1, hits)
        return hits[0]

    def add(self, kind, name, **props):
        self.action("add", entry=dict(kind=kind, name=name, **props))
        return self.card(name, kind)["id"]

    def send(self, text="拟一个活动方案", request_id="task", **opts):
        packet = dict(mode="direct", target="workbuddy", text=text, request_id=request_id)
        packet.update(opts)
        return self.ws.api("send", packet)

    def wait(self, expected="done"):
        worker = self.ws.studio.worker
        if worker:
            worker.join(5)
            self.assertFalse(worker.is_alive(), "worker did not finish")
        result = self.ws.state()
        self.assertEqual(result["jobs"][-1]["status"], expected, result["jobs"])
        return result

    def standby(self, client, seconds=4, **props):
        future = self.pool.submit(client.tool, "standby", seconds=seconds, **props)
        want = {("connector", n) for n in duty.names(props.get("connectors", ""))}
        want.update((k, props[k]) for k in ("team", "expert") if props.get(k))
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            if future.done():
                self.fail(f"standby ended before announcement: {future.result()}")
            with self.ws.room._db() as db:
                if any(want <= {(item["kind"], item["name"]) for item in offer["cards"]}
                       for offer in duty.offers(db, "workbuddy")):
                    return future
            time.sleep(0.02)
        self.fail("standby did not announce its capabilities")

    def task(self, future):
        result = future.result(timeout=6)
        self.assertEqual(result.get("state"), "task", result)
        return result

    def test_channel_preferences_global_flags_and_restart(self):
        initial = self.state()
        self.assertTrue(initial["keep"] and initial["match"])
        self.assertFalse(initial["auto_open"])
        self.assertFalse(initial["native_only"] or initial["duplex"])
        rid = self.ws.api("room", dict(action="new", name="新频道"))["room_id"]
        self.toggle("auto_open", True)
        self.assertTrue(self.state()["auto_open"])
        self.toggle("keep", False)
        self.assertFalse(self.state()["auto_open"])
        with self.assertRaises(ValueError):
            self.toggle("auto_open", True)
        self.toggle("native_only", True)
        self.toggle("duplex", True, rid)
        self.toggle("match", False)
        self.ws.studio.close()
        self.ws = self.create()
        local, other = self.state(), self.state(rid)
        self.assertTrue(local["native_only"] and other["keep"])
        self.assertFalse(other["auto_open"])
        self.assertFalse(local["keep"] or other["native_only"])
        for record in (local, other):
            self.assertTrue(record["duplex"])
            self.assertFalse(record["match"])
        self.toggle("duplex", False)
        self.assertFalse(self.state(rid)["duplex"])
        for key, value in (("duplex", 1), ("match", "1"), ("unknown", True), ("keep", None)):
            with self.assertRaises(ValueError):
                self.toggle(key, value)
        with self.assertRaises(ValueError):
            self.toggle("duplex", True, "missing-room")

    def test_directory_cannot_self_grant_duplicate_or_masquerade_as_live(self):
        expert = self.add("expert", OFFICER, description="公文写作")
        cid = self.add("connector", DOCS, allowed=True, live=True, id=PRIVATE,
                       source=PRIVATE, command=PRIVATE, token=PRIVATE)
        item = self.card(DOCS)
        self.assertFalse(item["allowed"] or item["live"])
        self.assertNotIn(PRIVATE, str(self.state()))
        for key, value in ((expert, True), (cid, 1), ("unknown", True)):
            with self.assertRaises(ValueError):
                self.action("allow", id=key, value=value)
        self.action("allow", id=cid, value=True)
        self.assertEqual(self.add("connector", DOCS, description="更新说明"), cid)
        self.assertTrue(self.card(DOCS)["allowed"])
        self.assertEqual(len(self.state()["cards"]), 2)
        self.action("remove", id=cid)
        self.assertEqual(self.add("connector", DOCS), cid)
        self.assertFalse(self.card(DOCS)["allowed"])
        self.action("remove", id=expert)
        with self.assertRaises(ValueError):
            self.send(expert_id=expert)
        self.assertFalse(self.ws.state()["jobs"])

    def test_import_and_scan_only_on_enabled_nonpreview_profile(self):
        raw = json.dumps(dict(expertType="team", name="demo", displayName={"zh": "材料组"},
                              defaultInitPrompt=PRIVATE, dependencies={"connectors": [DOCS]})).encode()
        encoded = base64.b64encode(raw).decode()
        provider = self.ws.providers
        with mock.patch.object(catalog, "discover") as scan, mock.patch.object(catalog, "parse_package") as parse:
            for enabled, preview in ((False, False), (True, True)):
                with mock.patch.object(provider, "enabled", enabled), mock.patch.object(provider, "preview", preview):
                    for op in ("scan", "import"):
                        with self.assertRaises(ValueError):
                            self.action(op, data=encoded)
            scan.assert_not_called()
            parse.assert_not_called()
        cached = self.home / ".codebuddy/plugins/cache/mock/demo/1.0.0/.codebuddy-plugin/plugin.json"
        cached.parent.mkdir(parents=True)
        cached.write_bytes(raw)
        with mock.patch.object(provider, "enabled", True), mock.patch.object(provider, "_detect"):
            self.action("import", data=encoded)
            self.action("scan")
            self.action("import", data=encoded)
            with self.assertRaises(ValueError):
                self.action("import", data="*** malformed ***")
        cards = self.state()["cards"]
        self.assertEqual(len(cards), 1)
        self.assertEqual(cards[0]["name"], "材料组")
        self.assertEqual(cards[0]["kind"], "team")
        self.assertEqual(cards[0]["source"], "专家清单")
        self.assertEqual(cards[0]["connectors"], [DOCS])
        self.assertFalse(cards[0]["live"] or cards[0]["allowed"])
        self.assertNotIn(PRIVATE, str(cards))

    def test_mcp_directory_search_requires_duplex_and_connector_grants(self):
        peer = self.wire("codex")
        self.add("expert", OFFICER, tags=["材料整理"])
        cid = self.add("connector", DOCS)
        self.assertFalse(peer.tool("search", query="材料整理")["ok"])
        self.toggle("duplex", True)
        result = peer.tool("search", query="材料整理", limit=1)
        self.assertTrue(result["ok"], result)
        self.assertEqual([item["name"] for item in result["cards"]], [OFFICER])
        self.assertFalse(peer.tool("search", query=DOCS)["cards"])
        self.action("allow", id=cid, value=True)
        self.assertEqual(peer.tool("search", query=DOCS)["cards"][0]["id"], cid)
        for params in (dict(query="x" * 501), dict(query="检索", limit=13), dict(query="", limit=0)):
            self.assertFalse(peer.tool("search", **params)["ok"])
        self.action("allow", id=cid, value=False)
        self.assertFalse(peer.tool("search", query=DOCS)["cards"])
        self.toggle("duplex", False)
        self.assertFalse(peer.tool("search", query=OFFICER)["ok"])

    def test_invalid_or_unauthorized_selections_create_no_job(self):
        eid = self.add("expert", OFFICER)
        cid = self.add("connector", DOCS)
        for props in ({"expert_id": cid}, {"expert_id": False}, {"connector_ids": "not-list"},
                      {"connector_ids": [cid]}, {"connector_ids": [eid]}, {"connector_ids": [cid, cid]},
                      {"connector_ids": [None]}, {"connector_ids": ["a", "b", "c", "d"]},
                      {"expert_id": eid, "target": "codex"}):
            with self.subTest(props=props), self.assertRaises(ValueError):
                self.send(**props)
        self.assertFalse(self.ws.state()["messages"])
        self.assertFalse(self.ws.state()["jobs"])

    def test_expert_and_connector_receipt_only_from_the_correct_session(self):
        valid, wrong, codex = self.wire(), self.wire(), self.wire("codex")
        self.assertFalse(codex.tool("standby", seconds=1, expert=OFFICER)["ok"])
        self.assertFalse(wrong.tool("standby", seconds=1, expert=OFFICER, team="其他专家团")["ok"])
        good = self.standby(valid, expert=OFFICER, connectors=DOCS + "," + MAIL)
        incorrect = self.standby(wrong, seconds=2, expert="另一位专家", connectors=DOCS)
        expert = self.card(OFFICER)
        self.assertTrue(expert["live"])
        docs = self.card(DOCS)
        self.assertTrue(docs["live"])
        self.assertFalse(docs["allowed"])
        payload = dict(expert_id=expert["id"], connector_ids=[docs["id"]])
        with self.assertRaises(ValueError):
            self.send(**payload)
        self.action("allow", id=docs["id"], value=True)
        job = self.send(**payload)
        duplicate = self.send(**payload)
        self.assertEqual(duplicate["job_id"], job["job_id"])
        self.assertTrue(duplicate["deduplicated"])
        with self.assertRaises(ValueError):
            self.send(expert_id=expert["id"], connector_ids=[])
        task = self.task(good)
        self.assertEqual(task["expert"], OFFICER)
        self.assertEqual(task["read_only"], [DOCS])
        ticket = task["ticket"]
        self.assertEqual(incorrect.result(timeout=4).get("state"), "waiting")
        for intruder in (wrong, codex):
            self.assertFalse(intruder.tool("deliver", ticket=ticket, result="冒领", used_connectors=DOCS)["ok"])
        self.assertFalse(valid.tool("deliver", ticket=ticket, result="越权", used_connectors=MAIL)["ok"])
        self.assertTrue(valid.tool("deliver", ticket=ticket, result="已核对示例内容", used_connectors=DOCS)["ok"])
        state = self.wait()
        self.assertEqual([m["text"] for m in state["messages"]], ["拟一个活动方案", "已核对示例内容"])
        self.assertEqual(len(state["jobs"]), 1)
        report = state["collaboration"]["recent"][0]
        self.assertEqual(report["actor"], "workbuddy")
        self.assertEqual(report["expert"], OFFICER)
        self.assertEqual(report["connectors"], [DOCS])
        self.assertIn("自报已用 " + DOCS, report["detail"])
        self.assertNotIn("未确认使用", report["detail"])
        self.assertFalse(state["collaboration"]["threads"]["workbuddy"]["can_open"])
        self.assertFalse(valid.tool("deliver", ticket=ticket, result="迟到的更改")["ok"])

    def test_matching_expert_is_a_reference_not_a_connector_grant(self):
        self.add("expert", OFFICER, tags=["年终总结"], connectors=[DOCS], description="梳理年度工作")
        cid = self.add("connector", DOCS)
        self.action("allow", id=cid, value=True)
        peer = self.wire()
        pending = self.standby(peer, connectors=DOCS)
        self.send(text="帮我写一份年终总结")
        task = self.task(pending)
        self.assertIn(OFFICER, task["text"])
        self.assertFalse(task["expert"])
        self.assertEqual(task["read_only"], [])
        self.assertTrue(peer.tool("deliver", ticket=task["ticket"], result="总结草稿")["ok"])
        report = self.wait()["collaboration"]["recent"][0]
        self.assertEqual(report["connectors"], [])
        self.assertIn("未召唤", report["detail"])

    def test_connector_matching_respects_user_intent_and_switch(self):
        cid = self.add("connector", DOCS)
        self.action("allow", id=cid, value=True)
        peer = self.wire()
        for index, (match, text, expected) in enumerate([
                (True, "从示例文档查找活动日程", [DOCS]),
                (True, "不要用示例文档，直接写提纲", []),
                (False, "从示例文档查找活动日程", [])]):
            self.toggle("match", match)
            future = self.standby(peer, connectors=DOCS)
            self.send(text=text, request_id=f"auto-{index}")
            task = self.task(future)
            self.assertEqual(task["read_only"], expected)
            self.assertTrue(peer.tool("deliver", ticket=task["ticket"], result="本次没有使用连接器")["ok"])
            report = self.wait()["collaboration"]["recent"][0]
            self.assertEqual(report["connectors"], expected)
            self.assertNotIn("自报已用", report["detail"])
            if expected:
                self.assertIn("未确认使用 " + DOCS, report["detail"])
            else:
                self.assertNotIn("未确认使用", report["detail"])

    def test_granted_connector_still_requires_a_matching_live_offer(self):
        cid = self.add("connector", DOCS)
        self.action("allow", id=cid, value=True)
        peer = self.wire()
        waiting = self.standby(peer, seconds=1, connectors=MAIL)
        self.send(connector_ids=[cid])
        result = self.wait("failed")
        self.assertEqual(waiting.result(timeout=3).get("state"), "waiting")
        self.assertEqual(len(result["messages"]), 1)
        self.assertFalse(result["collaboration"]["recent"])

    def test_same_name_team_and_expert_are_not_interchangeable(self):
        team, other = self.wire(), self.wire()
        selected = self.standby(team, team=OFFICER)
        ignored = self.standby(other, expert=OFFICER, seconds=1)
        team_id = self.card(OFFICER, "team")["id"]
        self.assertNotEqual(team_id, self.card(OFFICER, "expert")["id"])
        self.send(expert_id=team_id)
        task = self.task(selected)
        self.assertEqual(task["expert"], OFFICER)
        self.assertTrue(team.tool("deliver", ticket=task["ticket"], result="专家团共同起草")["ok"])
        self.assertEqual(ignored.result(timeout=3).get("state"), "waiting")
        self.assertEqual(self.wait()["messages"][-1]["text"], "专家团共同起草")

    def test_native_only_prevents_workbuddy_cli_fallback(self):
        provider = self.ws.providers
        with mock.patch.object(provider, "select", return_value={"workbuddy": ("wbcode", "模拟命令行")}), \
             mock.patch.object(provider, "call", return_value="模拟普通命令行答复") as run:
            self.toggle("native_only", True)
            self.send(request_id="strict")
            state = self.wait("failed")
            self.assertIn("原生", state["jobs"][-1]["detail"])
            run.assert_not_called()
            self.toggle("native_only", False)
            self.send(request_id="normal")
            state = self.wait()
            self.assertEqual(state["messages"][-1]["text"], "模拟普通命令行答复")
            run.assert_called_once()

    def test_revoking_an_active_grant_stops_result_and_rejects_late_delivery(self):
        peer = self.wire()
        waiting = self.standby(peer, connectors=DOCS)
        cid = self.card(DOCS)["id"]
        self.action("allow", id=cid, value=True)
        self.send(connector_ids=[cid])
        task = self.task(waiting)
        for action in (lambda: self.toggle("keep", False),
                       lambda: self.action("reset", actor="workbuddy")):
            with self.assertRaises(ValueError):
                action()
        self.action("allow", id=cid, value=False)
        result = self.wait("cancelled")
        self.assertFalse(self.card(DOCS)["allowed"])
        self.assertFalse(peer.tool("deliver", ticket=task["ticket"], result="迟到", used_connectors=DOCS)["ok"])
        self.assertEqual(len(result["messages"]), 1)
        self.assertFalse(result["collaboration"]["recent"])


if __name__ == "__main__":
    unittest.main()
