"""Interactive BridgeChat installer only. Pinned Windows x64 desktop installers, no account access."""
from dataclasses import dataclass
from pathlib import Path
import hashlib
import os
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import bridge
import connections
import dependencies


@dataclass(frozen=True)
class Package:
    filename: str
    url: str
    size: int
    digest: str


# Mirror the exact user-scope Tencent.WorkBuddy and OpenAI.ChatGPT x64 manifests in microsoft/winget-pkgs.
DESKTOP = {
    "workbuddy": Package("WorkBuddySetup.exe",
        "https://download.codebuddy.cn/workbuddy/saas/win32-x64-user/WorkBuddy-win32-x64-user-5.13.2.46730741-396a5079.exe",
        469379968, "b0d42262b1c6f0bdc6a87ec09c2af24e4b792c8027da1dd281064292045c110b"),
    "codex": Package("CodexDesktop.msix",
        "https://persistent.oaistatic.com/codex-app-prod/releases/26.1218.14179.0/ChatGPT-x64.msix",
        855219759, "616b57398349bc3585363302bf6033517cb80a796fa4b2ee545b9415c12f2fd4"),
}


def verify(path, spec):
    if path.is_symlink() or not path.is_file() or path.stat().st_size != spec.size:
        raise RuntimeError("安装文件大小不符。")
    with path.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != spec.digest:
            raise RuntimeError("安装文件校验失败。")


def present(manager, actor):
    # A config directory, CLI or old ChatGPT-only package is not a Codex desktop installation.
    _, launcher, _ = manager._discover(actor, manager.paths[actor])
    if actor == "codex":
        if launcher.startswith("shell:AppsFolder\\" + connections.CHATGPT + "!"):
            return False
    return bool(launcher)


def target_for(install):
    return install.parent / "WorkBuddy"


def vendor_command(actor, path, install):
    if actor == "workbuddy":
        target = target_for(install)
        dependencies._guard(target)
        if target.exists() and (not target.is_dir() or any(target.iterdir())):
            raise RuntimeError("WorkBuddy 目录已有文件，请保留原目录。")
        # The NSIS /D switch must be last, with the full directory unquoted even with spaces.
        return dict(executable=str(path), args='"' + str(path) + '" /currentuser /S /D=' + str(target))
    # Windows verifies package signing and chooses the MSIX location. No policy overrides.
    # Pass only a fixed script, not a command containing the installer's path.
    ps = bridge.folder(37) / "WindowsPowerShell/v1.0/powershell.exe"
    return dict(args=[str(ps), "-NoLogo", "-NoProfile", "-NonInteractive", "-Command",
                      "try { Add-AppxPackage -Path $env:BRIDGECHAT_MSIX -ErrorAction Stop; exit 0 } catch { exit 1 }"],
                env=dict(os.environ, BRIDGECHAT_MSIX=str(path)))


def install(manager, actor, source=None):
    if present(manager, actor):
        return 0
    spec = DESKTOP[actor]
    with tempfile.TemporaryDirectory(prefix="BridgeChat-client-") as root:
        if source is None:
            path = Path(root) / spec.filename
            with path.open("x+b") as out:
                dependencies._download(spec, out, limit=spec.size)
        else:
            path = source / spec.filename
        verify(path, spec)
        if present(manager, actor):
            return 0
        result = subprocess.run(**vendor_command(actor, path, manager.install),
            cwd=root, close_fds=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            timeout=1200)
        if result.returncode != 0:
            return 3
        for _ in range(16):
            if present(manager, actor):
                return 0
            time.sleep(.5)
        return 4


def main(args):
    if os.name != "nt" or not 2 <= len(args) <= 3 or args[1] not in DESKTOP:
        return 1
    action, actor = args[:2]
    manager = bridge.manager_for(bridge.INSTALL)
    try:
        if action == "check":
            return 0 if present(manager, actor) else 10
        if action == "install":
            return install(manager, actor, Path(args[2]) if len(args)==3 else None)
        if action == "tool" and actor == "codex":
            from cli_agents import CliAgents
            cli = CliAgents(manager.home, manager.local, manager.roaming, manager.data)
            if not cli.inspect("codex")["available"]:
                dependencies.install("codex", manager.data)
            return 0 if cli.inspect("codex")["available"] else 4
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError):
        return 2
    return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
