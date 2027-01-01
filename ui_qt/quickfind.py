# -*- coding: utf-8 -*-
"""卷宗速查（Qt 版，UI 重构 Phase 5 第三个 / 最后一个迁移的工具窗）。

与旧 Tk 版同口径：
  - 命令行参数 ``--dir <案卷目录> --pdf <PDF 可多次> --state <状态文件>`` 完全沿用；
  - 状态文件默认仍为仓库根 ``home/quickfind_state.json``（DPAPI：recent_roots / geometry /
    compare_geometry / compare_split / compare_zoom / compare_follow / compare_topmost）；
  - 引擎全部沿用 ``quickfind``（取稿链 / FTS5 检索 / 上下文扩展 / 坐标层定位 / 页面缓存），不重写算法；
  - 入库 worker 线程只投 ``queue.Queue``，主线程 QTimer 轮询；切库推进 ``_lib_gen`` 代际并限时
    收掉旧 worker，任务入队即绑定库快照（root / index_path），旧库任务不会写进新库；
  - 预览里直接改校正稿：写回 ``OCR校正稿.md`` → ``index_document(force=True)`` 重建本卷索引 → 重跑搜索；
  - 独立对比窗（Ctrl+P）：左原文 + 右原页，分栏比例 / 整体缩放 / 跟随 / 置顶全部持久化。
"""
from __future__ import annotations

import argparse
import os
import queue
import re
import sys
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

from PIL import Image, ImageDraw
from PySide6 import QtCore, QtGui, QtWidgets

import activity_log as oplog
import fsutil
import page_cache
import paths
import quickfind as qf
import secure_store
from ocr_layout import LayoutDocument

from . import theme
from .app import create_application
from .tool_window_base import ToolWindowBase, get_clipboard
from .widgets import AppButton, Card, CheckBox, Input, ModalDialog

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
    except Exception:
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
    except Exception as exc:
        return False, repr(exc)


def _record_oplog(kind: str, title: str, summary: str,
                  details: Optional[Dict[str, Any]] = None) -> None:
    """只记条数/耗时等聚合信息（不记查询词、卷名、文件名）。"""
    try:
        if not getattr(oplog, "ENABLED", True):
            return
        oplog.record(kind, title, summary, details or {})
    except Exception:
        pass


def _open_pdf_at_page(pdf: str, page: int) -> None:
    """让系统默认 PDF 阅读器打开到第 page 页（`#page=N`；不支持就退回只打开文档）。"""
    try:
        os.startfile("%s#page=%d" % (pdf, int(page)))  # type: ignore[attr-defined]
    except OSError:
        os.startfile(pdf)  # type: ignore[attr-defined]


# =========================================================================
# 通用小组件
# =========================================================================

class ClickableFrame(QtWidgets.QFrame):
    clicked = QtCore.Signal()

    def __init__(self, parent: Optional[QtWidgets.QWidget] = None) -> None:
        super().__init__(parent)
        self.setCursor(QtCore.Qt.PointingHandCursor)
        self.setFocusPolicy(QtCore.Qt.StrongFocus)

    def mousePressEvent(self, event) -> None:
        if getattr(event, "button", lambda: None)() == QtCore.Qt.LeftButton:
            self.clicked.emit()
            try:
                event.accept()
            except Exception:
                pass
            return
        super().mousePressEvent(event)

    def keyPressEvent(self, event) -> None:
        if event.key() in (QtCore.Qt.Key_Return, QtCore.Qt.Key_Enter, QtCore.Qt.Key_Space):
            self.clicked.emit()
            event.accept()
            return
        super().keyPressEvent(event)


class ResultItem(ClickableFrame):
    """结果列表里的一条：整行（含普通片段文字）都可点选中。"""

    keyPressed = QtCore.Signal(int)

    def __init__(self, parent: Optional[QtWidgets.QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("ResultItem")
        self.setFocusPolicy(QtCore.Qt.StrongFocus)
        self.setAttribute(QtCore.Qt.WA_StyledBackground, True)

    def keyPressEvent(self, event) -> None:
        if event.key() in (QtCore.Qt.Key_Down, QtCore.Qt.Key_Up,
                           QtCore.Qt.Key_Left, QtCore.Qt.Key_Right):
            self.keyPressed.emit(int(event.key()))
            event.accept()
            return
        super().keyPressEvent(event)


class ReadingTextEdit(QtWidgets.QTextEdit):
    """只读摘录 / 对比窗左栏：可拖选复制，自定义右键菜单。"""

    def __init__(self, parent: Optional[QtWidgets.QWidget] = None) -> None:
        super().__init__(parent)
        self.setReadOnly(True)
        self.setAcceptRichText(True)
        self.setFrameShape(QtWidgets.QFrame.NoFrame)
        self.setWordWrapMode(QtGui.QTextOption.WrapAtWordBoundaryOrAnywhere)
        self.setFont(theme.app_font(13))
        self.document().setDocumentMargin(12)
        self.setContextMenuPolicy(QtCore.Qt.CustomContextMenu)
        self._theme_callback: Optional[Callable[[], None]] = None

    def changeEvent(self, event) -> None:
        if event.type() in (QtCore.QEvent.PaletteChange, QtCore.QEvent.StyleChange):
            cb = getattr(self, "_theme_callback", None)
            if cb is not None:
                try:
                    cb()
                except Exception:
                    pass
        super().changeEvent(event)


class CompareTextEdit(ReadingTextEdit):
    """对比窗左栏：Ctrl+滚轮缩放（整窗同步），其余滚轮正常滚动。"""

    zoomRequested = QtCore.Signal(int)

    def wheelEvent(self, event) -> None:
        if event.modifiers() & QtCore.Qt.ControlModifier:
            dy = event.angleDelta().y()
            if dy:
                self.zoomRequested.emit(1 if dy > 0 else -1)
                event.accept()
                return
        super().wheelEvent(event)


class PageView(QtWidgets.QScrollArea):
    """原页图显示区（主窗适应窗口；对比窗可缩放 + 滚动 + 拖拽平移）。

    - 内部 QLabel 显示「PIL 图等比缩放 + 琥珀命中框」后的 QPixmap；
    - zoom=1.0 时整页缩到视口内居中（默认「适应窗口」）；zoom>1 按倍率放大，
      超出部分用滚动条/拖拽查看（保持视口中心）；
    - 加载前可先 show_loading() 给出「正在载入原页，请稍候…」即时提示。
    """

    zoomRequested = QtCore.Signal(int)

    def __init__(self, parent: Optional[QtWidgets.QWidget] = None) -> None:
        super().__init__(parent)
        self._img: Optional[Image.Image] = None
        self._boxes: List[Dict[str, Any]] = []
        self._photo: Optional[QtGui.QPixmap] = None
        self.image_size: Tuple[int, int] = (0, 0)       # 原页渲染尺寸（未含放大留白）
        self.fit_size: Tuple[int, int] = (0, 0)         # 适应窗口的目标尺寸
        self.mode = "placeholder"                       # placeholder / loading / image / empty
        self.zoom = 1.0
        self._forced_size: Optional[Tuple[int, int]] = None
        self._panning = False
        self._pan_origin = (0, 0)
        self._pan_start = (0, 0)
        self._label: Optional[QtWidgets.QLabel] = None
        self._label_text = ""
        self._label_role = "MUTED"
        self._label_bold = False
        self._label_size: Optional[Tuple[int, int]] = None
        self._theme_busy = False
        self.setWidgetResizable(False)
        self.setAlignment(QtCore.Qt.AlignHCenter | QtCore.Qt.AlignTop)
        self.setFrameShape(QtWidgets.QFrame.NoFrame)
        self.setObjectName("PageView")
        self.setAccessibleName("原页图预览")
        self._apply_style()
        self._label = QtWidgets.QLabel()
        self._label.setAlignment(QtCore.Qt.AlignCenter)
        self._label.setWordWrap(True)
        self._label.setAttribute(QtCore.Qt.WA_TransparentForMouseEvents, True)
        self.setWidget(self._label)
        # label 透明不吃鼠标事件，事件落在 viewport 上：平移过滤器必须装 viewport
        # （装在 label 上永远收不到按下/移动 → 放大后拖不动，第二轮审查 P2）。
        self.viewport().installEventFilter(self)

    # ---------- 尺寸 ----------
    def set_forced_size(self, width: int, height: int) -> None:
        """测试/脚本：固定视口尺寸（与旧 Tk 测试的 _canvas_user_set 同口径）。"""
        self._forced_size = (max(int(width), 80), max(int(height), 80))

    def clear_forced_size(self) -> None:
        self._forced_size = None

    def target_size(self) -> Tuple[int, int]:
        if self._forced_size is not None:
            return self._forced_size
        vp = self.viewport().size()
        if vp.width() > 40 and vp.height() > 40:
            return max(vp.width() - 2, 80), max(vp.height() - 2, 80)
        return 300, 520

    # ---------- 状态显示 ----------
    def _apply_style(self) -> None:
        t = theme.active_tokens()
        self.setStyleSheet(
            "QScrollArea#PageView{background:%s;border:1px solid %s;border-radius:6px;}"
            "QLabel{background:transparent;color:%s;}" % (t["PAGE_BG"], t["BORDER"], t["MUTED"]))

    def _apply_label_style(self) -> None:
        t = theme.active_tokens()
        color = t.get(self._label_role, t["MUTED"])
        self._label.setStyleSheet("QLabel{background:transparent;color:%s;%s}"
                                  % (color, "font-weight:700;" if self._label_bold else ""))

    def _set_label_text(self, text: str, *, color_role: str = "MUTED", bold: bool = False,
                        size: Optional[Tuple[int, int]] = None) -> None:
        self._img = None
        self._boxes = []
        self._photo = None
        self.image_size = (0, 0)
        self._label_text = text
        self._label_role = color_role
        self._label_bold = bold
        if size is None:
            vp = self.viewport().size()
            size = (max(vp.width(), 200), max(vp.height(), 120))
        self._label_size = (max(int(size[0]), 80), max(int(size[1]), 80))
        self._apply_label_style()
        self._label.setWordWrap(True)
        self._label.setPixmap(QtGui.QPixmap())
        self._label.setText(text)
        self._label.setFixedSize(*self._label_size)

    def show_placeholder(self, text: str = "选中左侧结果后显示原页图") -> None:
        self.mode = "placeholder"
        self._set_label_text(text)

    def show_loading(self, text: str = "正在载入原页，请稍候…") -> None:
        self.mode = "loading"
        self._set_label_text(text, color_role="WARN", bold=True)

    def show_empty(self, text: str) -> None:
        self.mode = "empty"
        self._set_label_text(text)

    def refresh_theme(self) -> None:
        """主题切换后：重刷底色与占位文字颜色，并按新主题重绘原页（放大留白底色）。"""
        self._apply_style()
        if self.mode == "image" and self._img is not None:
            self._render()
        elif self.mode in ("placeholder", "loading", "empty") and self._label is not None:
            self._apply_label_style()

    def changeEvent(self, event) -> None:
        if event.type() in (QtCore.QEvent.PaletteChange, QtCore.QEvent.StyleChange):
            if not self._theme_busy:
                self._theme_busy = True
                try:
                    self.refresh_theme()
                finally:
                    self._theme_busy = False
        super().changeEvent(event)

    # ---------- 图像 ----------
    def show_image(self, img: "Image.Image", boxes: Optional[List[Dict[str, Any]]] = None,
                   zoom: Optional[float] = None, keep_anchor: Optional[Tuple[float, float]] = None) -> None:
        self._img = img
        self._boxes = list(boxes or [])
        if zoom is not None:
            self.zoom = float(zoom)
        self.mode = "image"
        self._render()
        if keep_anchor is not None:
            self.restore_view_anchor(keep_anchor)
        elif self.zoom <= 1.0001:
            self.reset_view()

    def set_zoom(self, zoom: float) -> None:
        self.zoom = float(zoom)
        if self.mode == "image":
            self._render()

    def _render(self) -> None:
        img = self._img
        if img is None:
            return
        iw, ih = img.size
        if iw <= 0 or ih <= 0:
            return
        max_w, max_h = self.target_size()
        self.fit_size = (max_w, max_h)
        fit_k = min(float(max_w) / iw, float(max_h) / ih)
        k = fit_k * max(float(self.zoom), 0.01)
        rw, rh = max(1, int(iw * k)), max(1, int(ih * k))
        resized = img.convert("RGB").resize((rw, rh), Image.Resampling.LANCZOS)
        pad = 6 if self.zoom > 1.0001 else 0
        canvas = Image.new("RGB", (rw + pad * 2, rh + pad * 2),
                           _hex_rgb(theme.active_tokens()["PAGE_BG"]))
        canvas.paste(resized, (pad, pad))
        draw = ImageDraw.Draw(canvas)
        for box in self._boxes or []:
            try:
                x0, y0, x1, y1 = [float(v) for v in box["bbox"]]
            except (KeyError, TypeError, ValueError):
                continue
            draw.rectangle([pad + x0 * rw, pad + y0 * rh, pad + x1 * rw, pad + y1 * rh],
                           outline=BOX_COLOR, width=3)
        pixmap = QtGui.QPixmap.fromImage(_pil_to_qimage(canvas))
        self._photo = pixmap
        self.image_size = (rw, rh)
        self._label.setStyleSheet("QLabel{background:transparent;}")
        self._label.setWordWrap(False)
        self._label.setPixmap(pixmap)
        self._label.setFixedSize(pixmap.size())

    def reset_view(self) -> None:
        try:
            self.horizontalScrollBar().setValue(0)
            self.verticalScrollBar().setValue(0)
        except Exception:
            pass

    def view_anchor(self) -> Tuple[float, float]:
        """当前视口中心在滚动内容里的相对位置（0–1）。"""
        def rel(bar: QtWidgets.QScrollBar) -> float:
            span = bar.maximum() + bar.pageStep()
            if span <= 0:
                return 0.5
            return (bar.value() + bar.pageStep() / 2.0) / float(span)
        return rel(self.horizontalScrollBar()), rel(self.verticalScrollBar())

    def restore_view_anchor(self, anchor: Tuple[float, float]) -> None:
        ax, ay = anchor
        for bar, a in ((self.horizontalScrollBar(), ax), (self.verticalScrollBar(), ay)):
            span = bar.maximum() + bar.pageStep()
            if span <= 0:
                continue
            val = int(round(a * span - bar.pageStep() / 2.0))
            bar.setValue(max(bar.minimum(), min(bar.maximum(), val)))

    # ---------- 事件 ----------
    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self.mode == "image" and self._img is not None and self._forced_size is None:
            anchor = self.view_anchor()
            self._render()
            if self.zoom > 1.0001:
                self.restore_view_anchor(anchor)

    def wheelEvent(self, event) -> None:
        if event.modifiers() & QtCore.Qt.ControlModifier:
            dy = event.angleDelta().y()
            if dy:
                self.zoomRequested.emit(1 if dy > 0 else -1)
                event.accept()
                return
        if event.modifiers() & QtCore.Qt.ShiftModifier:
            dy = event.angleDelta().y()
            if dy:
                bar = self.horizontalScrollBar()
                bar.setValue(bar.value() - dy)
                event.accept()
                return
        super().wheelEvent(event)

    def eventFilter(self, obj, event) -> bool:
        if obj is self.viewport() and self.zoom > 1.0001:
            etype = event.type()
            if etype == QtCore.QEvent.MouseButtonPress and event.button() == QtCore.Qt.LeftButton:
                self._panning = True
                self._pan_origin = (event.position().x(), event.position().y())
                self._pan_start = (self.horizontalScrollBar().value(), self.verticalScrollBar().value())
                self.viewport().setCursor(QtCore.Qt.ClosedHandCursor)
                return True
            if etype == QtCore.QEvent.MouseMove and self._panning:
                dx = event.position().x() - self._pan_origin[0]
                dy = event.position().y() - self._pan_origin[1]
                self.horizontalScrollBar().setValue(int(self._pan_start[0] - dx))
                self.verticalScrollBar().setValue(int(self._pan_start[1] - dy))
                return True
            if etype == QtCore.QEvent.MouseButtonRelease and self._panning:
                self._panning = False
                self.viewport().setCursor(QtCore.Qt.ArrowCursor)
                return True
        return super().eventFilter(obj, event)


# =========================================================================
# 摘录渲染（命中块淡黄底、查询词蓝底）
# =========================================================================

def render_reading(editor: QtWidgets.QTextEdit, blocks: Optional[List[Dict[str, Any]]],
                   query: str) -> List[str]:
    """把扩展上下文块写进阅读框：命中块淡黄底、查询词蓝底，并滚到第一处命中。

    返回实际高亮的查询词文本列表（测试/状态判断用）。
    """
    t = theme.active_tokens()
    doc = editor.document()
    editor.clear()
    cursor = QtGui.QTextCursor(doc)
    fmt_plain = QtGui.QTextCharFormat()
    fmt_hit = QtGui.QTextCharFormat()
    fmt_hit.setBackground(QtGui.QColor(t["HIT_BG"]))
    fmt_label = QtGui.QTextCharFormat()
    fmt_label.setForeground(QtGui.QColor(t["WARN"]))
    fmt_label.setBackground(QtGui.QColor(t["HIT_BG"]))
    fmt_label.setFontWeight(QtGui.QFont.Bold)
    hit_pos: Optional[int] = None
    for i, b in enumerate(blocks or []):
        if i:
            cursor.insertText("\n\n", fmt_plain)
        if b.get("is_hit"):
            if hit_pos is None:
                hit_pos = cursor.position()
            label = "命中块 · %s · 第 %d 页" % (
                KIND_LABELS.get(b.get("kind") or "", b.get("kind") or ""), int(b.get("page") or 0))
            cursor.insertText(label + "\n", fmt_label)
            cursor.insertText(b.get("text") or "", fmt_hit)
        else:
            cursor.insertText(b.get("text") or "", fmt_plain)
    matches: List[str] = []
    first_match: Optional[QtGui.QTextCursor] = None
    q = qf.normalize_query(query or "")
    if q:
        fmt_match = QtGui.QTextCharFormat()
        fmt_match.setBackground(QtGui.QColor(t["ACCENT_SOFT"]))
        fmt_match.setForeground(QtGui.QColor(t["ACCENT"]))
        fmt_match.setFontWeight(QtGui.QFont.Bold)
        find_cursor = QtGui.QTextCursor(doc)
        while len(matches) < 40:
            found = doc.find(q, find_cursor)
            if found.isNull():
                break
            if first_match is None:
                first_match = QtGui.QTextCursor(found)
            fmt_cursor = QtGui.QTextCursor(found)
            fmt_cursor.mergeCharFormat(fmt_match)
            matches.append(found.selectedText())
            find_cursor = found
    target = first_match
    if target is None and hit_pos is not None:
        target = QtGui.QTextCursor(doc)
        target.setPosition(hit_pos)
    if target is not None:
        editor.setTextCursor(target)
        editor.ensureCursorVisible()
    return matches


# =========================================================================
# 独立对比窗（Ctrl+P）：左原文摘录 + 右原页图
# =========================================================================

class CompareWindow(QtWidgets.QMainWindow):
    """「原文 + 原页」并排的独立顶层窗口。

    - 跟随主窗（默认勾）：主窗换一条结果时同步刷新；取消勾选即固定当前这一条。
    - 置顶（默认勾）：压在文书草稿旁边对照。
    - 单实例：由 QuickFindWindow.open_compare() 管理；关闭不影响主窗。
    """

    def __init__(self, app: "QuickFindWindow") -> None:
        super().__init__(app)
        self.app = app
        self.setWindowTitle("卷见 · 速查对比")
        self._closing = False
        self.hit: Any = None
        self.query = ""
        self.blocks: Optional[List[Dict[str, Any]]] = None
        self.page = 0
        self._photo: Optional[QtGui.QPixmap] = None
        self._split_ratio = self._clamp_split(app.state.get("compare_split", DEFAULT_COMPARE_SPLIT))
        self._sash_adjusting = False
        self._zoom = self._clamp_zoom(app.state.get("compare_zoom", 1.0))
        self._text_zoom_px = self._zoom_px()
        w, h = _parse_geometry(app.state.get("compare_geometry") or DEFAULT_COMPARE_GEOMETRY,
                               (980, 620))
        self.resize(w, h)
        self.setMinimumSize(720, 480)
        self._build()
        self._bind_keys()
        self.apply_topmost(save=False)
        self._show_placeholder()

    # ---------- 构建 ----------
    def _build(self) -> None:
        root = QtWidgets.QWidget()
        self.setCentralWidget(root)
        outer = QtWidgets.QVBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        head = QtWidgets.QFrame()
        head.setObjectName("TopBar")
        hl = QtWidgets.QHBoxLayout(head)
        hl.setContentsMargins(14, 6, 14, 6)
        hl.setSpacing(6)
        brand = QtWidgets.QLabel("卷见")
        brand.setProperty("role", "h3")
        hl.addWidget(brand)
        sub = QtWidgets.QLabel("· 速查对比")
        sub.setProperty("role", "muted")
        hl.addWidget(sub)
        hl.addStretch(1)
        self.title_label = QtWidgets.QLabel("（还没有选中的命中）")
        self.title_label.setProperty("role", "h3")
        hl.addWidget(self.title_label)
        self.query_label = QtWidgets.QLabel("")
        self.query_label.setObjectName("Pill")
        self.query_label.setProperty("variant", "accent")
        self.query_label.setVisible(False)
        hl.addWidget(self.query_label)
        outer.addWidget(head)

        tool = QtWidgets.QFrame()
        tl = QtWidgets.QHBoxLayout(tool)
        tl.setContentsMargins(14, 5, 14, 5)
        tl.setSpacing(6)
        self.copy_sentence_btn = AppButton("复制这句话", size="small")
        self.copy_sentence_btn.clicked.connect(self.copy_this_sentence)
        tl.addWidget(self.copy_sentence_btn)
        self.copy_citation_btn = AppButton("复制引用", size="small")
        self.copy_citation_btn.clicked.connect(self.copy_citation)
        tl.addWidget(self.copy_citation_btn)
        self.open_pdf_btn = AppButton("在 PDF 阅读器打开本页", size="small")
        self.open_pdf_btn.clicked.connect(self.open_pdf)
        tl.addWidget(self.open_pdf_btn)
        hint = QtWidgets.QLabel("分隔条可拖动 · Ctrl+滚轮缩放 · 放大后可拖拽平移")
        hint.setProperty("role", "muted")
        tl.addWidget(hint)
        tl.addStretch(1)
        self.follow_cb = CheckBox("跟随主窗", bool(self.app.state.get("compare_follow", True)))
        tl.addWidget(self.follow_cb)
        self.topmost_cb = CheckBox("置顶", bool(self.app.state.get("compare_topmost", True)))
        tl.addWidget(self.topmost_cb)
        esc_hint = QtWidgets.QLabel("Esc 关闭")
        esc_hint.setProperty("role", "muted")
        tl.addWidget(esc_hint)
        outer.addWidget(tool)

        self.splitter = QtWidgets.QSplitter(QtCore.Qt.Horizontal)
        self.splitter.setChildrenCollapsible(False)
        self.splitter.setHandleWidth(4)
        self.splitter.splitterMoved.connect(self._on_splitter_moved)

        left = QtWidgets.QWidget()
        left.setMinimumWidth(220)
        ll = QtWidgets.QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 0, 0)
        ll.setSpacing(0)
        t = theme.active_tokens()
        self.text = CompareTextEdit()
        self.text.setStyleSheet("QTextEdit{background:%s;color:%s;}" % (t["CARD"], t["TEXT"]))
        self.text._theme_callback = self._refresh_theme
        self.text.zoomRequested.connect(self._on_wheel_zoom)
        self.text.customContextMenuRequested.connect(self._show_text_menu)
        ll.addWidget(self.text)
        self.splitter.addWidget(left)

        right = QtWidgets.QWidget()
        right.setMinimumWidth(260)
        rl = QtWidgets.QVBoxLayout(right)
        rl.setContentsMargins(12, 8, 12, 10)
        rl.setSpacing(6)
        rhead = QtWidgets.QHBoxLayout()
        rhead.setSpacing(4)
        self.page_title_label = QtWidgets.QLabel("原页")
        self.page_title_label.setProperty("role", "h3")
        rhead.addWidget(self.page_title_label)
        self.page_pos_label = QtWidgets.QLabel("")
        self.page_pos_label.setProperty("role", "muted")
        rhead.addWidget(self.page_pos_label)
        rhead.addStretch(1)
        self.fit_btn = AppButton("适应", size="small", variant="subtle")
        self.fit_btn.clicked.connect(self.zoom_fit)
        rhead.addWidget(self.fit_btn)
        self.zoom_out_btn = AppButton("−", size="small", variant="subtle")
        self.zoom_out_btn.clicked.connect(self.zoom_out)
        rhead.addWidget(self.zoom_out_btn)
        self.zoom_label = QtWidgets.QLabel(self._zoom_text())
        self.zoom_label.setProperty("role", "mono")
        self.zoom_label.setMinimumWidth(44)
        self.zoom_label.setAlignment(QtCore.Qt.AlignCenter)
        rhead.addWidget(self.zoom_label)
        self.zoom_in_btn = AppButton("＋", size="small", variant="subtle")
        self.zoom_in_btn.clicked.connect(self.zoom_in)
        rhead.addWidget(self.zoom_in_btn)
        rl.addLayout(rhead)

        self.page_view = PageView()
        self.page_view.zoomRequested.connect(self._on_wheel_zoom)
        rl.addWidget(self.page_view, 1)

        self.caption_label = QtWidgets.QLabel("")
        self.caption_label.setProperty("role", "muted")
        self.caption_label.setWordWrap(True)
        self.caption_label.setMinimumHeight(30)
        rl.addWidget(self.caption_label)

        nav = QtWidgets.QHBoxLayout()
        self.prev_btn = AppButton("← 上一页", size="small", variant="subtle")
        self.prev_btn.clicked.connect(lambda: self.flip_page(-1))
        nav.addWidget(self.prev_btn)
        nav.addStretch(1)
        self.next_btn = AppButton("下一页 →", size="small", variant="subtle")
        self.next_btn.clicked.connect(lambda: self.flip_page(1))
        nav.addWidget(self.next_btn)
        rl.addLayout(nav)
        self.splitter.addWidget(right)

        self.splitter.setStretchFactor(0, 45)
        self.splitter.setStretchFactor(1, 55)
        outer.addWidget(self.splitter, 1)

        self.follow_cb.toggled.connect(lambda _c: self._on_follow_change())
        self.topmost_cb.toggled.connect(lambda _c: self.apply_topmost())

    def _bind_keys(self) -> None:
        def add(key: str, handler: Any) -> None:
            sc = QtGui.QShortcut(QtGui.QKeySequence(key), self)
            sc.setContext(QtCore.Qt.WindowShortcut)
            sc.activated.connect(handler)

        add("Esc", self.close)
        add("Ctrl+=", self.zoom_in)
        add("Ctrl++", self.zoom_in)
        add("Ctrl+-", self.zoom_out)
        add("Ctrl+0", self.zoom_fit)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        QtCore.QTimer.singleShot(0, self._apply_split_ratio)

    def _refresh_theme(self) -> None:
        """主题切换：左栏文字框底色与命中高亮按新 token 重排（QTextEdit 字符格式不跟 QSS）。"""
        if getattr(self, "_theme_refreshing", False):
            return
        self._theme_refreshing = True
        try:
            t = theme.active_tokens()
            self.text.setStyleSheet("QTextEdit{background:%s;color:%s;}" % (t["CARD"], t["TEXT"]))
            if self.blocks:
                render_reading(self.text, self.blocks, self.query)
            self.page_view.refresh_theme()
        except Exception:
            pass
        finally:
            self._theme_refreshing = False

    # ---------- 分栏比例 ----------
    @staticmethod
    def _clamp_split(value: Any) -> float:
        try:
            v = float(value)
        except (TypeError, ValueError):
            v = DEFAULT_COMPARE_SPLIT
        return min(MAX_SPLIT_RATIO, max(MIN_SPLIT_RATIO, v))

    @staticmethod
    def _clamp_zoom(value: Any) -> float:
        try:
            v = float(value)
        except (TypeError, ValueError):
            v = 1.0
        return min(MAX_ZOOM, max(MIN_ZOOM, v))

    def _apply_split_ratio(self) -> None:
        try:
            w = int(self.splitter.width())
            if w <= 120:
                return
            left = max(80, min(w - 100, int(round(w * self._split_ratio))))
            self._sash_adjusting = True
            try:
                self.splitter.setSizes([left, w - left])
            finally:
                self._sash_adjusting = False
        except Exception:
            self._sash_adjusting = False

    def _on_splitter_moved(self, *_a) -> None:
        if self._sash_adjusting or self._closing:
            return
        try:
            w = int(self.splitter.width())
            sizes = self.splitter.sizes()
            if w <= 120 or len(sizes) < 2:
                return
            ratio = self._clamp_split(sizes[0] / float(w))
            if abs(ratio - self._split_ratio) > 0.004:
                self._split_ratio = ratio
                self.app.state["compare_split"] = round(ratio, 4)
                self.app._schedule_save_state()
        except Exception:
            pass

    def set_split_ratio(self, ratio: float, save: bool = True) -> float:
        """设置左右比例（左侧宽度占比，0.28~0.72）；save=True 时写回状态文件。"""
        self._split_ratio = self._clamp_split(ratio)
        self._apply_split_ratio()
        if save:
            self.app.state["compare_split"] = round(self._split_ratio, 4)
            self.app._save_state()
        return self._split_ratio

    # ---------- 整体缩放（左文 + 右原页同步） ----------
    def _zoom_text(self) -> str:
        return "%d%%" % int(round(self._zoom * 100))

    def _zoom_px(self) -> int:
        return max(9, min(34, int(round(13 * self._zoom))))

    def _apply_text_zoom(self) -> None:
        self._text_zoom_px = self._zoom_px()
        try:
            self.text.setFont(theme.app_font(self._text_zoom_px))
        except Exception:
            pass

    def set_zoom(self, zoom: float, save: bool = True) -> float:
        """设置整个对比窗内容缩放（左文+右原页）；1.0 = 适应窗口，范围 0.75–3.0。"""
        new = self._clamp_zoom(zoom)
        if abs(new - self._zoom) < 1e-6:
            self.zoom_label.setText(self._zoom_text())
            return self._zoom
        anchor = self.page_view.view_anchor()
        self._zoom = new
        self.zoom_label.setText(self._zoom_text())
        self._apply_text_zoom()
        if self.hit is not None:
            self.show_page(self.page, keep_view=True, anchor=anchor)
        else:
            self.page_view.set_zoom(self._zoom)
        if save:
            self.app.state["compare_zoom"] = round(self._zoom, 3)
            self.app._save_state()
        return self._zoom

    def _step_zoom(self, direction: int) -> float:
        buckets = list(ZOOM_BUCKETS)
        cur = min(buckets, key=lambda b: abs(b - self._zoom))
        idx = buckets.index(cur)
        ni = max(0, min(len(buckets) - 1, idx + direction))
        if ni == idx and abs(cur - self._zoom) < 1e-6:
            return self._zoom
        return self.set_zoom(buckets[ni])

    def zoom_in(self) -> float:
        return self._step_zoom(1)

    def zoom_out(self) -> float:
        return self._step_zoom(-1)

    def zoom_fit(self) -> float:
        return self.set_zoom(1.0)

    def _on_wheel_zoom(self, direction: int) -> None:
        if direction > 0:
            self.zoom_in()
        elif direction < 0:
            self.zoom_out()

    # ---------- 勾选 ----------
    def _on_follow_change(self) -> None:
        self.app.state["compare_follow"] = bool(self.follow_cb.isChecked())
        self.app._save_state()

    def apply_topmost(self, save: bool = True) -> None:
        want = bool(self.topmost_cb.isChecked())
        try:
            was_visible = self.isVisible()
            self.setWindowFlag(QtCore.Qt.WindowStaysOnTopHint, want)
            if was_visible:
                self.show()
        except Exception:
            pass
        if save:
            self.app.state["compare_topmost"] = want
            self.app._save_state()

    # ---------- 显示 ----------
    def _show_placeholder(self) -> None:
        self.page_view.show_placeholder("（还没有选中的命中）")

    def show_hit(self, hit: Any, query: str, blocks: Optional[List[Dict[str, Any]]]) -> None:
        self.hit = hit
        self.query = query or ""
        self.blocks = blocks
        doc = self.app._doc_by_id(hit.doc_id)
        name = (doc or {}).get("title") or getattr(hit, "doc_name", "") or getattr(hit, "doc_title", "")
        if hit.page == hit.page_end:
            ptxt = "第 %d 页" % hit.page
        else:
            ptxt = "第 %d-%d 页" % (hit.page, hit.page_end)
        self.title_label.setText("《%s》 %s" % (name, ptxt))
        self.query_label.setText(("“%s”" % self.query) if self.query else "")
        self.query_label.setVisible(bool(self.query))
        render_reading(self.text, blocks, self.query)
        if self.hit is not None:
            self.show_page(hit.page)

    def show_page(self, page: int, keep_view: bool = False,
                  anchor: Tuple[float, float] = (0.5, 0.5)) -> None:
        hit = self.hit
        if hit is None:
            return
        doc = self.app._doc_by_id(hit.doc_id)
        pages = int((doc or {}).get("pages") or 0) or int(hit.page_end or hit.page or 1)
        page = max(1, min(int(page), pages))
        self.page = page
        self.page_title_label.setText("原页 · 第 %d 页" % page)
        self.page_pos_label.setText("第 %d / %d 页" % (page, pages))
        if not keep_view:
            self.page_view.show_loading("正在载入原页，请稍候…")
        try:
            pdf = self.app._pdf_path(hit.doc_id)
            img, boxes, why, note = self.app.page_view_data(hit, self.query, page)
        except Exception:
            pdf, img, boxes, why, note = None, None, [], "none", "原页渲染失败"
        if img is None:
            self._photo = None
            self.page_view.show_empty("（无原页图）")
        else:
            try:
                self.page_view.show_image(img, boxes, zoom=self._zoom,
                                          keep_anchor=anchor if keep_view else None)
                self._photo = self.page_view._photo
            except Exception:
                self._photo = None
                self.page_view.show_empty("（原页图显示失败）")
        self.caption_label.setText(self.app.page_caption_text(pdf, boxes, why, note))

    def flip_page(self, delta: int) -> None:
        if self.hit is None:
            return
        doc = self.app._doc_by_id(self.hit.doc_id)
        pages = int((doc or {}).get("pages") or 0) or int(self.hit.page_end or 1)
        self.show_page(max(1, min(self.page + delta, pages)))

    # ---------- 复制 / 打开 ----------
    def build_text_menu(self) -> QtWidgets.QMenu:
        menu = QtWidgets.QMenu(self)
        menu.addAction("复制选中", lambda: self.app.copy_selection(self.text))
        menu.addAction("复制这句话", self.copy_this_sentence)
        menu.addAction("复制引用", self.copy_citation)
        return menu

    def _show_text_menu(self, pos: QtCore.QPoint) -> None:
        menu = self.build_text_menu()
        try:
            menu.exec(self.text.viewport().mapToGlobal(pos))
        finally:
            menu.deleteLater()

    def copy_this_sentence(self) -> None:
        if self.hit is None:
            self.app._set_status("对比窗还没有内容：先在主窗选一条结果")
            return
        self.app._set_clipboard(self.hit.text, "已复制这句话（%d 字）· 对比窗" % len(self.hit.text))

    def copy_citation(self) -> None:
        if self.hit is None:
            self.app._set_status("对比窗还没有内容：先在主窗选一条结果")
            return
        text = citation_text(self.hit, self.app._doc_by_id(self.hit.doc_id))
        self.app._set_clipboard(text, "已复制引用：" + text + " · 对比窗")

    def open_pdf(self) -> None:
        if self.hit is None:
            return
        self.app.open_pdf_reader(self.hit, self.page or self.hit.page)

    # ---------- 关闭 ----------
    def _handle_close(self) -> None:
        if self._closing:
            return
        self._closing = True
        geo = _format_geometry(self)
        if geo:
            self.app.state["compare_geometry"] = geo
        if self.app.compare is self:
            self.app.compare = None
        try:
            self.app._save_state()
        except Exception:
            pass

    def close(self) -> bool:
        self._handle_close()
        return super().close()

    def closeEvent(self, event: QtGui.QCloseEvent) -> None:
        self._handle_close()
        event.accept()


# =========================================================================
# 主窗口
# =========================================================================

class QuickFindWindow(ToolWindowBase):
    """卷宗速查主窗口（三栏）。测试时可注入 parse_fn / state_path 驱动。"""

    def __init__(self, *, root_dir: Optional[str] = None, pdfs: Optional[List[str]] = None,
                 state_path: Optional[str] = None, cache_root: Optional[str] = None,
                 parse_fn: Optional[Callable[..., Any]] = None, auto_scan: bool = True,
                 parent: Optional[QtWidgets.QWidget] = None) -> None:
        super().__init__(parent)
        self.state_path = state_path or ""
        self.cache_root = cache_root
        self.parse_fn = parse_fn
        self._confirm_switch = True
        self.state = self._load_state()
        self.lib: Optional[Dict[str, Any]] = None
        self.con: Any = None
        self.docs: List[Dict[str, Any]] = []
        self.doc_status: List[Dict[str, Any]] = []
        self.result: Any = None
        self.hits: List[Any] = []
        self.current_index = -1
        self.current_hit: Any = None
        self.current_page = 0
        self.current_blocks: Optional[List[Dict[str, Any]]] = None
        self.current_query = ""
        self.boxes: List[Dict[str, Any]] = []
        self._layouts: Dict[str, Any] = {}
        self.page_cache: Any = None
        self.render_scale = 2.0
        self.jobs: List[Dict[str, Any]] = []
        self._job_seq = 0
        self._ui_q: "queue.Queue[Tuple[Any, ...]]" = queue.Queue()
        self._worker: Optional[threading.Thread] = None
        # 切库/关窗时被取消但还没退出的旧 worker：不 join 卡 UI 线程，由 gen 隔离其事件
        self._retired_workers: List[threading.Thread] = []
        self._cancel_evt = threading.Event()
        # 索引写盘串行锁：后台入库写索引 vs 校正稿保存/刷新重建同一库时互斥
        self._index_lock = threading.RLock()
        self._lib_gen = 0          # 库代际：切库后旧 worker 的事件/任务不再影响新库
        self._search_raw_query = ""
        self._closing = False
        self.compare: Optional[CompareWindow] = None
        self._jobs_visible = False
        self._result_widgets: List[Dict[str, Any]] = []
        self._result_page = 0
        self._result_page_start = 0
        self._pager_visible = False
        self._filter_guard = False
        self._near_banner_label: Optional[QtWidgets.QLabel] = None
        self.reading_matches: List[str] = []
        # 预览里直接校正稿（写回 OCR校正稿.md 并重建本卷索引）
        self._edit_mode = False
        self._edit_doc_id = ""
        self._edit_blocks: List[Dict[str, Any]] = []
        self._edit_note_before = ""
        self.near_suggest: Any = None
        self._page_range: Tuple[Optional[int], Optional[int]] = (None, None)
        self._shortcuts: Dict[str, QtGui.QShortcut] = {}
        self._main_split = self._clamp_main_split(
            self.state.get("main_split") or DEFAULT_MAIN_SPLIT)
        self._main_split_adjusting = False

        self.setWindowTitle("卷见 · 卷宗速查")
        gw, gh = _parse_geometry(self.state.get("geometry") or DEFAULT_GEOMETRY, (1360, 860))
        self.resize(gw, gh)
        self.setMinimumSize(1040, 660)
        self.setAcceptDrops(True)
        self._build()
        self._bind_keys()
        self._start_poll()

        if root_dir or pdfs:
            base = root_dir or os.path.dirname(os.path.abspath(pdfs[0]))
            self.open_library(base, add_pdfs=(pdfs or None),
                              scan=(bool(root_dir) and not pdfs and auto_scan))

    # ------------------------------------------------------------ 状态文件
    def _load_state(self) -> Dict[str, Any]:
        st: Dict[str, Any] = {"recent_roots": [], "geometry": DEFAULT_GEOMETRY,
                              "compare_geometry": DEFAULT_COMPARE_GEOMETRY,
                              "compare_split": DEFAULT_COMPARE_SPLIT,
                              "compare_zoom": 1.0,
                              "compare_follow": True, "compare_topmost": True,
                              "main_split": list(DEFAULT_MAIN_SPLIT)}
        if self.state_path and os.path.isfile(self.state_path):
            try:
                # 状态含案卷目录（recent_roots）：走 secure_store 透明加密/兼容旧明文
                data = secure_store.read_json(self.state_path, None)
                if isinstance(data, dict):
                    st["recent_roots"] = [str(r) for r in (data.get("recent_roots") or [])
                                          if isinstance(r, str)][:5]
                    for key in ("geometry", "compare_geometry"):
                        val = data.get(key)
                        if isinstance(val, str) and "x" in val and len(val) < 40:
                            st[key] = val
                    for key in ("compare_follow", "compare_topmost"):
                        if isinstance(data.get(key), bool):
                            st[key] = data[key]
                    split = data.get("compare_split")
                    if isinstance(split, (int, float)):
                        st["compare_split"] = min(MAX_SPLIT_RATIO, max(MIN_SPLIT_RATIO, float(split)))
                    zoom = data.get("compare_zoom")
                    if isinstance(zoom, (int, float)):
                        st["compare_zoom"] = min(MAX_ZOOM, max(MIN_ZOOM, float(zoom)))
                    ms = data.get("main_split")
                    if isinstance(ms, (list, tuple)) and len(ms) == 3:
                        st["main_split"] = list(self._clamp_main_split(ms))
            except (OSError, ValueError):
                pass
        return st

    def _save_state(self) -> None:
        if not self.state_path:
            return
        if self.compare_alive():
            try:
                c = self.compare
                self.state["compare_follow"] = bool(c.follow_cb.isChecked())
                self.state["compare_topmost"] = bool(c.topmost_cb.isChecked())
                self.state["compare_zoom"] = round(float(c._zoom), 3)
            except Exception:
                pass
        try:
            secure_store.write_json(self.state_path, self.state, indent=1)
        except Exception:
            pass

    def _schedule_save_state(self, delay_ms: int = 250) -> None:
        """拖动分栏时每次 move 不立刻写 DPAPI 文件：防抖到停手后再落盘。"""
        timer = getattr(self, "_save_state_timer", None)
        if timer is None:
            timer = QtCore.QTimer(self)
            timer.setSingleShot(True)
            timer.timeout.connect(self._save_state)
            self._save_state_timer = timer
        try:
            timer.start(int(delay_ms))
        except Exception:
            self._save_state()

    # ------------------------------------------------------------ 构建
    def _build(self) -> None:
        central = QtWidgets.QWidget()
        self.setCentralWidget(central)
        outer = QtWidgets.QVBoxLayout(central)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self._build_topbar(outer)
        self.stack = QtWidgets.QStackedWidget()
        outer.addWidget(self.stack, 1)
        self._build_empty()
        self._build_main()
        self.stack.addWidget(self.empty_frame)
        self.stack.addWidget(self.main_frame)
        self._build_statusbar(outer)
        self._show_empty()
        self._refresh_recent()
        self._sync_root_combo()
        self._refresh_lib_label()

    def _build_topbar(self, outer: QtWidgets.QVBoxLayout) -> None:
        wrap = QtWidgets.QFrame()
        wrap.setObjectName("TopBar")
        wl = QtWidgets.QVBoxLayout(wrap)
        wl.setContentsMargins(0, 0, 0, 0)
        wl.setSpacing(0)
        bar = QtWidgets.QHBoxLayout()
        bar.setContentsMargins(12, 6, 12, 6)
        bar.setSpacing(8)
        t = theme.active_tokens()
        mark = QtWidgets.QLabel("速")
        mark.setAlignment(QtCore.Qt.AlignCenter)
        mark.setFixedSize(22, 22)
        mark.setStyleSheet("background:%s;color:%s;border-radius:4px;font-weight:700;font-size:12px;"
                           % (t["ACCENT"], t["ON_ACCENT"]))
        bar.addWidget(mark)
        title = QtWidgets.QLabel("卷宗速查")
        title.setProperty("role", "h2")
        bar.addWidget(title)
        sub = QtWidgets.QLabel("原话 / 页码 / 原页框选")
        sub.setProperty("role", "muted")
        bar.addWidget(sub)
        bar.addStretch(1)
        self.lib_label = QtWidgets.QLabel("未打开卷宗")
        self.lib_label.setProperty("role", "mono")
        bar.addWidget(self.lib_label)
        wl.addLayout(bar)

        tool = QtWidgets.QHBoxLayout()
        tool.setContentsMargins(12, 5, 12, 6)
        tool.setSpacing(6)
        lab = QtWidgets.QLabel("卷宗")
        lab.setProperty("role", "muted")
        tool.addWidget(lab)
        self.root_combo = QtWidgets.QComboBox()
        self.root_combo.setMinimumWidth(200)
        self.root_combo.setMaximumWidth(260)
        self.root_combo.activated.connect(lambda _i: self._on_pick_recent())
        tool.addWidget(self.root_combo)
        self.open_folder_btn = AppButton("打开文件夹…", size="small", variant="primary")
        self.open_folder_btn.clicked.connect(self.on_open_folder)
        tool.addWidget(self.open_folder_btn)
        self.open_pdf_btn = AppButton("打开 PDF…", size="small")
        self.open_pdf_btn.clicked.connect(self.on_open_pdf)
        tool.addWidget(self.open_pdf_btn)
        self.refresh_btn = AppButton("刷新", size="small")
        self.refresh_btn.clicked.connect(self.on_refresh)
        tool.addWidget(self.refresh_btn)
        tool.addStretch(1)
        wl.addLayout(tool)
        outer.addWidget(wrap)

    def _build_statusbar(self, outer: QtWidgets.QVBoxLayout) -> None:
        wrap = QtWidgets.QFrame()
        wrap.setObjectName("StatusBar")
        sl = QtWidgets.QHBoxLayout(wrap)
        sl.setContentsMargins(12, 4, 12, 4)
        sl.setSpacing(8)
        self.status_label = QtWidgets.QLabel("就绪 · 把 PDF 或案卷文件夹拖进窗口，或点「打开文件夹」")
        self.status_label.setProperty("role", "muted")
        sl.addWidget(self.status_label, 1)
        hint = QtWidgets.QLabel("Enter 搜索 · ↑↓ 选结果 · ←→ 翻原页 · Ctrl+P 对比窗")
        hint.setProperty("role", "muted")
        sl.addWidget(hint)
        outer.addWidget(wrap)

    def _build_empty(self) -> None:
        self.empty_frame = QtWidgets.QWidget()
        el = QtWidgets.QVBoxLayout(self.empty_frame)
        el.setContentsMargins(24, 24, 24, 24)
        el.setSpacing(12)
        el.addStretch(1)
        card = Card("", "", pad=28, spacing=8)
        card.setMaximumWidth(680)
        card_wrap = QtWidgets.QHBoxLayout()
        card_wrap.addStretch(1)
        card_wrap.addWidget(card)
        card_wrap.addStretch(1)
        el.addLayout(card_wrap)
        mark = QtWidgets.QLabel("速")
        mark.setAlignment(QtCore.Qt.AlignCenter)
        mark.setFixedSize(44, 40)
        t = theme.active_tokens()
        mark.setStyleSheet("background:%s;color:%s;border-radius:8px;font-size:22px;font-weight:700;"
                           % (t["ACCENT_SOFT"], t["ACCENT"]))
        card.body.addWidget(mark, 0, QtCore.Qt.AlignHCenter)
        title = QtWidgets.QLabel("把 PDF 或整个案卷文件夹拖到这里")
        title.setProperty("role", "h1")
        title.setAlignment(QtCore.Qt.AlignCenter)
        card.add(title)
        desc = QtWidgets.QLabel(
            "扫描件没有文字层也能搜。首次会把卷宗识别成文字并建本地索引（约 0.7 秒/页），"
            "之后再打开秒开；索引与页面缓存只存在本机本案目录，不联网。")
        desc.setProperty("role", "secondary")
        desc.setAlignment(QtCore.Qt.AlignCenter)
        desc.setWordWrap(True)
        card.add(desc)
        btns = QtWidgets.QHBoxLayout()
        btns.setSpacing(8)
        btns.addStretch(1)
        b1 = AppButton("打开文件夹…", variant="primary")
        b1.clicked.connect(self.on_open_folder)
        btns.addWidget(b1)
        b2 = AppButton("打开 PDF…")
        b2.clicked.connect(self.on_open_pdf)
        btns.addWidget(b2)
        btns.addStretch(1)
        card.body.addLayout(btns)
        hint = QtWidgets.QLabel("拖入窗口也可以 · 索引存在案卷目录的「速查」文件夹")
        hint.setProperty("role", "muted")
        hint.setAlignment(QtCore.Qt.AlignCenter)
        card.add(hint)
        self.recent_frame = QtWidgets.QWidget()
        self.recent_layout = QtWidgets.QVBoxLayout(self.recent_frame)
        self.recent_layout.setContentsMargins(0, 0, 0, 0)
        self.recent_layout.setSpacing(4)
        recent_wrap = QtWidgets.QHBoxLayout()
        recent_wrap.addStretch(1)
        recent_wrap.addWidget(self.recent_frame)
        recent_wrap.addStretch(1)
        self.recent_frame.setMinimumWidth(560)
        el.addLayout(recent_wrap)
        el.addStretch(2)

    def _refresh_recent(self) -> None:
        while self.recent_layout.count():
            item = self.recent_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                # 与 _clear_layout 同理：先 hide 再摘父，避免空态已切走时旧行
                # 变成「没被显式隐藏」的顶层小窗弹出来
                try:
                    w.hide()
                except Exception:
                    pass
                w.setParent(None)
                w.deleteLater()
        roots = self.state.get("recent_roots", [])
        if not roots:
            return
        cap = QtWidgets.QLabel("最近打开的卷宗")
        cap.setProperty("role", "muted")
        self.recent_layout.addWidget(cap)
        for root in roots:
            row = ClickableFrame()
            row.setObjectName("Card")
            row.setAttribute(QtCore.Qt.WA_StyledBackground, True)
            hl = QtWidgets.QHBoxLayout(row)
            hl.setContentsMargins(10, 6, 10, 6)
            hl.setSpacing(8)
            t = theme.active_tokens()
            icon = QtWidgets.QLabel("卷")
            icon.setAlignment(QtCore.Qt.AlignCenter)
            icon.setFixedSize(20, 20)
            icon.setStyleSheet("background:%s;color:%s;border-radius:4px;font-size:11px;font-weight:700;"
                               % (t["ACCENT_SOFT"], t["ACCENT"]))
            hl.addWidget(icon)
            name = QtWidgets.QLabel(os.path.basename(root.rstrip("\\/")) or root)
            name.setProperty("role", "h3")
            hl.addWidget(name)
            hl.addStretch(1)
            indexed = os.path.isfile(os.path.join(root, "速查", qf.INDEX_FILE_NAME))
            st = QtWidgets.QLabel("已索引" if indexed else "未索引")
            st.setProperty("role", "mono")
            hl.addWidget(st)
            for w in (icon, name, st):
                w.setAttribute(QtCore.Qt.WA_TransparentForMouseEvents, True)
            row.clicked.connect(lambda r=root: self.open_library(r))
            self.recent_layout.addWidget(row)

    def _show_empty(self) -> None:
        self.stack.setCurrentWidget(self.empty_frame)

    def _build_main(self) -> None:
        self.main_frame = QtWidgets.QWidget()
        ml = QtWidgets.QVBoxLayout(self.main_frame)
        ml.setContentsMargins(0, 0, 0, 0)
        ml.setSpacing(0)
        # 三栏（检索 / 摘录 / 原页）用可拖分隔条：默认 文字:原页 = 1:1，三条框体
        # 之间的分隔条都能拖（旧 Tk 版能手动调，Qt 版之前左右写死 304px、
        # 中间文字区吃掉剩余宽度 → 纯文字框太大）。
        self.main_splitter = QtWidgets.QSplitter(QtCore.Qt.Horizontal)
        self.main_splitter.setObjectName("MainSplitter")
        self.main_splitter.setChildrenCollapsible(False)
        self.main_splitter.setHandleWidth(5)
        self.main_splitter.splitterMoved.connect(self._on_main_splitter_moved)
        ml.addWidget(self.main_splitter, 1)
        self._build_main_left()
        self._build_main_mid()
        self._build_main_right()
        # 不设 stretch 因子：三栏宽度完全由 _main_split 比例控制（设成相等会让
        # QSplitter 在布局时按等分重排，把 setSizes 的比例冲掉）。

    def _build_main_left(self) -> None:
        # ---- 左：检索
        left = QtWidgets.QWidget()
        left.setMinimumWidth(220)
        left.setMaximumWidth(520)
        left.setObjectName("Sidebar")
        ll = QtWidgets.QVBoxLayout(left)
        ll.setContentsMargins(12, 12, 12, 12)
        ll.setSpacing(6)
        srow = QtWidgets.QHBoxLayout()
        srow.setSpacing(6)
        self.query_input = Input("输入原话、人名、金额、卡号…")
        self.query_input.returnPressed.connect(lambda: self.run_search())
        self.query_input.installEventFilter(self)
        srow.addWidget(self.query_input, 1)
        self.search_btn = AppButton("搜索", variant="primary", size="small")
        self.search_btn.clicked.connect(lambda: self.run_search())
        srow.addWidget(self.search_btn)
        ll.addLayout(srow)

        frow = QtWidgets.QHBoxLayout()
        frow.setSpacing(4)
        self.doc_combo = QtWidgets.QComboBox()
        self.doc_combo.addItem("全部卷")
        self.doc_combo.currentIndexChanged.connect(self._on_filter_change)
        frow.addWidget(self.doc_combo, 1)
        self.kind_combo = QtWidgets.QComboBox()
        self.kind_combo.addItems([k for k, _ in KIND_FILTERS])
        self.kind_combo.currentIndexChanged.connect(self._on_filter_change)
        frow.addWidget(self.kind_combo)
        self.sort_combo = QtWidgets.QComboBox()
        self.sort_combo.addItems([s for s, _ in SORT_OPTS])
        self.sort_combo.currentIndexChanged.connect(self._on_filter_change)
        frow.addWidget(self.sort_combo)
        ll.addLayout(frow)

        self.meta_label = QtWidgets.QLabel("输入原话、人名、金额、卡号…")
        self.meta_label.setProperty("role", "muted")
        self.meta_label.setWordWrap(True)
        ll.addWidget(self.meta_label)

        self.results_scroll = QtWidgets.QScrollArea()
        self.results_scroll.setWidgetResizable(True)
        self.results_scroll.setFrameShape(QtWidgets.QFrame.NoFrame)
        self.results_scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        self.results_inner = QtWidgets.QWidget()
        self.results_layout = QtWidgets.QVBoxLayout(self.results_inner)
        self.results_layout.setContentsMargins(0, 0, 0, 0)
        self.results_layout.setSpacing(4)
        self.results_layout.setAlignment(QtCore.Qt.AlignTop)
        self.results_scroll.setWidget(self.results_inner)
        ll.addWidget(self.results_scroll, 1)

        self.pager = QtWidgets.QWidget()
        pl = QtWidgets.QHBoxLayout(self.pager)
        pl.setContentsMargins(0, 0, 0, 0)
        pl.setSpacing(4)
        self.pager_prev = AppButton("‹ 上一页", size="small", variant="subtle")
        self.pager_prev.clicked.connect(lambda: self._turn_page(-1))
        pl.addWidget(self.pager_prev)
        self.pager_label = QtWidgets.QLabel("")
        self.pager_label.setProperty("role", "muted")
        self.pager_label.setAlignment(QtCore.Qt.AlignCenter)
        pl.addWidget(self.pager_label, 1)
        self.pager_next = AppButton("下一页 ›", size="small", variant="subtle")
        self.pager_next.clicked.connect(lambda: self._turn_page(1))
        pl.addWidget(self.pager_next)
        self.pager.setVisible(False)
        ll.addWidget(self.pager)

        self.tip_label = QtWidgets.QLabel(
            "未找到？换更短的词，或删掉一个可能认错的字；数字/金额命中太多时，"
            "再加一个词（日期、金额、姓名）一起搜。")
        self.tip_label.setProperty("role", "muted")
        self.tip_label.setWordWrap(True)
        ll.addWidget(self.tip_label)
        self.main_splitter.addWidget(left)

    def _build_main_mid(self) -> None:
        # ---- 中：摘录
        mid = QtWidgets.QWidget()
        mid.setMinimumWidth(320)
        mpad = QtWidgets.QVBoxLayout(mid)
        mpad.setContentsMargins(14, 12, 14, 12)
        mpad.setSpacing(4)
        head = QtWidgets.QHBoxLayout()
        head.setSpacing(6)
        self.where_label = QtWidgets.QLabel("选一条结果，这里显示摘录，右侧显示原页")
        self.where_label.setProperty("role", "h2")
        self.where_label.setWordWrap(True)
        head.addWidget(self.where_label, 1)
        self.source_chip = QtWidgets.QLabel("")
        self.source_chip.setObjectName("Pill")
        self.source_chip.setProperty("variant", "accent")
        self.source_chip.setVisible(False)
        head.addWidget(self.source_chip, 0, QtCore.Qt.AlignTop)
        mpad.addLayout(head)
        self.crumb_label = QtWidgets.QLabel("")
        self.crumb_label.setProperty("role", "muted")
        mpad.addWidget(self.crumb_label)
        self.reading_note = QtWidgets.QLabel("")
        self.reading_note.setProperty("role", "muted")
        self.reading_note.setWordWrap(True)
        mpad.addWidget(self.reading_note)

        # 入库进度卡（有任务时才显示）
        self.job_card = QtWidgets.QFrame()
        self.job_card.setObjectName("Card")
        self.job_card.setAttribute(QtCore.Qt.WA_StyledBackground, True)
        self._job_layout = QtWidgets.QVBoxLayout(self.job_card)
        self._job_layout.setContentsMargins(12, 8, 12, 8)
        self._job_layout.setSpacing(6)
        self.job_card.setVisible(False)
        mpad.addWidget(self.job_card)

        self.reading = ReadingTextEdit()
        self._style_reading(editing=False)
        self.reading._theme_callback = self._refresh_theme
        self.reading.customContextMenuRequested.connect(self._show_reading_menu)
        mpad.addWidget(self.reading, 1)

        arow = QtWidgets.QHBoxLayout()
        arow.setSpacing(6)
        self.copy_sentence_btn = AppButton("复制这句话", size="small")
        self.copy_sentence_btn.clicked.connect(self.copy_this_sentence)
        arow.addWidget(self.copy_sentence_btn)
        self.copy_citation_btn = AppButton("复制引用", size="small")
        self.copy_citation_btn.clicked.connect(self.copy_citation)
        arow.addWidget(self.copy_citation_btn)
        self.copy_image_btn = AppButton("复制带框截图", size="small")
        self.copy_image_btn.clicked.connect(self.copy_hit_image)
        arow.addWidget(self.copy_image_btn)
        self.compare_btn = AppButton("⧉ 弹出对比窗", variant="soft", size="small")
        self.compare_btn.clicked.connect(self.open_compare)
        arow.addWidget(self.compare_btn)
        self.edit_btn = AppButton("编辑校正稿", size="small")
        self.edit_btn.clicked.connect(self.toggle_edit_reading)
        arow.addWidget(self.edit_btn)
        self.cancel_edit_btn = AppButton("取消校正", size="small", variant="ghost")
        self.cancel_edit_btn.clicked.connect(self.cancel_edit_reading)
        self.cancel_edit_btn.setVisible(False)
        arow.addWidget(self.cancel_edit_btn)
        arow.addStretch(1)
        self.edit_hint = QtWidgets.QLabel("拖选文字可复制")
        self.edit_hint.setProperty("role", "muted")
        arow.addWidget(self.edit_hint)
        mpad.addLayout(arow)
        self.main_splitter.addWidget(mid)

    def _build_main_right(self) -> None:
        # ---- 右：原页
        right = QtWidgets.QWidget()
        right.setMinimumWidth(280)
        right.setObjectName("Sidebar")
        rl = QtWidgets.QVBoxLayout(right)
        rl.setContentsMargins(12, 12, 12, 12)
        rl.setSpacing(6)
        rhead = QtWidgets.QHBoxLayout()
        rhead.setSpacing(4)
        self.page_title = QtWidgets.QLabel("原页")
        self.page_title.setProperty("role", "h2")
        rhead.addWidget(self.page_title)
        self.page_sub = QtWidgets.QLabel("")
        self.page_sub.setProperty("role", "muted")
        rhead.addStretch(1)
        self.page_fit_btn = AppButton("适应", size="small", variant="subtle")
        self.page_fit_btn.clicked.connect(self.zoom_fit)
        rhead.addWidget(self.page_fit_btn)
        self.page_zoom_in_btn = AppButton("＋", size="small", variant="subtle")
        self.page_zoom_in_btn.clicked.connect(self.zoom_in)
        rhead.addWidget(self.page_zoom_in_btn)
        self.page_zoom_out_btn = AppButton("−", size="small", variant="subtle")
        self.page_zoom_out_btn.clicked.connect(self.zoom_out)
        rhead.addWidget(self.page_zoom_out_btn)
        rl.addLayout(rhead)
        self.page_view = PageView()
        rl.addWidget(self.page_view, 1)
        self.page_caption = QtWidgets.QLabel("")
        self.page_caption.setProperty("role", "muted")
        self.page_caption.setWordWrap(True)
        self.page_caption.setMinimumHeight(32)
        rl.addWidget(self.page_caption)
        nav = QtWidgets.QHBoxLayout()
        nav.setSpacing(4)
        self.page_prev_btn = AppButton("← 上一页", size="small", variant="subtle")
        self.page_prev_btn.clicked.connect(lambda: self.flip_page(-1))
        nav.addWidget(self.page_prev_btn)
        self.page_pos = QtWidgets.QLabel("")
        self.page_pos.setProperty("role", "mono")
        self.page_pos.setAlignment(QtCore.Qt.AlignCenter)
        nav.addWidget(self.page_pos, 1)
        self.page_next_btn = AppButton("下一页 →", size="small", variant="subtle")
        self.page_next_btn.clicked.connect(lambda: self.flip_page(1))
        nav.addWidget(self.page_next_btn)
        rl.addLayout(nav)
        self.open_reader_btn = AppButton("在 PDF 阅读器打开本页", size="small")
        self.open_reader_btn.clicked.connect(self.on_open_pdf_reader)
        rl.addWidget(self.open_reader_btn)
        self.main_splitter.addWidget(right)

    # ---------- 主界面三栏比例（检索 / 摘录 / 原页） ----------
    @staticmethod
    def _clamp_main_split(values: Any) -> Tuple[float, float, float]:
        """把三栏比例规整成「每栏不低于下限、和为 1」；非法值回默认。

        做法：先抬到各自下限，再把「高出下限的部分」按比例缩放到剩余空间
        （保证规整结果仍然 ≥ 下限，不会因为归一化把某栏又压到下限以下）。
        """
        try:
            vals = [float(v) for v in (values or ())]
        except (TypeError, ValueError):
            vals = []
        if len(vals) != 3 or any(v <= 0 for v in vals) or sum(vals) <= 0:
            vals = list(DEFAULT_MAIN_SPLIT)
        vals = [max(MIN_MAIN_RATIOS[i], v) for i, v in enumerate(vals)]
        # 只是取整误差（和≈1 且都不低于下限）就原样保留：反复夹紧/归一化会让
        # 保存的 [0.2, 0.5515, 0.2486] 读回来变成另一串小数，比对不上。
        if abs(sum(vals) - 1.0) <= 0.01:
            return (vals[0], vals[1], vals[2])
        slack = [vals[i] - MIN_MAIN_RATIOS[i] for i in range(3)]
        over = sum(slack)
        if over > 1e-12:
            room = 1.0 - sum(MIN_MAIN_RATIOS)
            vals = [MIN_MAIN_RATIOS[i] + slack[i] * room / over for i in range(3)]
        else:
            vals = list(DEFAULT_MAIN_SPLIT)
        return (vals[0], vals[1], vals[2])

    def _apply_main_split(self) -> None:
        try:
            w = int(self.main_splitter.width())
            if w <= 240:
                return
            sizes = [int(round(w * r)) for r in self._main_split]
            sizes[1] += w - sum(sizes)          # 舍入误差补到中间栏
            self._main_split_adjusting = True
            try:
                self.main_splitter.setSizes(sizes)
            finally:
                self._main_split_adjusting = False
        except Exception:
            self._main_split_adjusting = False

    def _on_main_splitter_moved(self, *_a) -> None:
        if getattr(self, "_main_split_adjusting", False) or self._closing:
            return
        try:
            w = int(self.main_splitter.width())
            sizes = self.main_splitter.sizes()
            if w <= 240 or len(sizes) != 3 or sum(sizes) <= 0:
                return
            ratios = self._clamp_main_split([sz / float(w) for sz in sizes])
            if any(abs(a - b) > 0.004 for a, b in zip(ratios, self._main_split, strict=False)):
                self._main_split = ratios
                self.state["main_split"] = [round(r, 4) for r in ratios]
                self._schedule_save_state()
        except Exception:
            pass

    def set_main_split(self, values: Any, save: bool = True) -> Tuple[float, float, float]:
        """设置三栏比例（检索 / 摘录 / 原页，和为 1）；save=True 写回状态文件。"""
        self._main_split = self._clamp_main_split(values)
        self._apply_main_split()
        if save:
            self.state["main_split"] = [round(r, 4) for r in self._main_split]
            self._save_state()
        return self._main_split

    def showEvent(self, event) -> None:
        super().showEvent(event)
        # 窗口第一次显示/再次显示时按保存的比例落三栏宽度（show 之前宽度是 0）
        QtCore.QTimer.singleShot(0, self._apply_main_split)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        # 缩放窗口时按比例重排（QTimer 防抖：拖边框时不要每像素 setSizes）
        timer = getattr(self, "_main_split_timer", None)
        if timer is None:
            timer = QtCore.QTimer(self)
            timer.setSingleShot(True)
            timer.setInterval(60)
            timer.timeout.connect(self._apply_main_split)
            self._main_split_timer = timer
        timer.start()

    def _style_reading(self, *, editing: bool) -> None:
        t = theme.active_tokens()
        border = t["ACCENT"] if editing else t["BORDER"]
        self.reading.setStyleSheet(
            "QTextEdit{background:%s;color:%s;border:1px solid %s;border-radius:6px;}"
            % (t["CARD"], t["TEXT"], border))

    def _refresh_theme(self) -> None:
        """主题切换：文字框底色/边框、命中高亮与结果条目按新 token 重排。"""
        if getattr(self, "_theme_refreshing", False):
            return
        self._theme_refreshing = True
        try:
            self._style_reading(editing=self._edit_mode)
            if not self._edit_mode and self.current_blocks:
                self.reading_matches = render_reading(
                    self.reading, self.current_blocks, self.current_query)
            if self.hits:
                self._render_result_page()
            self.page_view.refresh_theme()
        except Exception:
            pass
        finally:
            self._theme_refreshing = False

    # ------------------------------------------------------------ 键盘
    def _bind_keys(self) -> None:
        def add(key: str, handler: Any) -> None:
            sc = QtGui.QShortcut(QtGui.QKeySequence(key), self)
            sc.setContext(QtCore.Qt.WindowShortcut)
            sc.activated.connect(handler)
            self._shortcuts[key] = sc

        add("Ctrl+P", self.open_compare)
        add("Ctrl+O", self.on_open_folder)
        add("Ctrl+Shift+C", self.copy_citation)
        add("F5", self.on_refresh)
        add("F3", lambda: self.find_next(1))
        add("Shift+F3", lambda: self.find_next(-1))
        add("Ctrl+S", self._on_edit_save_key)
        add("Esc", self._on_edit_escape_key)

    def eventFilter(self, obj, event) -> bool:
        if obj is getattr(self, "query_input", None) and event.type() == QtCore.QEvent.KeyPress:
            if event.key() == QtCore.Qt.Key_Down:
                if self.hits:
                    self._move_selection(1)
                return True
        return super().eventFilter(obj, event)

    def keyPressEvent(self, event) -> None:
        key = event.key()
        focus = QtWidgets.QApplication.focusWidget()
        typing = isinstance(focus, (QtWidgets.QLineEdit, QtWidgets.QComboBox)) or (
            focus is self.reading and self._edit_mode)
        if key in (QtCore.Qt.Key_Down, QtCore.Qt.Key_Up) and not typing and self.hits:
            self._move_selection(1 if key == QtCore.Qt.Key_Down else -1)
            event.accept()
            return
        if key in (QtCore.Qt.Key_Left, QtCore.Qt.Key_Right) and not typing and self.current_hit is not None:
            self.flip_page(-1 if key == QtCore.Qt.Key_Left else 1)
            event.accept()
            return
        super().keyPressEvent(event)

    def dragEnterEvent(self, event: QtGui.QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dropEvent(self, event: QtGui.QDropEvent) -> None:
        paths = [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()]
        if paths:
            self._on_drop_files(paths)
            event.acceptProposedAction()

    # ------------------------------------------------------------ 库管理
    def _doc_name(self, doc: Dict[str, Any]) -> str:
        return (doc.get("title") or os.path.splitext(os.path.basename(doc.get("rel_path") or ""))[0]
                or doc.get("doc_id") or "")

    def _doc_by_id(self, doc_id: str) -> Optional[Dict[str, Any]]:
        for d in self.docs:
            if d.get("doc_id") == doc_id:
                return d
        return None

    def _pdf_path(self, doc_id: str) -> Optional[str]:
        doc = self._doc_by_id(doc_id)
        if not doc or not self.lib:
            return None
        if not doc.get("pdf_sha256"):
            return None
        path = os.path.join(self.lib["root"], doc.get("rel_path") or "")
        return path if os.path.isfile(path) else None

    def _close_con(self) -> None:
        if self.con is not None:
            try:
                self.con.close()
            except Exception:
                pass
            self.con = None

    def _touch_recent(self, root: str) -> None:
        rec = [r for r in self.state.get("recent_roots", [])
               if os.path.normcase(r) != os.path.normcase(root)]
        rec.insert(0, root)
        self.state["recent_roots"] = rec[:5]
        self._sync_root_combo(current=root)
        self._refresh_recent()
        self._save_state()

    def _sync_root_combo(self, current: Optional[str] = None) -> None:
        roots = self.state.get("recent_roots", [])
        vals = [os.path.basename(r.rstrip("\\/")) or r for r in roots]
        self.root_combo.blockSignals(True)
        try:
            self.root_combo.clear()
            self.root_combo.addItems(vals)
            if current:
                self.root_combo.setCurrentText(os.path.basename(current.rstrip("\\/")) or current)
            elif vals and not self.root_combo.currentText():
                self.root_combo.setCurrentIndex(0)
        finally:
            self.root_combo.blockSignals(False)

    def _on_pick_recent(self) -> None:
        idx = self.root_combo.currentIndex()
        roots = self.state.get("recent_roots", [])
        if 0 <= idx < len(roots):
            self.open_library(roots[idx])

    def open_library(self, root_dir: str, *, add_pdfs: Optional[List[str]] = None,
                     scan: bool = False, auto_enqueue: bool = True) -> bool:
        """打开一个卷宗文件夹（一个文件夹一个库）。

        切库前必须先收掉旧库的入库任务：取消未完成任务并限时等待 worker 退出、
        清空任务列表与队列，并推进库代际——否则旧库排队的 PDF 会写进新库索引。
        """
        root = os.path.abspath(root_dir)
        if not os.path.isdir(root):
            self._set_status("打不开文件夹：" + root)
            return False
        # 正在编辑校正稿：先问「放弃修改？」——以前这里直接切库，_clear_selection_display
        # 里无条件 _leave_edit_ui()，长段校正白改无任何提示（第二轮审查 P1-8）。
        if self._edit_mode:
            if not self._confirm_leave_edit():
                self._set_status("已取消切换卷宗：仍在编辑校正稿")
                return False
            self._leave_edit_ui()
        self._cancel_all_jobs(timeout=5.0)
        self._lib_gen = getattr(self, "_lib_gen", 0) + 1
        self._close_con()
        # 切库后对比窗里的旧案命中/摘录不能留在屏幕上（投屏/共享场景泄露）
        if self.compare_alive():
            try:
                self.compare._handle_close()
                self.compare.close()
            except Exception:
                pass
        self.compare = None
        if self.page_cache is not None:
            try:
                self.page_cache.close()
            except Exception:
                pass
        self.lib = qf.library_paths(root, cache_root=self.cache_root)
        self._touch_recent(root)
        self._layouts.clear()
        self.page_cache = qf.PageImageCache(self.lib["page_cache_dir"])
        # 页面缓存自动过期清理（防长期堆积；删了下次看图重渲染，不影响索引）
        try:
            page_cache.clean(page_cache.find_cache_dirs([root]), days=page_cache.DEFAULT_DAYS)
        except Exception:
            pass
        if os.path.isfile(self.lib["index_path"]):
            try:
                self.con = qf.open_index(self.lib["index_path"])
            except Exception:
                self.con = None
        self.stack.setCurrentWidget(self.main_frame)
        QtCore.QTimer.singleShot(0, self._apply_main_split)
        self._clear_results_and_reading()
        self._reload_docs()
        self._refresh_lib_label()
        todo: List[str] = []
        if add_pdfs:
            for p in add_pdfs:
                p = os.path.abspath(p)
                if p.lower().endswith(".pdf") and os.path.isfile(p):
                    todo.append(p)
        if scan:
            inv = {os.path.normcase(p) for p in todo}
            todo += [p for p in qf.scan_pdfs(root) if os.path.normcase(p) not in inv]
        if auto_enqueue and todo:
            self.enqueue_ingest(todo)
        self._set_status("已打开卷宗：%s（%d 卷）%s" % (
            os.path.basename(root.rstrip("\\/")) or root, len(self.docs),
            " · 正在入库 %d 份 PDF…" % len(todo) if todo else ""))
        return True

    def _reload_docs(self) -> None:
        if self.lib and self.con is None and os.path.isfile(self.lib["index_path"]):
            try:
                self.con = qf.open_index(self.lib["index_path"])
            except Exception:
                self.con = None
        self.docs = []
        self.doc_status = []
        if self.con is not None:
            try:
                self.docs = qf.list_docs(self.con)
                self.doc_status = qf.doc_status(self.con, self.lib["root"]) if self.lib else []
            except Exception:
                self.docs, self.doc_status = [], []
            if self.con is not None:
                try:
                    self.con.execute("PRAGMA busy_timeout = 3000")
                except Exception:
                    pass
        # 卷下拉用 itemData 存 doc_id：不同子目录下的同名卷（卷一/讯问笔录.pdf、
        # 卷二/讯问笔录.pdf）以前按显示名取第一个，选卷二实际查到卷一（P1-8）。
        # 重名时显示相对路径，唯一时保持短名。
        prev_id = self.doc_combo.currentData() if self.doc_combo.currentIndex() > 0 else None
        counts: Dict[str, int] = {}
        for d in self.docs:
            name = self._doc_name(d)
            counts[name] = counts.get(name, 0) + 1
        self._filter_guard = True
        try:
            self.doc_combo.clear()
            self.doc_combo.addItem("全部卷", None)
            for d in self.docs:
                name = self._doc_name(d)
                if counts.get(name, 0) > 1:
                    rel = str(d.get("rel_path") or "").replace("\\", "/")
                    if rel:
                        name = rel
                self.doc_combo.addItem(name, d.get("doc_id"))
            target = 0
            if prev_id:
                found = self.doc_combo.findData(prev_id)
                if found >= 0:
                    target = found
            self.doc_combo.setCurrentIndex(target)
        finally:
            self._filter_guard = False

    def _refresh_lib_label(self) -> None:
        if self.lib is None:
            self.lib_label.setText("未打开卷宗")
        elif self.con is None:
            self.lib_label.setText("索引：尚未建立")
        else:
            chunks = sum(int(d.get("n_chunks") or 0) for d in self.docs)
            tail = " · 本机缓存" if self.lib.get("fallback") else ""
            self.lib_label.setText("索引：%d 卷 · %s 块%s" % (len(self.docs), format(chunks, ","), tail))

    def on_open_folder(self) -> None:
        if self._confirm_switch:
            init = self.lib["root"] if self.lib else ""
            picked = QtWidgets.QFileDialog.getExistingDirectory(
                self, "选择案卷文件夹（整个文件夹里的 PDF 都会入库）", init or "")
        else:
            picked = ""
        if not picked:
            if self._confirm_switch:
                self._set_status("已取消打开文件夹")
            return
        self.open_library(picked, scan=True)

    def on_open_pdf(self) -> None:
        if self._confirm_switch:
            picked, _f = QtWidgets.QFileDialog.getOpenFileNames(
                self, "选择 PDF（可多选）", "", "PDF (*.pdf);;全部文件 (*.*)")
            pdfs = list(picked or [])
        else:
            pdfs = []
        if not pdfs:
            if self._confirm_switch:
                self._set_status("已取消打开 PDF")
            return
        self._open_pdfs(pdfs)

    def _open_pdfs(self, pdfs: List[str], *, ask: bool = True) -> None:
        """打开/添加若干 PDF：未开库→以其所在目录为根；PDF 在别的目录→问是否切换卷宗。"""
        pdfs = [os.path.abspath(p) for p in pdfs if p.lower().endswith(".pdf") and os.path.isfile(p)]
        if not pdfs:
            return
        first_dir = os.path.dirname(pdfs[0])
        if self.lib is None:
            self.open_library(first_dir, add_pdfs=pdfs)
            return
        if os.path.normcase(first_dir) != os.path.normcase(self.lib["root"]):
            switch = True
            if ask and self._confirm_switch:
                switch = ModalDialog.confirm(
                    self, "切换卷宗？",
                    "这些 PDF 不在当前卷宗目录里：\n%s\n\n"
                    "「切换」= 切换到它们所在的文件夹（另开一个卷宗库）\n"
                    "「仍加进当前卷宗」= 仍加进当前卷宗（%s）"
                    % (first_dir, os.path.basename(self.lib["root"])),
                    ok_text="切换", cancel_text="仍加进当前卷宗")
            if switch:
                self.open_library(first_dir, add_pdfs=pdfs)
                return
        self.enqueue_ingest(pdfs)

    def on_refresh(self) -> None:
        """刷新：按磁盘现状**重建需要重建的卷索引**，再重读列表 / 重跑搜索。

        以前这里只 `_reload_docs()`（重读索引表）——从不重建索引；而保存校正稿
        被拦时又都提示「请先点刷新重建索引」，用户点了刷新（编辑中还会被问
        「是否放弃校正」= 退出编辑）却什么都没重建，于是陷入死循环
        （维护者 2026-12-30 反馈：编辑校正稿后无法保存）。
        """
        if self._edit_mode:
            if not self._confirm_leave_edit("刷新索引（按磁盘现状重建过期的卷）"):
                self._set_status("已取消刷新：仍在编辑校正稿")
                return
            self._leave_edit_ui()
        rebuilt, failed = self._rebuild_stale_indexes()
        self._layouts.clear()
        self._reload_docs()
        self._refresh_lib_label()
        bad = [d for d in self.doc_status if d.get("status") != "ok"]
        note = ""
        if failed:
            note = "刷新：%d 卷索引重建失败（%s）" % (
                len(failed), "；".join("%s：%s" % (self._doc_name(d), err)
                                      for d, err in failed[:2]))
        elif rebuilt:
            note = "刷新完成：已按磁盘现状重建 %d 卷索引（%s）" % (
                len(rebuilt), "、".join(self._doc_name(d) for d in rebuilt[:3]))
        elif bad:
            note = "刷新：%d 卷有变化（%s）" % (
                len(bad), "；".join("%s：%s" % (self._doc_name(d), d.get("reason") or d.get("status"))
                                   for d in bad[:2]))
        elif self.docs:
            hints = [d for d in self.doc_status if d.get("hint")]
            note = "刷新完成：%d 卷%s" % (
                len(self.docs), ("；" + hints[0]["hint"]) if hints else "")
        searched = False
        if self.query_input.text().strip() and self.con is not None:
            before = self.status_label.text()
            self.run_search()
            searched = self.status_label.text() != before
        if note:
            # 重建结果不能被搜索状态盖掉：拼在一起说
            self._set_status(note + ("；" + self.status_label.text() if searched else ""))
        self._refresh_recent()

    def _stale_index_plan(self) -> List[Dict[str, Any]]:
        """哪些卷的索引该按磁盘现状重建（只切块建索引，不重跑 OCR/解析）。

        触发条件任一：索引记的稿内容和磁盘不一致 / 有更该用的稿（校阅台导出的
        校正稿优先）/ 索引版本过期或原 PDF 变了（doc_status 非 ok）。
        """
        plan: List[Dict[str, Any]] = []
        if not self.lib or self.con is None:
            return plan
        root = self.lib.get("root") or ""
        try:
            statuses = {d.get("doc_id"): d for d in qf.doc_status(self.con, root)}
        except Exception:
            statuses = {}
        for doc in self.docs:
            doc_id = str(doc.get("doc_id") or "")
            pdf = self._pdf_path(doc_id)
            if not pdf:
                continue
            md_path = str(doc.get("md_path") or "")
            md_src = str(doc.get("md_source") or "")
            md_sha = str(doc.get("md_sha256") or "")
            target_md, target_src = md_path, md_src
            try:
                found = qf.resolve_source_md(pdf, root_dir=root or None)
            except Exception:
                found = None
            if found and found.get("md_path"):
                target_md, target_src = str(found["md_path"]), str(found.get("source") or "")
            if not target_md or not os.path.isfile(target_md):
                continue
            try:
                with open(target_md, "r", encoding="utf-8", errors="replace") as handle:
                    cur_sha = qf.sha256_text(handle.read())
            except OSError:
                continue
            status = str((statuses.get(doc_id) or {}).get("status") or "ok")
            same_path = (os.path.normcase(os.path.abspath(target_md))
                         == os.path.normcase(os.path.abspath(md_path))) if md_path else False
            need = (cur_sha != md_sha) or (not same_path) or (target_src != md_src) \
                or status not in ("ok", "")
            if need:
                plan.append({"doc": doc, "pdf": pdf, "md_path": target_md,
                             "source": target_src})
        return plan

    def _rebuild_stale_indexes(self):
        """按 `_stale_index_plan` 逐卷重建索引。返回 (重建成功的 doc 列表, [(doc, 错误)])。"""
        plan = self._stale_index_plan()
        rebuilt: List[Dict[str, Any]] = []
        failed: List[Tuple[Dict[str, Any], str]] = []
        if not plan or self.lib is None:
            return rebuilt, failed
        db = self.lib.get("index_path") or ""
        if not db:
            return rebuilt, failed
        # 先关掉界面持有的读连接：避免与重建的写连接互相等锁
        self._close_con()
        self._layouts.clear()
        for item in plan:
            doc = item["doc"]
            try:
                with self._index_lock:
                    qf.index_document(
                        db, md_path=item["md_path"], pdf_path=item["pdf"],
                        doc_id=doc["doc_id"], rel_path=doc.get("rel_path") or "",
                        title=doc.get("title") or "", source=item["source"], force=True)
                rebuilt.append(doc)
            except Exception as exc:
                failed.append((doc, "%s: %s" % (type(exc).__name__, exc)))
        return rebuilt, failed

    def _on_drop_files(self, paths: List[str]) -> None:
        """拖放回调：只塞队列，不碰控件（由主线程轮询处理）。"""
        try:
            self._ui_q.put(("drop", list(paths or [])))
        except Exception:
            pass

    def _handle_drop(self, paths: List[str]) -> None:
        dirs = [p for p in paths if os.path.isdir(p)]
        pdfs = [p for p in paths if p.lower().endswith(".pdf") and os.path.isfile(p)]
        if dirs:
            self.open_library(dirs[0], add_pdfs=pdfs, scan=True)
        elif pdfs:
            self._open_pdfs(pdfs)

    # ------------------------------------------------------------ 入库任务
    def _job(self, job_id: int) -> Optional[Dict[str, Any]]:
        for j in self.jobs:
            if j["id"] == job_id:
                return j
        return None

    def enqueue_ingest(self, pdfs: List[str]) -> List[Dict[str, Any]]:
        if self.lib is None:
            return []
        active = {os.path.normcase(j["path"]) for j in self.jobs
                  if j["state"] in ("排队", "解析中", "入库中")}
        # 每个任务入队即绑定当前库快照（root / index_path）：之后切库也不会写错库
        lib_snap = {"root": self.lib["root"], "index_path": self.lib["index_path"],
                    "fallback": bool(self.lib.get("fallback"))}
        added: List[Dict[str, Any]] = []
        for p in pdfs or []:
            p = os.path.abspath(p)
            if not p.lower().endswith(".pdf") or not os.path.isfile(p):
                continue
            if os.path.normcase(p) in active:
                continue
            self._job_seq += 1
            job = {"id": self._job_seq, "path": p, "name": os.path.basename(p), "state": "排队",
                   "text": "排队中", "pct": 0.0, "result": None,
                   "lib": dict(lib_snap), "cancel": threading.Event()}
            self.jobs.append(job)
            added.append(job)
        if added:
            self._refresh_jobs_ui()
            self._ensure_worker()
        return added

    def _cancel_all_jobs(self, timeout: float = 5.0) -> None:
        """取消未完成的入库任务并作废旧 worker 代际（切库/关窗收尾用）。

        不在 UI 线程 join 等待：以前 join(timeout=5) 会把界面卡最多 5 秒，超时后
        又假装已收尾（清 jobs / 置 worker=None），后台线程其实还在写索引。
        现在只置取消事件 + 推进代际，旧 worker 自行退出；它的后续事件都带旧 gen，
        在 _drain_queue 里统一丢弃（timeout 参数仅为兼容旧调用保留）。
        """
        self._lib_gen = getattr(self, "_lib_gen", 0) + 1
        try:
            self._cancel_evt.set()
        except Exception:
            pass
        for job in list(getattr(self, "jobs", []) or []):
            ev = job.get("cancel")
            if ev is not None:
                try:
                    ev.set()
                except Exception:
                    pass
        worker = getattr(self, "_worker", None)
        self._worker = None
        if worker is not None and worker.is_alive():
            retired = [w for w in getattr(self, "_retired_workers", []) if w.is_alive()]
            retired.append(worker)
            self._retired_workers = retired[-8:]
        self.jobs = []
        try:
            while True:
                self._ui_q.get_nowait()
        except queue.Empty:
            pass
        if hasattr(self, "_refresh_jobs_ui"):
            try:
                self._refresh_jobs_ui()
            except Exception:
                pass

    def _ensure_worker(self) -> None:
        if self._worker is not None and self._worker.is_alive():
            return
        self._cancel_evt.clear()
        gen = getattr(self, "_lib_gen", 0)
        self._worker = threading.Thread(target=self._ingest_worker, args=(gen,), daemon=True)
        self._worker.start()

    def _ingest_worker(self, gen: Optional[int] = None) -> None:
        if gen is None:
            gen = getattr(self, "_lib_gen", 0)
        t0 = time.time()
        n_ok = n_fail = n_chunks = n_pages = 0
        while True:
            if getattr(self, "_lib_gen", 0) != gen:
                break                   # 已切库：旧 worker 不再认领任何任务
            job = next((j for j in self.jobs if j["state"] == "排队"), None)
            if job is None:
                break
            job["state"] = "解析中"
            self._ui_q.put(("job", job["id"], "解析中", gen))
            jid = job["id"]
            lib_snap = job.get("lib") or {
                "root": self.lib["root"] if self.lib else "",
                "index_path": self.lib["index_path"] if self.lib else ""}

            def on_prog(info, _jid=jid, _gen=gen):
                self._ui_q.put(("progress", _jid, info, _gen))

            try:
                # cancel 始终传入该任务自己的 Event（取消一次不会让后续任务失去取消能力）
                res = qf.ingest_pdf(
                    job["path"], lib_snap["root"], db_path=lib_snap["index_path"],
                    parse_fn=self.parse_fn, log=lambda *a, **k: None, progress=on_prog,
                    cancel=job.get("cancel"), index_lock=self._index_lock)
            except Exception as exc:  # 单卷失败不拖垮队列
                res = {"status": "failed", "error": "%s: %s" % (type(exc).__name__, exc)}
            if res.get("status") == "ready":
                n_ok += 1
                n_chunks += int(res.get("chunks") or 0)
                n_pages += int(res.get("pages") or 0)
            else:
                n_fail += 1
            self._ui_q.put(("job_done", jid, res, gen))
        summary = {"ok": n_ok, "failed": n_fail, "chunks": n_chunks,
                   "pages": n_pages, "elapsed": round(time.time() - t0, 2),
                   "gen": gen}
        self._ui_q.put(("worker_done", summary, gen))

    def _event_gen(self, ev: Tuple[Any, ...]) -> Optional[int]:
        """取出队列事件携带的库代际（旧格式没有则返回 None = 视为当前代际）。"""
        kind = ev[0] if ev else ""
        if kind in ("job", "progress", "job_done"):
            return ev[3] if len(ev) > 3 and isinstance(ev[3], int) else None
        if kind == "worker_done":
            return ev[2] if len(ev) > 2 and isinstance(ev[2], int) else None
        return None

    def _drain_queue(self) -> None:
        cur_gen = getattr(self, "_lib_gen", 0)
        jobs_dirty = False
        docs_dirty = False
        while True:
            try:
                ev = self._ui_q.get_nowait()
            except queue.Empty:
                break
            kind = ev[0]
            gen = self._event_gen(ev)
            if gen is not None and gen != cur_gen:
                continue            # 旧库 worker 的事件：切库后一律丢弃
            if kind == "drop":
                self._handle_drop(ev[1])
            elif kind == "job":
                job = self._job(ev[1])
                if job is not None:
                    job["state"] = "解析中"
                    job["text"] = "开始解析…"
                jobs_dirty = True
            elif kind == "progress":
                job = self._job(ev[1])
                if job is not None and job["state"] == "解析中":
                    info = ev[2] if isinstance(ev[2], dict) else {}
                    text = "解析中 · " + fmt_progress(info)
                    pct = float(info.get("percent") or 0)
                    # 进度快照 0.4s 一条、文案按秒变：没变就不重建进度卡
                    if text != job["text"] or abs(pct - float(job.get("pct") or 0)) >= 0.5:
                        job["text"] = text
                        job["pct"] = pct
                        jobs_dirty = True
            elif kind == "job_done":
                job = self._job(ev[1])
                res = ev[2] if isinstance(ev[2], dict) else {}
                if job is not None:
                    job["result"] = res
                    if res.get("status") == "ready":
                        job["state"] = "完成"
                        job["pct"] = 100.0
                        if res.get("skipped"):
                            job["text"] = "已入库 · %d 块" % int(res.get("chunks") or 0)
                        else:
                            job["text"] = "%d 块 · %d 页 · 稿源 %s" % (
                                int(res.get("chunks") or 0), int(res.get("pages") or 0),
                                SOURCE_LABELS.get(res.get("source") or "", res.get("source") or ""))
                    else:
                        job["state"] = "失败"
                        job["text"] = "失败：" + str(res.get("error") or "未知错误")[:80]
                docs_dirty = True
                jobs_dirty = True
            elif kind == "worker_done":
                summary = ev[1] if len(ev) > 1 and isinstance(ev[1], dict) else {}
                gen = ev[2] if len(ev) > 2 else getattr(self, "_lib_gen", 0)
                if gen != getattr(self, "_lib_gen", 0):
                    continue            # 旧库 worker 的收尾事件：不影响新库状态
                if docs_dirty:          # 收尾文案里的「库内共 N 卷」要读最新的
                    self._reload_docs()
                    self._refresh_lib_label()
                    docs_dirty = False
                done = [j for j in self.jobs if j["state"] == "完成"]
                failed = [j for j in self.jobs if j["state"] == "失败"]
                if failed:
                    self._set_status("入库结束：成功 %d 卷 · 失败 %d 卷（见中间列表，可点「清除失败项」）"
                                     % (len(done), len(failed)))
                elif done:
                    self._set_status("入库完成：%d 卷 · 库内共 %d 卷" % (len(done), len(self.docs)))
                jobs_dirty = True
                n_ok = int(summary.get("ok") or 0)
                n_fail = int(summary.get("failed") or 0)
                if n_ok or n_fail:
                    _record_oplog(
                        "卷宗速查", "入库完成",
                        "入库 %d 卷%s · %d 块 · 用时 %.1f s" % (
                            n_ok, ("（失败 %d）" % n_fail) if n_fail else "",
                            int(summary.get("chunks") or 0),
                            float(summary.get("elapsed") or 0.0)),
                        {"成功卷数": n_ok, "失败卷数": n_fail,
                         "块数": int(summary.get("chunks") or 0),
                         "页数": int(summary.get("pages") or 0),
                         "用时秒": float(summary.get("elapsed") or 0.0)})
        # 一轮事件处理完只重读/重建一次：同一轮里连来 job/progress/job_done
        # 时不再反复重建进度卡、反复逐卷校验索引（大卷宗时会把界面拖卡）。
        if docs_dirty:
            self._reload_docs()
            self._refresh_lib_label()
        if jobs_dirty:
            self._refresh_jobs_ui()

    def _clear_layout(self, layout: QtWidgets.QLayout) -> None:
        """递归清空布局：嵌套的 addLayout 子布局里的控件也要 hide+setParent(None)+deleteLater，
        否则每次进度刷新都叠一层旧标签/按钮（第二轮审查 P2 进度卡泄漏）。

        必须先 ``hide()`` 再 ``setParent(None)``：刚 add 进布局、Qt 还没来得及显示
        的控件（WA_WState_Hidden 未置位），直接摘掉父级会变成一个「没被显式隐藏」
        的顶层窗口，待排队的 Show 事件一到就弹出来——同一轮事件里连刷两次进度卡
        时，旧控件就会变成一串标题为「卷见」的小窗反复弹跳，并把界面拖死
        （2026-12-31 维护者反馈：添加文件夹时窗口卡死 + 小窗弹跳 + Python 未响应）。
        """
        if layout is None:
            return
        while layout.count():
            item = layout.takeAt(0)
            w = item.widget()
            if w is not None:
                try:
                    w.hide()
                except Exception:
                    pass
                w.setParent(None)
                w.deleteLater()
                continue
            child = item.layout()
            if child is not None:
                self._clear_layout(child)
                try:
                    child.setParent(None)
                    child.deleteLater()
                except Exception:
                    pass

    def _refresh_jobs_ui(self) -> None:
        self._clear_layout(self._job_layout)
        active = [j for j in self.jobs if j["state"] in ("排队", "解析中", "入库中")]
        failed = [j for j in self.jobs if j["state"] == "失败"]
        if not active and not failed:
            if self._jobs_visible:
                self.job_card.setVisible(False)
                self._jobs_visible = False
            return
        if not self._jobs_visible:
            self.job_card.setVisible(True)
            self._jobs_visible = True
        t = theme.active_tokens()
        if active:
            cur = active[0]
            done_count = len([j for j in self.jobs if j["state"] in ("完成", "失败")])
            idx = done_count + 1
            total = done_count + len(active)
            head = QtWidgets.QHBoxLayout()
            title = QtWidgets.QLabel("正在把这批卷宗变成可搜的（%d / %d）" % (idx, total))
            title.setProperty("role", "h3")
            head.addWidget(title)
            head.addStretch(1)
            cancel_btn = AppButton("取消当前解析", size="small", variant="subtle")
            cancel_btn.clicked.connect(self._cancel_current)
            head.addWidget(cancel_btn)
            self._job_layout.addLayout(head)
            for j in active:
                row = QtWidgets.QHBoxLayout()
                name = QtWidgets.QLabel(j["name"])
                row.addWidget(name)
                row.addStretch(1)
                txt = QtWidgets.QLabel(j["text"])
                txt.setStyleSheet("color:%s;font-family:%s;font-size:11px;"
                                  % (t["ACCENT"] if j is cur else t["MUTED"], theme.mono_family()))
                row.addWidget(txt)
                self._job_layout.addLayout(row)
                bar = QtWidgets.QProgressBar()
                bar.setRange(0, 100)
                bar.setValue(int(max(0.0, min(100.0, float(j.get("pct") or 0)))))
                bar.setTextVisible(False)
                bar.setFixedHeight(8)
                self._job_layout.addWidget(bar)
            hint = QtWidgets.QLabel("已入库的卷可以照常检索（不阻塞）；关掉窗口会暂停，下次打开请重新拖入。")
            hint.setProperty("role", "muted")
            self._job_layout.addWidget(hint)
        for j in failed:
            row = QtWidgets.QHBoxLayout()
            name = QtWidgets.QLabel("✕ " + j["name"])
            name.setStyleSheet("color:%s;font-weight:700;" % t["DANGER"])
            row.addWidget(name)
            row.addStretch(1)
            txt = QtWidgets.QLabel(j["text"])
            txt.setStyleSheet("color:%s;font-size:11px;" % t["DANGER"])
            row.addWidget(txt)
            self._job_layout.addLayout(row)
        if failed:
            brow = QtWidgets.QHBoxLayout()
            if not active:
                lab = QtWidgets.QLabel("有 %d 卷入库失败（可重新拖入重试）" % len(failed))
                lab.setStyleSheet("color:%s;font-weight:700;" % t["DANGER"])
                brow.addWidget(lab)
            brow.addStretch(1)
            clear_btn = AppButton("清除失败项", size="small", variant="subtle")
            clear_btn.clicked.connect(self.clear_failed_jobs)
            brow.addWidget(clear_btn)
            self._job_layout.addLayout(brow)

    def _cancel_current(self) -> None:
        self._cancel_evt.set()
        for job in self.jobs:
            if job.get("state") in ("解析中", "入库中"):
                ev = job.get("cancel")
                if ev is not None:
                    ev.set()
        self._set_status("已请求取消当前解析（当前这份会停下，已入库的卷不受影响）")

    def clear_failed_jobs(self) -> None:
        self.jobs = [j for j in self.jobs if j["state"] != "失败"]
        self._refresh_jobs_ui()

    def wait_jobs(self, timeout: float = 15.0) -> None:
        """测试/脚本用：把任务队列跑到没有活动任务为止。"""
        t0 = time.time()
        while time.time() - t0 < timeout:
            self._drain_queue()
            active = [j for j in self.jobs if j["state"] in ("排队", "解析中", "入库中")]
            if not active and (self._worker is None or not self._worker.is_alive()):
                break
            time.sleep(0.01)
        self._drain_queue()

    # ------------------------------------------------------------ 检索
    def _selected_doc_ids(self) -> Optional[List[str]]:
        if self.doc_combo.currentIndex() <= 0:
            return None
        doc_id = self.doc_combo.currentData()
        if doc_id:
            return [str(doc_id)]
        # 兼容没有 itemData 的旧调用方（手工 addItems 的）：退回收显名匹配
        name = self.doc_combo.currentText()
        for d in self.docs:
            if self._doc_name(d) == name:
                return [d["doc_id"]]
        return None

    def _on_filter_change(self, *_a) -> None:
        if getattr(self, "_filter_guard", False):
            return
        if self.query_input.text().strip():
            self.run_search(log_activity=False)

    def _clear_results_list(self) -> None:
        self._clear_layout(self.results_layout)
        self._result_widgets = []
        self._result_page = 0
        self._result_page_start = 0
        self._pager_visible = False
        self._near_banner_label = None
        if hasattr(self, "pager"):
            self.pager.setVisible(False)

    def _clear_selection_display(self) -> None:
        if self._edit_mode:
            self._leave_edit_ui()
        self.current_index = -1
        self.current_hit = None
        self.current_blocks = None
        self.current_page = 0
        self.boxes = []
        self.where_label.setText("选一条结果，这里显示摘录，右侧显示原页")
        self.crumb_label.setText("")
        self.source_chip.setText("")
        self.source_chip.setVisible(False)
        self.reading_note.setText("")
        self.reading.clear()
        self.reading_matches = []
        self.page_title.setText("原页")
        self.page_sub.setText("")
        self.page_pos.setText("")
        self.page_caption.setText("")
        self.page_view.show_placeholder("选中左侧结果后显示原页图")

    def _clear_results_and_reading(self) -> None:
        self.hits = []
        self.result = None
        self._clear_results_list()
        self._clear_selection_display()
        self.meta_label.setText("输入原话、人名、金额、卡号…")

    def run_search(self, query: Optional[str] = None, *, auto_select: bool = True,
                   log_activity: bool = True) -> List[Any]:
        if self._edit_mode:
            if not self._confirm_leave_edit():
                return self.hits
            self._leave_edit_ui()
        if query is not None:
            self.query_input.setText(query)
        raw_q = self.query_input.text().strip()
        clean_q, page_min, page_max = qf.extract_page_range(raw_q)
        if raw_q and not clean_q:
            self.hits = []
            self._clear_results_list()
            self._clear_selection_display()
            self.meta_label.setText("请输入要搜的词（可带 p:3-5 限页码）")
            self._set_status("页码范围要配合关键词一起用，例如：付款期限 p:3-5")
            return []
        q = clean_q or raw_q
        self.current_query = q
        self._search_raw_query = raw_q
        self._page_range = (page_min, page_max)
        if not q:
            self.hits = []
            self._clear_results_list()
            self._clear_selection_display()
            self.meta_label.setText("输入原话、人名、金额、卡号…")
            return []
        if self.con is None:
            self.hits = []
            self._clear_results_list()
            self._clear_selection_display()
            self.meta_label.setText("还没有索引：把 PDF 拖进来，或点「打开文件夹」自动入库")
            self._set_status("还没有索引：先打开卷宗（或把 PDF 拖进窗口）")
            return []
        kinds = KIND_FILTERS[self.kind_combo.currentIndex()][1] if self.kind_combo.currentIndex() >= 0 else None
        sort = SORT_OPTS[self.sort_combo.currentIndex()][1] if self.sort_combo.currentIndex() >= 0 else "relevance"
        try:
            res = qf.search(self.con, q, limit=RESULTS_LIMIT, doc_ids=self._selected_doc_ids(),
                            kinds=kinds, sort=sort, page_min=page_min, page_max=page_max)
        except Exception as exc:
            self.hits = []
            self._clear_results_list()
            self._clear_selection_display()
            self.meta_label.setText("检索出错：%s" % str(exc)[:50])
            self._set_status("检索出错：" + str(exc)[:80])
            return []
        self.result = res
        self.hits = res.hits
        self.near_suggest = None
        self._render_results(res)
        if res.hits:
            mode_txt = "全部词" if res.mode == "and" else "部分匹配"
            shown_note = ("（仅显示前 %d 条）" % len(res.hits)
                          if int(res.total or 0) > len(res.hits) else "")
            if log_activity:
                _record_oplog(
                    "卷宗速查", "检索",
                    "命中 %d 条 · %s · %.1f ms" % (res.total, mode_txt, res.elapsed_ms),
                    {"命中数": int(res.total), "模式": mode_txt,
                     "耗时ms": round(float(res.elapsed_ms), 1)})
            self.meta_label.setText("命中 %d 条%s · %s · %.1f ms" % (
                res.total, shown_note, mode_txt, res.elapsed_ms))
            tip = "（部分匹配：有些字词没对上，结果可能更杂）" if res.mode == "or" else ""
            near_suffix = ""
            if res.mode == "or":
                probe, nhits = self._near_probe(clean_q or raw_q, kinds, page_min, page_max)
                if probe:
                    self.near_suggest = (probe, nhits)
                    self._attach_near_banner(probe)
                    tip += "（可能有个别字认错：稿里写作「%s」）" % probe
                    near_suffix = " · 近似「%s」" % probe
            if page_min is not None:
                rng_txt = ("p:%d-%d" % (page_min, page_max)) if page_min != page_max else ("p:%d" % page_min)
                tip += "（页码限定 %s）" % rng_txt
                self.meta_label.setText("命中 %d 条%s · %s · %.1f ms · %s" % (
                    res.total, shown_note, mode_txt, res.elapsed_ms, rng_txt))
            if near_suffix:
                self.meta_label.setText(self.meta_label.text() + near_suffix)
            self._set_status("命中 %d 条%s · %s · %.1f ms%s" % (
                res.total, shown_note, mode_txt, res.elapsed_ms, tip))
            if auto_select:
                self.select_hit(0)
        else:
            self._clear_selection_display()
            self.meta_label.setText("未命中 · %.1f ms" % res.elapsed_ms)
            self._set_status("未找到：换更短的词，或删掉一个可能认错的字；数字/金额太多时加一个词一起搜")
            self._suggest_near(clean_q or raw_q, kinds, page_min, page_max)
        return res.hits

    def _near_probe(self, query: str, kinds, page_min, page_max):
        """近似错字探测：返回 (probe, nhits)；没有近似返回 (None, [])。"""
        try:
            nhits, probe = qf.near_hits(self.con, query, limit=3,
                                        doc_ids=self._selected_doc_ids(), kinds=kinds,
                                        page_min=page_min, page_max=page_max)
        except Exception:
            nhits, probe = [], ""
        return (probe, nhits) if probe and nhits else (None, [])

    def _attach_near_banner(self, probe: str) -> None:
        """部分匹配时在结果列表顶部加一条「可能错字」提示（不清空已有结果）。"""
        wrap = QtWidgets.QFrame()
        wrap.setObjectName("InfoBar")
        wrap.setProperty("variant", "warn")
        hl = QtWidgets.QHBoxLayout(wrap)
        hl.setContentsMargins(8, 4, 8, 4)
        hl.setSpacing(6)
        lab = QtWidgets.QLabel("部分匹配 · 稿里可能是「%s」" % probe)
        lab.setStyleSheet("color:%s;font-weight:700;" % theme.active_tokens()["WARN"])
        hl.addWidget(lab)
        btn = AppButton("按此重搜", variant="soft", size="small")
        btn.clicked.connect(lambda _c=False, p=probe: self._adopt_near(p))
        hl.addWidget(btn)
        hl.addStretch(1)
        self._near_banner_label = lab
        self.results_layout.insertWidget(0, wrap)

    def _suggest_near(self, query: str, kinds, page_min, page_max) -> None:
        """0 命中时的近似错字提示：去一字子串重搜，列出可点重搜的近似写法。"""
        probe, nhits = self._near_probe(query, kinds, page_min, page_max)
        if not probe:
            return
        self.near_suggest = (probe, nhits)
        self._render_near_suggestions(probe, nhits)
        self.meta_label.setText("未命中原句 · 近似「%s」%d 条（可能有个别字认错）" % (
            probe, len(nhits)))
        self._set_status("未找到原句；有近似写法「%s」——点结果区可按它重搜" % probe)

    def _render_near_suggestions(self, probe: str, nhits: List[Any]) -> None:
        self._clear_results_list()
        wrap = QtWidgets.QWidget()
        wl = QtWidgets.QVBoxLayout(wrap)
        wl.setContentsMargins(4, 8, 4, 8)
        wl.setSpacing(4)
        lab = QtWidgets.QLabel("未找到原句，稿里可能是「%s」→" % probe)
        lab.setStyleSheet("color:%s;font-weight:700;" % theme.active_tokens()["WARN"])
        lab.setWordWrap(True)
        wl.addWidget(lab)
        btn = AppButton("按「%s」重搜" % probe, variant="soft", size="small")
        btn.clicked.connect(lambda _c=False, p=probe: self._adopt_near(p))
        row = QtWidgets.QHBoxLayout()
        row.addWidget(btn)
        row.addStretch(1)
        wl.addLayout(row)
        for h in nhits:
            doc = self._doc_by_id(h.doc_id)
            name = (doc or {}).get("title") or h.doc_name or h.doc_title
            txt = " ".join(str(h.text or "").split())[:70]
            item = ClickableFrame()
            il = QtWidgets.QHBoxLayout(item)
            il.setContentsMargins(0, 0, 0, 0)
            lb = QtWidgets.QLabel("· 《%s》第 %d 页：%s" % (name, h.page, txt))
            lb.setProperty("role", "secondary")
            lb.setWordWrap(True)
            lb.setAttribute(QtCore.Qt.WA_TransparentForMouseEvents, True)
            il.addWidget(lb)
            item.clicked.connect(lambda _c=False, p=probe: self._adopt_near(p))
            wl.addWidget(item)
        self.results_layout.addWidget(wrap)

    def _adopt_near(self, probe: str) -> None:
        """采用近似写法重搜（把查询框换成近似词并正常检索）。"""
        self.query_input.setText(probe)
        self.near_suggest = None
        self.run_search(probe)

    def find_next(self, delta: int = 1) -> None:
        """F3 / Shift+F3：在结果列表里跳到下一条 / 上一条命中（循环）。"""
        if not self.hits:
            return
        n = len(self.hits)
        cur = getattr(self, "current_index", -1)
        nxt = (cur + delta) % n if 0 <= cur < n else (0 if delta >= 0 else n - 1)
        self.select_hit(nxt)

    def _page_count(self) -> int:
        n = len(getattr(self, "hits", None) or [])
        return max(1, (n + RESULT_PAGE_SIZE - 1) // RESULT_PAGE_SIZE)

    def _render_results(self, res: Any) -> None:
        self._render_total = int(getattr(res, "total", 0) or 0)
        self._clear_results_list()
        if not getattr(res, "hits", None):
            lab = QtWidgets.QLabel("没有找到。\n试试更短的词，或删掉一个可能认错的字。")
            lab.setProperty("role", "secondary")
            lab.setWordWrap(True)
            self.results_empty_label = lab
            self.results_layout.addWidget(lab)
            return
        self._result_page = 0
        self._render_result_page()

    def _render_result_page(self) -> None:
        """只渲染当前页（默认每页 20 条）：50 条全量重建太重，分页后压到 1/3 以内。"""
        self._clear_layout(self.results_layout)
        self._result_widgets = []
        page = max(0, min(self._result_page, self._page_count() - 1))
        self._result_page = page
        start = page * RESULT_PAGE_SIZE
        self._result_page_start = start
        end = min(len(self.hits), start + RESULT_PAGE_SIZE)
        for i in range(start, end):
            self._build_result_item(i, self.hits[i], self.current_query)
        self._update_pager()

    def _update_pager(self) -> None:
        pages = self._page_count()
        if pages <= 1:
            self._pager_visible = False
            self.pager.setVisible(False)
            return
        self._pager_visible = True
        self.pager.setVisible(True)
        lo = self._result_page * RESULT_PAGE_SIZE + 1
        hi = min(len(self.hits), (self._result_page + 1) * RESULT_PAGE_SIZE)
        total = max(int(getattr(self, "_render_total", 0) or 0), len(self.hits))
        if total > len(self.hits):
            # qf.search 只返回前 RESULTS_LIMIT 条：别写「共 50 条」把总命中数说小
            count_txt = "显示前 %d / 共 %d 条" % (len(self.hits), total)
        else:
            count_txt = "共 %d 条" % len(self.hits)
        self.pager_label.setText("第 %d/%d 页 · 第 %d–%d 条 · %s" % (
            self._result_page + 1, pages, lo, hi, count_txt))
        self.pager_prev.setEnabled(self._result_page > 0)
        self.pager_next.setEnabled(self._result_page < pages - 1)

    def _turn_page(self, delta: int) -> None:
        if not self.hits:
            return
        page = max(0, min(self._result_page + delta, self._page_count() - 1))
        if page == self._result_page:
            return
        self._result_page = page
        self._render_result_page()
        first = page * RESULT_PAGE_SIZE
        if first < len(self.hits):
            self.select_hit(first)

    def _result_item_for(self, idx: int):
        local = idx - getattr(self, "_result_page_start", 0)
        if 0 <= local < len(self._result_widgets):
            return self._result_widgets[local]
        return None

    def _build_result_item(self, idx: int, hit: Any, query: str) -> None:
        t = theme.active_tokens()
        item = ResultItem()
        hl = QtWidgets.QHBoxLayout(item)
        hl.setContentsMargins(0, 0, 6, 0)
        hl.setSpacing(0)
        bar = QtWidgets.QFrame()
        bar.setFixedWidth(3)
        hl.addWidget(bar)
        body = QtWidgets.QVBoxLayout()
        body.setContentsMargins(8, 5, 2, 5)
        body.setSpacing(3)
        r1 = QtWidgets.QHBoxLayout()
        r1.setSpacing(6)
        name = getattr(hit, "doc_name", "") or getattr(hit, "doc_title", "") or getattr(hit, "rel_path", "")
        name_label = QtWidgets.QLabel("《%s》" % name)
        name_label.setFont(theme.app_font(12, QtGui.QFont.Bold))
        r1.addWidget(name_label)
        pg = "P%d" % hit.page if hit.page == hit.page_end else "P%d-%d" % (hit.page, hit.page_end)
        page_label = QtWidgets.QLabel(pg)
        page_label.setStyleSheet("color:%s;font-weight:700;" % t["ACCENT"])
        page_label.setFont(theme.mono_font(12, QtGui.QFont.Bold))
        r1.addWidget(page_label)
        r1.addStretch(1)
        kind_label = QtWidgets.QLabel(KIND_LABELS.get(hit.kind, hit.kind))
        kind_label.setStyleSheet("background:%s;color:%s;border-radius:4px;padding:1px 5px;font-size:11px;"
                                 % (t["CHIP_BG"], t["MUTED"]))
        r1.addWidget(kind_label)
        body.addLayout(r1)
        r2 = QtWidgets.QHBoxLayout()
        r2.setSpacing(0)
        snippet_labels: List[QtWidgets.QLabel] = []
        match_labels: List[QtWidgets.QLabel] = []
        plain_labels: List[QtWidgets.QLabel] = []
        for seg, is_mark in snippet_segments(hit.text, query, max_units=42):
            lb = QtWidgets.QLabel(seg)
            if is_mark:
                lb.setStyleSheet("background:%s;color:%s;font-weight:700;"
                                 % (t["ACCENT_SOFT"], t["ACCENT"]))
                match_labels.append(lb)
            else:
                lb.setStyleSheet("color:%s;" % t["TEXT_SECONDARY"])
                plain_labels.append(lb)
            lb.setAttribute(QtCore.Qt.WA_TransparentForMouseEvents, True)
            r2.addWidget(lb)
            snippet_labels.append(lb)
        r2.addStretch(1)
        body.addLayout(r2)
        hl.addLayout(body, 1)
        for w in (name_label, page_label, kind_label):
            w.setAttribute(QtCore.Qt.WA_TransparentForMouseEvents, True)
        item.clicked.connect(lambda i=idx: self._on_result_click(i))
        item.keyPressed.connect(self._on_result_key)
        self.results_layout.addWidget(item)
        self._result_widgets.append({
            "frame": item, "bar": bar, "name_label": name_label, "page_label": page_label,
            "kind_label": kind_label, "snippet_labels": snippet_labels,
            "match_labels": match_labels, "plain_labels": plain_labels,
        })
        self._paint_result_item(idx)

    def _paint_result_item(self, idx: int) -> None:
        item = self._result_item_for(idx)
        if item is None:
            return
        t = theme.active_tokens()
        selected = (idx == self.current_index)
        bg = t["ROW_SELECTED"] if selected else "transparent"
        item["frame"].setStyleSheet(
            "QFrame#ResultItem{background:%s;border-radius:6px;}" % bg)
        item["bar"].setStyleSheet(
            "background:%s;border-radius:2px;" % (t["ACCENT"] if selected else "transparent"))
        item["selected"] = selected

    def _on_result_click(self, idx: int) -> None:
        self.select_hit(idx)
        item = self._result_item_for(idx)
        if item is not None:
            try:
                item["frame"].setFocus()
            except Exception:
                pass

    def _on_result_key(self, key: int) -> None:
        if key == QtCore.Qt.Key_Down:
            self._move_selection(1)
        elif key == QtCore.Qt.Key_Up:
            self._move_selection(-1)
        elif key == QtCore.Qt.Key_Left:
            self.flip_page(-1)
        elif key == QtCore.Qt.Key_Right:
            self.flip_page(1)

    def _move_selection(self, delta: int) -> None:
        if not self.hits:
            return
        if self.current_index < 0:
            self.select_hit(0)
            return
        i = max(0, min(len(self.hits) - 1, self.current_index + delta))
        if i != self.current_index:
            self.select_hit(i)
            item = self._result_item_for(i)
            if item is not None:
                try:
                    item["frame"].setFocus()
                    self.results_scroll.ensureWidgetVisible(item["frame"])
                except Exception:
                    pass

    # ------------------------------------------------------------ 预览里直接校正稿
    def build_reading_menu(self) -> QtWidgets.QMenu:
        menu = QtWidgets.QMenu(self)
        if self._edit_mode:
            menu.addAction("保存到校正稿（Ctrl+S）", self.save_reading_edits)
            menu.addAction("取消校正（Esc）", self.cancel_edit_reading)
            return menu
        menu.addAction("复制选中", lambda: self.copy_selection(self.reading))
        menu.addAction("复制这句话", self.copy_this_sentence)
        menu.addAction("复制引用", self.copy_citation)
        return menu

    def _show_reading_menu(self, pos: QtCore.QPoint) -> None:
        menu = self.build_reading_menu()
        try:
            menu.exec(self.reading.viewport().mapToGlobal(pos))
        finally:
            menu.deleteLater()

    def _on_edit_save_key(self) -> None:
        if self._edit_mode:
            self.save_reading_edits()

    def _on_edit_escape_key(self) -> None:
        if self._edit_mode:
            self.cancel_edit_reading()

    def _confirm_leave_edit(self, reason: str = "") -> bool:
        if not self._edit_mode:
            return True
        detail = ""
        if reason:
            detail = "接着会「%s」，本次未保存的改动会丢弃。\n\n" % reason
        return bool(ModalDialog.confirm(
            self, "放弃校正？", "正在编辑校正稿，还有改动没有保存。\n\n" + detail
            + "确定放弃修改并继续？",
            ok_text="放弃修改", cancel_text="继续编辑", danger=True))

    def _leave_edit_ui(self) -> None:
        self._edit_mode = False
        self._edit_blocks = []
        self._edit_doc_id = ""
        self.reading.setReadOnly(True)
        self.reading.clear()
        self._style_reading(editing=False)
        self.edit_btn.setText("编辑校正稿")
        self.cancel_edit_btn.setVisible(False)
        self.edit_hint.setText("拖选文字可复制")

    def toggle_edit_reading(self) -> None:
        if self._edit_mode:
            self.save_reading_edits()
        else:
            self.begin_edit_reading()

    def begin_edit_reading(self) -> None:
        if self._edit_mode:
            return
        if self.current_hit is None or not self.current_blocks:
            self._set_status("先在左侧选一条结果，再编辑校正稿")
            return
        doc = self._doc_by_id(self.current_hit.doc_id)
        md_path = (doc or {}).get("md_path") or ""
        if not doc or not md_path or not os.path.isfile(md_path):
            self._set_status("这卷没有可编辑的文字稿文件，无法保存校正稿")
            return
        if self.con is None:
            self._set_status("索引未建立，无法校正")
            return
        self._edit_doc_id = self.current_hit.doc_id
        self._edit_blocks = [dict(b) for b in self.current_blocks]
        self._edit_note_before = str(self.reading_note.text() or "")
        self._edit_mode = True
        self.reading.setReadOnly(False)
        self.reading.setPlainText("\n\n".join(b.get("text") or "" for b in self._edit_blocks))
        self.reading.setFont(theme.app_font(13))
        self._style_reading(editing=True)
        self.edit_btn.setText("保存到校正稿")
        self.cancel_edit_btn.setVisible(True)
        self.edit_hint.setText("删改后保存：写入校正稿并重建索引")
        self.reading_note.setText(
            "校正模式：直接在框内删改文字；Ctrl+S 保存到校正稿并重建本卷索引"
            "（以后在 OCR 校阅台重新导出会覆盖这里的修改）")
        self.reading.setFocus()

    def cancel_edit_reading(self) -> None:
        if not self._edit_mode:
            return
        self._leave_edit_ui()
        if self.current_hit is not None:
            self.reading_matches = render_reading(self.reading, self.current_blocks, self.current_query)
            self.reading_note.setText(self._edit_note_before)
        self._set_status("已取消校正（未保存）")

    def _warn(self, title: str, text: str) -> None:
        QtWidgets.QMessageBox.warning(self, title, text)

    def _error(self, title: str, text: str) -> None:
        QtWidgets.QMessageBox.critical(self, title, text)

    def save_reading_edits(self) -> None:
        if not self._edit_mode:
            return
        doc = self._doc_by_id(self._edit_doc_id) or {}
        md_path = doc.get("md_path") or ""
        if not md_path or not os.path.isfile(md_path):
            self._error("无法保存校正稿", "找不到当前文字稿文件，可能已被移动或删除。")
            return
        pdf = self._pdf_path(doc["doc_id"])
        if doc.get("pdf_sha256") and not pdf:
            self._warn("原 PDF 不在",
                       "原 PDF 不在当前卷宗目录，无法重建索引。\n请先把原 PDF 放回原位，再回来保存校正稿。")
            return
        parts = self.reading.toPlainText().split("\n\n")
        if len(parts) != len(self._edit_blocks):
            self._warn("无法写回校正稿",
                       "编辑时块与块之间的空行（分隔空行）被增删了，无法对应回原来的块。\n"
                       "请保持块与块之间空一行再保存。")
            return
        changes = []
        for i, b in enumerate(self._edit_blocks):
            old_text = b.get("text") or ""
            new_text = parts[i].strip("\n")
            if new_text != old_text:
                changes.append((b, old_text, new_text))
        if not changes:
            self._set_status("没有改动，未写入校正稿")
            return
        try:
            with open(md_path, "r", encoding="utf-8") as fh:
                md_old = fh.read()
        except OSError as exc:
            self._error("无法保存校正稿", "读不开当前稿：\n%s\n\n%s" % (md_path, exc))
            return
        if doc.get("md_sha256") and qf.sha256_text(md_old) != doc["md_sha256"]:
            self._warn("校正稿已变化",
                       "这份稿在索引建立后已经被改动过。\n"
                       "请点上方「刷新」——它会按磁盘现状重建这一卷的索引；"
                       "刷新完成后再点「编辑校正稿」重新改。")
            return
        edits = []
        for b, old_text, new_text in changes:
            row = None
            if self.con is not None:
                try:
                    row = self.con.execute(
                        "SELECT kind, char_start, char_end, text FROM chunks WHERE chunk_id = ?",
                        (b.get("chunk_id"),)).fetchone()
                except Exception:
                    row = None
            if row is None:
                self._warn("索引已过期",
                           "找不到这个块在索引里的记录。\n请点上方「刷新」重建索引（会按磁盘现状重编），"
                           "刷新后再点「编辑校正稿」重新改。")
                return
            kind = row["kind"]
            if kind not in ("para", "qa"):
                self._warn("暂不支持改表格行",
                           "当前预览里有改动的表格行。表格请在 OCR 校阅台修改；本次未保存。")
                return
            if (row["text"] or "") != old_text:
                self._warn("索引已过期",
                           "这个块的内容和索引对不上。\n请点上方「刷新」重建索引（会按磁盘现状重编），"
                           "刷新后再点「编辑校正稿」重新改。")
                return
            edits.append({"chunk_id": b.get("chunk_id"), "kind": kind,
                          "char_start": row["char_start"], "char_end": row["char_end"],
                          "old_text": old_text, "new_text": new_text})
        try:
            md_new = qf.apply_preview_edits(md_old, edits)
        except qf.MdEditError as exc:
            self._warn("无法写回校正稿", str(exc))
            return
        target = md_path
        if doc.get("md_source") != "corrected":
            existing = []
            if pdf:
                try:
                    existing = [p for p, src in qf.md_candidates(
                        pdf, root_dir=self.lib["root"] if self.lib else None)
                        if src == "corrected" and os.path.isfile(p)]
                except Exception:
                    existing = []
            if existing:
                self._warn("已有校正稿",
                           "这卷目录里已经有校正稿，但当前索引用的还是旧稿。\n"
                           "请点上方「刷新」——它会改用已有校正稿重建索引；"
                           "刷新完成后再点「编辑校正稿」。")
                return
            try:
                target = qf.corrected_md_path(pdf or "", md_path, doc.get("md_source") or "")
            except qf.MdEditError as exc:
                self._warn("无法保存校正稿", str(exc))
                return
        try:
            os.makedirs(os.path.dirname(os.path.abspath(target)) or ".", exist_ok=True)
            fsutil.atomic_write_text(target, md_new, encoding="utf-8", newline="")
        except Exception as exc:
            self._error("保存校正稿失败", "写不进校正稿：\n%s\n\n%s" % (target, exc))
            return
        try:
            # 与后台入库 worker 的索引写入串行（只锁写库那一小段，不挡解析）
            with self._index_lock:
                qf.index_document(self.lib["index_path"], md_path=target, pdf_path=pdf,
                                  doc_id=doc["doc_id"], rel_path=doc.get("rel_path") or "",
                                  title=doc.get("title") or "", source="corrected", force=True)
        except Exception as exc:
            self._error("校正稿已保存，但重建索引失败",
                        "校正稿已写入：\n%s\n\n重建索引出错：\n%s\n\n"
                        "请点「刷新」或稍后重新入库这份 PDF。" % (target, exc))
            return
        self._leave_edit_ui()
        self._close_con()
        self._layouts.clear()
        self._reload_docs()
        self._refresh_lib_label()
        # 保留原始查询串（含 p:3-5 页码范围）；current_query 只剩关键词
        query = getattr(self, "_search_raw_query", "") or self.current_query
        try:
            self.run_search(query, auto_select=True, log_activity=False)
        except Exception:
            pass
        self._set_status("已保存到校正稿并重建索引：%s" % os.path.basename(target))

    # ------------------------------------------------------------ 选中命中
    def select_hit(self, index: int, *, page: Optional[int] = None) -> None:
        if self._edit_mode:
            if index == self.current_index:
                return
            if not self._confirm_leave_edit():
                return
            self._leave_edit_ui()
        if index < 0 or index >= len(self.hits):
            return
        want_page = index // RESULT_PAGE_SIZE
        if want_page != getattr(self, "_result_page", 0):
            self._result_page = want_page
            self._render_result_page()
        old = self.current_index
        self.current_index = index
        if old != index:
            self._paint_result_item(old)
            self._paint_result_item(index)
        hit = self.hits[index]
        self.current_hit = hit
        doc = self._doc_by_id(hit.doc_id)
        name = (doc or {}).get("title") or hit.doc_name or hit.doc_title
        q = self.current_query
        try:
            exp = qf.expand_context(self.con, hit.chunk_id, budget=1200)
        except Exception:
            exp = {"blocks": [{"chunk_id": hit.chunk_id, "text": hit.text, "is_hit": True,
                               "page": hit.page, "page_end": hit.page_end, "kind": hit.kind,
                               "section": hit.section}], "count": 1, "text": hit.text}
        self.current_blocks = exp.get("blocks") or []
        ptxt = "第 %d 页" % hit.page if hit.page == hit.page_end else "第 %d-%d 页" % (hit.page, hit.page_end)
        self.where_label.setText("《%s》 · %s" % (name, ptxt))
        self.crumb_label.setText(hit.section or "")
        src = (doc or {}).get("md_source") or ""
        chip = ("基于%s" % SOURCE_LABELS.get(src, src)) if src else ""
        self.source_chip.setText(chip)
        self.source_chip.setVisible(bool(chip))
        self.reading_note.setText("扩展 %d 块 · %s · 输出 %d 字" % (
            int(exp.get("count") or 1), KIND_LABELS.get(hit.kind, hit.kind), len(exp.get("text") or "")))
        self.reading_matches = render_reading(self.reading, self.current_blocks, q)
        self._show_page(hit.page if page is None else page)
        if self.compare_alive() and self.compare.follow_cb.isChecked():
            self.compare.show_hit(hit, q, self.current_blocks)
        self._set_status("第 %d/%d 条 · 《%s》%s · %s" % (
            index + 1, len(self.hits), name, ptxt, KIND_LABELS.get(hit.kind, hit.kind)))

    def _show_page(self, page: int) -> None:
        hit = self.current_hit
        if hit is None:
            return
        doc = self._doc_by_id(hit.doc_id)
        pages = int((doc or {}).get("pages") or 0) or int(hit.page_end or hit.page or 1)
        page = max(1, min(int(page), pages))
        self.current_page = page
        self.page_title.setText("原页 · 第 %d 页" % page)
        self.page_sub.setText(("共 %d 页" % pages) if pages else "")
        self.page_pos.setText("第 %d / %d 页" % (page, pages))
        prev_status = self.status_label.text()
        self.page_view.show_loading("正在载入原页，请稍候…")
        self._set_status("正在载入原页，请稍候…")
        try:
            pdf = self._pdf_path(hit.doc_id)
            img, boxes, why, note = self.page_view_data(hit, self.current_query, page)
            self.boxes = boxes
            if img is None:
                self.page_view.show_empty("（无原页图）")
            else:
                try:
                    self.page_view.show_image(img, boxes, zoom=1.0)
                except Exception:
                    self.page_view.show_empty("（原页图显示失败）")
            self.page_caption.setText(self.page_caption_text(pdf, boxes, why, note))
        finally:
            if prev_status:
                self._set_status(prev_status)

    # 注意：原页显示控件占用 self.page_view（PageView），所以「取原页图 + 命中框」的方法
    # 命名为 page_view_data()（与旧 Tk QuickFindApp.page_view 同口径同返回值）。
    def page_view_data(self, hit: Any, query: str, page: int):
        """返回 (PIL 图或 None, boxes, matched_by, note)：取原页图 + 该页的命中框。"""
        pdf = self._pdf_path(hit.doc_id)
        if pdf is None:
            return None, [], "none", "原 PDF 不在（%s），无法显示原页" % (
                (self._doc_by_id(hit.doc_id) or {}).get("rel_path") or "文件缺失")
        note = ""
        boxes: List[Dict[str, Any]] = []
        why = "none"
        if hit.page <= page <= hit.page_end:
            boxes, why, note = self.boxes_for(hit, query, page)
        else:
            rng = "第 %d 页" % hit.page if hit.page == hit.page_end else "第 %d-%d 页" % (hit.page, hit.page_end)
            note = "本页不是这条命中的位置（命中在%s）" % rng
        img = self.page_image(hit.doc_id, page, self.render_scale)
        if img is None:
            note = "原页渲染失败（缺 pypdfium2/PIL，或 PDF 打不开）"
        return img, boxes, why, note

    @staticmethod
    def page_caption_text(pdf: Optional[str], boxes: List[Dict[str, Any]], why: str, note: str) -> str:
        if note:
            return note
        if boxes:
            return "琥珀框 = 命中块在原页的位置（块级坐标 · %s）" % WHY_LABELS.get(why, why)
        return ""

    def boxes_for(self, hit: Any, query: str, page: int):
        layout = self._layout_for(hit.doc_id)
        if layout is None:
            return [], "none", "未找到解析坐标（这份卷没有 MinerU 解析结果），不画框"
        res = qf.locate_hit(layout, hit, query, page=page)
        if res.get("matched_by") == "none" or not res.get("boxes"):
            return [], "none", "本页没定位到命中块（对不上不画框）"
        return res["boxes"], res["matched_by"], ""

    def _layout_for(self, doc_id: str) -> Any:
        if doc_id in self._layouts:
            return self._layouts[doc_id]
        layout = None
        pdf = self._pdf_path(doc_id)
        if pdf is not None:
            try:
                layout = LayoutDocument.load_for_pdf(pdf)
            except Exception:
                layout = None
        if layout is not None:
            self._layouts[doc_id] = layout       # 没找到不缓存：解析稿补上后刷新即可命中
        return layout

    def page_image(self, doc_id: str, page: int, scale: float = 2.0) -> Any:
        pdf = self._pdf_path(doc_id)
        if pdf is None or self.page_cache is None:
            return None
        try:
            path = self.page_cache.render(pdf, doc_id, int(page), scale)
            with Image.open(path) as im:
                return im.convert("RGB").copy()
        except Exception:
            return None

    def flip_page(self, delta: int) -> None:
        hit = self.current_hit
        if hit is None:
            return
        doc = self._doc_by_id(hit.doc_id)
        pages = int((doc or {}).get("pages") or 0) or int(hit.page_end or 1)
        self._show_page(max(1, min(self.current_page + delta, pages)))

    def _set_render_scale(self, scale: float) -> None:
        self.render_scale = qf.snap_scale(scale)
        self._set_status("原页清晰度档位：×%.1f" % self.render_scale)
        if self.current_hit is not None:
            self._show_page(self.current_page)

    def zoom_in(self) -> None:
        buckets = list(qf.SCALE_BUCKETS)
        i = buckets.index(qf.snap_scale(self.render_scale))
        self._set_render_scale(buckets[min(i + 1, len(buckets) - 1)])

    def zoom_out(self) -> None:
        buckets = list(qf.SCALE_BUCKETS)
        i = buckets.index(qf.snap_scale(self.render_scale))
        self._set_render_scale(buckets[max(i - 1, 0)])

    def zoom_fit(self) -> None:
        self._set_render_scale(2.0)

    # ------------------------------------------------------------ 复制 / 打开
    def _clipboard_instance(self):
        return _clipboard()

    def _on_theme_changed(self) -> None:
        self._refresh_theme()

    def copy_selection(self, widget: Optional[QtWidgets.QTextEdit] = None) -> str:
        w = widget if widget is not None else self.reading
        text = ""
        try:
            text = (w.textCursor().selectedText() or "").replace("\u2029", "\n")
        except Exception:
            text = ""
        if text:
            self._set_clipboard(text, "已复制选中（%d 字）" % len(text))
        elif w is self.reading:
            self.copy_this_sentence()
        return text

    def copy_this_sentence(self) -> None:
        if self.current_hit is None:
            self._set_status("先选一条结果")
            return
        self._set_clipboard(self.current_hit.text, "已复制这句话（%d 字）" % len(self.current_hit.text))

    def copy_citation(self) -> None:
        if self.current_hit is None:
            self._set_status("先选一条结果")
            return
        text = citation_text(self.current_hit, self._doc_by_id(self.current_hit.doc_id))
        self._set_clipboard(text, "已复制引用：" + text)

    def copy_hit_image(self) -> None:
        """复制带框截图到剪贴板：裁出当前页命中框附近并画琥珀框。"""
        hit = self.current_hit
        if hit is None:
            self._set_status("先选一条结果")
            return
        page = int(getattr(self, "current_page", 0) or hit.page)
        if self._pdf_path(hit.doc_id) is None:
            self._set_status("原 PDF 不在，无法截图")
            return
        img = self.page_image(hit.doc_id, page, max(2.0, float(getattr(self, "render_scale", 2.0))))
        if img is None:
            self._set_status("原页渲染失败，无法截图")
            return
        boxes = getattr(self, "boxes", None)
        if boxes is None:
            boxes, _why, _note = self.boxes_for(hit, self.current_query, page)
        try:
            crop = make_hit_crop(img, boxes or [])
        except Exception as exc:
            self._set_status("截图失败：%s" % str(exc)[:60])
            return
        ok, err = copy_image_to_clipboard(crop)
        if ok:
            self._set_status("已复制带框截图（%d×%d，含 %d 个框）— 可直接粘贴到文档/聊天"
                             % (crop.size[0], crop.size[1], len(boxes or [])))
        else:
            self._set_status("复制图片失败：%s" % err[:80])

    def open_pdf_reader(self, hit: Any, page: int) -> None:
        """在系统默认 PDF 阅读器打开对应页（`#page=N` 尽力而为，不支持则打开文档）。"""
        pdf = self._pdf_path(hit.doc_id) if hit is not None else None
        if pdf is None:
            self._set_status("原 PDF 不在，打不开")
            return
        _open_pdf_at_page(pdf, int(page or getattr(hit, "page", 1)))
        self._set_status("已在系统 PDF 阅读器打开：%s（第 %d 页）" % (os.path.basename(pdf), int(page or 1)))

    def on_open_pdf_reader(self) -> None:
        if self.current_hit is None:
            self._set_status("先选一条结果")
            return
        self.open_pdf_reader(self.current_hit, self.current_page or self.current_hit.page)

    # ------------------------------------------------------------ 对比窗
    def compare_alive(self) -> bool:
        c = self.compare
        return c is not None and not c._closing

    def open_compare(self) -> Optional[CompareWindow]:
        if self.compare_alive():
            c = self.compare
            try:
                c.showNormal()
                c.raise_()
                c.activateWindow()
            except Exception:
                pass
            if self.current_hit is not None:
                c.show_hit(self.current_hit, self.current_query, self.current_blocks)
            return c
        self.compare = CompareWindow(self)
        if self.current_hit is not None:
            self.compare.show_hit(self.current_hit, self.current_query, self.current_blocks)
        self.compare.show()
        self.compare.raise_()
        self.compare.activateWindow()
        self._set_status("已弹出对比窗（Ctrl+P 再按聚焦；Esc 关闭对比窗）")
        return self.compare

    # ------------------------------------------------------------ 消息循环 / 关闭
    def _on_poll(self) -> None:
        if self._closing:
            return
        self._drain_queue()

    def closeEvent(self, event: QtGui.QCloseEvent) -> None:
        if self._destroyed:
            event.accept()
            return
        if not getattr(self, "_allow_close", False):
            if self._edit_mode:
                if not self._confirm_leave_edit():
                    event.ignore()
                    return
                self._leave_edit_ui()
        self._closing = True
        # 先取消入库任务并限时等 worker 退出，再关数据库/缓存（避免后台线程写已关闭的库/缓存）
        self._cancel_all_jobs(timeout=5.0)
        self._stop_poll()
        geo = _format_geometry(self)
        if geo and len(geo) < 40:
            self.state["geometry"] = geo
        if self.compare_alive():
            try:
                self.state["compare_split"] = round(
                    self.compare._clamp_split(self.compare._split_ratio), 4)
            except Exception:
                pass
        self._save_state()
        if self.compare_alive():
            try:
                self.compare._handle_close()
                self.compare.close()
            except Exception:
                pass
        self.compare = None
        self._close_con()
        if self.page_cache is not None:
            try:
                self.page_cache.close()
            except Exception:
                pass
            self.page_cache = None
        self._cleanup()
        event.accept()

    def close(self) -> bool:
        return super().close()


# ====================================================================== 入口
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="卷宗速查（无文字层 PDF 卷宗的快速检索与定位）")
    parser.add_argument("--dir", default="", help="案卷目录：打开并扫描其下 PDF 入库")
    parser.add_argument("--pdf", action="append", default=[], help="PDF 路径（可多次）")
    parser.add_argument("--state", default="", help="状态文件路径（默认 home/quickfind_state.json）")
    return parser


def run_app(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(list(argv) if argv is not None else sys.argv[1:])
    app = create_application([sys.argv[0]], enable_exception_hook=True)
    win = QuickFindWindow(root_dir=(args.dir or None), pdfs=(args.pdf or None),
                          state_path=(args.state or _default_state_path()))
    win.show()
    return int(app.exec())


def main(argv: Optional[List[str]] = None) -> int:
    return run_app(argv)


if __name__ == "__main__":
    raise SystemExit(main())
