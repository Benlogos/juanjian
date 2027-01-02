# -*- coding: utf-8 -*-
"""独立工具窗口（校阅台 / 复核台 / 速查）子进程生命周期（Qt-free / 无 Tk）。

这些工具是独立子进程；主窗只做两件事：
  - 记录 `_review_procs`（proc / label / t0 / done ...）；
  - 轮询退出并写日志、回调 ``on_review_window_closed`` 刷新阶段条/检查器。
本模块只操作记录字典与回调，不碰 Tk 控件。
"""
from __future__ import annotations

import time
from typing import Any, Callable, Dict, List, Optional


def format_elapsed(sec: Any) -> str:
    try:
        sec = int(round(float(sec)))
    except (ValueError, TypeError):  # 兜底：失败时走默认分支（返回/继续）
        return "?"
    if sec < 60:
        return "%d 秒" % sec
    if sec < 3600:
        return "%d 分 %02d 秒" % (sec // 60, sec % 60)
    return "%d 小时 %02d 分" % (sec // 3600, (sec % 3600) // 60)


def log_tail(log_path: str, limit: int = 180) -> str:
    """子进程日志最后一条有效输出（给异常退出提示用）。"""
    import os
    if not log_path or not os.path.isfile(log_path):
        return ""
    try:
        with open(log_path, "rb") as fh:
            text = fh.read()[-3000:].decode("utf-8", "replace")
        lines = [ln.strip() for ln in text.splitlines()
                 if ln.strip() and not ln.startswith("===") and not ln.startswith("--")]
        return (" · " + lines[-1][:limit]) if lines else ""
    except OSError:
        return ""


def record_launch(procs: List[Dict[str, Any]], proc: Any, *, label: str,
                  script: str, args: List[str], now: Optional[float] = None) -> Dict[str, Any]:
    """登记一次子进程启动（列表最多保留最近 20 条）。"""
    t0 = time.time() if now is None else float(now)
    rec = {"proc": proc, "label": label, "script": script,
           "args": list(args), "t0": t0, "done": False,
           "code": None, "elapsed": 0.0, "notified": False,
           "finished_at": ""}
    procs.append(rec)
    del procs[:-20]
    return rec


def mark_finished(rec: Dict[str, Any], code: Any,
                  now: Optional[float] = None) -> Dict[str, Any]:
    """把一条记录标成已结束（幂等，已结束的不重复改）。"""
    now = time.time() if now is None else float(now)
    rec.update(done=True, code=code,
               elapsed=round(now - rec.get("t0", now), 1),
               finished_at=time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now)))
    return rec


def active_windows(procs: Optional[List[Dict[str, Any]]]) -> List[Dict[str, Any]]:
    return [r for r in (procs or []) if not r.get("done")]


def last_window(procs: Optional[List[Dict[str, Any]]]) -> Optional[Dict[str, Any]]:
    done = [r for r in (procs or []) if r.get("done")]
    return done[-1] if done else None


def poll_windows(procs: Optional[List[Dict[str, Any]]],
                 log_fn: Callable[..., None],
                 tail_fn: Callable[[], str],
                 on_closed: Callable[[Dict[str, Any]], None],
                 now: Optional[float] = None) -> List[Dict[str, Any]]:
    """轮询未结束的子进程；退出时补日志并触发回调。返回本轮结束的记录。"""
    finished: List[Dict[str, Any]] = []
    for rec in list(procs or []):
        if rec.get("done"):
            continue
        try:
            code = rec["proc"].poll()
        except Exception:  # 兜底：异常降级，继续后续流程
            code = None
        if code is None:
            continue
        mark_finished(rec, code, now=now)
        if not rec.get("notified"):
            el = format_elapsed(rec.get("elapsed", 0))
            if code == 0:
                log_fn("%s 已关闭（用时 %s）" % (rec.get("label", "窗口"), el), "dim")
            else:
                try:
                    # 每条记录自带 stderr 日志文件时优先用它（多个工具窗同时开着
                    # 也不会把尾巴指到别人头上）；旧调用方仍走 tail_fn()。
                    if rec.get("log_path"):
                        tail = log_tail(str(rec.get("log_path")))
                    else:
                        tail = tail_fn()
                except Exception:  # 兜底：异常降级，继续后续流程
                    tail = ""
                log_fn("%s 异常退出（退出码 %s，用时 %s）%s" % (
                    rec.get("label", "窗口"), code, el, tail), "err")
        try:
            on_closed(rec)
        except Exception:  # 兜底：非关键失败忽略
            pass
        finished.append(rec)
    return finished


def startup_failure_message(rec: Dict[str, Any], code: Any, log_path: str,
                            tail: str = "") -> str:
    name = rec.get("label", "窗口")
    return "%s 启动失败（退出码 %s）%s%s" % (
        name, code, tail, (" · 日志 " + log_path) if log_path else "")
