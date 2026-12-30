"""Local capability directory, grant checks, channel preferences and native receipts."""
import base64
import json
import re
import secrets
import time
import catalog
import duty
import fulltext
import pairing
from room import CLIENTS, paused, _text

DDL = pairing.DDL+"""
CREATE TABLE IF NOT EXISTS options(room TEXT,field TEXT,value INTEGER,PRIMARY KEY(room,field));
CREATE TABLE IF NOT EXISTS directory(id TEXT PRIMARY KEY,metadata TEXT,source TEXT,allowed INTEGER);
CREATE TABLE IF NOT EXISTS plans(job TEXT PRIMARY KEY,origin TEXT,expert TEXT,connectors TEXT);
CREATE TABLE IF NOT EXISTS desktop_pairs(job TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS choices(job TEXT PRIMARY KEY, candidates TEXT);
CREATE TABLE IF NOT EXISTS native_threads(room TEXT,actor TEXT,segment TEXT,tool TEXT,scope TEXT,
    native_id TEXT,stamp REAL,PRIMARY KEY(room,actor,segment));
CREATE TABLE IF NOT EXISTS reports(job TEXT,actor TEXT,expert TEXT,connectors TEXT,detail TEXT,stamp REAL,
    PRIMARY KEY(job,actor));
CREATE TABLE IF NOT EXISTS cutoffs(room TEXT,actor TEXT,stamp REAL,PRIMARY KEY(room,actor));
"""
DEFAULTS=dict(keep=True,auto_open=False,native_only=False,match=True,duplex=False,mirror=False,desktop_pair=False,intent=False)
GLOBAL=("match","duplex","intent")


def settings(db,rid):
    result=DEFAULTS.copy()
    for row in db.execute("SELECT field,value FROM options WHERE room IN ('*',?)",(rid,)):
        result[row[0]]=bool(row[1])
    return result


def listing(db,root):
    items={r["id"]:dict(json.loads(r["metadata"]),source=r["source"],live=False,allowed=bool(r["allowed"]))
           for r in db.execute("SELECT * FROM directory ORDER BY rowid DESC")}
    if not paused(root,"workbuddy"):
        for offer in duty.offers(db,"workbuddy"):
            for entry in offer["cards"]:
                item=items.setdefault(entry["id"],dict(entry,source="桌面值班自报",allowed=False))
                item["live"]=True
    return items


def search(room,client,sid,query="",limit=5):
    if type(limit) is not int or not 1<=limit<=12 or not isinstance(query,str) or len(query)>500:
        raise ValueError("检索文字限 500 字，返回 1 到 12 项。")
    if query:
        query=_text(query)
    with room._db(client) as db:
        room._pulse(db,client,sid,time.time())
        opt=settings(db,"local")
        if not opt["duplex"]:
            raise ValueError("请由本人在工作台开启双向互调后再检索。")
        items=listing(db,room.root)
        visible=[e for e in items.values() if e["kind"]!="connector" or e["allowed"]]
        cards=[items[r["id"]] for r in catalog.rank(visible,query,limit)]
        return dict(ok=True,cards=cards,instruction="资料仅供检索。live 表示值班自报。仅允许已授权连接器只读查询，需实际回执核实。")


def save(db,entry,source,allow=None):
    old=db.execute("SELECT * FROM directory WHERE id=?",(entry["id"],)).fetchone()
    if not old and db.execute("SELECT count(*) FROM directory").fetchone()[0]>=512:
        raise ValueError("目录已满，请先移除不需要的项目。")
    if old and allow is None:
        if source=="本机缓存" and old["source"]!="本机缓存":
            return
        allow=bool(old["allowed"]) and entry["name"]==json.loads(old["metadata"])["name"]
    db.execute("INSERT OR REPLACE INTO directory VALUES(?,?,?,?)",
               (entry["id"],json.dumps(catalog.clean(entry),ensure_ascii=False),source,int(bool(allow))))


def query_allowed(text):
    return not re.search(r"不要|无需|不必|别用|禁止|不用|勿|不使用|不调用|不许|不要查|不(要|能|用)?(查|搜|读|看)|"
                         r"无需|不需要|不允许|别(查|看|搜|读)|无需打开|without|do not|don't|never|"
                         r"删除|发布|转发|发送|授权|付款|新建|覆盖|修改|写入",text,re.I)


def mentioned(text,term):
    return len(term)>=2 and re.search(r"(?<![a-zA-Z0-9])"+re.escape(term)+r"(?![a-zA-Z0-9])",text,re.I)


def by_purpose(items,text):
    if not query_allowed(text):
        return []
    if not re.search(r"查|搜索|检索|找|看看|查看|核对|核实|对照|读取|翻阅|\b(search|find|look up|check)\b",text,re.I):
        return []
    return [c["id"] for c in items.values()
            if c["kind"]=="connector" and c["allowed"] and c["source"]=="手动添加"
            and any(mentioned(text,t) for t in c["tags"])]


def bind(db,root,job,origin,rid,text,expert_id,connector_ids,wb):
    if (not isinstance(expert_id,str) or not isinstance(connector_ids,list) or len(connector_ids)>3
        or any(type(v) is not str for v in connector_ids) or len(set(connector_ids))!=len(connector_ids)):
        raise ValueError("请选一位专家和最多三个不同的连接器。")
    if not wb and (expert_id or connector_ids):
        raise ValueError("专家和连接器只能用于有 WorkBuddy 参与的任务。")
    expert={}
    chosen=[]
    if wb:
        items=listing(db,root)
        if expert_id:
            expert=items.get(expert_id)
            if not expert or expert["kind"]=="connector":
                raise ValueError("该专家已不在目录中，请刷新后选择。")
        elif settings(db,rid)["match"]:
            hits=catalog.rank([c for c in items.values() if c["kind"]!="connector"],text,4)
            if hits:
                choices=[items[h["id"]] for h in hits]
                expert=choices[0]
                if len(choices)>1:
                    db.execute("INSERT INTO choices VALUES(?,?)",(job,json.dumps(choices)))
        if connector_ids:
            for cid in connector_ids:
                entry=items.get(cid)
                if not entry or entry["kind"]!="connector" or not entry["allowed"]:
                    raise ValueError("请先由本人逐项允许所选连接器。")
                chosen.append(entry["id"])
        elif settings(db,rid)["match"] and not origin:
            # Match only the user's new text. Quotes, catalog dependencies and model output never grant access.
            if query_allowed(text):
                chosen=[c["id"] for c in items.values() if c["kind"]=="connector" and
                        c["allowed"] and mentioned(text,c["name"])]
            if not chosen and settings(db,rid)["intent"]:
                hits=by_purpose(items,text)
                if len(hits)>1:
                    raise ValueError("多个连接器的用途匹配，请手动指定本次只读范围。")
                if hits:
                    chosen=hits
                    db.execute("INSERT INTO matched_by_tag VALUES(?)",(job,))
            if len(chosen)>3:
                raise ValueError("命中超过三个连接器，请手动指定。")
    db.execute("INSERT INTO plans VALUES(?,?,?,?)",(job,origin,json.dumps(expert),json.dumps(chosen)))


def segment(job,origin):
    return "peer-"+job["id"] if origin else ("direct" if job["mode"]=="direct" else "pair")


def latest(db,rid,actor):
    return db.execute("SELECT * FROM native_threads WHERE room=? AND actor=? ORDER BY stamp DESC LIMIT 1",
                      (rid,actor)).fetchone()


def state(db,room,rid):
    data=settings(db,rid)
    data.update(cards=list(listing(db,room.root).values()),threads={},recent=[],transcripts=fulltext.recent(db,rid))
    for a in CLIENTS:
        t=latest(db,rid,a)
        if t:
            labels={"desktop":("桌面值班已回信","在接单的桌面对话查看，工作台没有该会话的打开链接。"),
                    "openapi":("本地助理已回信","在 WorkBuddy 的本地助理查看。多个入口共用历史。"),
                    "wbcode":("已记录命令行会话","可在 WorkBuddy Code 命令行续聊，普通桌面会话可能不显示。"),
                    "codex":("已记录 Codex 会话","可以请求桌面端打开。需同一账号和本机会话目录，无法验证侧栏是否已显示。")}
            label,detail=labels.get(t["tool"],("已收到回复","本次未记录可续聊的客户端会话。"))
            if t["segment"].startswith("peer-"):
                detail="单次互调，不自动续接。"+detail
        else:
            label="尚无回执"
            detail="接单后显示会话来源。"+("可用桌面值班或本地助理。" if a=="workbuddy" else "保留会话后可请求打开 Codex。")
        data["threads"][a]=dict(label=label,detail=detail,can_open=bool(t and t["native_id"]),can_reset=bool(t))
    for r in db.execute("SELECT reports.* FROM reports JOIN jobs ON reports.job=jobs.id WHERE jobs.room_id=? "
                        "ORDER BY reports.stamp DESC LIMIT 6",(rid,)):
        data["recent"].append(dict(actor=r["actor"],expert=r["expert"],connectors=json.loads(r["connectors"]),detail=r["detail"]))
    return data


def action(studio,p):
    from turns import channel
    providers=studio.providers
    room=studio.room
    op=p.get("op")
    actor=p.get("actor")
    rid=p.get("room_id","local")
    value=p.get("value")
    entries=[]
    if op=="authorize":
        with room._db() as db:
            if db.execute("SELECT 1 FROM jobs WHERE status IN ('running','queued')").fetchone():
                raise ValueError("请等待讨论结束再更换授权。")
        return providers.authorize(studio,p.get("issuer"))
    if op=="cancel_login":
        providers.cancel_login()
        return dict(detail="已取消等待。服务端授权请在 WorkBuddy 内管理。")
    if op=="probe":
        if providers.preview:
            return dict(detail="离线演示，不会连接真实助理。")
        started=providers.watch(force=True)
        return dict(detail="正在检测本地助理。" if started else providers.inspect()["workbuddy"]["assistant"]["detail"])
    if op=="transcript":
        with room._db() as db:
            channel(db,rid)
            return fulltext.view(db,rid,p.get("id"))
    if op in ("open","reset") and actor not in CLIENTS:
        raise ValueError("请选择主助手。")
    if op in ("scan","import","open") and (not getattr(providers,"enabled",False) or providers.preview):
        raise ValueError("请在 Windows 正式版操作。")
    if op=="add":
        entries=[catalog.clean(p.get("entry"))]
    elif op=="scan":
        entries=catalog.discover(providers.manager.home)
    elif op=="import":
        try:
            raw=base64.b64decode(p["data"],validate=True)
            if len(raw)>4*1024**2:
                raise ValueError()
        except (TypeError,ValueError,KeyError):
            raise ValueError("请选择不超过 4 MiB 的专家包或清单。") from None
        entries=[catalog.parse_package(raw)]
    stop=[]
    detail="已保存。"
    with room._db() as db:
        channel(db,rid,True)
        if op=="open":
            idle(db,rid)
            thread=latest(db,rid,actor)
            if not thread or not thread["native_id"] or paused(room.root,actor):
                raise ValueError("当前没有可直接打开的会话，或该助手已暂停。")
        elif op=="set":
            field=p.get("field")
            if not isinstance(field,str) or field not in DEFAULTS or type(value) is not bool:
                raise ValueError("设置无效。")
            if field=="duplex" and not value:
                stop=[r[0] for r in db.execute("SELECT job_id FROM peer_requests JOIN jobs ON job_id=jobs.id "
                                             "WHERE status IN ('running','queued')")]
            elif field not in GLOBAL:
                idle(db,rid)
            if field=="mirror" and value:
                db.execute("INSERT OR REPLACE INTO options VALUES(?,'keep',1)",(rid,))
                db.execute("INSERT OR REPLACE INTO options VALUES(?,'desktop_pair',0)",(rid,))
                detail="双人接力将使用 Codex 本机会话和已授权的 WorkBuddy 本地助理。双人讨论仍由两个桌面端接单。"
            if field in ("desktop_pair","native_only","keep"):
                opt=settings(db,rid)
                opt[field]=value
                if opt["desktop_pair"] and opt["native_only"] and not opt["keep"]:
                    raise ValueError("仅原生会话与桌面双人接单同时开启时，请保留 Codex 会话。")
            if field=="desktop_pair" and value:
                db.executemany("INSERT OR REPLACE INTO options VALUES(?,?,0)",[(rid,"mirror"),(rid,"auto_open")])
                detail="双人接力将使用 Codex CLI 和 WorkBuddy 桌面值班。双人讨论仍由两个桌面端接单。"
            if field in ("intent","match") and not value:
                stop=[r[0] for r in db.execute("SELECT job FROM matched_by_tag JOIN jobs ON jobs.id=job "
                                              "WHERE status IN ('running','queued')")]
            if field=="keep" and not value:
                db.execute("INSERT OR REPLACE INTO options VALUES(?,'mirror',0)",(rid,))
                db.execute("DELETE FROM native_threads WHERE room=? AND native_id<>''",(rid,))
                db.execute("INSERT OR REPLACE INTO options VALUES(?,'auto_open',0)",(rid,))
            if field=="auto_open" and value and not settings(db,rid)["keep"]:
                raise ValueError("请先开启保留会话。")
            db.execute("INSERT OR REPLACE INTO options VALUES(?,?,?)",("*" if field in GLOBAL else rid,field,int(value)))
        elif op=="reset":
            idle(db,rid)
            db.execute("DELETE FROM native_threads WHERE room=? AND actor=?",(rid,actor))
            db.execute("INSERT OR REPLACE INTO cutoffs VALUES(?,?,?)",(rid,actor,time.time()))
            detail="下次从新上下文开始。客户端原有记录、桌面值班和本地助理共用历史不变。"
        elif op in ("add","import","scan"):
            source=dict(add="手动添加",scan="本机缓存",**{"import":"专家清单"})[op]
            for item in entries:
                save(db,item,source)
            detail=f"识别到 {len(entries)} 项。只保存展示资料，未安装插件或开通权限。"
        elif op in ("allow","remove"):
            key=p.get("id")
            entry=listing(db,room.root).get(key) if type(key) is str else None
            if not entry:
                raise ValueError("请刷新目录。")
            if op=="remove":
                db.execute("DELETE FROM directory WHERE id=?",(key,))
                detail="已移除本地目录记录。正在值班的项目结束后将不再显示。"
            elif entry["kind"]=="connector" and type(value) is bool:
                save(db,entry,entry["source"],value)
                detail="已允许发送只读请求，仍需 WorkBuddy 本人授权。" if value else "已停止后续请求，已发出的请求无法撤回。"
            else:
                raise ValueError("请选择一项连接器。")
            if entry["kind"]=="connector" and (op=="remove" or not value):
                stop=[r[0] for r in db.execute("SELECT job,connectors FROM plans JOIN jobs ON jobs.id=job "
                             "WHERE status IN ('running','queued')") if key in json.loads(r[1])]
        else:
            raise ValueError("请选择协作设置。")
    for jid in stop:
        try:
            studio.control("stop",jid)
        except ValueError:
            pass
    if op=="open":
        try:
            detail=providers.cli.open_session(thread["tool"],thread["scope"],thread["native_id"])
        except RuntimeError as e:
            raise ValueError(str(e)) from None
    return dict(detail=detail)


def idle(db,rid):
    if db.execute("SELECT 1 FROM jobs WHERE room_id=? AND status IN ('running','queued')",(rid,)).fetchone():
        raise ValueError("请先停止或等待当前频道的任务完成。")


STANDBY_HINT="WorkBuddy 尚未值班。请在「双人设置」里开启 WorkBuddy 值班。"


def dual_routes(studio,actors):
    """A desktop discussion cannot delegate to CLI, API or a simulated actor."""
    labels={"codex":"ChatGPT（Codex）","workbuddy":"WorkBuddy"}
    missing=[title for actor,title in labels.items() if actor in actors and not duty.ready(studio.room,actor)]
    if missing:
        raise RuntimeError("、".join(missing)+" 尚未值班。请点「开启双方值班」，等双方就绪后再发起讨论。")
    return {actor:("desktop",labels[actor]+" 桌面值班") for actor in actors}


def desktop_routes(studio,actors):
    provider=studio.providers
    if provider.preview:
        return {actor:("demo","模拟") for actor in actors}
    if any(paused(studio.room.root,c) for c in actors):
        raise RuntimeError("接单已暂停，请先在连接管理中恢复。")
    info=provider.inspect()
    if not provider.enabled:
        raise RuntimeError("当前无法使用本机命令行工具。")
    if "codex" in actors and not info["codex"].get("configured"):
        raise RuntimeError("请在「双人设置」安装并登录 Codex CLI。")
    if "workbuddy" in actors and not info["workbuddy"].get("waiting"):
        raise RuntimeError(STANDBY_HINT)
    routes={"codex":("codex","Codex CLI"),"workbuddy":("desktop","WorkBuddy 桌面值班")}
    return {actor:routes[actor] for actor in actors}


class Routing:
    """Freeze this turn's selected routes; never silently resubmit through another provider."""
    def __init__(self,studio,job,routes,*,mirror=False,desktop_pair=False):
        self.mirror=mirror
        self.desktop_pair=desktop_pair
        self.pending_open=None
        self.too_long=False
        self.room=studio.room
        self.providers=studio.providers
        self.routes=routes
        self.job=job
        self.rid=job["room_id"]
        self.jid=job["id"]
        self.sids={}
        self.shift=""
        self.prefs=dict.fromkeys(pairing.FIELDS,"")
        self.live=""
        with self.room._db() as db:
            row=db.execute("SELECT * FROM plans WHERE job=?",(self.jid,)).fetchone()
            self.origin=row["origin"] if row else ""
            self.expert=json.loads(row["expert"]) if row else {}
            self.ids=json.loads(row["connectors"]) if row else []
            choice=db.execute("SELECT candidates FROM choices WHERE job=?",(self.jid,)).fetchone()
            self.options=json.loads(choice[0]) if choice and job["lead"]=="codex" and job["mode"] in ("relay","discuss") else []
            self.opt=settings(db,self.rid)
            if desktop_pair:
                self.prefs=pairing.job_prefs(db,self.jid)
            self.segment="desktop-discuss" if self.prefs.get("dual_desktop") else ("full" if mirror else segment(job,self.origin))
            self.connectors=self.check(db)
            if self.options and routes.get("workbuddy",("",))[0]=="desktop":
                compatible=[o["cards"] for o in duty.offers(db,"workbuddy") if duty.supports(o["cards"],"",self.connectors)]
                by_id={c["id"] for group in compatible for c in group if c["kind"]!="connector"}
                if by_id and not any(not any(c["kind"]!="connector" for c in group) for group in compatible):
                    self.options=[e for e in self.options if e["id"] in by_id]
                    if self.options:
                        self.expert=self.options[0]
            self._resolve(db)

    def check(self,db):
        if self.origin and (not settings(db,self.rid)["duplex"] or any(paused(self.room.root,c) for c in CLIENTS)):
            raise RuntimeError("双端互调已暂停。")
        if self.ids and db.execute("SELECT 1 FROM matched_by_tag WHERE job=?",(self.jid,)).fetchone():
            opt=settings(db,self.rid)
            if not opt["match"] or not opt["intent"]:
                raise RuntimeError("已关闭按用途匹配，请重新检查只读范围。")
        result=[]
        for cid in self.ids:
            entry=db.execute("SELECT metadata FROM directory WHERE id=? AND allowed=1",(cid,)).fetchone()
            if not entry:
                raise RuntimeError("连接器权限已撤销，请检查确认后重新发送。")
            result.append(json.loads(entry[0])["name"])
        return result

    def _resolve(self,db,actors=CLIENTS):
        for actor in actors:
            if actor not in self.routes:
                continue
            kind=self.routes[actor][0]
            offers=duty.offers(db,actor)
            if self.desktop_pair and actor=="workbuddy":
                offers=pairing.selected_offers(db,self.prefs,offers)
            if not self.mirror and not self.desktop_pair and actor=="codex" and offers and kind=="codex":
                self.routes[actor]=("desktop","Codex 桌面值班")
                kind="desktop"
            if kind=="desktop":
                if self.desktop_pair and actor=="workbuddy" and not offers:
                    raise RuntimeError(STANDBY_HINT)
                exact=[]
                if actor=="workbuddy" and self.expert:
                    exact=[o for o in offers if any(c["id"]==self.expert["id"] for c in o["cards"])]
                candidates=exact if exact else [o for o in offers if not any(c["kind"]!="connector" for c in o["cards"])]
                requested=self.connectors if actor=="workbuddy" else []
                target=next((o for o in candidates if duty.supports(o["cards"],"",requested)),None)
                if not target:
                    raise RuntimeError("没有符合条件的桌面值班会话。请在相应对话中确认专家和只读连接器后重新开启值班。")
                self.sids[actor]=target["sid"]
                if self.desktop_pair and actor=="workbuddy":
                    self.shift=target.get("shift","")
                if exact:
                    self.live=self.expert["name"]
            if self.opt["native_only"] and kind!="demo":
                valid=(kind=="desktop" or (actor=="workbuddy" and kind=="openapi") or
                       (actor=="codex" and kind=="codex" and self.opt["keep"] and getattr(self.providers,"enabled",False)))
                if not valid:
                    raise RuntimeError("仅原生会话已开启。请使用桌面值班、WorkBuddy 本地助理或开启 Codex 会话保留。")
            if actor=="workbuddy" and self.connectors and kind not in ("desktop","openapi","demo"):
                raise RuntimeError("只读连接器需要 WorkBuddy 桌面值班或已授权的本地助理。当前接单方式不支持。")

    def select_from_reply(self,db,reply,receipt):
        # The model can select only among metadata matches. It cannot grant, add, or modify tools.
        if not self.options or receipt["actor"]!="codex":
            return reply
        match=re.fullmatch(r"(.*?)\s*\nBC_PICK ([1-4])",reply,re.S)
        if match and match[1].strip() and int(match[2])<=len(self.options):
            self.expert=self.options[int(match[2])-1]
            self.live=""
            self._resolve(db,("workbuddy",))
            receipt["detail"]+=" · 建议 "+self.expert["name"]
            receipt["expert"]=self.expert["name"]
            reply=match[1].strip()
        db.execute("UPDATE plans SET expert=? WHERE job=?",(json.dumps(self.expert),self.jid))
        db.execute("DELETE FROM choices WHERE job=?",(self.jid,))
        self.options=[]
        return reply

    def usage(self,reply,receipt):
        if receipt["route"]!="openapi" or receipt["actor"]!="workbuddy":
            return reply
        text,sep,tail=reply.rpartition("\n")
        match=re.fullmatch(r"BC_USE ([01]) ([0-3](?:,[1-3]){0,2})",tail)
        if not sep or not text.strip() or not match or (not self.expert and not self.connectors and not self.opt["match"]):
            return reply
        idx=match[2].split(",")
        if match[2]!="0" and ("0" in idx or len(set(idx))!=len(idx) or max(map(int,idx))>len(self.connectors)):
            return text.strip()
        used=[] if match[2]=="0" else [self.connectors[int(n)-1] for n in idx]
        detail=receipt["detail"].split(" · 请求专家 ")[0].split(" · 未确认使用 ")[0].split(" · 已请求自动选专家")[0]
        if self.expert:
            detail+=(" · 自报已用专家 " if match[1]=="1" else " · 未确认使用专家 ")+self.expert["name"]
        elif self.opt["match"]:
            detail+=(" · 自报已使用当前专家" if match[1]=="1" else " · 未确认使用专家")
        if used:
            detail+=" · 自报已用 "+"、".join(used)
        remaining=[n for n in self.connectors if n not in used]
        if remaining:
            detail+=" · 未确认使用 "+"、".join(remaining)
        receipt["detail"]=detail
        return text.strip()

    def guidance(self,actor):
        info={}
        if self.expert:
            info["专家匹配"]={"名称":self.expert["name"],"展示简介":self.expert["description"],
                            "方式":"值班自报" if self.live else "只参考公开简介，未召唤原生专家"}
        if self.options and actor=="codex":
            info["专家候选"]=[dict(序号=i+1,名称=e["name"],类型=e["kind"],简介=e["description"][:100],值班=e["live"])
                               for i,e in enumerate(self.options)]
        if actor=="workbuddy" and self.connectors:
            info["本人允许尝试的只读连接器"]=self.connectors
        if actor=="workbuddy" and self.routes[actor][0]=="openapi" and (self.expert or self.connectors or self.opt["match"]):
            if self.expert:
                info["专家匹配"]["方式"]="如本地助理可使用此已启用专家，请优先使用。不可用时只参考简介并说明，不代为安装或授权。"
            elif self.opt["match"]:
                info["专家匹配"]={"方式":"如本地助理已有匹配本次要求的已启用专家，可优先按其方法完成并在正文注明名称。"
                                       "没有匹配项就直接回答。禁止安装、授权、调用未列明工具或向其他对话转发内容。"}
            info["使用情况回执"]=("在答复正文最后另起一行写 BC_USE A B。实际使用上述专家则 A 填 1，否则填 0。"
                              "B 只填本次实际成功查询的只读连接器序号，从 1 开始，多个用英文逗号分隔，无则填 0。"
                              "仅参考简介不算使用。此行也要置于回复结束标记之前。")
        if self.origin:
            info["来源"]="另一客户端的一次性委派，禁止继续转派"
        return info

    def call(self,actor,msg,cancel,*,ack=False):
        route,title=self.routes[actor]
        requested=self.connectors if actor=="workbuddy" and not ack else []
        scope=native_id=""
        info={}
        keep=(actor in CLIENTS and route in ("codex","wbcode") and self.opt["keep"]
              and getattr(self.providers,"enabled",False))
        with self.room._db() as db:
            self.check(db)
            if keep:
                t=db.execute("SELECT * FROM native_threads WHERE room=? AND actor=? AND segment=? AND tool=?",
                             (self.rid,actor,self.segment,route)).fetchone()
                scope,native_id=(t["scope"],t["native_id"]) if t else (secrets.token_hex(16),"")
                if self.mirror:
                    previous=fulltext.pending(db,self.jid)["scope"]
                    if (previous and scope!=previous) or (ack and (not native_id or not previous)):
                        raise RuntimeError("原 Codex 会话关联已改变，已停止续接，请核对后新建讨论。")
        if cancel.is_set() or (actor in CLIENTS and paused(self.room.root,actor)):
            raise RuntimeError("接单已暂停。")
        detail=title
        opts={k:self.prefs[k] for k in ("model","effort") if actor=="codex" and self.prefs[k]}
        if route=="desktop":
            reply=duty.submit(self.room,actor,msg,cancel,self.jid,sid=self.sids[actor],
                              expert=self.live if actor=="workbuddy" else "",connectors=requested,receipt=info,
                              **({"shift":self.shift} if self.shift and actor=="workbuddy" else {}))
            detail+="已交回"
        elif keep:
            fresh=not native_id
            reply,native_id=self.providers.cli.run_session(route,msg,cancel,scope,native_id,**opts)
            detail+=" · "+("已取得会话编号" if fresh else "已续接")
            if fresh and actor==route=="codex" and self.opt["auto_open"]:
                # Opening now would let the desktop claim this thread before the next CLI write.
                self.pending_open=(scope,native_id)
        elif route=="codex" and opts:
            reply=self.providers.cli.run(route,msg,cancel,timeout=180,**opts)
        elif requested and route=="openapi":
            reply=self.providers.call(actor,route,msg,cancel,self.jid,connectors=requested)
        else:
            reply=self.providers.call(actor,route,msg,cancel,self.jid)
        if self.desktop_pair and not (actor=="codex" and route=="desktop"):
            fields=("model","effort") if actor=="codex" else ("wb_model","wb_effort")
            for field in fields:
                if self.prefs[field]:
                    detail+=" · "+self.prefs[field]
        name=self.expert.get("name","")
        if name and actor=="workbuddy":
            if route=="openapi":
                detail+=" · 请求专家 "+name+"（使用未确认）"
            else:
                detail+=(" · 值班自报 "+name if self.live else " · 参考资料 "+name+"（未召唤）")
        elif route=="openapi" and not ack and self.opt["match"]:
            detail+=" · 已请求自动选专家，使用未确认"
        if requested:
            used=info.get("used",[])
            if used:
                detail+=" · 自报已用 "+"、".join(used)
            remaining=[c for c in requested if c not in used]
            if remaining:
                detail+=" · 未确认使用 "+"、".join(remaining)
        return reply,dict(actor=actor,route=route,detail=detail,scope=scope,native_id=native_id,
                          expert=name,requested=requested)

    def record(self,db,r):
        if r["actor"] not in CLIENTS:
            return
        now=time.time()
        if self.mirror and r["actor"]=="codex" and r["scope"]:
            db.execute("UPDATE copies SET scope=? WHERE job=?",(r["scope"],self.jid))
        if self.origin:
            db.execute("DELETE FROM native_threads WHERE room=? AND actor=? AND segment LIKE 'peer-%'",
                       (self.rid,r["actor"]))
        db.execute("INSERT OR REPLACE INTO native_threads VALUES(?,?,?,?,?,?,?)",
                   (self.rid,r["actor"],self.segment,r["route"],r["scope"],r["native_id"],now))
        db.execute("INSERT OR REPLACE INTO reports VALUES(?,?,?,?,?,?)",
                   (self.jid,r["actor"],r["expert"],json.dumps(r["requested"]),r["detail"],now))
