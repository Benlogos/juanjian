# -*- coding: utf-8 -*-
"""批量解析队列与进度状态（Qt-free / 无 Tk）。

worker 只往队列里丢事件，主线程按固定协议消费：
  parse_q: ("status", path, text) / ("out", path, out) / ("done", ok_n, total)
  prog_q:  ("reset",) / ("tick", path, info) / ("finish",)
本模块把 worker 循环、进度文案、进度节流状态抽出来，旧 Tk 壳与后续 Qt 壳
都只负责把事件渲染到控件。
"""
from __future__ import annotations

import os
import threading
import time
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence


def pending_paths(files: Iterable[Dict[str, Any]]) -> List[str]:
    """未完成的文件路径（状态以「完成」开头的不重复跑）。"""
    return [f["path"] for f in files if not str(f.get("status") or "").startswith("完成")]


def format_progress(info: Optional[Dict[str, Any]], elapsed: float) -> str:
    """把进度快照翻译成一句人话。

    页数只有在「版面分析」阶段才讲得通——那之后页早就全过完了，
    再显示「文字识别 · 第 60/60 页」会让人以为在重复解析。
    """
    if info is None:
        return "排队中 … · %.0fs" % elapsed
    phase = info.get("phase") or ""
    if phase == "排队":
        return "排队中 … · %.0fs" % elapsed
    if phase == "生成 Markdown":
        return "正在生成 Markdown · %.0fs" % elapsed
    if phase == "版面分析" and info.get("total"):
        return "版面分析 · 第 %s/%s 页 · %.0fs" % (
            info.get("done"), info.get("total"), elapsed)
    if info.get("sub_total"):
        return "%s %s/%s · %.0fs" % (
            phase, info.get("sub_done"), info.get("sub_total"), elapsed)
    if info.get("total"):
        return "%s · 已解析 %s/%s 页 · %.0fs" % (
            phase, info.get("done"), info.get("total"), elapsed)
    return "%s · 已用 %.0fs" % (phase, elapsed)


def run_parse_batch(todo: Sequence[str], tier: str, cancel_evt: threading.Event,
                    parse_q: Any, prog_q: Any,
                    *, log_fn: Optional[Callable[..., None]] = None,
                    parse_fn: Optional[Callable[..., Any]] = None,
                    out_path_fn: Optional[Callable[[str], str]] = None,
                    on_file_start: Optional[Callable[[str], None]] = None) -> int:
    """后台线程目标：逐个调 OCR 解析并把状态/进度写回队列。返回成功数。

    不碰任何 Tk/Qt 控件；``parse_fn`` / ``out_path_fn`` 缺省时动态取
    ``mineru_core.parse_file`` / ``default_out_path``（便于测试替换且尊重运行期 patch）。
    """
    import mineru_core as core
    log = log_fn or (lambda *_a, **_k: None)
    parse = parse_fn or core.parse_file
    make_out = out_path_fn or core.default_out_path
    ok_n = 0
    total = len(todo)
    for idx, path in enumerate(todo, 1):
        if cancel_evt.is_set():
            for rest_path in todo[idx - 1:]:
                parse_q.put(("status", rest_path, "已取消"))
            break
        if on_file_start is not None:
            try:
                on_file_start(path)
            except Exception:  # 兜底：非关键失败忽略
                pass
        parse_q.put(("status", path, "解析中"))
        if total > 1:
            log("[%d/%d] %s" % (idx, total, os.path.basename(path)), "dim")
        prog_q.put(("reset",))

        def on_prog(info: Dict[str, Any], _p: str = path) -> None:
            prog_q.put(("tick", _p, info))

        out = make_out(path)
        try:
            ok, msg = parse(path, out_md=out, tier=tier,
                            log=log, cancel=cancel_evt, progress=on_prog)
        except Exception as exc:
            log("解析异常：" + repr(exc), "err")
            ok, msg = False, "异常"
        prog_q.put(("finish",))
        if ok:
            status = "完成 · " + str(msg)
        elif msg == "已取消":
            status = "已取消"
        else:
            status = "失败 · " + str(msg)
        parse_q.put(("status", path, status))
        parse_q.put(("out", path, out if ok else ""))
        if ok:
            ok_n += 1
        if cancel_evt.is_set():
            for rest_path in todo[idx:]:
                parse_q.put(("status", rest_path, "已取消"))
            break
    parse_q.put(("done", ok_n, total))
    return ok_n


class ProgressTracker:
    """解析进度节流与「已用 N 秒」心跳（无 UI 依赖）。"""

    def __init__(self) -> None:
        self.mark = 0
        self.info: Optional[Dict[str, Any]] = None
        self.active = False
        self.started = 0.0
        self.heartbeat = 0.0

    def reset(self, now: Optional[float] = None) -> None:
        self.mark = 0
        self.info = None
        self.active = True
        self.started = time.time() if now is None else float(now)

    def finish(self) -> None:
        self.info = None
        self.active = False

    def apply_tick(self, info: Dict[str, Any]) -> Optional[str]:
        """应用一条 tick；跨过 25% 时返回要写进日志的一行（否则 None）。"""
        self.info = info
        try:
            pct = int(info.get("percent") or 0)
        except (TypeError, ValueError):
            pct = 0
        mark = pct // 25
        if mark <= self.mark:
            return None
        self.mark = mark
        phase = info.get("phase") or ""
        done, total = info.get("done") or 0, info.get("total") or 0
        elapsed = float(info.get("elapsed") or 0)
        if total:
            return "  进度 %d%% · %s · %s/%s 页（%.1fs）" % (pct, phase, done, total, elapsed)
        return "  进度 %d%% · %s（%.1fs）" % (pct, phase, elapsed)

    def elapsed_tick(self, now: float, parsing: bool) -> Optional[tuple]:
        """日志静默时每秒刷新「已用 x 秒」：返回 (pct, text) 或 None。"""
        if not self.active or not parsing:
            return None
        if now - self.heartbeat < 1.0:
            return None
        self.heartbeat = now
        elapsed = now - self.started
        info = self.info
        pct = 0
        if info:
            try:
                pct = int(info.get("percent") or 0)
            except (TypeError, ValueError):
                pct = 0
        return pct, format_progress(info, elapsed)
