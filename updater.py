"""Signed, anonymous GitHub releases. Only a compatible static asset set can be switched live."""
import base64
import hashlib
import io
import json
import os
import re
import subprocess
import tempfile
import threading
import time
import zipfile
from edition import STATIC, VERSION, EXE, UI, fingerprint
from release_feed import Feed, REPO
from signature import verify

PERIOD=60
LIMITS={UI:8<<20,EXE:128<<20}
BAD="更新签名或文件校验未通过，已保留当前版本。"

def version(text):
    if not isinstance(text,str) or not re.fullmatch(r"(?:0|[1-9]\d{0,7})(?:\.(?:0|[1-9]\d{0,7})){2}",text,re.ASCII):
        raise RuntimeError(BAD)
    return tuple(map(int,text.split(".")))

def checksum(data):
    return hashlib.sha256(data).hexdigest()

def inspect_manifest(raw,sig,tag=None):
    if len(raw)>32768 or not verify(raw,sig):
        raise RuntimeError(BAD)
    try:
        obj=json.loads(raw)
        if obj["project"]!=REPO or obj["schema"]!=1 or obj["platform"]!="win-x64":
            raise ValueError
        version(obj["version"])
        if tag is not None and "v"+obj["version"]!=tag:
            raise ValueError
        if not re.fullmatch("[a-f0-9]{64}",obj["backend"]):
            raise ValueError
        for name,limit in LIMITS.items():
            info=obj["files"][name]
            if type(info["size"]) is not int or not 1<=info["size"]<=limit or not re.fullmatch("[a-f0-9]{64}",info["sha256"]):
                raise ValueError
        return obj
    except (TypeError,KeyError,ValueError,RecursionError):
        raise RuntimeError(BAD) from None

def check(data,record):
    if len(data)!=record["size"] or checksum(data)!=record["sha256"]:
        raise RuntimeError(BAD)

def load_ui(data,record):
    check(data,record)
    with zipfile.ZipFile(io.BytesIO(data)) as package:
        if sorted(package.namelist())!=sorted(STATIC) or sum(i.file_size for i in package.infolist())>16<<20:
            raise RuntimeError(BAD)
        files={name:package.read(name) for name in STATIC}
        if not all(files.values()):
            raise RuntimeError(BAD)
        for name in ("index.html","app.js","style.css"):
            files[name].decode("utf-8")
        return files

def atomic(path,data):
    with tempfile.NamedTemporaryFile(prefix="update-",dir=path.parent,delete=False) as temp:
        name=temp.name
        temp.write(data)
        temp.flush()
        os.fsync(temp.fileno())
    try:
        os.replace(name,path)
    finally:
        if os.path.exists(name):
            os.unlink(name)

def run_setup(path):
    if os.name!="nt":
        raise OSError
    # The signed per-user NSIS installer owns maintenance, rollback and relaunch.
    return subprocess.Popen([str(path),"/S","/BRIDGEUPDATE"],cwd=path.parent,close_fds=True)

class Updater:
    def __init__(self,workspace,feed=None,launch=run_setup):
        self.desk=workspace
        self.supported=feed is not None or (workspace.manager.native and os.name=="nt" and not workspace.providers.preview)
        self.feed=feed or Feed()
        self.launch=launch
        self.folder=workspace.data/"updates"
        self.check_flag=self.folder/"checks-off"
        self.auto_flag=self.folder/"install-off"
        self.cache=self.folder/"interface.bundle"
        self.previous=self.folder/"interface.previous"
        self.marker=self.folder/"restarting"
        self.lock=threading.RLock()
        self.assets={}
        self.version=VERSION
        self.status="idle"
        self.detail="尚未检查更新。" if self.supported else "隔离预览不检查更新。"
        self.latest=self.kind=""
        self.pending=None
        self.worker=None
        self.next=0
        self.generation=0
        self.manual=False
        self.blocked=False
        self.installer=None
        self.automatic=self.enabled=False
        if self.supported:
            try:
                self.folder.mkdir(parents=True,exist_ok=True)
                if self.folder.is_symlink() or self.folder.is_junction():
                    raise OSError
                self.enabled=not self.check_flag.exists()
                self.automatic=not self.auto_flag.exists()
                self.restore()
            except Exception:
                self.status="error"
                self.detail="上次更新未能载入，已使用内置界面，当前可继续工作。"

    def restore(self):
        if self.marker.is_file():
            expected=self.marker.read_text(encoding="ascii")
            self.marker.unlink()
            if version(expected)>version(VERSION):
                self.auto_flag.touch()
                self.automatic=False
                self.status="error"
                self.detail="上次完整更新未生效。请手动检查更新，或从 GitHub 下载最新版。"
                self.next=time.monotonic()+PERIOD
        if not self.cache.is_file():
            return
        try:
            self.restore_ui(self.cache)
        except Exception:
            self.restore_ui(self.previous)
            if not self.assets:
                raise RuntimeError(BAD)
            atomic(self.cache,self.previous.read_bytes())
            self.status,self.detail="error","界面缓存校验失败，已恢复上一个可用界面。"

    def restore_ui(self,path):
        if path.stat().st_size>12<<20:
            raise RuntimeError(BAD)
        raw,sig,data=[base64.b64decode(s,validate=True) for s in json.loads(path.read_bytes())]
        obj=inspect_manifest(raw,sig)
        if version(obj["version"])<=version(VERSION) or obj["backend"]!=fingerprint():
            path.unlink()
            return
        self.assets=load_ui(data,obj["files"][UI])
        self.version=obj["version"]

    def snapshot(self):
        with self.lock:
            return dict(version=self.version,base=VERSION,revision=self.version,latest=self.latest,
                        enabled=self.enabled,automatic=self.automatic,status=self.status,kind=self.kind,detail=self.detail)

    def busy(self):
        pair=getattr(self.desk,"pairs",None)
        if self.desk.providers.downloads or self.desk.check_lock.locked() or (pair and pair.lock.locked()):
            return True
        with self.desk.room._db() as db:
            return bool(db.execute("SELECT 1 FROM jobs WHERE status IN ('running','queued') LIMIT 1").fetchone())

    def start(self,manual):
        if self.worker and self.worker.is_alive():
            return
        self.next=time.monotonic()+PERIOD
        self.status="checking"
        self.detail="正在检查 GitHub 正式版…"
        self.manual=manual
        self.latest=self.kind=""
        self.pending=None
        self.generation+=1
        self.worker=threading.Thread(target=self.fetch,args=(self.generation,),daemon=True,name="BridgeChat-update")
        self.worker.start()

    def valid(self,seq):
        return seq==self.generation and not self.desk.stopped.is_set()

    def fetch(self,seq):
        try:
            # A lightweight HEAD avoids spending anonymous API quota on unchanged releases.
            hint=None
            if not self.manual and hasattr(type(self.feed),"latest_tag"):
                hint=self.feed.latest_tag()
            if hint and version(hint[1:])<=version(self.version):
                rel={"tag":hint}
            else:
                rel=self.feed.latest()
                if hint and hint!=rel["tag"]:
                    raise RuntimeError("GitHub 正在同步新版，请稍后重试。")
            tag=rel["tag"]
            if not tag.startswith("v"):
                raise RuntimeError(BAD)
            if version(tag[1:])<=version(self.version):
                with self.lock:
                    if self.valid(seq):
                        self.status,self.detail="current","当前已是最新版本。"
                return
            ids=rel["assets"]
            raw=self.feed.download(ids["manifest.json"],32768)
            sig=self.feed.download(ids["manifest.sig"],384)
            obj=inspect_manifest(raw,sig,tag)
            ui=obj["backend"]==fingerprint()
            name=UI if ui else EXE
            record=obj["files"][name]
            with self.lock:
                if not self.valid(seq):
                    return
                self.latest=obj["version"]
                self.kind="ui" if ui else "full"
                self.detail="已验证发布签名，正在获取"+("界面包…" if ui else "完整更新…")
            data=self.feed.download(ids[name],record["size"])
            check(data,record)
            if ui:
                load_ui(data,record)
            elif data[:2]!=b"MZ":
                raise RuntimeError(BAD)
            with self.lock:
                if not self.valid(seq):
                    return
                self.pending=(raw,sig,data)
                self.status="ready"
                self.detail=("界面已就绪，刷新后生效。" if ui else "完整更新已就绪，安装后工作台会重新打开。")
        except Exception as exc:
            with self.lock:
                if self.valid(seq):
                    self.status="error"
                    self.next=time.monotonic()+5*PERIOD
                    self.detail=str(exc) if isinstance(exc,RuntimeError) else "暂时无法取得完整更新，已保留当前版本。"

    def apply(self,auto):
        if self.status not in ("waiting","ready") or not self.pending:
            raise ValueError("目前没有可用更新。")
        if auto and not(self.enabled and self.automatic):
            raise ValueError("自动更新已关闭。")
        if self.busy():
            self.status="waiting"
            self.detail="当前有任务或安装正在进行，空闲后可更新。"
            raise ValueError(self.detail)
        try:
            raw,sig,data=self.pending
            obj=inspect_manifest(raw,sig,"v"+self.latest)
            if version(self.latest)<=version(self.version):
                raise RuntimeError(BAD)
            if self.kind=="ui":
                if obj["backend"]!=fingerprint():
                    raise RuntimeError(BAD)
                files=load_ui(data,obj["files"][UI])
                payload=json.dumps([base64.b64encode(s).decode() for s in self.pending]).encode()
                if self.assets and self.cache.is_file() and self.cache.stat().st_size<=12<<20:
                    atomic(self.previous,self.cache.read_bytes())
                atomic(self.cache,payload)
                self.assets=files
                self.version=self.latest
                self.status="updated"
                self.detail="新界面已载入，页面将在编辑结束后刷新。"
            else:
                record=obj["files"][EXE]
                check(data,record)
                path=self.folder/("BridgeChat-"+self.latest+"-Setup.exe")
                atomic(path,data)
                check(path.read_bytes(),record)
                atomic(self.marker,self.latest.encode("ascii"))
                self.installer=self.launch(path)
                self.blocked=True
                self.status="applying"
                self.detail="正在安装，完成后工作台会重新打开。"
            self.pending=None
        except Exception:
            self.marker.unlink(missing_ok=True)
            self.status="error"
            self.next=float("inf")
            self.detail="更新应用失败，请检查磁盘空间或从 GitHub 下载完整安装包。"
            raise ValueError(self.detail) from None

    def handle(self,action):
        if not self.supported:
            raise ValueError("隔离环境不执行更新。")
        with self.desk.studio.lock,self.lock:
            if self.blocked:
                raise ValueError("正在安装更新。")
            if action=="check":
                self.start(True)
            elif action in ("disable","enable","auto_on","auto_off"):
                cron=action in ("disable","enable")
                flag=self.check_flag if cron else self.auto_flag
                if action in ("disable","auto_off"):
                    flag.touch()
                else:
                    flag.unlink(missing_ok=True)
                self.enabled=not self.check_flag.exists()
                self.automatic=not self.auto_flag.exists()
                if action=="disable" and self.status=="checking" and not self.manual:
                    self.generation+=1
                    self.status,self.detail="idle","已关闭自动检查。"
                if action=="enable":
                    self.next=0
            elif action in ("apply","auto_apply"):
                self.apply(action=="auto_apply")
            else:
                raise ValueError("未知的更新操作。")
            return self.snapshot()

    def tick(self):
        if not self.supported or self.desk.stopped.is_set():
            return
        with self.desk.studio.lock,self.lock:
            if self.blocked:
                if self.installer.poll() is not None:
                    self.status,self.detail="error","安装程序已退出，请检查应用安装策略并手动更新。"
                    self.blocked=False
                    self.next=float("inf")
                    self.marker.unlink(missing_ok=True)
                return
            if self.status=="waiting" and not self.busy():
                self.status,self.detail="ready","更新已就绪，可以安装。"
            if self.status=="ready" and self.kind=="ui" and self.enabled and self.automatic:
                try:
                    self.apply(True)
                except ValueError:
                    pass
            elif self.enabled and time.monotonic()>=self.next and self.status not in ("ready","waiting","checking"):
                self.start(False)
