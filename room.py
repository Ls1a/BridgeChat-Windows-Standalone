"""One local, shared text room. Every transaction owns its SQLite connection."""
from contextlib import contextmanager
import os
from pathlib import Path
import re
import secrets
import sqlite3
import time
from urllib.parse import unquote

CLIENTS = ("codex", "workbuddy")
HEARTBEAT = 3
STALE = 12
PENDING_TTL = 86400
CLAIM_TTL = 1800
MAX_TEXT = 4000
FIELDS = "id,sender,text,ts,target,reply_to,status"
_SCHEMA = """
CREATE TABLE IF NOT EXISTS messages(
    seq INTEGER PRIMARY KEY, id TEXT UNIQUE NOT NULL, sender TEXT NOT NULL,
    text TEXT NOT NULL, ts REAL NOT NULL, target TEXT NOT NULL, reply_to TEXT NOT NULL,
    status TEXT NOT NULL, request_id TEXT, deadline REAL NOT NULL DEFAULT 0,
    owner TEXT NOT NULL DEFAULT '', receipt TEXT NOT NULL DEFAULT '',
    UNIQUE(sender,request_id)
);
CREATE INDEX IF NOT EXISTS pending ON messages(target,status,seq);
CREATE TABLE IF NOT EXISTS activity(
    client TEXT PRIMARY KEY, last_seen REAL DEFAULT 0, last_read REAL DEFAULT 0,
    last_post REAL DEFAULT 0, last_handshake REAL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS sessions(
    id TEXT PRIMARY KEY, client TEXT NOT NULL, beat REAL NOT NULL
);
"""
# Conservative checks for accidental paste. The room is shared, never a secret store.
_UNSAFE = re.compile(
    r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\u200b\u200e\u200f\u202a-\u202e\u2060-\u206f\ufeff\ud800-\udfff]"
    r"|BCOAUTH1:|-----BEGIN [A-Z0-9 -]{0,64}PRIVATE KEY|\b(?:Bearer\s+\S+|Basic\s+[A-Za-z0-9+/]{8,})"
    r"|(?<![a-z0-9])(?:sk[-_]|gh[pousr]_|github_pat_|glpat-|xox[baprs]-|AIza|AKIA|hf_|eyJ)[a-z0-9_.+=/-]{7,}"
    r"|(?:password|passwd|passphrase|token|api[_ -]?key|secret|cookie|authorization|session[_ -]?id"
    r"|密码|口令|令牌|密钥|秘钥|凭证|私钥|验证码|动态码|配对码|登录码|授权码)[ \"'\t]*[:：=是为]\s*\S"
    r"|(?:验证码|动态码|配对码|密码|口令|私钥|令牌)\s*[0-9a-z]{3,}"
    r"|(?:\A|\n)\s*(?:BRIDGECHAT[_ -]SUBTURN|AGENTS\.md instructions|私密便签|私人便签|(?:system|developer|analysis|tool)\s*[:：])"
    r"|<[/|]?(?:system|developer|environment_context|user_instructions|oai-mem-citation|tool_calls?)\b"
    r"|://[^/\s]{1,200}@|[?&#](?:code|key|sig|auth|ticket|jwt|session|state)=[^\s&]+", re.I
)


def _text(value):
    if not isinstance(value, str) or not value.strip() or len(value) > MAX_TEXT:
        raise ValueError("请输入 1 到 4000 字的文字。")
    text = value.strip()
    if _UNSAFE.search(unquote(unquote(text))) or re.fullmatch(r"\d{6,8}|\d{3}[ -]\d{3}", text):
        raise ValueError("文字可能包含凭据、私密内容或隐藏字符，请检查后再发。")
    return text


def _message_id(value):
    if not isinstance(value, str) or not re.fullmatch(r"m_[0-9a-f]{24}", value):
        raise ValueError("消息编号无效。")
    return value


def _receipt(mid, repeated=False):
    return dict(ok=True, id=mid, event_id=mid, deduplicated=repeated)


def paused(root, client):
    """Treat unreadable markers and dangling links as a pause."""
    if client not in CLIENTS:
        return True
    try:
        (Path(root) / (client + ".paused")).lstat()
    except FileNotFoundError:
        return False
    except OSError:
        return True
    return True


def _enabled(root, client):
    if paused(root, client):
        raise PermissionError("连接已暂停。")


def _active(now, beat):
    return 0 <= now - beat <= STALE


def _expire(db, now):
    db.execute("UPDATE messages SET status='expired' WHERE status IN ('pending','claimed') "
               "AND (deadline<=? OR ts>?)", (now, now + 60))


class Room:
    def __init__(self, data_dir: Path):
        self.root = Path(data_dir)
        self.root.mkdir(parents=True, exist_ok=True)
        self.path = self.root / "room.sqlite3"
        with self._db() as db:
            from duty import DDL
            from partners import DDL as PARTNERS
            from peer import DDL as PEER
            db.executescript(_SCHEMA+DDL+PARTNERS+PEER)
            db.executemany("INSERT OR IGNORE INTO activity(client) VALUES(?)",
                           [(c,) for c in CLIENTS])

    @contextmanager
    def _db(self, client=None):
        if client:
            _enabled(self.root, client)
        db = sqlite3.connect(self.path, timeout=5, isolation_level=None)
        db.row_factory = sqlite3.Row
        try:
            db.execute("BEGIN IMMEDIATE")
            if client:
                _enabled(self.root, client)
            yield db
            if client:
                _enabled(self.root, client)
            db.commit()
        finally:
            db.close()  # an uncommitted transaction is rolled back

    def state(self):
        with self._db() as db:
            now = time.time()
            _expire(db, now)
            # Always include outstanding tasks, even after a long conversation.
            rows = db.execute(f"SELECT {FIELDS} FROM messages WHERE "
                              "seq IN (SELECT seq FROM messages ORDER BY seq DESC LIMIT 200) "
                              "OR status IN ('pending','claimed') ORDER BY seq")
            messages = [dict(row) for row in rows]
            online = {c for c, beat in db.execute("SELECT client,beat FROM sessions")
                      if _active(now, beat) and not paused(self.root, c)}
            clients = {row["client"]: dict(row, connected=row["client"] in online)
                       for row in db.execute("SELECT * FROM activity")}
            return dict(messages=messages, clients=clients)

    @staticmethod
    def _post(db, sender, message, request_id="", target="", reply_to=""):
        text = _text(message)
        if target not in ("", *CLIENTS) or (target and sender != "user"):
            raise ValueError("请选择正确的接单客户端。")
        if not isinstance(request_id, str) or not re.fullmatch(r"[a-zA-Z0-9_.-]{0,96}", request_id):
            raise ValueError("请求编号限 96 个字母、数字、点、横线或下划线。")
        if reply_to != "":
            _message_id(reply_to)
        if request_id:
            row = db.execute("SELECT * FROM messages WHERE sender=? AND request_id=?",
                             (sender, request_id)).fetchone()
            if row:
                if (text, target, reply_to) != (row["text"], row["target"], row["reply_to"]):
                    raise ValueError("这个请求编号已经用于其他消息。")
                return _receipt(row["id"], True)
        if reply_to and not db.execute("SELECT 1 FROM messages WHERE id=? AND status "
                                       "NOT IN ('cancelled','expired')", (reply_to,)).fetchone():
            raise ValueError("只能回复本房间有效的消息。")
        mid = "m_" + secrets.token_hex(12)
        now = time.time()
        db.execute(f"INSERT INTO messages({FIELDS},request_id,deadline) VALUES(?,?,?,?,?,?,?,?,?)",
                   (mid, sender, text, now, target, reply_to, "pending" if target else "",
                    request_id or None, now + PENDING_TTL if target else 0))
        if sender in CLIENTS:
            db.execute("UPDATE activity SET last_post=? WHERE client=?", (now, sender))
        return _receipt(mid)

    def post_user(self, text, request_id, target="", reply_to=""):
        with self._db() as db:
            _expire(db, time.time())
            return self._post(db, "user", text, request_id, target, reply_to)

    def cancel(self, id):
        mid = _message_id(id)
        with self._db() as db:
            _expire(db, time.time())
            row = db.execute("SELECT status FROM messages WHERE id=? AND sender='user'", (mid,)).fetchone()
            if not row or row[0] not in ("claimed", "pending", "cancelled"):
                raise ValueError("仅待领取或已领取的任务可取消。")
            db.execute("UPDATE messages SET status='cancelled' WHERE id=?", (mid,))
            return _receipt(mid, row[0] == "cancelled")

    def connect(self, client, session):
        with self._db(client) as db:
            now = time.time()
            db.execute("DELETE FROM sessions WHERE beat<? OR beat>?", (now - STALE, now + 60))
            db.execute("INSERT OR REPLACE INTO sessions VALUES(?,?,?)", (session, client, now))
            db.execute("UPDATE activity SET last_seen=?,last_handshake=? WHERE client=?",
                       (now, now, client))

    def disconnect(self, client, session):
        with self._db() as db:
            db.execute("DELETE FROM sessions WHERE id=? AND client=?", (session, client))
            db.execute("DELETE FROM duty WHERE session=? AND client=?", (session, client))

    @staticmethod
    def _pulse(db, client, session, now):
        db.execute("INSERT OR REPLACE INTO sessions VALUES(?,?,?)", (session, client, now))
        db.execute("UPDATE activity SET last_seen=? WHERE client=?", (now, client))

    def beat(self, client, session):
        with self._db(client) as db:
            self._pulse(db, client, session, time.time())

    @staticmethod
    def _claim(db, client, session, now, task_id=""):
        if task_id != "":
            _message_id(task_id)
        # The session may retry a lost response, and its replacement can resume
        # the same claim after EOF. A second live session cannot steal the lease.
        task = db.execute(
            "SELECT * FROM messages m WHERE target=? AND sender='user' AND (?='' OR id=?) "
            "AND (status='pending' OR (status='claimed' AND (owner=? OR NOT EXISTS "
            "(SELECT 1 FROM sessions s WHERE s.id=m.owner AND s.beat BETWEEN ? AND ?)))) "
            "ORDER BY (status='claimed') DESC, seq LIMIT 1",
            (client, task_id, task_id, session, now - STALE, now + 60)).fetchone()
        if not task:
            if task_id:
                raise ValueError("任务不可领取，请检查接单方、任务状态或其他会话。")
            return dict(ok=True, state="empty", task=None)
        if task["status"] == "pending":
            db.execute("UPDATE messages SET status='claimed',deadline=? WHERE id=?",
                       (now + CLAIM_TTL, task["id"]))
        db.execute("UPDATE messages SET owner=? WHERE id=?", (session, task["id"]))
        db.execute("UPDATE activity SET last_read=? WHERE client=?", (now, client))
        result = dict(ok=True, state="claimed", task_id=task["id"], text=task["text"],
                      deduplicated=task["status"] == "claimed")
        if task["reply_to"]:
            quoted = db.execute("SELECT id,sender,text FROM messages WHERE id=? AND status "
                                "NOT IN ('cancelled','expired')", (task["reply_to"],)).fetchone()
            if quoted:
                result["quote"] = dict(quoted)
        return result

    def _complete(self, db, client, session, task_id, result):
        _message_id(task_id)
        text = _text(result)
        task = db.execute("SELECT * FROM messages WHERE id=? AND target=? AND sender='user'",
                          (task_id, client)).fetchone()
        if task and task["status"] == "done":
            row = db.execute("SELECT text FROM messages WHERE id=?", (task["receipt"],)).fetchone()
            if row and row[0] == text:
                return _receipt(task["receipt"], True)
            raise ValueError("任务已交回，不能更换结果。")
        if not task or task["status"] != "claimed" or task["owner"] != session:
            raise ValueError("请先在当前会话领取有效任务。已取消或过期的任务不能交回。")
        posted = self._post(db, client, text, reply_to=task_id)
        db.execute("UPDATE messages SET status='done',receipt=? WHERE id=?", (posted["id"], task_id))
        return posted

    def tool(self, client, session, name, args):
        writable = os.environ.get("BRIDGECHAT_SUBTURN", "0").strip() in ("", "0")
        if name=="bridgechat_search":
            from partners import search
            return search(self,client,session,**args)
        if name in ("bridgechat_ask_peer","bridgechat_peer_result"):
            from peer import tool
            return tool(self,client,session,name,args)
        if name in ("bridgechat_standby","bridgechat_deliver"):
            if not writable:
                raise ValueError("子轮次不允许接单。")
            from duty import standby, deliver
            return (standby if name=="bridgechat_standby" else deliver)(self, client, session, **args)
        with self._db(client) as db:
            now = time.time()
            self._pulse(db, client, session, now)
            _expire(db, now)
            if name == "bridgechat_status":
                count = db.execute("SELECT count(*) FROM messages WHERE status='pending' AND target=?",
                                   (client,)).fetchone()[0]
                return dict(ok=True, room_id="local", sender_id=client, can_post=writable, pending=count)
            if name == "bridgechat_read_room":
                limit = args.get("limit", 14)
                if type(limit) is not int or not 1 <= limit <= 30:
                    raise ValueError("请读取 1 至 30 条消息。")
                rows = db.execute(f"SELECT {FIELDS} FROM messages WHERE status NOT IN "
                                  "('cancelled','expired') ORDER BY seq DESC LIMIT ?", (limit,))
                messages = [dict(row) for row in rows][::-1]
                if messages:
                    db.execute("UPDATE activity SET last_read=? WHERE client=?", (now, client))
                return dict(ok=True, room_id="local", recent_messages=messages)
            if not writable:
                raise ValueError("当前为只读子轮次。")
            if name == "bridgechat_post":
                return self._post(db, client, **args)
            if name == "bridgechat_claim_task":
                return self._claim(db, client, session, now, **args)
            if name == "bridgechat_complete_task":
                return self._complete(db, client, session, **args)
            raise ValueError("工具不存在。")
