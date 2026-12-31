"""Real model catalogues and the user-initiated desktop standby handshake."""
import json
import os
from pathlib import Path
import secrets
import subprocess
import threading
import time
import duty
from urllib.parse import quote
from room import paused

# The public ChatGPT URL scheme can prefill a composer, never submit it.
# Only fixed instructions go into the URI. No room text, secrets or machine paths.
CODEX_DUTY=("请在当前 ChatGPT 桌面会话为 BridgeChat 值班。现在用 bridgechat_win 的 bridgechat_standby 等待任务，"
            "每次等 35 秒，不指定专家、团队、连接器或班次。返回 waiting 时继续等。收到任务只依据任务文字作答，"
            "用 bridgechat_deliver 交回 ticket 和 result，然后继续等待下一步，包含最后的汇总。"
            "只使用上述两个工具，不读取文件、不运行命令、不发起委派。收到 end 或我叫停时立即结束，最多 30 分钟。")
CODEX_URL="codex://threads/new?prompt="+quote(CODEX_DUTY,safe="")

FIELDS=("model","effort","wb_model","wb_effort")
DDL="""
CREATE TABLE IF NOT EXISTS pair_preferences(room TEXT PRIMARY KEY,prefs TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS pair_jobs(job TEXT PRIMARY KEY,prefs TEXT NOT NULL);
"""


def selection(db,rid):
    row=db.execute("SELECT prefs FROM pair_preferences WHERE room=?",(rid,)).fetchone()
    return json.loads(row[0]) if row else dict.fromkeys(FIELDS,"")


def job_prefs(db,jid):
    row=db.execute("SELECT prefs FROM pair_jobs WHERE job=?",(jid,)).fetchone()
    return json.loads(row[0]) if row else dict.fromkeys(FIELDS,"")


def selected_offers(db,prefs,offers):
    shift=duty.shift_state(db)
    if shift["state"]=="pending":
        return []
    if prefs["wb_model"] and (shift["state"]!="ready" or shift["model"]!=prefs["wb_model"] or
                              shift["effort"]!=prefs["wb_effort"]):
        return []
    if shift["state"]=="ready":
        return [o for o in offers if o.get("shift")==shift["shift"]]
    return [o for o in offers if not o.get("shift")]


class PairOptions:
    def __init__(self,workspace):
        self.ws=workspace
        self.catalog={"codex":[],"wb":[],"wb_current":"","wb_efforts":{}}
        self.lock=threading.Lock()
        self.notice=""
        self.codex_until=0.0

    def snapshot(self,result,rid):
        with self.ws.room._db() as db:
            prefs=selection(db,rid)
            current=duty.shift_state(db)
            if (self.ws.studio.desktop_discussion or result["collaboration"]["desktop_pair"]) and not result["preview"]:
                result["agents"]=dict(result["agents"])
                wb=result["agents"]["workbuddy"]=dict(result["agents"]["workbuddy"])
                wb["waiting"]=bool(wb.get("waiting") and selected_offers(db,prefs,duty.offers(db,"workbuddy")))
                cdx=result["agents"]["codex"]=dict(result["agents"]["codex"])
                cdx["waiting"]=not paused(self.ws.room.root,"codex") and any(not o["cards"] for o in duty.offers(db,"codex"))
                if cdx["waiting"]:
                    self.codex_until=0.0
        notice=self.notice
        if current["state"]=="pending":
            notice="已请求开启值班，等待 WorkBuddy 确认。两分钟内不会重复发送。"
        if current["state"]=="expired" and notice.startswith("口令已发送"):
            notice="未检测到本次值班。请查看 WorkBuddy 是否提示积分用完、等待信任或未登录。"
        result["pair_options"]=dict(self.catalog,selection=prefs,busy=self.lock.locked(),notice=notice,
                                   codex_pending=self.codex_until>time.monotonic(),codex_prompt=CODEX_DUTY,
                                   shift={k:v for k,v in current.items() if k!="shift"})
        return result

    def save(self,rid,p):
        from turns import channel
        from partners import idle,settings
        prefs={key:p.get(key,"") for key in FIELDS}
        if any(not isinstance(v,str) or len(v)>128 for v in prefs.values()):
            raise ValueError("模型选择无效。")
        with self.ws.room._db() as db:
            old=selection(db,rid)
        if (prefs["model"] or prefs["effort"]) and any(old[k]!=prefs[k] for k in ("model","effort")):
            models=self.catalog["codex"] or self.ws.providers.cli.codex_models()
            found=next((m for m in models if (m["model"]==prefs["model"] if prefs["model"] else m["default"])),None)
            if not found or (prefs["effort"] and prefs["effort"] not in found["efforts"]):
                raise ValueError("请重新读取 Codex 模型并选择可用的思考程度。")
            prefs["model"]=found["model"]
        with self.ws.studio.lock,self.ws.room._db() as db:
            channel(db,rid,True)
            idle(db,rid)
            if not self.ws.studio.desktop_discussion and not settings(db,rid)["desktop_pair"]:
                raise ValueError("请先在本频道一键配置双人讨论。")
            old=selection(db,rid)
            model,effort=prefs["wb_model"],prefs["wb_effort"]
            if (model,effort)!=(old["wb_model"],old["wb_effort"]):
                if (model and model not in self.catalog["wb"]) or (effort and effort not in self.catalog["wb_efforts"].get(model,[])):
                    raise ValueError("请从 WorkBuddy 实际菜单选择模型和思考程度。")
            if duty.shift_state(db)["state"]=="pending":
                raise ValueError("正在等待新班次确认，请稍后再修改。")
            db.execute("INSERT OR REPLACE INTO pair_preferences VALUES(?,?)",(rid,json.dumps(prefs)))
        return "已保存本频道设置。新任务将按此次选择执行。"

    def native(self,p,permit):
        proc=subprocess.Popen([str(Path(__file__).with_name("BuddyLink.exe"))],
                 stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                 creationflags=subprocess.CREATE_NO_WINDOW,close_fds=True)
        try:
            permit(proc.pid)
            out,_=proc.communicate(json.dumps(p).encode("ascii")+b"\n",timeout=36)
            if proc.returncode!=0 or len(out)>32768:
                raise RuntimeError("桌面联动未结束，请确认 WorkBuddy 的接单状态。")
            return json.loads(out)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()

    def start_both(self,rid,permit,*,chat_only=False):
        from turns import channel
        ws=self.ws
        with ws.studio.lock,ws.room._db() as db:
            channel(db,rid,True)
            if db.execute("SELECT 1 FROM jobs WHERE status IN ('running','queued')").fetchone():
                raise ValueError("请等当前任务结束后再开启值班。")
            ready={"codex":any(not o["cards"] for o in duty.offers(db,"codex")),
                   "workbuddy":chat_only or bool(selected_offers(db,selection(db,rid),duty.offers(db,"workbuddy")))}
            pending=duty.shift_state(db)["state"]=="pending"
            for client,title in (("codex","ChatGPT"),("workbuddy","WorkBuddy")):
                if chat_only and client=="workbuddy":
                    continue
                info=ws.clients.get(client,{})
                if paused(ws.room.root,client) or (not ready[client] and
                        (not info.get("registered") or not info.get("launch") or info.get("error"))):
                    raise ValueError("请先在双人设置检查 "+title+" 的安装和连接。")
        if all(ready.values()):
            self.codex_until=0
            return dict(detail="ChatGPT 已在值班，可以继续定稿。" if chat_only else "双方已在值班，可以发送问题。")
        # Finish WorkBuddy's foreground operation before opening ChatGPT.
        if not ready["workbuddy"] and not pending:
            self.workbuddy("start",rid,{},permit)
        if not duty.ready(ws.room,"codex"):
            if time.monotonic()>=self.codex_until:
                try:
                    os.startfile(CODEX_URL)
                except (AttributeError,OSError):
                    raise ValueError("未能打开 ChatGPT，请在双人设置复制口令，发到 ChatGPT 的 Codex 新对话。") from None
                self.codex_until=time.monotonic()+120
            return dict(detail="请在 ChatGPT 的新对话中核对值班口令，点发送。接单后工作台会自动更新。")
        return dict(detail="ChatGPT 已在值班，可以继续定稿。" if chat_only else "ChatGPT 已在值班，正在等 WorkBuddy 接单。")

    def run(self,p,permit):
        ws=self.ws
        if not ws.providers.enabled or ws.providers.preview or os.name!="nt":
            raise ValueError("仅可在本机正式桌面版使用。")
        a=p.get("action")
        rid=p.get("room_id","local")
        fields={"codex":(),"workbuddy":(),"efforts":("wb_model",),"start":("room_id",),"both":("room_id",),"chat":("room_id",),"save":("room_id",*FIELDS)}
        if not isinstance(a,str) or a not in fields or set(p)-{"action",*fields[a]}:
            raise ValueError("模型设置无效。")
        if not self.lock.acquire(False):
            raise ValueError("正在处理上一次操作，请稍候。")
        try:
            self.notice=""
            if a=="save":
                return dict(detail=self.save(rid,p))
            if a=="codex":
                items=ws.providers.cli.codex_models()
                self.catalog=dict(self.catalog,codex=items)
                return dict(detail="已从 Codex 读取 "+str(len(items))+" 个可见模型。")
            if a in ("both","chat"):
                return self.start_both(rid,permit,chat_only=a=="chat")
            return self.workbuddy(a,rid,p,permit)
        except RuntimeError as exc:
            raise ValueError(str(exc)) from None
        except (OSError,subprocess.SubprocessError,KeyError,json.JSONDecodeError):
            raise ValueError("未收到完整结果，请先核对 WorkBuddy 窗口。不会自动重发。") from None
        finally:
            self.lock.release()

    def workbuddy(self,a,rid,p,permit):
        from turns import channel
        from partners import settings
        ws=self.ws
        info=ws.clients.get("workbuddy",{})
        if paused(ws.room.root,"workbuddy") or not info.get("launch"):
            raise ValueError("请先安装 WorkBuddy 桌面版并恢复连接。")
        if a=="start" and not info.get("registered"):
            raise ValueError("请在双人设置中先配置并确认 WorkBuddy 连接。")
        model=p.get("wb_model","")
        if a=="efforts" and model not in self.catalog["wb"]:
            raise ValueError("请先从 WorkBuddy 刷新模型列表。")
        effort=shift=""
        with ws.studio.lock,ws.room._db() as db:
            if db.execute("SELECT 1 FROM jobs WHERE status IN ('running','queued')").fetchone():
                raise ValueError("请等本轮讨论完成后再操作 WorkBuddy。")
            if duty.shift_state(db)["state"]=="pending":
                raise ValueError("上一条值班口令还在等待确认，请勿重复发送。")
            if a=="start":
                channel(db,rid,True)
                if not ws.studio.desktop_discussion and not settings(db,rid)["desktop_pair"]:
                    raise ValueError("请先在本频道一键配置双人讨论。")
                prefs=selection(db,rid)
                model,effort=prefs["wb_model"],prefs["wb_effort"]
                if selected_offers(db,prefs,duty.offers(db,"workbuddy")):
                    return dict(detail="当前已在值班，无需重复开启。")
                shift=secrets.token_hex(8)
                duty.request_shift(db,shift,model,effort)
        if not info.get("running") and not ws._launch("workbuddy"):
            if shift:
                with ws.room._db() as db:
                    duty.cancel_shift(db,shift)
            raise ValueError("无法打开 WorkBuddy，请先打开客户端。")
        result=self.native(dict(action=a,launch=info["launch"],model=model,effort=effort,shift=shift),permit)
        if not result.get("ok"):
            if shift and (result.get("sent") is False or result.get("rejected") is True):
                with ws.room._db() as db:
                    duty.cancel_shift(db,shift)
            self.notice=result["error"]
            raise ValueError(self.notice)
        items=result["models"]
        levels={k:v for k,v in self.catalog["wb_efforts"].items() if k in items}
        if a=="efforts":
            levels[model]=result["efforts"]
        self.catalog=dict(self.catalog,wb=items,wb_current=result["current"],wb_efforts=levels,wb_free=result.get("free",[]))
        if shift:
            with ws.room._db() as db:
                db.execute("UPDATE wb_shifts SET model=? WHERE shift=? AND model=''",(result["current"],shift))
            self.notice="口令已发送，请以工作台的值班状态为准。"
            return dict(detail=self.notice)
        return dict(detail=("已读取当前模型的可选思考程度。" if result["efforts"] else "当前模型未读到可调档位，保留原设置。")
                    if a=="efforts" else "已从 WorkBuddy 读取 "+str(len(items))+" 项。")
