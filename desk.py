"""Local-only workspace service. The two stdio adapters work without this process."""
from __future__ import annotations

import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import secrets
import sqlite3
import subprocess
import threading
import time

from bridge import HERE, CLIENTS, probe
from platform_win import Instance, active_apps, is_running, launch_app
from room import Room
from providers import Providers
from turns import Studio
from updater import Updater
from pairing import PairOptions

ASSETS = {
    "index.html": "text/html; charset=utf-8", "style.css": "text/css; charset=utf-8",
    "app.js": "text/javascript; charset=utf-8", "bridgechat_icon.png": "image/png",
    "avatar_codex.jpg": "image/jpeg", "studio_backdrop.jpg": "image/jpeg",
    "studio_backdrop_dark.jpg": "image/jpeg", "bridgechat.ico": "image/x-icon"
}
ASSETS.update({"avatar_"+key+".jpg":"image/jpeg" for key in ("antigravity","muse","grok","grokbot","chatgpt_web")})
IDLE_TIMEOUT = 600


class Workspace:
    def __init__(self, data, manager, launch=launch_app, apps=active_apps, check=probe, provider_factory=None):
        self.data, self.manager = data, manager
        self.launch, self.apps, self.check = launch, apps, check
        self.room = Room(data)
        self.providers = (provider_factory or Providers)(manager, self.room)
        self.studio = Studio(self.room, self.providers)
        self.key = secrets.token_urlsafe(32)
        self.stopped = threading.Event()
        self.lock = threading.RLock()
        self.last_request = time.monotonic()
        self.autostart_off = data / "manual-only"
        self.clients = {}
        self.test = "正在自检"
        self.check_lock = threading.Lock()
        self.refresh_apps = 0
        self.updates = Updater(self)
        self.pairs = PairOptions(self)

    def selftest(self):
        if not self.check_lock.acquire(False):
            return
        self.test = "正在自检"
        try:
            self.check(self.data.parent / "checks")
            self.test = "本机自检通过"
        except Exception:
            self.test = "自检异常，请重新安装"
        finally:
            self.check_lock.release()

    def refresh(self, on_open=False):
        with self.lock:
            if self.stopped.is_set():
                return
            active = self.apps()
            for client in CLIENTS:
                previous = self.clients.get(client, {})
                info = self.manager.sync(client)
                self.clients[client] = info
                info["running"] = is_running(client, info["launch"], active)
                just_available = not previous.get("launch") or not previous.get("registered")
                if ((on_open or just_available) and not self.autostart_off.exists()
                        and info["registered"] and not info["paused"] and not info["running"]
                        and not info.get("error") and info["launch"]):
                    self._launch(client)

        self.providers.watch()
        self.providers.watch_codex(force=on_open)

    def _launch(self, client):
        info = self.clients[client]
        try:
            self.launch(client, info["launch"])
            return True
        except (OSError, ValueError):
            info["detail"] = "无法自动启动，请从开始菜单打开客户端并登录。"
            return False

    def state(self, rid="local"):
        result = self.room.state()
        with self.lock:
            if time.monotonic() >= self.refresh_apps:
                apps = self.apps()
                for client, info in self.clients.items():
                    info["running"] = is_running(client, info["launch"], apps)
                self.refresh_apps = time.monotonic() + 5
            for client in CLIENTS:
                result["clients"][client].update(self.clients[client])
            result.update(autostart=not self.autostart_off.exists(), selftest=self.test)
        result["update"]=self.updates.snapshot()
        return self.pairs.snapshot(self.studio.state(result, rid),rid)

    def api(self, name, payload):
        if not isinstance(payload, dict):
            raise ValueError("请求格式不正确。")
        self.last_request = time.monotonic()
        if self.stopped.is_set():
            raise ValueError("工作台已退出。")
        if name == "state" and set(payload) <= {"room_id"}:
            return self.state(payload.get("room_id","local"))
        if name=="update" and set(payload)=={"action"}:
            return self.updates.handle(payload["action"])
        if self.updates.blocked:
            raise ValueError("安装更新中，请等待工作台重新打开。")
        if name=="pair":
            return self.pairs.run(payload,_permit)
        if name=="guide" and not payload:
            try:
                os.startfile(str(HERE/"快速开始.html"))
            except (OSError,AttributeError):
                raise ValueError("无法打开教程，请从开始菜单打开 BridgeChat 的「快速开始」。") from None
            return {}
        if name in ("collab","send","import","stop","retry","room","note","conclusion"):
            with self.studio.lock:
                if self.updates.blocked:
                    raise ValueError("请等待更新完成。")
                return self.studio.action(name,payload)
        if name in ("login","install","configure","launch_peer"):
            with self.studio.lock:
                if self.updates.blocked:
                    raise ValueError("请等待更新完成。")
                if name=="configure":
                    with self.room._db() as db:
                        if db.execute("SELECT 1 FROM jobs WHERE status IN ('running','queued')").fetchone():
                            raise ValueError("请先等待任务结束或停止任务，再更换账号或接单方式。")
                result=self.providers.manage(name,payload)
                if name=="configure" and payload.get("actor")=="workbuddy":
                    self.providers.watch(force=True)
                return result
        if name == "exit" and not payload:
            self.stopped.set()
            return {}
        if name == "post" and set(payload) <= {"request_id", "text", "target", "reply_to"}:
            if not payload.get("request_id") or not payload.get("text"):
                raise ValueError("内容和发送编号不能为空。")
            return self.room.post_user(**payload)
        if name == "cancel" and set(payload) == {"id"}:
            return self.room.cancel(payload["id"])
        with self.lock:
            if self.stopped.is_set():
                raise ValueError("工作台已退出。")
            if name == "autostart" and set(payload) == {"enabled"} and type(payload["enabled"]) is bool:
                if payload["enabled"]:
                    self.autostart_off.unlink(missing_ok=True)
                else:
                    self.autostart_off.touch()
                return {}
            client = payload.get("client")
            if client in CLIENTS:
                if name == "open" and set(payload) == {"client"}:
                    if not self._launch(client):
                        raise ValueError(self.clients[client]["detail"])
                    return {}
                if name == "sync" and set(payload) == {"client","action"}:
                    action = payload.get("action")
                    if action in ("auto", "enable", "disable"):
                        if action == "disable":
                            self.studio.pause(client)
                            if client=="workbuddy":
                                self.providers.cancel_login()
                        self.providers.next=0
                        info = self.manager.sync(client, action)
                        self.clients[client] = info
                        self.providers.watch()
                        self.providers.watch_codex()
                        info["running"] = is_running(client, info["launch"], self.apps())
                        if info.get("error"):
                            raise ValueError(info["detail"])
                        if (action != "disable" and info["registered"] and not info["paused"]
                                and not info["running"] and info["launch"] and not self.autostart_off.exists()):
                            self._launch(client)
                        return {}
        raise ValueError("不支持的操作。")


class Handler(BaseHTTPRequestHandler):
    server_version = "BridgeChat"
    sys_version = ""

    def log_message(self, *args):
        pass

    def output(self, code, body, content_type="application/json; charset=utf-8"):
        if not isinstance(body, bytes):
            body = json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Security-Policy",
                         "default-src 'none'; script-src 'self'; style-src 'self'; "
                         "img-src 'self'; connect-src 'self'; frame-ancestors 'none'; "
                         "base-uri 'none'; form-action 'none'; object-src 'none'")
        self.end_headers()
        self.wfile.write(body)

    def same_host(self):
        return self.headers.get_all("Host") == [self.server.authority]

    def do_GET(self):
        if not self.same_host():
            return self.output(403, {})
        filename = "index.html" if self.path == "/" else self.path[1:]
        if filename not in ASSETS:
            return self.output(404, {})
        current=getattr(self.server.desk,"updates",None)
        body=current.assets.get(filename) if current else None
        self.output(200,body or (HERE / "static" / filename).read_bytes(),ASSETS[filename])

    def do_POST(self):
        desk = self.server.desk
        key = self.headers.get("X-Bridge-Key", "")
        if (not self.same_host() or self.headers.get_all("Origin") != [self.server.origin]
                or not key.isascii() or not hmac.compare_digest(key, desk.key)
                or self.headers.get_content_type() != "application/json"
                or "Transfer-Encoding" in self.headers or not self.path.startswith("/api/")):
            return self.output(403, dict(ok=False, error="此页面已失效，请从桌面重新打开。"))
        try:
            size = int(self.headers.get("Content-Length", ""))
            if not 0 < size <= (5600000 if self.path=="/api/collab" else 65536):
                raise ValueError
            payload = json.loads(self.rfile.read(size).decode("utf-8"))
            if size>65536 and (not isinstance(payload,dict) or payload.get("op")!="import"):
                raise ValueError
        except (ValueError, RecursionError):
            return self.output(400, dict(ok=False, error="无法读取请求。"))
        try:
            result = desk.api(self.path[5:], payload)
        except ValueError as exc:
            return self.output(400, dict(ok=False, error=str(exc)))
        except Exception:
            return self.output(503, dict(ok=False, error="本机服务暂时不可用，请重试或检查磁盘空间。"))
        self.output(200, dict(result, ok=True))


class LocalHTTP(ThreadingHTTPServer):
    allow_reuse_address = False
    daemon_threads = False
    request_queue_size = 16

    def __init__(self, desk):
        self.desk = desk
        super().__init__(("127.0.0.1", 0), Handler)
        self.authority = "127.0.0.1:" + str(self.server_port)
        self.origin = "http://" + self.authority
        self.url = self.origin + "/#" + desk.key
        self.timeout = .35

    def get_request(self):
        conn, address = super().get_request()
        conn.settimeout(5)
        return conn, address

    def handle_error(self, *args):
        pass


_desktop=None


def _permit(pid):
    if _desktop and _desktop.poll() is None:
        _desktop.stdin.write(("permit:"+str(pid)+"\n").encode("ascii"))
        _desktop.stdin.flush()
        time.sleep(.15)


def _show(url):
    # Pass the private loopback entry via a pipe, never through argv or browser history.
    global _desktop
    try:
        if _desktop and _desktop.poll() is None:
            try:
                _desktop.stdin.write(b"show\n")
                _desktop.stdin.flush()
                return
            except OSError:
                pass
        _desktop=subprocess.Popen([str(HERE/"BridgeChat.exe")],cwd=HERE,stdin=subprocess.PIPE,
                                  stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,close_fds=True)
        _desktop.stdin.write(url.encode("ascii")+b"\n")
        _desktop.stdin.flush()
    except OSError:
        raise RuntimeError("无法打开桌面窗口，请重新安装 BridgeChat 并确认 WebView2 运行时可用。") from None


def _close_desktop():
    global _desktop
    if _desktop:
        try:
            _desktop.stdin.close()
            _desktop.wait(timeout=3)
        except (OSError,subprocess.TimeoutExpired):
            pass
        _desktop=None


def configure_first_start(desk, fresh):
    # A prior workspace or an explicitly paused connection belongs to the existing user.
    if fresh and desk.manager.native and not any((desk.data/(c+".paused")).exists() for c in CLIENTS):
        desk.api("collab", dict(op="set",room_id="local",field="desktop_pair",value=True))


def start(data, make_manager, show=_show, factory=Workspace):
    lock = Instance(data)
    reopen = data / "reopen"
    desk = None
    probes = []
    stop = data / "stop"
    try:
        if not lock.acquire():
            reopen.touch()
            for i in range(60):
                time.sleep(.15)
                if not reopen.exists():
                    return
                if lock.acquire():
                    break
            else:
                raise RuntimeError("另一个工作台仍在启动或正在安装，请稍后再打开。")
        stop.unlink(missing_ok=True)
        reopen.unlink(missing_ok=True)
        fresh = not (data / "room.sqlite3").exists()
        desk = factory(data, make_manager())
        configure_first_start(desk, fresh)
        with LocalHTTP(desk) as http:
            def present():
                desk.last_request = time.monotonic()
                desk.refresh(on_open=True)
                probes[:] = [thread for thread in probes if thread.is_alive()]
                if not probes:
                    probe_thread=threading.Thread(target=desk.selftest, daemon=False)
                    probe_thread.start()
                    probes.append(probe_thread)
                show(http.url)
            present()
            next_check = time.monotonic() + 30
            while not desk.stopped.is_set() and not stop.exists():
                http.handle_request()
                now = time.monotonic()
                try:
                    desk.updates.tick()
                except Exception:
                    desk.updates.next=now+300
                try:
                    if not desk.updates.blocked and desk.studio.tick():
                        desk.last_request=now
                except sqlite3.OperationalError:
                    # Retry on the next main-loop poll. Peer submission rejects an expired heartbeat.
                    pass
                if reopen.exists():
                    reopen.unlink(missing_ok=True)
                    present()
                    next_check = now + 30
                if now - desk.last_request > IDLE_TIMEOUT:
                    break
                if now >= next_check:
                    desk.refresh()
                    next_check = now + 30
            desk.stopped.set()
    finally:
        try:
            if desk is not None:
                desk.stopped.set()
                desk.studio.close()
                for thread in probes:
                    thread.join()
        finally:
            if show is _show:
                _close_desktop()
            if lock.owned:
                stop.unlink(missing_ok=True)
            lock.close()
