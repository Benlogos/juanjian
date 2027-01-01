# -*- coding: utf-8 -*-
"""Windows 会话级单实例命名 Mutex（Qt-free helper，供新主入口/测试用）。"""
from __future__ import annotations

import os
from typing import Optional

_HANDLE: Optional[int] = None
DEFAULT_MUTEX = "Local\\JuanJian-Main-v1"


def acquire(name: str = DEFAULT_MUTEX) -> bool:
    """返回 False 表示同会话已有主窗口在运行。取不到 kernel32 时放行不拦。"""
    global _HANDLE
    if os.name != "nt":
        return True
    try:
        import ctypes
        from ctypes import wintypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
        k32.CreateMutexW.restype = wintypes.HANDLE
        handle = k32.CreateMutexW(None, False, name)
        if not handle:
            return True
        if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
            try:
                k32.CloseHandle(handle)
            except Exception:
                pass
            return False
        _HANDLE = int(handle)
        return True
    except Exception:
        return True


def release() -> None:
    global _HANDLE
    if _HANDLE is not None and os.name == "nt":
        try:
            import ctypes
            ctypes.windll.kernel32.CloseHandle(_HANDLE)
        except Exception:
            pass
    _HANDLE = None


def handle() -> Optional[int]:
    return _HANDLE
