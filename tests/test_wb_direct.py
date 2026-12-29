"""All WorkBuddy HTTP exchanges are synthetic. No OS account or network is used."""
import json
from pathlib import Path
import re
import ssl
import sys
import threading
from unittest import TestCase, main, mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import wb_direct as wb

TOKEN = "synthetic.invalid-test-token"
PRIVATE = "unrelated text must never leave test harness"


def good(**values):
    return 200, json.dumps({"code": 0, "data": values}, ensure_ascii=False).encode()


def row(text, role="assistant", typ="text", mid="other"):
    return dict(message_id=mid, role=role, msg_type=typ, content=[text])


class FakeHTTP:
    def __init__(self, test):
        self.test = test
        self.records, self.plan = [], []
        self.key = None
        self.open = 0

    def __call__(self, domain, *, timeout, context):
        if domain != "www.workbuddy.cn" or timeout > 8:
            raise AssertionError("Unexpected destination or timeout")
        self.open += 1
        self.context = context
        return self

    def connect(self):
        pass

    def set_debuglevel(self, value):
        self.debug = value

    def request(self, method, path, *, body, headers):
        self.records.append((method, path, body, headers))
        if method == "POST":
            self.key = re.search(r"BCBEGIN-([a-f0-9]{32})", json.loads(body)["content"])[1]

    def getresponse(self):
        outcome = self.plan.pop(0)
        if callable(outcome):
            outcome = outcome()
        if isinstance(outcome, Exception):
            raise outcome
        self.status, self.reply = outcome
        return self

    def read(self, n):
        return self.reply[:n]

    def close(self):
        self.open -= 1

    def marked(self, text):
        return f"BCBEGIN-{self.key}\n{text}\nBCEND-{self.key}"

    def success(self):
        return good(messages=[row(self.marked("中文回复 🪷"))])

    def ready(self):
        self.plan = [good(online=True), good(message_id="request+a&b")]


class TestWorkBuddy(TestCase):
    def setUp(self):
        self.http = FakeHTTP(self)
        for p in (mock.patch.object(wb.http.client, "HTTPSConnection", new=self.http),
                  mock.patch.object(ssl.SSLContext, "load_default_certs", return_value=None)):
            p.start()
            self.addCleanup(p.stop)
        self.cancel = threading.Event()
        self.agent = wb.WorkBuddy(TOKEN)
        self.http.ready()

    def run_task(self, **opts):
        return self.agent.run("请起草本周读书会通知", self.cancel, **opts)

    def test_authenticated_incremental_only(self):
        self.http.plan += [self.http.success]
        self.assertEqual(self.run_task(),"中文回复 🪷")
        self.assertEqual(self.http.open,0)
        self.assertTrue(self.http.context.check_hostname)
        self.assertEqual(self.http.context.verify_mode, ssl.CERT_REQUIRED)
        self.assertEqual(self.http.debug,0)
        paths = [(r[0],r[1]) for r in self.http.records]
        self.assertEqual(paths,[
            ("GET","/openapi/v2/localassistant"),
            ("POST","/openapi/v2/localassistant/message"),
            ("GET","/openapi/v2/localassistant/message?message_id=request%2Ba%26b")])
        for method,path,body,headers in self.http.records:
            self.assertEqual(headers["Authorization"], "Bearer " + TOKEN)
            self.assertNotIn(TOKEN,path)
            if method == "POST":
                data = json.loads(body)
                self.assertNotIn(TOKEN,data["content"])
                self.assertIn("本周读书会",data["content"])
                self.assertEqual(data["msg_type"], "text")
            else:
                self.assertIsNone(body)
        self.assertNotIn(TOKEN,repr(self.agent))

    def test_no_foreign_message_or_unfinished_text(self):
        def mixed():
            tag = self.http.marked
            return good(messages=[
                row(PRIVATE), row(tag(PRIVATE),"user"), row(tag(PRIVATE),"assistant","tool"),
                row(tag(PRIVATE),mid="request+a&b"), row(tag(PRIVATE)[:-3]),
                row(tag(PRIVATE).replace(self.http.key,"wrong")),
                row(tag("本次回复"))])
        self.http.plan += [mixed]
        self.assertEqual(self.run_task(),"本次回复")
        key = self.http.key
        self.http.ready()
        self.http.plan += [self.http.success]
        self.run_task()
        self.assertNotEqual(self.http.key,key)

    def test_no_auto_permissions(self):
        self.http.plan += [good(messages=[row(PRIVATE,typ="permission")])]
        with self.assertRaisesRegex(RuntimeError,"本人确认"):
            self.run_task()
        self.assertEqual(len(self.http.records),3)
        self.assertEqual(sum(x[0]=="POST" for x in self.http.records),1)

    def test_offline_cancel_and_invalid_credentials(self):
        for value in ["", None, "Bearer 123", "invalid\r\nfoo", "x"*8193]:
            with self.assertRaises(RuntimeError):
                wb.WorkBuddy(value)
        self.cancel.set()
        with self.assertRaisesRegex(RuntimeError,"停止"):
            self.run_task()
        self.assertFalse(self.http.records)
        self.cancel.clear()
        self.http.plan = [good(online=False), good(online=False),good(online=True),good(online=1)]
        with self.assertRaisesRegex(RuntimeError,"离线"):
            self.run_task()
        self.assertFalse(self.agent.check())
        self.assertTrue(self.agent.check())
        with self.assertRaisesRegex(RuntimeError,"格式"):
            self.agent.check()
        self.assertTrue(all(method=="GET" for method,*_ in self.http.records))

    def test_http_errors_and_no_redirects(self):
        for status, message in ((301,"跳转"),(302,"跳转"),(307,"跳转"),(401,"授权"),
                                (403,"权限"), (429,"频繁"), (502,"网络")):
            self.http.plan = [(status, (TOKEN+PRIVATE).encode())]
            with self.assertRaisesRegex(RuntimeError,message) as result:
                self.agent.check()
            self.assertNotIn(TOKEN,str(result.exception))
            self.assertNotIn(PRIVATE,str(result.exception))
        self.assertEqual(len(self.http.records),7)
        self.assertEqual(self.http.open,0)
        for obj in [b'[]',b'{',b'{"code":false}', b'{"code":0,"data":[]}',b'x'*(wb._MAX_BYTES+1)]:
            self.http.plan = [(200,obj)]
            with self.assertRaises(RuntimeError):
                self.agent.check()

    def test_no_repost_after_unknown_result(self):
        for fault in (TimeoutError(TOKEN), RuntimeError(PRIVATE), (500, b"failure"),good(message_id="")):
            self.http.records.clear()
            self.http.plan = [good(online=True), fault, self.http.success]
            with self.assertRaisesRegex(RuntimeError,"状态未知") as result:
                self.run_task()
            self.assertNotIn(TOKEN, str(result.exception))
            self.assertNotIn(PRIVATE, str(result.exception))
            self.assertEqual([r[0] for r in self.http.records],["GET","POST"])

    def test_poll_recovery_cancel_timeout(self):
        self.http.plan += [OSError("network"), self.http.success]
        with mock.patch.object(self.cancel,'wait',return_value=False):
            self.assertEqual(self.run_task(),"中文回复 🪷")
        self.assertEqual(sum(r[0]=="POST" for r in self.http.records),1)
        self.http.ready()
        self.http.plan += [good(messages=[row(PRIVATE)])]
        with self.assertRaisesRegex(RuntimeError,"超时"):
            self.run_task(timeout=.15)
        self.http.ready()
        self.http.plan += [lambda:self.cancel.set() or self.http.success()]
        with self.assertRaisesRegex(RuntimeError,"停止"):
            self.run_task()

    def test_limits_and_token_never_reflected(self):
        for unsafe in (TOKEN,"x"*4001):
            self.http.ready()
            self.http.plan += [lambda:good(messages=[row(self.http.marked(unsafe))])]
            with self.assertRaises(RuntimeError) as result:
                self.run_task()
            self.assertNotIn(unsafe,str(result.exception))
        count = len(self.http.records)
        for text in ("", "x" * 48001, "\udc08", TOKEN):
            with self.assertRaises(RuntimeError):
                self.agent.run(text, self.cancel)
        self.assertEqual(len(self.http.records),count)

    def test_cancel_while_connecting_never_dispatches(self):
        original = self.http.connect
        def connect():
            if len(self.http.records) == 1:
                self.cancel.set()
            original()
        self.http.connect = connect
        with self.assertRaisesRegex(RuntimeError,"停止"):
            self.run_task()
        self.assertEqual([r[0] for r in self.http.records],["GET"])

if __name__ == "__main__":
    main()
