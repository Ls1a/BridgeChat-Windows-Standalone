"""Join the actual Windows login protocol to the WSGI service with in-memory transports only."""
import io
import json
import os
from pathlib import Path
import socket
import sys
import tempfile
from types import SimpleNamespace
import time
import unittest
from unittest.mock import Mock, patch
from urllib.parse import urlsplit, parse_qs, urlencode

APP=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(APP),str(APP/"authorization")]
import connections,desk,providers,server,wb_login,wb_direct
from test_vault import Store

ISSUER="https://login.example.org"


class ApplicationPair(unittest.TestCase):
    def test_grant_reopen_rotate_revoke_without_sending_chat(self):
        root=APP.parent/"tmp"
        root.mkdir(exist_ok=True)
        sandbox=tempfile.TemporaryDirectory(dir=root)
        self.addCleanup(sandbox.cleanup)
        home=Path(sandbox.name)
        data=home/"data"
        data.mkdir()
        (data/"workbuddy-issuer.txt").write_text(ISSUER+"\n",encoding="utf8")
        self.app=server.Application(ISSUER,"synthetic-client","demo-private-value",
                                    vault=server.Vault(Store(),"s"*32))
        self.steps=[]
        self.seen=[]
        self.now=1790000000
        manager=connections.Manager(home,home/"local",home/"roaming",data,home/"program",native=False)
        def start():
            ws=desk.Workspace(data,manager,apps=lambda:set(),launch=lambda *_:self.fail("real launch"))
            self.addCleanup(ws.studio.close)
            ws.providers.enabled=True
            ws.providers.login_service.enabled=True
            ws.refresh()
            return ws
        def online(client,cancel):
            self.seen.append(client._token)
            return True
        def oauth(payload):
            grant=payload["grant_type"]
            self.assertEqual(payload["client_secret"],"demo-private-value")
            self.assertEqual(payload["client_id"],"synthetic-client")
            if grant=="authorization_code":
                self.assertEqual(payload["redirect_uri"],ISSUER+"/callback")
                self.assertEqual(payload["code"],"synthetic-return-code")
                tag="first"
            else:
                self.assertEqual(grant,"refresh_token")
                self.assertEqual(payload["refresh_token"],"renew-first")
                tag="next"
            return dict(scope=" ".join(server.SCOPES),token_type="Bearer",expires_in=3600,
                        access_token="demo-"+tag,refresh_token="renew-"+tag)

        for obj,key,sub in [(server,"_token_request",oauth),(wb_login,"_addresses",lambda *_:None),
                          (wb_login,"os",SimpleNamespace(name="nt",path=os.path,fstat=os.fstat,startfile=self.open_browser)),
                          (wb_login,"_connect",self.connection),(wb_login,"time",SimpleNamespace(time=lambda:self.now,monotonic=time.monotonic)),
                          (wb_direct.WorkBuddy,"check",online),
                          (providers,"protect",lambda raw,decrypt=False:raw[::-1]),
                          (socket,"getaddrinfo",Mock(side_effect=AssertionError("no external DNS"))),
                          (socket,"create_connection",Mock(side_effect=AssertionError("no outbound connections")))]:
            handle=patch.object(obj,key,sub)
            handle.start()
            self.addCleanup(handle.stop)
        ws=start()
        ws.api("collab",dict(op="authorize",issuer=ISSUER))
        def wait_for_login(ws):
            deadline=time.monotonic()+5
            while time.monotonic()<deadline:
                a=ws.state()["agents"]["workbuddy"]
                if a["assistant"]["state"]=="online":
                    return a
                time.sleep(.015)
            self.fail(str(ws.state()["agents"]["workbuddy"]))
        actor=wait_for_login(ws)
        self.assertTrue(actor["configured"])
        self.assertEqual(actor["route"],"openapi")
        self.assertEqual(self.seen,["demo-first"])
        ws.studio.close()
        self.now+=3550
        ws=start()
        wait_for_login(ws)
        self.assertEqual(self.steps,["/start","/confirm","/callback","/claim","/refresh"])
        self.assertEqual(self.seen,["demo-first","demo-next"])
        for item in ("demo-first","demo-next","renew-first","renew-next","demo-private-value"):
            self.assertNotIn(item,str(ws.state()))
            self.assertNotIn(item,(data/"workbuddy.provider").read_text())
        self.assertFalse(ws.state()["messages"])
        ws.api("configure",dict(actor="workbuddy",clear=True))
        self.assertFalse((data/"workbuddy.provider").exists())
        ws.studio.close()

    def wsgi(self,method,path,query="",cookie="",body=b""):
        self.steps.append(path)
        meta={}
        env=dict(REMOTE_ADDR="127.0.0.1",HTTP_HOST=urlsplit(ISSUER).netloc,HTTP_X_FORWARDED_PROTO="https",
                 REQUEST_METHOD=method,PATH_INFO=path,QUERY_STRING=query,CONTENT_TYPE="application/json",
                 CONTENT_LENGTH=str(len(body)),HTTP_COOKIE=cookie)
        env["wsgi.input"]=io.BytesIO(body)
        def respond(status,headers):
            meta.update(code=int(status[:3]),headers=dict(headers))
        raw=b"".join(self.app(env,respond))
        return meta["code"],meta["headers"],raw

    def open_browser(self,location):
        u=urlsplit(location)
        code,h,body=self.wsgi("GET",u.path,u.query)
        self.assertEqual(code,200)
        self.assertIn(parse_qs(u.query)["challenge"][0][:8].encode(),body)
        cookie=h["Set-Cookie"].split(";")[0]
        code,h,_=self.wsgi("GET","/confirm",cookie=cookie)
        self.assertEqual(code,302)
        auth=urlsplit(h["Location"])
        self.assertEqual(auth.netloc,"www.workbuddy.cn")
        fields=parse_qs(auth.query)
        self.assertEqual(set(fields["scope"][0].split()),set(server.SCOPES))
        query=urlencode(dict(state=fields["state"][0],code="synthetic-return-code"))
        code,h,body=self.wsgi("GET","/callback",query,cookie)
        self.assertEqual(code,200)
        self.assertNotIn(b"demo-first",body)
        self.assertNotIn(b"renew-first",body)

    def connection(self,host,deadline):
        self.assertEqual(host,"login.example.org")
        wire=Mock()
        def request(method,path,body,headers):
            code,_,raw=self.wsgi(method,path,body=body)
            if path in ("/claim","/refresh") and code==200:
                self.assertTrue(json.loads(raw)["refresh_token"].startswith("bc2_"))
                self.assertNotIn(b"renew-",raw+body)
            wire.getresponse.return_value=SimpleNamespace(status=code,read=io.BytesIO(raw).read)
        wire.request.side_effect=request
        return wire
