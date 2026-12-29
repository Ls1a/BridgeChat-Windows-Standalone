"""Public regression vector, signed once. Running these tests never needs a release key."""
import base64
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import signature
import sign_release


DATA = b"BridgeChat update verification fixture v1\n"
SIGNED = base64.b64decode(b"""
XmPm21yG4Kf91Q/vzfJ/+Vew5qut2BSlzAAxCdBUFjUZwZd+F/RSTUC2RHFmSkvu
W6y9xPAR4zJZ5oYKQU5nHw+fRvnbSHUQEpeOPPWso8iBd1UCjLAmi+rCYDG0QWFk
VxqD2UdZ+mewV05Gg+u8i6kuE+IdFolpN2jDuc2fA0AAlwkvTgh4nt28d7LpKcMs
WssmEkOFMei0v0aGrRy2tMEgTiRng9Pm5A/dyvwSem3VS7+bIYV+AsNfJW8TnzeG
WK1dFYLf24q1JX1fpZSGYPHhJOJCMRaqox2w8gSxjU1xcU9aREyPfmM9kY4WWAjg
QOXchhibUBOY1J8gyUqteesWjrjoLISEUHNrksoSbSIFdzUlRXoznvdAYsmDNGof
cPjOF8IUo6RIEvhuwpjvZ0qPxP2wjf+XekYbjYIFOW1PzvJci5ssZN8LrDzi1NHS
/gnq8w2qPAy0pefWqniEJrKOGTYQY4amwNj1Inrnnc26mcDaCZAL+v52Ubqjxx8i
""")


class UpdateSignature(unittest.TestCase):
    def test_known_public_fixture(self):
        self.assertEqual(len(SIGNED), 384)
        self.assertIs(signature.verify(DATA, SIGNED), True)

    def test_modified_payload(self):
        for data in (DATA[:-1], DATA + b"\n", DATA.replace(b"1", b"2"), b"", b"\0" + DATA):
            self.assertIs(signature.verify(data, SIGNED), False)

    def test_modified_signature(self):
        altered = bytes([SIGNED[0] ^ 1]) + SIGNED[1:]
        for sig in (altered, SIGNED[:-1], SIGNED + b"\n", b"\0" * 384, b"", None, "invalid"):
            self.assertIs(signature.verify(DATA, sig), False)
        self.assertIs(signature.verify(DATA.decode(), SIGNED), False)

    def test_unavailable_crypto_fails_closed(self):
        with patch.object(signature, "_windows", side_effect=OSError()), \
                patch.object(signature, "_openssl", side_effect=OSError()):
            self.assertIs(signature.verify(DATA, SIGNED), False)

    def test_publisher_checks_key_and_replaces_only_after_verification(self):
        temp = ROOT.parent / "tmp"
        temp.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=temp, prefix="signature-test-") as path:
            key = Path(path) / "not-a-key"
            key.write_bytes(b"placeholder")
            key.chmod(0o600)
            manifest = Path(path) / "manifest.json"
            manifest.write_bytes(DATA)
            target = manifest.with_suffix(".sig")
            target.write_bytes(b"old")
            run = subprocess.run

            def stub_sign(args, **kwargs):
                if "-sign" in args:
                    self.assertEqual(kwargs["input"], DATA)
                    return subprocess.CompletedProcess(args, 0, SIGNED)
                return run(args, **kwargs)

            with patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 0, b"wrong")):
                with self.assertRaises(ValueError):
                    sign_release.sign(key, manifest)
            self.assertEqual(target.read_bytes(), b"old")
            with patch.object(subprocess, "run", side_effect=stub_sign):
                self.assertEqual(sign_release.sign(key, manifest), target)
            self.assertEqual(target.read_bytes(), SIGNED)
            self.assertEqual(manifest.read_bytes(), DATA)


if __name__ == "__main__":
    unittest.main()
