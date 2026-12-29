"""Dispatch only to a route selected for this job. Secrets never enter browser responses."""
import base64
import ctypes
import http.client
import json
import os
import re
import secrets
import threading
import time
import ssl
from pathlib import Path
import duty
from room import paused, _UNSAFE
from turns import NAMES, PEERS

MODELS={"openai":"gpt-5-mini","deepseek":"deepseek-flash"}
SITES={"grok":"https://grok.com/","muse":"https://agent.meta.ai/",
       "chatgpt":"https://chatgpt.com/","grokbot":"https://grok.com/",
       "openai":"https://platform.openai.com/","deepseek":"https://platform.deepseek.com/"}


class Blob(ctypes.Structure):
    _fields_=[("size",ctypes.c_uint32),("data",ctypes.c_void_p)]


def protect(raw,decrypt=False):
    if os.name!="nt":
        raise ValueError("仅可在本人 Windows 账户保存凭据。")
    store=ctypes.create_string_buffer(raw)
    src=Blob(len(raw),ctypes.addressof(store))
    out=Blob()
    crypto=ctypes.WinDLL("crypt32")
    op=crypto.CryptUnprotectData if decrypt else crypto.CryptProtectData
    if not op(ctypes.byref(src),None,None,None,None,1,ctypes.byref(out)):
        raise ValueError("当前 Windows 用户无法使用此凭据，请重新设置。")
    try:
        return ctypes.string_at(out.data,out.size)
    finally:
        ctypes.memset(out.data,0,out.size)
        ctypes.WinDLL("kernel32").LocalFree(ctypes.c_void_p(out.data))


def completion(actor,model,secret,prompt,cancel):
    if actor not in MODELS or not secret or secret in prompt:
        raise RuntimeError("请核对 API 配置与正文。")
    if actor=="openai":
        host,path="api.openai.com","/v1/responses"
        payload=dict(model=model,input=prompt,store=False,max_output_tokens=5000)
    else:
        host,path="api.deepseek.com","/chat/completions"
        payload=dict(model=model,messages=[dict(role="user",content=prompt)],stream=False,max_tokens=5000)
    ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.load_default_certs()
    result=[]
    done=threading.Event()
    def send():
        client=None
        try:
            client=http.client.HTTPSConnection(host,timeout=150,context=ctx)
            if cancel.is_set():
                return
            client.request("POST",path,body=json.dumps(payload).encode(),headers={
                "Content-Type":"application/json","Authorization":"Bearer "+secret})
            res=client.getresponse()
            if res.status!=200:
                result.append(RuntimeError(f"{NAMES[actor]} 请求未完成（HTTP {res.status}）。请检查模型、权限与可用额度。"))
                return
            body=json.loads(res.read(2_000_000))
            if actor=="openai":
                if body.get("status") not in ("completed",None):
                    raise ValueError()
                out="\n".join(c["text"] for item in body["output"] if item.get("type")=="message"
                    for c in item["content"] if c.get("type")=="output_text")
            else:
                entry=body["choices"][0]
                if entry.get("finish_reason") not in ("stop",None):
                    raise ValueError()
                out=entry["message"]["content"]
            if not isinstance(out,str) or secret in out:
                raise ValueError()
            result.append(out)
        except Exception:
            result.append(RuntimeError("未取得完整答复，请核对网络和服务商状态。系统不会自动重复请求。"))
        finally:
            try:
                if client is not None:
                    client.close()
            finally:
                done.set()
    threading.Thread(target=send,daemon=True).start()
    until=time.monotonic()+180
    while not done.wait(.2):
        if cancel.is_set() or time.monotonic()>until:
            raise RuntimeError("已停止等待 API 答复。")
    if not result or isinstance(result[0],Exception):
        raise result[0] if result else RuntimeError("已停止。")
    return result[0]


class Providers:
    preview=False
    def __init__(self,manager,room,cli=None):
        self.manager,self.room=manager,room
        self.root=room.root
        self.enabled=bool(manager.native and os.name=="nt")
        self.cli=cli
        if self.enabled and cli is None:
            from cli_agents import CliAgents
            self.cli=CliAgents(manager.home,manager.local,manager.roaming,self.root,native=True)
        self.lock=threading.RLock()
        self.downloads={}
        self.install_log={}
        self.cache={}
        self.next=0
        self.grokbot=None

    def settings(self,actor):
        if actor not in ("workbuddy","openai","deepseek"):
            return {}
        p=self.root/(actor+".provider")
        if not p.is_file():
            return {}
        try:
            obj=json.loads(p.read_bytes())
            if type(obj) is dict and all(isinstance(val,str) for val in obj.values()):
                return obj
        except Exception:
            pass
        return {"error":"请重新配置此助手。"}

    def configure(self,p):
        if not self.enabled:
            raise ValueError("隔离环境不接受凭据。")
        actor=p.get("actor")
        if actor not in ("workbuddy","openai","deepseek"):
            raise ValueError("请选择要配置的助手。")
        secret=p.get("secret","")
        model=p.get("model","")
        route=p.get("route","auto")
        if (not all(isinstance(v,str) for v in (secret,model,route))
            or type(p.get("clear",False)) is not bool):
            raise ValueError("设置格式无效。")
        with self.lock:
            path=self.root/(actor+".provider")
            if p.get("clear",False):
                path.unlink(missing_ok=True)
                return dict(detail="已清除本版保存的该项设置，不影响客户端的独立登录。")
            out={}
            if actor=="workbuddy":
                if route not in ("desktop","wbcode","openapi","auto"):
                    raise ValueError("请核对 WorkBuddy 接单方式。")
                out["route"]=route
            else:
                model=model.strip() or MODELS[actor]
                if (not re.fullmatch(r"[a-zA-Z0-9._:/-]{1,96}",model) or _UNSAFE.search(model)
                        or (secret.strip() and secret.strip() in model)):
                    raise ValueError("请使用服务商的正式模型标识。")
                out["model"]=model
            if secret.strip():
                if not re.fullmatch(r"[!-~]{8,8192}",secret.strip()):
                    raise ValueError("请检查凭据是否完整，注意不要带空格。")
                out["sealed"]=base64.b64encode(protect(secret.strip().encode())).decode()
            else:
                out["sealed"]=self.settings(actor).get("sealed","")
            if not out["sealed"] and (actor!="workbuddy" or route=="openapi"):
                raise ValueError("需要由使用者自行提供对应的授权。")
            temp=path.with_suffix("."+secrets.token_hex(10)+".tmp")
            try:
                with temp.open("xb") as f:
                    f.write(json.dumps(out).encode())
                    f.flush()
                    os.fsync(f.fileno())
                os.replace(temp,path)
            finally:
                temp.unlink(missing_ok=True)
        return dict(detail="已保存到本机，登录和调用权限需由本人确认。")

    def _detect(self):
        if time.monotonic()<self.next:
            return
        for key in ("codex","wbcode","antigravity","grokbuild"):
            try:
                info=self.cli.inspect(key) if self.cli else {}
            except Exception:
                info=dict(detail="检测失败，请确认官方命令行工具和安装路径。")
            self.cache[key]=info
        if self.enabled:
            bases=[self.manager.local/"Programs"]
            bases.extend(Path(os.environ[k]) for k in ("ProgramFiles","ProgramFiles(x86)") if os.environ.get(k))
            self.grokbot=next((p for b in bases for n in ("Grok Bot","GrokBot") for p in [b/n/(n+".exe")]
                               if p.is_absolute() and p.is_file() and not p.is_symlink()),None)
        self.next=time.monotonic()+8

    def inspect(self):
        with self.lock:
            self._detect()
            agents={}
            for actor in NAMES:
                if actor=="user":
                    continue
                item=dict(available=False,detail="",kind="cli",url=SITES.get(actor,""),model="",
                          configured=False,login=False,can_login=False,installable=False)
                opt=self.settings(actor)
                if actor in PEERS:
                    item.update(kind="web",native=bool(actor=="grokbot" and self.grokbot),
                                detail="使用自己的账号打开，答复由本人选择录入。")
                elif actor in MODELS:
                    item.update(kind="api",model=opt.get("model",MODELS[actor]),configured=bool(opt.get("sealed")),
                                available=bool(opt.get("sealed")),detail="已保存本机凭据，首次调用核实权限。" if opt.get("sealed")
                                else "请使用自己的 API 凭据。调用可能产生费用。")
                else:
                    tool="wbcode" if actor=="workbuddy" else actor
                    info=self.cache[tool]
                    present=bool(info.get("available"))
                    item.update(available=present,configured=present,url=info.get("url",""),
                                detail=info.get("detail","未检测到可用的命令行工具。"),
                                can_login=bool(info.get("can_login")),login=bool(info.get("can_login")),
                                installable=bool(self.enabled and tool in ("wbcode","codex") and not present
                                                 and tool not in self.downloads))
                    if actor=="workbuddy":
                        item.update(kind="workbuddy",route=opt.get("route","auto"),wbcode=present,
                                    configured=bool(opt.get("sealed")),waiting=duty.ready(self.room,actor))
                        sel=self.wb_channel(item)
                        item["available"]=bool(sel)
                        item["detail"]=("接单方式 · "+sel[1]+("，调用时核实账号和权限。" if sel[0]!="desktop" else "，仅限本次值班。")
                                        if sel else "请开启桌面值班，或在助手设置安装并登录 WorkBuddy Code CLI。")
                    elif actor=="codex":
                        item["waiting"]=duty.ready(self.room,actor)
                        if not present and item["waiting"]:
                            item.update(available=True,detail="Codex 桌面值班已就绪。")
                    if tool in self.install_log:
                        item["detail"]=self.install_log[tool]+" "+item["detail"]
                    if actor in ("codex","workbuddy") and paused(self.root,actor):
                        item.update(available=False,detail="已暂停，请在连接管理中重新启用。")
                if opt.get("error"):
                    item.update(available=False,detail=opt["error"])
                agents[actor]=item
            return agents

    @staticmethod
    def wb_channel(info):
        for key,valid,title in (("desktop",info["waiting"],"WorkBuddy 桌面值班"),
                               ("openapi",info["configured"],"WorkBuddy 本地助理"),
                               ("wbcode",info["wbcode"],"WorkBuddy Code CLI")):
            if valid and info["route"] in ("auto",key):
                return key,title
        return None

    def select(self,actors):
        now=self.inspect()
        selected={}
        missing=[NAMES[a]+" 暂不能接单。"+now[a]["detail"] for a in sorted(actors) if not now[a]["available"]]
        if missing:
            raise RuntimeError(" ".join(missing))
        for actor in sorted(actors):
            info=now[actor]
            if actor=="workbuddy":
                pair=self.wb_channel(info)
            elif actor in MODELS:
                pair=("api",info["model"])
            elif actor=="codex" and not self.cache[actor].get("available") and info.get("waiting"):
                pair=("desktop","Codex 桌面值班")
            else:
                pair=(actor,NAMES[actor]+" CLI")
            selected[actor]=pair
        return selected

    def call(self,actor,route,prompt,cancel,jid,*,connectors=()):
        if cancel.is_set() or (actor in ("codex","workbuddy") and paused(self.root,actor)):
            raise RuntimeError("接单已暂停。")
        if route=="desktop":
            return duty.submit(self.room,actor,prompt,cancel,jid)
        if route in ("api","openapi"):
            opt=self.settings(actor)
            try:
                key=protect(base64.b64decode(opt["sealed"],validate=True),True).decode()
                if not key:
                    raise ValueError()
            except Exception:
                raise RuntimeError("无法使用本机授权，请本人在助手设置重新配置。") from None
            if route=="openapi":
                from wb_direct import WorkBuddy
                return WorkBuddy(key).run(prompt,cancel,connectors=connectors) if connectors else WorkBuddy(key).run(prompt,cancel)
            if key in opt.get("model",""):
                raise RuntimeError("请检查模型名称。")
            return completion(actor,opt["model"],key,prompt,cancel)
        return self.cli.run(route,prompt,cancel,timeout=180)

    def manage(self,name,p):
        if not self.enabled or self.preview:
            raise ValueError("预览中不会打开真实客户端或更改账号。")
        actor=p.get("actor")
        if name=="configure":
            return self.configure(p)
        if name=="launch_peer" and actor=="grokbot" and self.grokbot and self.grokbot.is_file():
            os.startfile(str(self.grokbot))
            return {}
        tool="wbcode" if actor=="workbuddy" else actor
        if tool not in ("codex","wbcode","antigravity","grokbuild"):
            raise ValueError("不支持此助手。")
        self.next=0
        if name=="login":
            try:
                return dict(detail=self.cli.login(tool))
            except RuntimeError as exc:
                raise ValueError(str(exc)) from None
        if name!="install" or tool not in ("codex","wbcode"):
            raise ValueError("请在官方网站安装该客户端。")
        def download():
            from dependencies import install
            msg="安装未完成，请检查磁盘空间与网络。"
            try:
                msg=install(tool,self.root)
            except RuntimeError as exc:
                msg=str(exc)
            finally:
                with self.lock:
                    self.next=0
                    self.install_log[tool]=msg
                    self.downloads.pop(tool,None)
        with self.lock:
            if self.inspect()[actor].get("installable"):
                self.install_log[tool]="正在下载并验证官方命令行工具，请保持工作台打开。"
                worker=threading.Thread(target=download,daemon=True)
                self.downloads[tool]=worker
                worker.start()
                return dict(detail=self.install_log[tool])
        raise ValueError("已在安装或检测到可用工具，请稍后查看状态。")
