# -*- coding: utf-8 -*-
"""卷宗速查（Qt 版）· 常量 + 纯函数小工具（自 ui_qt/quickfind.py 拆出）。

模块化（P2 ②，2027-01-01）：原 `ui_qt/quickfind.py` 的模块级常量与「纯函数小工具」区
整体搬到此：显示宽度 / 片段截取 / 进度文案 / 引用文案 / 几何解析 / 颜色与图像辅助
（`_pil_to_qimage` / `make_hit_crop`）/ 剪贴板 / oplog / 打开 PDF。

单向依赖：stdlib + PIL（仅内嵌 import）+ `quickfind`（核心引擎，取 `normalize_query`
/ `MD_SOURCE_LABELS`）+ `paths` / `activity_log` / `.tool_window_base.get_clipboard`。
不 import `ui_qt.quickfind`。
"""

from __future__ import annotations

import os
import re
from typing import Any, Dict, List, Optional, Tuple

from PIL import Image
from PySide6 import QtGui, QtWidgets

import activity_log as oplog
import paths
import quickfind as qf

from .tool_window_base import get_clipboard


KIND_LABELS = {"para": "段落", "qa": "问答", "table_row": "表格行"}
KIND_FILTERS: List[Tuple[str, Optional[List[str]]]] = [
    ("全部类型", None), ("正文段落", ["para"]), ("笔录问答", ["qa"]), ("表格行", ["table_row"])]
SORT_OPTS: List[Tuple[str, str]] = [("按相关", "relevance"), ("按页码", "page")]
SOURCE_LABELS = qf.MD_SOURCE_LABELS
WHY_LABELS = {"table": "整表", "window": "命中词所在块", "chunk": "命中块", "block": "命中块",
              "fuzzy": "模糊对齐（标点/个别字有出入）"}
RESULTS_LIMIT = 50
RESULT_PAGE_SIZE = 20
DEFAULT_GEOMETRY = "1360x860"
DEFAULT_COMPARE_GEOMETRY = "980x620"
#: 对比窗默认左右比例：左侧原文 45%，右侧原页 55%（原页稍大，优先看原卷）
DEFAULT_COMPARE_SPLIT = 0.45
MIN_SPLIT_RATIO, MAX_SPLIT_RATIO = 0.28, 0.72
#: 主界面三栏（检索 / 摘录 / 原页）默认比例：文字与原页 1:1（维护者 2026-12-30：
#: 之前左右两栏写死 304px、中间文字区吃掉全部剩余宽度）。三栏之间都能拖。
DEFAULT_MAIN_SPLIT = (0.18, 0.41, 0.41)
#: 三栏各自最小占比（检索 / 摘录 / 原页）——拖到头也留得住内容
MIN_MAIN_RATIOS = (0.12, 0.25, 0.22)
#: 对比窗整体缩放档位：1.0 = 适应窗口（默认）；放大后原页可滚动/拖拽平移
ZOOM_BUCKETS = (0.75, 1.0, 1.25, 1.5, 1.75, 2.0, 2.5, 3.0)
MIN_ZOOM, MAX_ZOOM = ZOOM_BUCKETS[0], ZOOM_BUCKETS[-1]
BOX_COLOR = (245, 158, 11)          # 原页命中框：琥珀色（与旧 Tk 版一致）

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


# =========================================================================
# 纯函数小工具（便于测试）
# =========================================================================

def _units_width(text: str) -> int:
    """显示宽度：中文/全角按 2，其余按 1。"""
    return sum(2 if ord(ch) > 0x2E7F else 1 for ch in text or "")


def _take_head_units(text: str, max_units: int) -> str:
    out, used = [], 0
    for ch in text or "":
        w = 2 if ord(ch) > 0x2E7F else 1
        if used + w > max_units:
            break
        out.append(ch)
        used += w
    return "".join(out)


def _take_tail_units(text: str, max_units: int) -> str:
    out, used = [], 0
    for ch in reversed(text or ""):
        w = 2 if ord(ch) > 0x2E7F else 1
        if used + w > max_units:
            break
        out.append(ch)
        used += w
    return "".join(reversed(out))


def snippet_segments(text: str, query: str, max_units: int = 44) -> List[Tuple[str, bool]]:
    """命中片段（单行）：以第一次原样命中为中心截取，返回 [(文字, 是否命中词)]。"""
    flat = re.sub(r"\s+", " ", text or "").strip()
    if not flat:
        return []
    q = re.sub(r"\s+", "", qf.normalize_query(query or ""))
    stripped, positions = [], []
    for i, ch in enumerate(flat):
        if not ch.isspace():
            stripped.append(ch)
            positions.append(i)
    stripped = "".join(stripped)
    idx = stripped.lower().find(q.lower()) if q else -1
    if idx < 0 or not positions:
        head = _take_head_units(flat, max_units - 2)
        return [(head + ("…" if len(head) < len(flat) else ""), False)]
    start = positions[idx]
    end = positions[min(len(positions) - 1, idx + len(q) - 1)] + 1
    mid = flat[start:end]
    mid_w = _units_width(mid)
    remain = max(max_units - mid_w, 8)
    left_w = remain // 2
    left = _take_tail_units(flat[:start], left_w)
    right = _take_head_units(flat[end:], max(max_units - _units_width(left) - mid_w, 4))
    segs: List[Tuple[str, bool]] = []
    if left:
        segs.append((("…" if len(left) < len(flat[:start]) else "") + left, False))
    segs.append((mid, True))
    if right:
        segs.append((right + ("…" if len(right) < len(flat[end:]) else ""), False))
    return [(s, m) for s, m in segs if s]


def fmt_progress(info: Any) -> str:
    """把 MinerU 进度快照翻成一句人话（页数只在版面分析阶段讲得通）。"""
    if not isinstance(info, dict):
        return "解析中…"
    phase = str(info.get("phase") or "解析中")
    done = int(info.get("done") or 0)
    total = int(info.get("total") or 0)
    sub_done = int(info.get("sub_done") or 0)
    sub_total = int(info.get("sub_total") or 0)
    elapsed = float(info.get("elapsed") or 0)
    if phase == "排队":
        return "排队中… %.0fs" % elapsed
    if phase == "读取缓存稿":
        return "读取缓存稿（已有解析稿，直接建索引）"
    if phase == "建立索引":
        return "建立索引中…"
    if phase == "版面分析" and total:
        return "版面分析 %d/%d 页 · %.0fs" % (done, total, elapsed)
    if sub_total:
        return "%s %d/%d · %.0fs" % (phase, sub_done, sub_total, elapsed)
    if total:
        return "%s · %d/%d 页 · %.0fs" % (phase, done, total, elapsed)
    return "%s · 已用 %.0fs" % (phase, elapsed)


def citation_text(hit: Any, doc: Optional[Dict[str, Any]] = None) -> str:
    """复制引用用：`《卷名》第 N 页`。"""
    name = (doc or {}).get("title") or getattr(hit, "doc_name", "") or getattr(hit, "doc_title", "") or ""
    return "《%s》第 %d 页" % (name, int(getattr(hit, "page", 0) or 0))


def _default_state_path() -> str:
    """状态文件默认位置：统一走 paths.home_dir()（MINERU_HOME 优先）。"""
    return os.path.join(paths.home_dir(), "quickfind_state.json")


def _parse_geometry(value: Any, default: Tuple[int, int]) -> Tuple[int, int]:
    """解析旧 Tk 保存的 `WxH+X+Y` 几何串（Qt 只取宽高）。"""
    m = re.match(r"^\s*(\d{2,5})x(\d{2,5})", str(value or ""))
    if not m:
        return default
    w, h = int(m.group(1)), int(m.group(2))
    if w < 200 or h < 200:
        return default
    return w, h


def _format_geometry(widget: QtWidgets.QWidget) -> str:
    w, h = int(widget.width()), int(widget.height())
    if w <= 1 or h <= 1:
        return ""
    return "%dx%d" % (w, h)


def _hex_rgb(color: str) -> Tuple[int, int, int]:
    s = str(color or "").strip().lstrip("#")
    if len(s) == 3:
        s = "".join(c * 2 for c in s)
    try:
        return int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)
    except (ValueError, TypeError):  # 兜底：失败时走默认分支（返回/继续）
        return (255, 255, 255)


def _pil_to_qimage(image: "Image.Image") -> QtGui.QImage:
    rgb = image.convert("RGB")
    data = rgb.tobytes("raw", "RGB")
    qimage = QtGui.QImage(data, rgb.width, rgb.height, rgb.width * 3,
                          QtGui.QImage.Format.Format_RGB888)
    return qimage.copy()


def make_hit_crop(img: Any, boxes: Optional[List[Any]] = None, *, pad: int = 18,
                  color: Tuple[int, int, int] = (245, 158, 11), width: int = 4,
                  max_side: int = 1800) -> Any:
    """按块级 0–1 bbox 裁出原页命中区域的带框截图（PIL Image）。

    - boxes 为 locate_hit 的 box 列表（取每个的 ``bbox``）或直接 4 元组列表；
    - 有框：裁到所有框的外接矩形 + pad 并画琥珀框；无框：整页（缩到 max_side 内）；
    - 返回 RGB PIL Image（新对象，可安全放进剪贴板/保存）。
    """
    from PIL import ImageDraw as _ImageDraw
    w, h = img.size
    rects = []
    for b in boxes or []:
        if isinstance(b, dict):
            bb = b.get("bbox")
        else:
            bb = b
        try:
            if not bb or len(bb) != 4:
                continue
            x0, y0, x1, y1 = (float(v) for v in bb)
        except (TypeError, ValueError):
            continue
        if x1 <= x0 or y1 <= y0:
            continue
        rects.append((max(0, int(x0 * w)), max(0, int(y0 * h)),
                      min(w, int(x1 * w)), min(h, int(y1 * h))))
    if rects:
        rx0 = max(0, min(r[0] for r in rects) - pad)
        ry0 = max(0, min(r[1] for r in rects) - pad)
        rx1 = min(w, max(r[2] for r in rects) + pad)
        ry1 = min(h, max(r[3] for r in rects) + pad)
        if rx1 <= rx0:
            rx1 = min(w, rx0 + 1)
        if ry1 <= ry0:
            ry1 = min(h, ry0 + 1)
    else:
        rx0, ry0, rx1, ry1 = 0, 0, w, h
    crop = img.crop((rx0, ry0, rx1, ry1)).convert("RGB")
    if rects:
        draw = _ImageDraw.Draw(crop)
        for (x0, y0, x1, y1) in rects:
            box = [x0 - rx0, y0 - ry0, max(x0 - rx0 + 1, x1 - rx0 - 1),
                   max(y0 - ry0 + 1, y1 - ry0 - 1)]
            draw.rectangle(box, outline=color, width=max(1, int(width)))
    if max(crop.size) > max_side:
        crop.thumbnail((max_side, max_side))
    return crop


def _clipboard() -> Optional[QtWidgets.QClipboard]:
    """取系统剪贴板并缓存包装对象（实现见 tool_window_base.get_clipboard）。

    保留模块级别名：既有测试/调用会 patch ui_qt.quickfind._clipboard。
    """
    return get_clipboard()


def copy_image_to_clipboard(img: Any) -> Tuple[bool, str]:
    """把 PIL 图放进系统剪贴板（Qt 剪贴板）。返回 (ok, err)。"""
    try:
        clipboard = _clipboard()
        if clipboard is None:
            return False, "界面未初始化或剪贴板不可用"
        clipboard.setImage(_pil_to_qimage(img))
        return True, ""
    except Exception as exc:  # 兜底：失败时走默认分支（返回/继续）
        return False, repr(exc)


def _record_oplog(kind: str, title: str, summary: str,
                  details: Optional[Dict[str, Any]] = None) -> None:
    """只记条数/耗时等聚合信息（不记查询词、卷名、文件名）。"""
    try:
        if not getattr(oplog, "ENABLED", True):
            return
        oplog.record(kind, title, summary, details or {})
    except Exception as exc:  # 兜底：操作记录写入失败不阻断速查，但留痕到 oplog_errors.log（P3-5）
        oplog.note_error("操作记录写入失败（%s）：%r" % (kind, exc))


def _open_pdf_at_page(pdf: str, page: int) -> None:
    """让系统默认 PDF 阅读器打开到第 page 页（`#page=N`；不支持就退回只打开文档）。"""
    try:
        os.startfile("%s#page=%d" % (pdf, int(page)))  # type: ignore[attr-defined]
    except OSError:
        os.startfile(pdf)  # type: ignore[attr-defined]
