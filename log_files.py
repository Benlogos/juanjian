# -*- coding: utf-8 -*-
"""应用文本日志：统一路径 + 追加写入 + 大小轮转（P3-4 健壮性 / 可观测）。

卷见自己的日志统一落在 ``paths.log_dir()``（= ``<home>/logs``），文件名集中在这里登记：

================  ===================  ===================================================
名字              文件                  写入方
================  ===================  ===================================================
``gui``           ``gui_errors.log``   ``ui_qt.app.log_error``（Qt 未捕获异常 + 堆栈）
``boot``          ``boot_error.log``   ``main._log_boot_error``（启动失败）
``oplog``         ``oplog_errors.log`` ``activity_log._note_error``（操作记录写入失败）
``shutdown``      ``shutdown.log``     ``main_window_tools._cleanup_blocking``（关闭告警）
================  ===================  ===================================================

另：独立工具窗的 stderr 落 ``<logs>/tools/<script>-<stamp>.log``（``tools_log_dir`` /
``prune_old_logs`` 控制数量）。MinerU 引擎自己写的 ``doclib*.log`` 不归本模块管。

**轮转**：单文件超过 ``max_bytes``（默认 512 KiB）→ ``x.log`` → ``x.log.1`` → … → ``x.log.<backups>``
（``backups`` 默认 3，最老丢弃），再开新文件写。追加一律 UTF-8；**所有函数不抛异常**
（日志写入失败绝不能影响主流程）。
"""
from __future__ import annotations

import os
import time

import paths

DEFAULT_MAX_BYTES = 512 * 1024
DEFAULT_BACKUPS = 3
TOOLS_KEEP = 30

NAMES = {
    "gui": "gui_errors.log",
    "boot": "boot_error.log",
    "oplog": "oplog_errors.log",
    "shutdown": "shutdown.log",
}


def log_path(name: str) -> str:
    """日志名（gui/boot/oplog/shutdown；也接受直接文件名）→ ``paths.log_dir()`` 下完整路径。"""
    return os.path.join(paths.log_dir(), NAMES.get(str(name), str(name)))


def rotate(path: str, max_bytes: int = DEFAULT_MAX_BYTES, backups: int = DEFAULT_BACKUPS) -> bool:
    """``path`` 超过 ``max_bytes`` 时轮转（``path``→``.1``→…→``.backups``，最老丢弃）→ 是否轮转过。

    文件不存在、体积未超、或参数无效 → 直接 False（不建目录、不抛异常）。
    """
    try:
        if max_bytes <= 0 or backups < 1 or not os.path.isfile(path):
            return False
        if os.path.getsize(path) <= max_bytes:
            return False
        for i in range(backups, 0, -1):
            src = path if i == 1 else "%s.%d" % (path, i - 1)
            dst = "%s.%d" % (path, i)
            if os.path.exists(src):
                os.replace(src, dst)          # 覆盖最老的那一份
        return True
    except OSError:
        return False


def append_log(name: str, text: str, *, stamp: bool = False, max_bytes: int = DEFAULT_MAX_BYTES,
               backups: int = DEFAULT_BACKUPS) -> bool:
    """追加写到 ``log_path(name)``（写前按大小轮转）。返回是否写成；不抛异常。

    ``stamp=True``：每行前面加 ``[YYYY-mm-dd HH:MM:SS] ``。
    """
    try:
        path = log_path(name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        rotate(path, max_bytes=max_bytes, backups=backups)
        body = "" if text is None else str(text)
        if body and not body.endswith("\n"):
            body += "\n"
        if stamp and body:
            ts = time.strftime("%Y-%m-%d %H:%M:%S")
            body = "".join("[%s] %s" % (ts, ln) for ln in body.splitlines(keepends=True))
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(body)
        return True
    except OSError:
        return False


def tools_log_dir() -> str:
    """独立工具窗 stderr 日志目录（``<logs>/tools``）。"""
    return os.path.join(paths.log_dir(), "tools")


def prune_old_logs(folder: str, keep: int = TOOLS_KEEP) -> int:
    """只保留 ``folder`` 下最新的 ``keep`` 个 ``.log``（按 mtime，旧的删）→ 删除个数；不抛异常。"""
    removed = 0
    try:
        if keep < 1 or not os.path.isdir(folder):
            return 0
        items = [os.path.join(folder, n) for n in os.listdir(folder) if n.endswith(".log")]
        items = [p for p in items if os.path.isfile(p)]
        if len(items) <= keep:
            return 0
        items.sort(key=lambda p: os.path.getmtime(p), reverse=True)
        for p in items[keep:]:
            try:
                os.remove(p)
                removed += 1
            except OSError:
                pass
    except OSError:
        pass
    return removed
