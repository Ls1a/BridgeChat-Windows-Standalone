"""Native Windows integration. No shell strings, network or credential access."""
import ctypes
from ctypes import wintypes as wt
import os
from pathlib import Path
import re
import subprocess

EXECUTABLES = {"workbuddy": {"workbuddy.exe"}, "codex": {"codex.exe", "chatgpt.exe"}}
# The launcher exits after opening the versioned desktop process. Never launch it directly.
WORKBUDDY_PROCESSES = EXECUTABLES["workbuddy"] | {"workbuddy-app.exe"}


def processes(names):
    """Only inspect executable names for the selected products."""
    if os.name != "nt":
        return set()

    class Entry(ctypes.Structure):
        _fields_ = [("size", wt.DWORD), ("usage", wt.DWORD), ("pid", wt.DWORD),
                    ("heap", ctypes.c_size_t), ("module", wt.DWORD), ("threads", wt.DWORD),
                    ("parent", wt.DWORD), ("priority", wt.LONG), ("flags", wt.DWORD),
                    ("exe", wt.WCHAR * 260)]

    lib = ctypes.WinDLL("kernel32", use_last_error=True)
    lib.CreateToolhelp32Snapshot.restype = wt.HANDLE
    snap = lib.CreateToolhelp32Snapshot(2, 0)
    if snap == wt.HANDLE(-1).value:
        return set()
    result = set()
    try:
        entry = Entry()
        entry.size = ctypes.sizeof(entry)
        first = lib.Process32FirstW
        caller_sid, other_sid = wt.DWORD(), wt.DWORD()
        lib.ProcessIdToSessionId(os.getpid(), ctypes.byref(caller_sid))
        while first(wt.HANDLE(snap), ctypes.byref(entry)):
            name = entry.exe.casefold()
            if (name in names and lib.ProcessIdToSessionId(entry.pid, ctypes.byref(other_sid))
                    and caller_sid.value == other_sid.value):
                result.add(name)
            first = lib.Process32NextW
    finally:
        lib.CloseHandle(wt.HANDLE(snap))
    return result


def active_apps():
    return processes(WORKBUDDY_PROCESSES | EXECUTABLES["codex"])


def is_running(client, launch, active):
    if client == "workbuddy":
        return bool(active & WORKBUDDY_PROCESSES)
    if launch.startswith("shell:AppsFolder\\"):
        return bool(active & EXECUTABLES[client])
    return Path(launch).name.casefold() in active if launch else bool(active & EXECUTABLES[client])


def launch_app(client, target):
    if not target:
        raise ValueError("没有找到可启动的桌面应用，请手动打开并登录。")
    if os.name != "nt":
        raise ValueError("仅可在 Windows 启动应用。")
    if client == "codex" and re.fullmatch(
            r"shell:AppsFolder\\OpenAI\.(?:Codex|ChatGPT-Desktop)_[a-z0-9]+![A-Za-z0-9._-]+", target, re.I):
        # Activate the registered package. Its install directory is versioned.
        windows = ctypes.create_unicode_buffer(32768)
        if not ctypes.windll.kernel32.GetWindowsDirectoryW(windows, len(windows)):
            raise OSError("无法定位 Windows 系统目录")
        subprocess.Popen([str(Path(windows.value) / "explorer.exe"), target],
                         cwd=windows.value, close_fds=True, stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return
    path = Path(target)
    if not path.is_absolute() or path.name.casefold() not in EXECUTABLES[client] or not path.is_file():
        raise ValueError("未检测到可启动的桌面应用。请手动打开并登录。")
    subprocess.Popen([str(path)], cwd=path.parent, close_fds=True, stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


class Instance:
    """The owner keeps a byte-range lock. Signalling an existing copy needs no browser key."""
    def __init__(self, data):
        data.mkdir(parents=True, exist_ok=True)
        self.file = (data / "desk.lock").open("a+b")
        self.file.seek(0)
        self.owned = False

    def acquire(self):
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(self.file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return False
        self.owned = True
        return True

    def close(self):
        self.file.close()
