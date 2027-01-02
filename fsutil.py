# -*- coding: utf-8 -*-
"""文件系统小工具：唯一临时名、原子写文本、跨进程文件锁（B1-5）。"""
from __future__ import annotations

import os
import threading
import time
import uuid
from typing import Any


def unique_tmp_path(path: str) -> str:
    """同目录下的唯一临时文件名（不再用固定 ``path + ".tmp"``，避免多进程互踩）。"""
    return "%s.%d.%d.%s.tmp" % (
        path, os.getpid(), threading.get_ident(), uuid.uuid4().hex[:8])


#: Windows 上 os.replace 偶发被短暂占用（杀软扫描/索引器/读句柄未释放）时，
#: 重试次数与退避（总等待约 1 秒），避免把瞬时共享冲突弹成操作报错。
REPLACE_ATTEMPTS = 8


def _is_transient_replace_error(exc: OSError) -> bool:
    if isinstance(exc, PermissionError):
        return True
    if getattr(exc, "winerror", None) in (5, 32, 33):   # ACCESS_DENIED / SHARING / LOCK
        return True
    return getattr(exc, "errno", None) in (13, 16)      # EACCES / EBUSY


def replace_with_retry(src: str, dst: str) -> None:
    """os.replace + 瞬时共享冲突重试（WinError 5/32/33、EACCES/EBUSY）。"""
    delay = 0.02
    for attempt in range(REPLACE_ATTEMPTS):
        try:
            os.replace(src, dst)
            return
        except OSError as exc:
            if attempt >= REPLACE_ATTEMPTS - 1 or not _is_transient_replace_error(exc):
                raise
            time.sleep(delay)
            delay = min(0.25, delay * 1.8)


def atomic_write_text(path: str, text: str, encoding: str = "utf-8",
                      newline: str = "") -> None:
    """写唯一临时文件后 os.replace 原子替换；偶发共享冲突自动短暂重试。

    瞬时的 PermissionError / WinError 5/32/33 往往来自杀软/索引器正在读临时文件
    或目标文件，重试即可成功；持续失败仍抛出原异常，并清理临时文件。
    """
    parent = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent, exist_ok=True)
    tmp = unique_tmp_path(path)
    try:
        with open(tmp, "w", encoding=encoding, newline=newline) as handle:
            handle.write(text)
        replace_with_retry(tmp, path)
    except Exception:  # 兜底：保存/写入失败不阻断主流程
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except OSError:
            pass
        raise


class FileLock:
    """跨进程文件锁（Windows: msvcrt.locking 字节锁；POSIX: fcntl.flock）。

    用法::

        with FileLock(target_path, timeout=10.0):
            ...
    锁文件为 ``<target>.lock``（不删除，避免删除与加锁的竞态）。
    单进程内并发由调用方的 threading 锁/本类一起串行化；超时抛 TimeoutError。
    """

    def __init__(self, path: str, timeout: float = 10.0, poll: float = 0.03) -> None:
        self.target = os.path.abspath(path)
        self.lock_path = self.target + ".lock"
        self.timeout = timeout
        self.poll = poll
        self._handle = None

    def _open(self) -> Any:
        parent = os.path.dirname(self.lock_path)
        os.makedirs(parent, exist_ok=True)
        handle = open(self.lock_path, "a+b")
        try:
            handle.seek(0, os.SEEK_END)
            if handle.tell() == 0:
                handle.write(b"0")
                handle.flush()
        except OSError:
            pass
        return handle

    def acquire(self) -> "FileLock":
        handle = self._open()
        self._handle = handle
        deadline = time.monotonic() + max(0.0, float(self.timeout))
        while True:
            try:
                if os.name == "nt":
                    import msvcrt
                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)  # type: ignore[attr-defined]
                return self
            except OSError as exc:
                if time.monotonic() >= deadline:
                    try:
                        handle.close()
                    except OSError:
                        pass
                    self._handle = None
                    raise TimeoutError("等待文件锁超时：" + self.lock_path) from exc
                time.sleep(self.poll)

    def release(self) -> None:
        handle, self._handle = self._handle, None
        if handle is None:
            return
        try:
            if os.name == "nt":
                import msvcrt
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)  # type: ignore[attr-defined]
        except OSError:
            pass
        try:
            handle.close()
        except OSError:
            pass

    def __enter__(self) -> "FileLock":
        return self.acquire()

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.release()
