"""Short, opt-in MCP long polls. Only user requests directed to the waiting actor."""
import secrets
import time
from room import paused, _text

DDL = """
CREATE TABLE IF NOT EXISTS duty(client TEXT, session TEXT PRIMARY KEY, started REAL, heartbeat REAL, polls INTEGER);
CREATE TABLE IF NOT EXISTS dispatch(ticket TEXT PRIMARY KEY, job TEXT, client TEXT, prompt TEXT,
    claimed TEXT DEFAULT '', result TEXT DEFAULT '', expires REAL);
"""
RULES = ("仅当用户已要求值班且本次会话仍获允许时，继续调用 bridgechat_standby。"
         "每次只处理收到的这份纯文字，不访问其他资料，不执行其他工具或命令。"
         "用 bridgechat_deliver(ticket, result) 交回文字后继续等待。若用户叫停或状态为 end 则立即结束。")


def ready(room,client):
    if paused(room.root,client):
        return False
    with room._db() as db:
        now=time.time()
        return bool(db.execute("SELECT 1 FROM duty d JOIN sessions s ON d.session=s.id "
                            "WHERE d.client=? AND d.heartbeat>=? AND s.beat>=? AND d.started>=?",
                            (client,now-48,now-12,now-1800)).fetchone())


def standby(room,client,sid,seconds=35):
    if type(seconds) is not int or not 1<=seconds<=35:
        raise ValueError("等待时长须在 1 到 35 秒之间。")
    now=time.time()
    with room._db(client) as db:
        db.execute("DELETE FROM duty WHERE session NOT IN (SELECT id FROM sessions) OR heartbeat<?",(now-300,))
        db.execute("INSERT INTO duty VALUES(?,?,?,?,1) ON CONFLICT(session) DO UPDATE "
                   "SET heartbeat=excluded.heartbeat,polls=polls+1",(client,sid,now,now))
        row=db.execute("SELECT started,polls FROM duty WHERE session=?",(sid,)).fetchone()
        if row[1]>60 or now-row[0]>1800:
            db.execute("DELETE FROM duty WHERE session=?",(sid,))
            return dict(ok=True,state="end",instruction="本次值班结束，请停止调用，交由本人决定是否重新开启。")
    due=time.monotonic()+seconds
    next_beat=0
    while True:
        with room._db(client) as db:
            now=time.time()
            if now>=next_beat:
                room._pulse(db,client,sid,now)
                db.execute("UPDATE duty SET heartbeat=? WHERE session=?",(now,sid))
                next_beat=now+3
            item=db.execute("SELECT ticket,prompt FROM dispatch WHERE client=? AND expires>? AND result='' AND "
                        "(claimed IN ('',?) OR NOT EXISTS (SELECT 1 FROM sessions s WHERE s.id=dispatch.claimed AND s.beat>?)) "
                        "ORDER BY rowid LIMIT 1",(client,now,sid,now-12)).fetchone()
            if item:
                db.execute("UPDATE dispatch SET claimed=? WHERE ticket=?",(sid,item["ticket"]))
                db.execute("UPDATE activity SET last_read=? WHERE client=?",(now,client))
                return dict(ok=True,state="task",ticket=item["ticket"],text=item["prompt"],instruction=RULES)
        left=due-time.monotonic()
        if left<=0:
            return dict(ok=True,state="waiting",instruction=RULES)
        time.sleep(min(.4,left))


def deliver(room,client,sid,ticket,result):
    text=_text(result)
    with room._db(client) as db:
        row=db.execute("SELECT * FROM dispatch WHERE ticket=? AND client=? AND expires>?",(ticket,client,time.time())).fetchone()
        if not row or row["claimed"]!=sid:
            raise ValueError("该任务已结束，或未在当前会话领取。")
        if row["result"] and row["result"]!=text:
            raise ValueError("已交回，不可更换内容。")
        db.execute("UPDATE dispatch SET result=? WHERE ticket=?",(text,ticket))
        db.execute("UPDATE activity SET last_post=? WHERE client=?",(time.time(),client))
        db.execute("UPDATE duty SET heartbeat=? WHERE session=?",(time.time(),sid))
    return dict(ok=True,state="received",instruction=RULES)


def submit(room,client,prompt,cancel,jid,timeout=180):
    ticket="t_"+secrets.token_hex(16)
    until=time.monotonic()+timeout
    try:
        with room._db(client) as db:
            if cancel.is_set():
                raise RuntimeError("任务已停止。")
            db.execute("INSERT INTO dispatch(ticket,job,client,prompt,expires) VALUES(?,?,?,?,?)",
                       (ticket,jid,client,prompt,time.time()+timeout))
        while not cancel.wait(.24):
            with room._db(client) as db:
                item=db.execute("SELECT result FROM dispatch WHERE ticket=?",(ticket,)).fetchone()
                if not item:
                    raise RuntimeError("任务已停止。")
                if item[0]:
                    return item[0]
            if time.monotonic()>=until:
                raise RuntimeError("等待桌面值班超时。请检查助手是否在等授权或已结束对话，确认后再重试。")
        raise RuntimeError("任务已停止。")
    finally:
        with room._db() as db:
            db.execute("DELETE FROM dispatch WHERE ticket=?",(ticket,))
