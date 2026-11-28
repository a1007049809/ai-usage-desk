"""检测当前前台窗口属于哪个 AI 客户端。"""

from __future__ import annotations

import ctypes
import ctypes.wintypes
from typing import Optional

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32

PROCESS_QUERY_LIMITED_INFORMATION = 0x1000

# 进程名（不含 .exe）-> provider_id
PROCESS_MAP = {
    "cursor": "cursor",
    "antigravity": "antigravity",
    "grok bot": "grokbot",
    "grokbot": "grokbot",
}

PROVIDER_LABELS = {
    "cursor": "Cursor",
    "grokbot": "Grok Bot",
    "antigravity": "Antigravity",
}


class _WinFocus:
    GetForegroundWindow = user32.GetForegroundWindow
    GetForegroundWindow.restype = ctypes.wintypes.HWND

    GetWindowThreadProcessId = user32.GetWindowThreadProcessId
    GetWindowThreadProcessId.argtypes = [
        ctypes.wintypes.HWND,
        ctypes.POINTER(ctypes.wintypes.DWORD),
    ]
    GetWindowThreadProcessId.restype = ctypes.wintypes.DWORD

    OpenProcess = kernel32.OpenProcess
    OpenProcess.argtypes = [
        ctypes.wintypes.DWORD,
        ctypes.wintypes.BOOL,
        ctypes.wintypes.DWORD,
    ]
    OpenProcess.restype = ctypes.wintypes.HANDLE

    CloseHandle = kernel32.CloseHandle
    CloseHandle.argtypes = [ctypes.wintypes.HANDLE]
    CloseHandle.restype = ctypes.wintypes.BOOL

    QueryFullProcessImageNameW = kernel32.QueryFullProcessImageNameW
    QueryFullProcessImageNameW.argtypes = [
        ctypes.wintypes.HANDLE,
        ctypes.wintypes.DWORD,
        ctypes.wintypes.LPWSTR,
        ctypes.POINTER(ctypes.wintypes.DWORD),
    ]
    QueryFullProcessImageNameW.restype = ctypes.wintypes.BOOL


def _process_image_name(pid: int) -> str:
    handle = _WinFocus.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = ctypes.wintypes.DWORD(len(buf))
        if not _WinFocus.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            return ""
        return buf.value
    finally:
        _WinFocus.CloseHandle(handle)


def detect_active_provider() -> Optional[str]:
    """若前台窗口是 Cursor / Grok Bot / Antigravity，返回 provider_id，否则 None。"""
    hwnd = _WinFocus.GetForegroundWindow()
    if not hwnd:
        return None
    pid = ctypes.wintypes.DWORD(0)
    _WinFocus.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    if not pid.value:
        return None
    path = _process_image_name(int(pid.value))
    if not path:
        return None
    name = path.replace("\\", "/").rsplit("/", 1)[-1]
    stem = name[:-4] if name.lower().endswith(".exe") else name
    key = stem.lower().strip()
    return PROCESS_MAP.get(key)
