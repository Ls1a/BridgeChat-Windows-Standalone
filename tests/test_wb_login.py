"""Synthetic browser, DNS, HTTPS and local-save callbacks. No real identity or network."""
import concurrent.futures
import hashlib
import json
import os
from pathlib import Path
import re
import socket
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import wb_login as w


ISSUER = "https://signin.bridgechat-fixture.org"
OTHER = "https://other.bridgechat-fixture.org"
PUBLIC = (socket.AF_INET,socket.SOCK_STREAM,socket.IPPROTO_TCP,"",("8.8.8.8",443))
FIRST = dict(access_token="synthetic-access", refresh_token="synthetic-refresh", expires_in=3600)
NEXT = dict(access_token="second-access", refresh_token="second-refresh", expires_in=7200)
HIDDEN = "DO_NOT_ECHO_THIS_DIAGNOSTIC"


class LoginTests(unittest.TestCase):
    def replace(self,obj,name,*args,**kwargs):
        p = patch.object(obj,name,*args,**kwargs)
        self.addCleanup(p.stop)
        return p.start()

    def setUp(self):
        temp = ROOT.parent / "tmp"
        temp.mkdir(exist_ok=True)
        fixture = tempfile.TemporaryDirectory(dir=temp, prefix="oauth-")
        self.addCleanup(fixture.cleanup)
        self.root = Path(fixture.name)
        self.file = self.root / "workbuddy-issuer.txt"
        self.file.write_bytes((ISSUER+"\r\n").encode())
        self.win = SimpleNamespace(name="nt",path=os.path,fstat=os.fstat,startfile=Mock())
        self.replace(w,"os",self.win)
        self.epoch = 1_900_000_000
        self.replace(w,"time",SimpleNamespace(monotonic=time.monotonic,time=lambda:self.epoch))
        self.replace(w,"_INTERVAL",0.02)
        self.resolve = self.replace(w.socket,"getaddrinfo",return_value=[PUBLIC])
        self.sock = self.replace(w.socket,"socket",side_effect=AssertionError("unexpected real socket"))
        self.tls = self.replace(w.ssl,"SSLContext")
        self.factory = self.replace(w.http.client,"HTTPSConnection")
        self.conn = self.factory.return_value
        self.gate = threading.Event()
        self.called = threading.Event()
        self.saved = []
        self.login = w.Login(self.root,True)
        self.addCleanup(self.stop)

    def stop(self):
        self.gate.set()
        self.login.cancel()
        if self.login._worker:
            self.wait()
        self.sock.assert_not_called()

    @staticmethod
    def response(status=200, payload=FIRST):
        raw = json.dumps(payload).encode() if not isinstance(payload,bytes) else payload
        return SimpleNamespace(status=status,read=lambda limit:raw[:limit])

    def wait(self):
        worker = self.login._worker
        if worker:
            worker.join(2)
            self.assertFalse(worker.is_alive())
        return self.login.info()

    def request(self, index=-1):
        call = self.conn.request.call_args_list[index]
        self.assertEqual(call.args[0],"POST")
        self.assertNotIn("Authorization",call.kwargs["headers"])
        return call.args[1],json.loads(call.kwargs["body"])

    def hold(self):
        self.called.set()
        self.gate.wait(3)
        return self.response()

    def not_public(self, address):
        self.resolve.return_value = [PUBLIC, (socket.AF_INET,socket.SOCK_STREAM,socket.IPPROTO_TCP,"",(address,443))]
        self.login.start(ISSUER,self.saved.append)
        self.assertEqual(self.wait()["status"],"error")
        self.assertEqual(self.saved,[])

    def test_only_one_canonical_issuer_and_windows(self):
        self.file.unlink()
        self.assertEqual(self.login.info()["status"],"disabled")
        self.assertEqual(self.login.token(FIRST["access_token"],None),FIRST["access_token"])
        for bad in ("http://unsafe.org", ISSUER+"/", ISSUER+"/callback", ISSUER+"?", ISSUER+"#",
                    "https://a@domain.org",ISSUER+":443",ISSUER+"\\bad",ISSUER+"\n"+OTHER,ISSUER+"\n\n",
                    "https://127.0.0.1","https://[::1]","https://2130706433","https://0x7f.1",
                    "https://localhost","https://corp.local","https://node.internal","https://node.test",
                    "https://bad-.org","https://-host.com","https://a..org","https://a.com/..",
                    "https://a%2eorg", " https://a.org", "https://a.org\x00", "x"*1000):
            with self.subTest(value=bad):
                self.file.write_bytes(bad.encode())
                self.assertEqual(self.login.info()["status"],"error")
                self.assertEqual(self.login.info()["issuer"],"")
                with self.assertRaises(RuntimeError):
                    self.login.start(bad,self.saved.append)
        self.file.write_text(ISSUER)
        with self.assertRaises(RuntimeError):
            self.login.start(OTHER,self.saved.append)
        with self.assertRaises(RuntimeError):
            w.Login(self.root,False).start(ISSUER,self.saved.append)
        self.win.name = "posix"
        with self.assertRaises(RuntimeError):
            self.login.start(ISSUER,self.saved.append)
        self.win.startfile.assert_not_called()
        self.resolve.assert_not_called()
        self.factory.assert_not_called()

    @unittest.skipIf(os.name == "nt","Do not request symbolic-link privileges on Windows")
    def test_reject_symbolic_link(self):
        target = self.root / "fixture"
        self.file.rename(target)
        self.file.symlink_to(target)
        self.assertEqual(self.login.info()["status"],"error")
        with self.assertRaises(w.LoginError):
            self.login.start(ISSUER,self.saved.append)
        self.win.startfile.assert_not_called()

    def test_mixed_private_dns_and_rebind_fail_closed(self):
        for addr in ("127.0.0.1","10.0.0.1","169.254.169.254","224.0.0.1","100.64.0.1","192.168.10.4"):
            self.not_public(addr)
        self.win.startfile.assert_not_called()
        self.resolve.side_effect = [[PUBLIC],[(socket.AF_INET6,1,6,"",("::1",443,0,0))]]
        self.login.start(ISSUER,self.saved.append)
        self.assertEqual(self.wait()["status"],"error")
        self.win.startfile.assert_called_once()
        self.factory.assert_not_called()

    def test_bound_socket_does_not_resolve_other_hosts(self):
        conn = w._connect(ISSUER[8:],time.monotonic()+3)
        with self.assertRaises(w.LoginError):
            conn._create_connection(("another.org",443),8,None)
        with self.assertRaises(w.LoginError):
            conn._create_connection((ISSUER[8:],8080),8,None)
        with patch.object(w.socket,"socket") as make:
            conn._create_connection((ISSUER[8:],443),8,None)
            make.return_value.connect.assert_called_once_with(PUBLIC[-1])
        self.resolve.assert_called_once()
        self.tls.assert_called_once_with(w.ssl.PROTOCOL_TLS_CLIENT)
        self.assertEqual(self.factory.call_args.args,(ISSUER[8:],443))
        self.conn.set_debuglevel.assert_called_once_with(0)

    def test_browser_challenge_confirmation_pending_then_save_and_refresh(self):
        n = 0
        def responses():
            nonlocal n
            n += 1
            if n == 1:
                return self.response(202,{})
            return self.hold()
        self.conn.getresponse.side_effect = responses
        def store(raw):
            # Reentry would deadlock if save() were called while holding the status lock.
            self.login.info()
            self.saved.append(raw)
        self.login.start(ISSUER,store)
        self.assertTrue(self.called.wait(1))
        pending = self.login.info()
        self.assertEqual(pending["status"],"pending")
        with self.assertRaises(RuntimeError):
            self.login.start(ISSUER,store)
        self.assertEqual(len(self.conn.request.call_args_list),2)
        path, body = self.request()
        self.assertEqual(path,"/claim")
        self.assertEqual(set(body),{"verifier"})
        verifier = body["verifier"]
        self.assertRegex(verifier,r"^[A-Za-z0-9_-]{43}$")
        challenge = hashlib.sha256(verifier.encode()).hexdigest()
        self.win.startfile.assert_called_once_with(ISSUER+"/start?challenge="+challenge)
        self.assertIn(challenge[:8],pending["detail"])
        self.assertNotIn(challenge,str(pending))
        self.assertNotIn(verifier,str(pending))
        self.assertNotIn(verifier,str(self.win.startfile.call_args))
        self.assertEqual(self.request(0),(path,body))
        self.gate.set()
        state = self.wait()
        self.assertEqual(state["status"],"success")
        self.assertEqual(len(self.saved),1)
        self.assertTrue(self.saved[0].startswith("BCOAUTH1:"))
        self.assertNotIn(FIRST["access_token"],str(state))
        self.assertEqual(self.login.token(self.saved[0],store),FIRST["access_token"])
        self.assertEqual(self.conn.request.call_count,2)
        self.epoch += 3500
        self.conn.getresponse.side_effect = [self.response(200,NEXT)]
        self.assertEqual(self.login.token(self.saved[0],store),NEXT["access_token"])
        self.assertEqual(self.request(),("/refresh",dict(refresh_token=FIRST["refresh_token"])))
        self.assertEqual(len(self.saved),2)
        self.assertIn(NEXT["refresh_token"],self.saved[-1])
        self.assertEqual(self.login.token(self.saved[-1],store),NEXT["access_token"])
        self.assertEqual(self.conn.request.call_count,3)

    def test_cancel_or_config_change_discards_pending_claim(self):
        self.conn.getresponse.side_effect = self.hold
        self.login.start(ISSUER,self.saved.append)
        self.assertTrue(self.called.wait(1))
        self.assertEqual(self.login.cancel()["status"],"ready")
        self.gate.set()
        self.assertEqual(self.wait()["status"],"ready")
        self.assertEqual(self.saved,[])
        self.gate.clear()
        self.called.clear()
        self.login.start(ISSUER,self.saved.append)
        self.assertTrue(self.called.wait(1))
        self.file.write_text(OTHER)
        self.gate.set()
        self.assertEqual(self.wait()["status"],"error")
        self.assertEqual(self.saved,[])
        with self.assertRaises(w.LoginError):
            self.login.token(w._pack(ISSUER,FIRST),self.saved.append)
        self.assertEqual(self.conn.request.call_count,2)

    def test_claim_timeout_and_redirect_never_follow(self):
        self.conn.getresponse.return_value = self.response(302,{"location":"https://other.org/?x="+HIDDEN})
        self.login.start(ISSUER,self.saved.append)
        status = self.wait()
        self.assertEqual(status["status"],"error")
        self.assertIn("跳转",status["detail"])
        self.assertNotIn(HIDDEN,str(status))
        self.assertEqual(self.conn.request.call_count,1)
        self.conn.getresponse.return_value = self.response(202,{})
        with patch.object(w,"_WAIT",0.04):
            self.login.start(ISSUER,self.saved.append)
            self.assertIn("超时",self.wait()["detail"])
        self.assertFalse(self.saved)

    def test_malformed_responses_and_sensitive_failure_hidden(self):
        for item in (b"{",b"x"*(w._LIMIT+1),b'{"a":1,"a":2}',{}, dict(FIRST,access_token="bad token"),
                     dict(FIRST,expires_in=True),dict(FIRST,expires_in=0),dict(FIRST,expires_in=1<<40),
                     dict(FIRST,refresh_token="a"*9000)):
            self.conn.getresponse.return_value = self.response(200,item)
            self.login.start(ISSUER,self.saved.append)
            self.assertEqual(self.wait()["status"],"error")
        self.conn.getresponse.side_effect = RuntimeError(HIDDEN)
        self.login.start(ISSUER,self.saved.append)
        self.assertNotIn(HIDDEN,str(self.wait()))
        self.assertEqual(self.saved,[])
        for raw in ("BCOAUTH1:{}", "BCOAUTH1:"+"x"*30000, "token\nsecond"):
            with self.assertRaises(w.LoginError):
                self.login.token(raw,self.saved.append)

    def test_local_save_failure_blocks_use_of_rotated_token(self):
        self.conn.getresponse.return_value = self.response()
        save = Mock(side_effect=OSError(HIDDEN))
        self.login.start(ISSUER,save)
        result = self.wait()
        self.assertIn("本机加密保存失败",result["detail"])
        self.assertNotIn(HIDDEN,str(result))
        raw = w._pack(ISSUER,FIRST)
        self.epoch += 3700
        with self.assertRaisesRegex(RuntimeError,"本机加密保存失败") as failure:
            self.login.token(raw,save)
        self.assertNotIn(HIDDEN,str(failure.exception))
        self.assertEqual(save.call_count,2)
        for code in (202,307,401,503):
            self.conn.getresponse.return_value = self.response(code,{"error":HIDDEN})
            with self.assertRaises(RuntimeError) as failure:
                self.login.token(raw,self.saved.append)
            self.assertNotIn(HIDDEN,str(failure.exception))
        self.assertEqual(self.saved,[])

    def test_concurrent_refresh_and_cancel_no_late_save(self):
        raw = w._pack(ISSUER,FIRST)
        self.epoch += 3601
        self.conn.getresponse.side_effect = self.hold
        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            first = pool.submit(self.login.token,raw,self.saved.append)
            self.assertTrue(self.called.wait(1))
            waiter_entered = threading.Event()
            event = self.login._refresh.done
            original = event.wait
            def waiting(*args):
                waiter_entered.set()
                return original(*args)
            with patch.object(event,"wait",side_effect=waiting):
                second = pool.submit(self.login.token,raw,self.saved.append)
                self.assertTrue(waiter_entered.wait(1))
                self.gate.set()
                self.assertEqual(first.result(2),FIRST["access_token"])
                self.assertEqual(second.result(2),FIRST["access_token"])
            self.assertEqual(len(self.saved),1)
            self.assertEqual(self.conn.request.call_count,1)
            self.called.clear()
            self.gate.clear()
            cancelled = pool.submit(self.login.token,raw,self.saved.append)
            self.assertTrue(self.called.wait(1))
            self.login.cancel()
            self.gate.set()
            with self.assertRaisesRegex(RuntimeError,"停止"):
                cancelled.result(2)
            self.assertEqual(len(self.saved),1)


if __name__ == "__main__":
    unittest.main()
