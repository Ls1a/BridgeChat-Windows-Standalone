"""File replacement must be reversible if the deployed transport does not start."""
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import setup


class RecoveryTest(unittest.TestCase):
    def test_revert_failed_check(self):
        with tempfile.TemporaryDirectory() as temp:
            home=Path(temp)
            dest=home/"BridgeChatWin"
            def prepare(name,items):
                bundle=home/name
                (bundle/"app").mkdir(parents=True)
                for file,data in items.items():
                    (bundle/file).write_bytes(data)
                manifest={k:hashlib.sha256(v).hexdigest() for k,v in items.items()}
                (bundle/setup.MANIFEST).write_bytes(json.dumps(manifest).encode())
                return bundle
            first=prepare("first",{"app/a":b"original"})
            second=prepare("second",{"app/a":b"updated","app/b":b"added"})
            setup.deploy(first,dest)
            def failed(root):
                self.assertEqual((root/"app/a").read_bytes(),b"updated")
                raise RuntimeError("probe")
            with self.assertRaisesRegex(RuntimeError,"probe"):
                setup.deploy(second,dest,failed)
            self.assertEqual((dest/"app/a").read_bytes(),b"original")
            self.assertFalse((dest/"app/b").exists())
            self.assertEqual((dest/setup.MANIFEST).read_bytes(),(first/setup.MANIFEST).read_bytes())
