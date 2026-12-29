"""One-hop, opt-in requests between the two local MCP clients.

Queue insertion and request ownership share the room's write transaction.
Only the workspace runs jobs. Polling releases the database between reads.
"""
import hashlib
import json
import os
import re
import secrets
import time

from room import CLIENTS, _text, paused

DDL = """
CREATE TABLE IF NOT EXISTS peer_runtime(singleton INTEGER PRIMARY KEY CHECK(singleton=1), beat REAL NOT NULL);
CREATE TABLE IF NOT EXISTS peer_requests(
    id TEXT PRIMARY KEY, client TEXT NOT NULL, job_id TEXT NOT NULL UNIQUE,
    request_id TEXT NOT NULL, fingerprint TEXT NOT NULL, created REAL NOT NULL,
    UNIQUE(client,request_id)
);
CREATE INDEX IF NOT EXISTS peer_rate ON peer_requests(client,created);
"""
_OTHER = {"codex": "workbuddy", "workbuddy": "codex"}
_LABEL = re.compile(r"e_[0-9a-f]{24}")
_NOT_FOUND = "未找到此客户端的互调请求。"
_DETAILS = {
    "queued": "已排队，等待对方处理。",
    "running": "对方正在处理。",
    "cancelled": "互调已取消。",
    "failed": "互调未完成，请在 BridgeChat 查看任务状态。",
}


def heartbeat(db, alive=True):
    if alive:
        db.execute("INSERT INTO peer_runtime VALUES(1,?) ON CONFLICT(singleton) "
                   "DO UPDATE SET beat=excluded.beat", (time.time(),))
    else:
        db.execute("DELETE FROM peer_runtime WHERE singleton=1")


def _fields(client, args):
    if set(args) - {"message", "request_id", "expert_id", "connector_ids"}:
        raise ValueError("互调只接受文字、请求编号及允许的助手和连接器编号。")
    text = _text(args.get("message"))
    request_id = args.get("request_id")
    if type(request_id) is not str or not re.fullmatch(r"[a-zA-Z0-9_.-]{1,96}", request_id):
        raise ValueError("请求编号限 1 至 96 个英文字母、数字、点、横线或下划线。")
    expert = args.get("expert_id", "")
    raw = args.get("connector_ids", "")
    if type(expert) is not str or type(raw) is not str or len(raw) > 128:
        raise ValueError("请核对专家与连接器编号。")
    if client != "codex" and (expert or raw):
        raise ValueError("仅向 WorkBuddy 请求时可以选择专家和连接器。")
    connectors = [s.strip(" ") for s in raw.split(",")] if raw else []
    if ((expert and not _LABEL.fullmatch(expert)) or len(connectors) > 3
            or len(set(connectors)) != len(connectors) or any(not _LABEL.fullmatch(c) for c in connectors)):
        raise ValueError("请使用有效的专家编号，连接器最多选三个，以英文逗号分隔且不可重复。")
    fingerprint = hashlib.sha256(json.dumps([text, expert, connectors]).encode()).hexdigest()
    return request_id, fingerprint, text, expert, connectors


def _status(db, client, ident):
    row = db.execute("SELECT job_id FROM peer_requests WHERE id=? AND client=?", (ident, client)).fetchone()
    if not row:
        raise ValueError(_NOT_FOUND)
    job = db.execute("SELECT status,target FROM jobs WHERE id=?", (row[0],)).fetchone()
    if not job or job[1] != _OTHER[client]:
        raise ValueError(_NOT_FOUND)
    state = job[0]
    if state == "done":
        reply = db.execute("SELECT body FROM outputs WHERE job=? AND actor=? ORDER BY ordinal DESC LIMIT 1",
                           (row[0], job[1])).fetchone()
        if reply:
            from turns import answer
            try:
                return dict(ok=True, id=ident, state="done", result=answer(reply[0]))
            except RuntimeError:
                pass
        state = "failed"
    if state not in _DETAILS:
        state = "failed"
    return dict(ok=True, id=ident, state=state, detail=_DETAILS[state])


def _enqueue(db, client, fields, now):
    request_id, fingerprint, text, expert, connectors = fields
    prior = db.execute("SELECT id,fingerprint FROM peer_requests WHERE client=? AND request_id=?",
                       (client, request_id)).fetchone()
    if prior:
        if prior[1] != fingerprint:
            raise ValueError("同一个请求编号已用于不同内容。")
        return _status(db, client, prior[0])

    beat = db.execute("SELECT beat FROM peer_runtime WHERE singleton=1").fetchone()
    if not beat or not 0 <= now - beat[0] <= 15:
        raise ValueError("请先打开 BridgeChat 工作台，待连接恢复后再请求。")
    from partners import settings
    if settings(db, "local").get("duplex") is not True:
        raise ValueError("双向互调未开启，请由本人在 BridgeChat 中确认。")
    if db.execute("SELECT 1 FROM peer_requests p JOIN jobs j ON p.job_id=j.id "
                  "WHERE j.status IN ('running','queued') LIMIT 1").fetchone():
        raise ValueError("已有互调正在处理，禁止继续转派。请查询原请求。")
    if (db.execute("SELECT 1 FROM dispatch WHERE client=? AND claimed<>'' AND result='' AND expires>? LIMIT 1",
                   (client, now)).fetchone()
            or db.execute("SELECT 1 FROM messages WHERE target=? AND sender='user' "
                          "AND status='claimed' AND deadline>? LIMIT 1", (client, now)).fetchone()):
        raise ValueError("本客户端正在处理已领取的任务，不能继续转派。")
    count = db.execute("SELECT count(*) FROM peer_requests WHERE client=? AND created>?",
                       (client, now - 3600)).fetchone()[0]
    if count >= 12:
        raise ValueError("此客户端一小时内已提交 12 次互调，请稍后再试。")

    from turns import Studio
    ident = "p_" + secrets.token_hex(12)
    payload = dict(request_id="peer." + ident, mode="direct", target=_OTHER[client], text=text,
                   expert_id=expert, connector_ids=connectors)
    result = Studio.send(db, payload, False, origin=client)
    if not result.get("job_id") or result.get("deduplicated"):
        raise ValueError("未能创建独立互调任务，请稍后重试。")
    db.execute("INSERT INTO peer_requests(id,client,job_id,request_id,fingerprint,created) VALUES(?,?,?,?,?,?)",
               (ident, client, result["job_id"], request_id, fingerprint, now))
    db.execute("UPDATE activity SET last_post=? WHERE client=?", (now,client))
    return _status(db, client, ident)


def _allowed(root, client):
    if os.environ.get("BRIDGECHAT_SUBTURN", "").strip() not in ("", "0"):
        raise ValueError("子轮次禁止调用互调工具。")
    if paused(root, client) or paused(root, _OTHER[client]):
        raise ValueError("连接已暂停，暂时无法互调。")


def tool(room, client, session, name, args):
    if client not in CLIENTS or type(session) is not str or not session or type(args) is not dict:
        raise ValueError("客户端或参数无效。")
    _allowed(room.root, client)
    if name == "bridgechat_ask_peer":
        fields = _fields(client, args)
        wait = 0
    elif name == "bridgechat_peer_result":
        ident = args.get("id")
        wait = args.get("wait_seconds", 0)
        if (set(args) - {"id", "wait_seconds"} or type(ident) is not str
                or not re.fullmatch(r"p_[a-f0-9]{24}", ident)):
            raise ValueError("请提供原互调编号。")
        if type(wait) is not int or not 0 <= wait <= 20:
            raise ValueError("等待时间限 0 至 20 秒。")
        fields = None
    else:
        raise ValueError("未知的互调工具。")

    deadline = time.monotonic() + wait
    while True:
        try:
            with room._db(client) as db:
                _allowed(room.root, client)
                now = time.time()
                owner = db.execute("SELECT client FROM sessions WHERE id=?", (session,)).fetchone()
                if owner and owner[0] != client:
                    raise ValueError("客户端会话不匹配。")
                room._pulse(db, client, session, now)
                if fields is not None:
                    result = _enqueue(db, client, fields, now)
                else:
                    result = _status(db, client, ident)
                    if result["state"] == "done":
                        db.execute("UPDATE activity SET last_read=? WHERE client=?", (now,client))
                _allowed(room.root, client)
        except PermissionError:
            raise ValueError("连接已暂停，暂时无法互调。") from None
        left = deadline - time.monotonic()
        if fields is not None or left <= 0 or result["state"] not in ("queued", "running"):
            return result
        time.sleep(min(.25, left))
