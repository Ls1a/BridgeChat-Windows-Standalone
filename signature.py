"""Detached update signatures, RSA-3072 PKCS#1 v1.5 with SHA-256.

The signed bytes are the EXACT manifest file. Decode JSON only after verify().
Windows uses CNG. OpenSSL on development hosts checks the same test vectors.
"""
from __future__ import annotations

import base64
import ctypes as C
import hashlib
import os


_PUBLIC = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAs+rl6J3T/MJZ8d3eILng
HoufsBvrc5tsDZWy0xUMhqa2pRKZ0vuwi5lOyxHdhrqwYP56mwXWzCmKqJnCnF/H
SyYay6KcErmBDAQko96dqGUJIRTNuC1pHjaBTfGatskNXo3h/cBfpi9WQfOtlcvS
aCyXmtv/Rp8NHxCdDE/edomV9RXf/ursNKD5lmni0HtgTpbxs5E3pcHcpr+ynOYU
ik87q0Oqv9v0dqb284PRVOrNmoK7gnDzMINZj09yolrrWrHnO+Nxv9LgZs3o5Mwx
dDhc91AA9PAS46aHuA/Echg1sgFySwDYhqTwsWkg6E7M1I8EAe8R1w5ovKZzufdD
swRRjj5jN9KVoqOSq879XqTjJ1tX5p+OZ0OUTZFEdibSoL5RsqN3KrYzpAYhGXqJ
xBBcEqDc/jEI4CzBear4aKCBJxuKkum06vREuAkkbu8dUYP+FlxvhIZCWWthMUp6
92yNcU3RTJufODBHOZoQEessVzMlbmKggJBOdJPBTDglAgMBAAE=
-----END PUBLIC KEY-----
"""
SIGNATURE_SIZE = 384


def _windows(data, signature):
    """Decode SubjectPublicKeyInfo using Crypt32 and pass its key to BCrypt."""
    crypt = C.WinDLL("crypt32.dll", winmode=0x800)  # LOAD_LIBRARY_SEARCH_SYSTEM32
    bcrypt = C.WinDLL("bcrypt.dll", winmode=0x800)
    ptr, dword = C.c_void_p, C.c_uint32
    decode = crypt.CryptDecodeObjectEx
    decode.argtypes = [dword, ptr, ptr, dword, dword, ptr, ptr, C.POINTER(dword)]
    decode.restype = C.c_int32
    import_key = crypt.CryptImportPublicKeyInfoEx2
    import_key.argtypes = [dword, ptr, dword, ptr, C.POINTER(ptr)]
    import_key.restype = C.c_int32
    check = bcrypt.BCryptVerifySignature
    check.argtypes = [ptr, ptr, ptr, dword, ptr, dword, dword]
    check.restype = C.c_int32
    destroy = bcrypt.BCryptDestroyKey
    destroy.argtypes = [ptr]
    destroy.restype = C.c_int32

    der = base64.b64decode(b"".join(_PUBLIC.splitlines()[1:-1]), validate=True)
    # X509_ASN_ENCODING = 1, X509_PUBLIC_KEY_INFO = (LPCSTR)8.
    params = (1, 8, C.create_string_buffer(der), len(der), 0, None)
    length = dword()
    if not decode(*params, None, C.byref(length)) or not 0 < length.value <= 16384:
        return False
    info = C.create_string_buffer(length.value)
    if not decode(*params, info, C.byref(length)):
        return False
    key = ptr()
    if not import_key(1, info, 0, None, C.byref(key)) or not key.value:
        return False
    try:
        class PKCS1Padding(C.Structure):
            _fields_ = [("pszAlgId", C.c_wchar_p)]
        padding = PKCS1Padding("SHA256")
        digest = hashlib.sha256(data).digest()
        return check(key, C.byref(padding), C.create_string_buffer(digest), len(digest),
                     C.create_string_buffer(signature), len(signature), 2) == 0  # BCRYPT_PAD_PKCS1
    finally:
        destroy(key)


def _openssl(data, signature):
    import subprocess
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory(prefix="bridge-signature-") as folder:
        pub = Path(folder) / "public.pem"
        sig = Path(folder) / "manifest.sig"
        pub.write_bytes(_PUBLIC)
        sig.write_bytes(signature)
        try:
            result = subprocess.run(
                ["openssl", "dgst", "-sha256", "-verify", str(pub), "-signature", str(sig),
                 "-sigopt", "rsa_padding_mode:pkcs1"],
                input=data, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)
        except subprocess.SubprocessError:
            return False
        return result.returncode == 0


def verify(data: bytes, signature: bytes) -> bool:
    if type(data) is not bytes or type(signature) is not bytes or len(signature) != SIGNATURE_SIZE:
        return False
    try:
        if os.name == "nt":
            return _windows(data, signature)
        return _openssl(data, signature)
    except (OSError, AttributeError, C.ArgumentError, ValueError):
        return False
