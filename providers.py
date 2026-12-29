"""Dispatch only to a route selected for this job. Secrets never enter browser responses."""
import base64
import ctypes
import hashlib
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
        from wb_login import Login
        self.login_service=Login(self.root,self.enabled and not self.preview)
        self._renew_lock=threading.Lock()
        self._login_generation=0
        self._codex_due=0.0
        self._codex_cancel=None
        self._codex_status=""
        self._watch_stopped=False
        self._watch_key=None
        self._probe=None
        self._watch_due=0
        self._last_probe=0
        self._assistant=dict(state="unconfigured",detail="尚未配置 WorkBuddy 本地助理授权。",checked=0)

    def cancel_login(self):
        with self.lock:
            self._login_generation+=1
            self.login_service.cancel()

    def authorize(self,studio,issuer):
        if not self.enabled or self.preview or paused(self.root,"workbuddy"):
            raise ValueError("请先在正式版启用 WorkBuddy 接入。")
        with self.lock:
            if self._watch_stopped or self.login_service.info()["status"]=="pending":
                raise ValueError("工作台已关闭或正在等待本人授权。")
            self._login_generation+=1
            generation=self._login_generation
            def save(raw):
                # Never switch the WorkBuddy account midway through a running discussion.
                with studio.lock:
                    with self.room._db() as db:
                        if db.execute("SELECT 1 FROM jobs WHERE status IN ('running','queued')").fetchone():
                            raise RuntimeError("有未完成的任务，请在结束后重新登录。")
                    with self.lock:
                        if (self._watch_stopped or generation!=self._login_generation
                            or paused(self.root,"workbuddy") or not raw.startswith("BCOAUTH1:")):
                            raise RuntimeError("授权已停止。")
                        updated=self._store_login(raw,"openapi")
                        self._gate_assistant(updated)
                        self.watch(force=True)
            try:
                result=self.login_service.start(issuer,save)
            except RuntimeError as exc:
                raise ValueError(str(exc)) from None
            return dict(detail=result["detail"])

    def _store_login(self,raw,route):
        if len(raw.encode("utf-8"))>38000:
            raise ValueError("授权响应过长。")
        data=dict(route=route,sealed=base64.b64encode(protect(raw.encode())).decode("ascii"))
        self._store_provider(self.root/"workbuddy.provider",data)
        return data

    def _assistant_key(self,sealed,cancel):
        # Serialize refreshes and always read the newest DPAPI-protected token inside the lock.
        # A config change while the network is in flight invalidates its result.
        with self._renew_lock:
            with self.lock:
                current=self.settings("workbuddy")
                if cancel.is_set() or self._watch_stopped or paused(self.root,"workbuddy") or not sealed:
                    raise RuntimeError("WorkBuddy 已暂停或授权已清除。")
                generation=self._login_generation
                if current.get("sealed")!=sealed:
                    raise RuntimeError("本地助理授权已更新，请重新检查。")
            raw=protect(base64.b64decode(sealed,validate=True),True).decode()
            if not raw.startswith("BCOAUTH1:"):
                return raw
            if not self.enabled or self.preview:
                raise RuntimeError("本地助理暂不可用。")
            def refresh(replacement):
                with self.lock:
                    if (self._watch_stopped or cancel.is_set() or paused(self.root,"workbuddy")
                        or generation!=self._login_generation or current!=self.settings("workbuddy")):
                        raise RuntimeError("授权已变更。")
                    route=current.get("route","auto")
                    data=self._store_login(replacement,route)
                    # Renewal of the same login is not a new grant. Retain the in-flight liveness probe.
                    if self._watch_key and self._watch_key[0]==route:
                        self._watch_key=(route,hashlib.sha256(data["sealed"].encode()).digest())
            return self.login_service.token(raw,refresh)

    @staticmethod
    def _store_provider(path,out):
        temp=path.with_suffix("."+secrets.token_hex(10)+".tmp")
        try:
            with temp.open("xb") as f:
                f.write(json.dumps(out).encode())
                f.flush()
                os.fsync(f.fileno())
            os.replace(temp,path)
        finally:
            temp.unlink(missing_ok=True)

    def _gate_assistant(self,opt):
        """Called with self.lock held. Invalidate old results on any change of scope."""
        sealed=opt.get("sealed","")
        route=opt.get("route","auto")
        state="inactive"
        key=None
        if self._watch_stopped:
            detail="已停止检测 WorkBuddy 本地助理。"
        elif not self.enabled or self.preview:
            detail="预览或隔离模式不连接 WorkBuddy 本地助理。"
        elif paused(self.root,"workbuddy"):
            detail="WorkBuddy 已暂停，请在连接管理中重新启用。"
        elif route not in ("auto","openapi"):
            detail="当前接单方式未启用 WorkBuddy 本地助理。"
        elif opt.get("error"):
            state,detail="error","无法读取本地助理授权，请在助手设置中重新配置。"
        elif not sealed:
            state,detail="unconfigured","请在助手设置中配置本人授权的 WorkBuddy 本地助理访问令牌。"
        else:
            key=(route,hashlib.sha256(sealed.encode("utf-8","surrogatepass")).digest())
            detail="已保存本地助理授权，等待在线检测。"
        if key is None or key!=self._watch_key:
            if self._probe:
                cancel,done=self._probe
                cancel.set()
                done.set()
                self._probe=None
            self._watch_key=key
            self._watch_due=self._last_probe=0
            self._assistant=dict(state=state,detail=detail,checked=0)
        return key is not None

    def _probe_once(self,cancel,sealed):
        """One status GET only. No opaque server message or credential reaches the UI."""
        from wb_direct import AuthorizationError, WorkBuddy
        try:
            if cancel.is_set():
                return
            try:
                token=self._assistant_key(sealed,cancel)
                if not token:
                    raise ValueError()
            except Exception:
                return "error","本地助理授权或续期暂不可用，请检查授权服务或在助手设置中重新授权。",60
            if cancel.is_set():
                return
            online=WorkBuddy(token).check(cancel)
            if online is True:
                return "online","WorkBuddy 本地助理在线，收发结果以本次任务回执为准。",60
            if online is False:
                return "offline","本地助理离线，请打开 WorkBuddy、登录并启用本地助理。工作台会自动复查。",20
        except AuthorizationError:
            return "error","本地助理授权失效或权限不足，请本人重新授权读取和发送消息并更新访问令牌。",300
        except Exception:
            pass
        return "error","暂时无法检测 WorkBuddy 本地助理，请检查网络和授权。工作台会自动复查。",20

    def _watch_worker(self,probe,sealed):
        cancel,done=probe
        try:
            result=self._probe_once(cancel,sealed)
            with self.lock:
                if self._probe is not probe or cancel.is_set() or not result:
                    return
                self._gate_assistant(self._watch_options())
                if self._probe is not probe:
                    return
                state,detail,interval=result
                self._last_probe=time.monotonic()
                self._watch_due=self._last_probe+interval
                self._assistant=dict(state=state,detail=detail,checked=time.time())
                self._probe=None
        finally:
            done.set()

    def watch_codex(self,force=False):
        """Only the configured Windows CLI checks its own login. Never expose its raw output."""
        with self.lock:
            if (self._watch_stopped or self.preview or not self.enabled or os.name!="nt" or
                not self.manager.native or getattr(self.cli,"native",False) is not True
                or paused(self.root,"codex")):
                if self._codex_cancel:
                    self._codex_cancel.set()
                self._codex_status=""
                self._codex_due=0.0
                return
            if self._codex_cancel or (not force and time.monotonic()<self._codex_due):
                return
            cancel=self._codex_cancel=threading.Event()
            self._codex_status="正在检查 Codex 登录状态。"

            def check():
                ready=None
                try:
                    ready=self.cli.login_status(cancel)
                except Exception:
                    pass
                with self.lock:
                    self._codex_cancel=None
                    if not cancel.is_set() and not self._watch_stopped:
                        self._codex_due=time.monotonic()+(300 if ready is True else 45)
                        self._codex_status=("Codex 已检测到登录，实际接单以回复为准。" if ready is True else
                                            "Codex 尚未登录，请在官方窗口完成登录。" if ready is False else
                                            "暂时无法核实 Codex 登录，请确认安装及授权。")
            try:
                threading.Thread(target=check,daemon=True,name="BridgeChat-CodexStatus").start()
            except RuntimeError:
                self._codex_cancel=None
                self._codex_due=time.monotonic()+45
                self._codex_status="暂时无法检查 Codex 登录。"

    def _watch_options(self):
        if self._watch_stopped or not self.enabled or self.preview or paused(self.root,"workbuddy"):
            return {}
        return self.settings("workbuddy")

    def watch(self,force=False):
        """Start a single non-blocking probe when due. The main loop drives retries."""
        with self.lock:
            opt=self._watch_options()
            if not self._gate_assistant(opt) or self._probe:
                return False
            if not force and time.monotonic()<self._watch_due:
                return False
            self._probe=threading.Event(),threading.Event()
            self._assistant=dict(state="checking",detail="正在检测 WorkBuddy 本地助理是否在线。",
                                 checked=self._assistant["checked"])
            try:
                threading.Thread(target=self._watch_worker,args=(self._probe,opt["sealed"]),
                                 name="BridgeChat-AssistantStatus",daemon=True).start()
            except RuntimeError:
                self._probe=None
                self._assistant=dict(state="error",detail="暂时无法启动本地助理检测，请稍后重试。",checked=0)
                self._watch_due=time.monotonic()+20
                return False
            return True

    def stop_watch(self):
        with self.lock:
            self._watch_stopped=True
            self.watch_codex()
            self.cancel_login()
            self._gate_assistant({})

    def check_assistant(self):
        """Before a transcript turn, share an in-flight check or use a fresh online result."""
        with self.lock:
            if not self._gate_assistant(self._watch_options()):
                raise RuntimeError(self._assistant["detail"])
            now=time.monotonic()
            state=self._assistant["state"]
            if state=="online" and now-self._last_probe<30:
                return True
            if state in ("offline","error") and now<self._watch_due:
                raise RuntimeError(self._assistant["detail"])
            if not self._probe:
                self.watch(force=True)
            if not self._probe:
                raise RuntimeError(self._assistant["detail"])
            cancel,done=self._probe
        if not done.wait(14):
            raise RuntimeError("本地助理在线检测超时，请检查网络后重试。")
        with self.lock:
            self._gate_assistant(self._watch_options())
            if cancel.is_set():
                raise RuntimeError("本地助理授权或接单方式已变更，请重新检查。")
            if self._assistant["state"]!="online":
                raise RuntimeError(self._assistant["detail"])
            return True

    def settings(self,actor):
        if actor not in ("workbuddy","openai","deepseek"):
            return {}
        p=self.root/(actor+".provider")
        try:
            if p.is_symlink():
                raise ValueError()
            if not p.is_file():
                return {}
            info=p.stat()
            if info.st_size>65536 or info.st_nlink!=1:
                raise ValueError()
            obj=json.loads(p.read_bytes())
            if type(obj) is dict and all(isinstance(val,str) for val in obj.values()):
                if actor=="workbuddy":
                    # A damaged configuration cannot pass arbitrary text as a UI
                    # status or route. Only BridgeChat's two persisted fields apply.
                    if obj.get("route","auto") not in ("auto","desktop","wbcode","openapi"):
                        raise ValueError()
                    return {k:obj[k] for k in ("route","sealed") if k in obj}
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
            if actor=="workbuddy":
                if secret.strip().startswith("BCOAUTH1:"):
                    raise ValueError("请使用本地助理授权入口。")
                self.cancel_login()
            path=self.root/(actor+".provider")
            if p.get("clear",False):
                path.unlink(missing_ok=True)
                if actor=="workbuddy":
                    self._gate_assistant({})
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
            self._store_provider(path,out)
            if actor=="workbuddy":
                self._gate_assistant(out)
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
                        self._gate_assistant(opt)
                        item["assistant"]=self._assistant.copy()
                        item["login_service"]=self.login_service.info()
                        item.update(kind="workbuddy",route=opt.get("route","auto"),wbcode=present,
                                    configured=bool(opt.get("sealed")),waiting=duty.ready(self.room,actor))
                        sel=self.wb_channel(item)
                        item["available"]=bool(sel)
                        item["detail"]=("接单方式 · "+sel[1]+("，调用时核实账号和权限。" if sel[0]!="desktop" else "，仅限本次值班。")
                                        if sel else "请开启桌面值班，或在助手设置安装并登录 WorkBuddy Code CLI。")
                    elif actor=="codex":
                        item["waiting"]=duty.ready(self.room,actor)
                        if self._codex_status and present:
                            item.update(login_status=self._codex_status,detail=self._codex_status)
                        if not present and item["waiting"]:
                            item.update(available=True,detail="Codex 桌面值班已就绪。")
                    if tool in self.install_log:
                        item["install_note"]=self.install_log[tool]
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
                key=(self._assistant_key(opt["sealed"],cancel) if route=="openapi" else
                     protect(base64.b64decode(opt["sealed"],validate=True),True).decode())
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
                result=self.cli.login(tool)
                if tool=="codex":
                    self._codex_due=time.monotonic()+12
                return dict(detail=result)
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
