# -*- coding: utf-8 -*-
"""卷宗速查（Qt 版）· 通用小组件 / PageView / 摘录渲染（自 ui_qt/quickfind.py 拆出）。

模块化（P2 ②，2027-01-01）：原 `ui_qt/quickfind.py` 的
「通用小组件」区（ClickableFrame / ResultItem / ReadingTextEdit / CompareTextEdit）、
`PageView` 与 `render_reading` 整体搬到此。

单向依赖：stdlib + PIL + PySide6 + `.theme` + `quickfind`（核心引擎）+ `.quickfind_util`
（常量 / 几何 / 颜色 / 图像辅助）。不 import `ui_qt.quickfind`。
"""

from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional, Tuple

from PIL import Image, ImageDraw
from PySide6 import QtCore, QtGui, QtWidgets

import quickfind as qf

from . import theme
from .quickfind_util import BOX_COLOR, KIND_LABELS, _hex_rgb, _pil_to_qimage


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
            except Exception:  # 兜底：非关键失败忽略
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
                except Exception:  # 兜底：非关键失败忽略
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
        except Exception:  # 兜底：非关键失败忽略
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
