"""All release files and the compatibility boundary for live UI updates."""
from pathlib import Path
import hashlib

APP=Path(__file__).resolve().parent
VERSION=(APP/"version.txt").read_text(encoding="utf-8-sig").strip()
EXE="BridgeChat-Windows-x64-Setup.exe"
UI="BridgeChat-UI.zip"
RUNTIME_SHA="52b9775fe08eb7344068fb2ea161482cd78fdccbbe921603271cd60aaaec5964"
NATIVE_SHA="9ad08aa045b685c3684a27514a84189a4289a9e4cbf98f2fe8d3123f566a355d"
PY_FILES=("bridge.py desk.py room.py mcp_server.py connections.py platform_win.py setup.py turns.py "
          "duty.py partners.py catalog.py peer.py fulltext.py wb_login.py providers.py cli_agents.py dependencies.py wb_direct.py edition.py updater.py "
          "signature.py release_feed.py pairing.py provision.py").split()
STATIC=("index.html app.js style.css avatar_codex.jpg bridgechat_icon.png bridgechat.ico "
        "avatar_antigravity.jpg avatar_muse.jpg avatar_chatgpt_web.jpg avatar_grok.jpg avatar_grokbot.jpg "
        "studio_backdrop.jpg studio_backdrop_dark.jpg").split()

def fingerprint():
    """Changes to native inputs, Python modules or interpreter require a full installer."""
    dig=hashlib.sha256(RUNTIME_SHA.encode())
    for name in sorted(PY_FILES):
        dig.update(name.encode())
        dig.update(hashlib.sha256((APP/name).read_bytes()).digest())
    return dig.hexdigest()
