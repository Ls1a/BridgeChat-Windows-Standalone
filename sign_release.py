"""Publisher-only helper. Sign exact manifest bytes using a private key kept outside the repository."""
import argparse
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from signature import verify


def sign(key: Path, manifest: Path) -> Path:
    if not key.is_file() or key.is_symlink():
        raise ValueError("请选择单独保管的发布私钥。")
    if os.name != "nt" and stat.S_IMODE(key.stat().st_mode) & 0o077:
        raise ValueError("发布私钥只能由持有人读取，请检查文件权限。")
    target = manifest.with_suffix(".sig")
    if (not manifest.is_file() or manifest.suffix.lower() != ".json" or manifest.is_symlink()
            or target.is_symlink() or manifest.samefile(key)
            or (target.exists() and target.samefile(key))):
        raise ValueError("请提供独立的 JSON 清单和签名路径。")
    data = manifest.read_bytes()
    result = subprocess.run(["openssl", "dgst", "-sha256", "-sign", str(key.resolve()),
                             "-sigopt", "rsa_padding_mode:pkcs1"],
                            input=data, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=30)
    if result.returncode != 0 or not verify(data, result.stdout):
        raise ValueError("签名或验签失败。请检查 OpenSSL 和本项目对应的发布私钥。")
    with tempfile.NamedTemporaryFile(dir=target.parent, prefix=".signature-", delete=False) as out:
        path = Path(out.name)
        out.write(result.stdout)
    try:
        if manifest.read_bytes() != data:
            raise ValueError("签名期间清单已变更，请重新签名。")
        os.replace(path, target)
    finally:
        path.unlink(missing_ok=True)
    return target


def main():
    parser = argparse.ArgumentParser(description="对 BridgeChat Windows 更新清单签名并核验。")
    parser.add_argument("key", type=Path, help="独立保存的 RSA 发布私钥")
    parser.add_argument("manifest", type=Path, help="最终清单 manifest.json")
    args = parser.parse_args()
    try:
        target = sign(args.key, args.manifest)
    except ValueError as exc:
        parser.error(str(exc))
    except (OSError, subprocess.SubprocessError):
        parser.error("签名未完成，请检查 OpenSSL 和文件权限。")
    print(f"已签名并验签通过，输出文件 {target.name}")


if __name__ == "__main__":
    main()
