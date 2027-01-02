# -*- coding: utf-8 -*-
"""关闭协议 / 后台收尾（Qt-free；只有对操作对象的属性读写，不碰 Tk 控件）。

旧 Tk App 与后续 Qt 主窗都可通过同一套小函数判断关闭行为、描述忙碌状态、
按顺序清理：取消解析 → 终止 DeTars 模型进程树 → 按需关闭工具子进程 → 停托盘。
"""
from __future__ import annotations

import os
import subprocess
from typing import Any, Callable, Optional

import mineru_core as core

from .config import get_close_action, normalize_close_action, set_close_action


def busy_description(app: Any) -> str:
    """当前阻碍直接退出的任务，用「、」串成一句人话；空闲返回空串。"""
    parts = []
    if getattr(app, "parsing", False):
        parts.append("正在解析文档")
    if getattr(app, "desensing", False):
        parts.append("后台脱敏/打码任务进行中")
    if getattr(app, "busy", False):
        parts.append("引擎操作进行中")
    try:
        n_tool = len(app.active_review_windows())
    except Exception:  # 兜底：异常降级，继续后续流程
        n_tool = 0
    if n_tool:
        parts.append("有 %d 个工具窗口在运行" % n_tool)
    proc = getattr(app, "_model_proc", None)
    if proc is not None and proc.poll() is None:
        parts.append("DeTars 模型进程在运行")
    return "、".join(parts)


def request_graceful_tool_close(proc: Any, timeout: float = 6.0) -> bool:
    """先请工具子进程自己关（WM_CLOSE → 它会提交当前页编辑/保存状态）。

    能正常退出返回 True；超时或无窗口可关返回 False，由调用方决定强杀。
    Windows 上 ``taskkill /PID``（不带 /F）就是向该进程的顶层窗口投 WM_CLOSE，
    工具窗的 closeEvent 会走「提交编辑 → 保存状态 → 记操作记录」那条正常路径。
    """
    if proc is None:
        return True
    try:
        if proc.poll() is not None:
            return True
    except Exception:  # 兜底：关闭/清理失败不阻断主流程
        return True
    try:
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/PID", str(proc.pid)],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, timeout=5,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        else:
            proc.terminate()
    except (OSError, subprocess.SubprocessError):  # 兜底：关闭/清理失败不阻断主流程
        return False
    try:
        proc.wait(timeout=timeout)
        return True
    except Exception:  # 兜底：关闭/清理失败不阻断主流程
        return False


def cleanup_for_close(app: Any, stop_tools: bool = True) -> list:
    """关窗前收尾：取消解析、终止 DeTars 进程树、优雅关闭工具子进程、停托盘。

    返回需要告知用户的告警（例如某个工具窗没响应关闭请求、已被强杀）。
    """
    warnings = []
    evt = getattr(app, "_parse_cancel", None)
    if evt is not None and getattr(app, "parsing", False):
        try:
            evt.set()
        except Exception:  # 兜底：关闭/清理失败不阻断主流程
            pass
    proc = getattr(app, "_model_proc", None)
    if proc is not None and proc.poll() is None:
        try:
            core._kill(proc.pid)
            proc.wait(timeout=10)
        except Exception:  # 兜底：关闭/清理失败不阻断主流程
            try:
                proc.terminate()
            except Exception:  # 兜底：关闭/清理失败不阻断主流程
                pass
    if stop_tools:
        grace = float(getattr(app, "_tool_close_grace", 6.0) or 6.0)
        for rec in list(getattr(app, "_review_procs", None) or []):
            if rec.get("done"):
                continue
            p = rec.get("proc")
            if p is None or p.poll() is not None:
                continue
            # 先让窗口自己走 closeEvent（OCR 校阅台会在那里提交当前页编辑、
            # 保存视图状态；复核台会写收尾记录）。直接杀进程会丢这些改动。
            if not request_graceful_tool_close(p, timeout=grace):
                label = rec.get("label") or "工具窗口"
                warnings.append(
                    "「%s」未在 %.0f 秒内响应关闭请求（可能有未保存内容），已强制结束"
                    % (label, grace))
                try:
                    core._kill(p.pid)
                except Exception:  # 兜底：关闭/清理失败不阻断主流程
                    pass
    tray = getattr(app, "_tray", None)
    if tray is not None:
        try:
            tray.stop()
        except Exception:  # 兜底：关闭/清理失败不阻断主流程
            pass
        app._tray = None
    return warnings


def request_exit_prompt(desc: str) -> Optional[tuple]:
    """有任务时退出的确认框文案；空闲返回 None。"""
    if not desc:
        return None
    return ("仍有任务在进行",
            "%s。\n现在退出会终止这些任务，确定要退出吗？" % desc)


def close_action(cfg: Any) -> str:
    return get_close_action(cfg)


def persist_close_action(cfg: dict, action: Any, save_fn: Callable[[dict], Any]) -> str:
    chosen = normalize_close_action(action)
    set_close_action(cfg, chosen)
    try:
        save_fn(cfg)
    except Exception:  # 兜底：关闭/清理失败不阻断主流程
        pass
    return chosen
