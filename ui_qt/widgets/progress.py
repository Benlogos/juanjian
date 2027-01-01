# -*- coding: utf-8 -*-
"""进度条、阶段流水线与步骤清单。"""
from __future__ import annotations

from typing import List, Optional, Sequence, Tuple

from PySide6 import QtCore, QtGui, QtWidgets

from .. import theme


class LinearProgress(QtWidgets.QProgressBar):
    def __init__(self, value: int = 0, variant: str = "default",
                 parent: Optional[QtWidgets.QWidget] = None) -> None:
        super().__init__(parent)
        self.setRange(0, 100)
        self.setValue(int(value))
        self.setTextVisible(False)
        self.setFixedHeight(8)
        self.setProperty("variant", variant)

    def set_value(self, value: int) -> None:
        self.setValue(max(self.minimum(), min(self.maximum(), int(value))))

    def set_variant(self, variant: str) -> None:
        self.setProperty("variant", variant)
        theme.repolish(self)


class StagePipeline(QtWidgets.QWidget):
    """六阶段流水线：done / now / ready / todo。自绘，支持点击阶段发信号。

    键盘可达：Tab 聚焦后用 ←/→ 或 Home/End 移动当前阶段，Enter/空格 打开。
    """

    stepClicked = QtCore.Signal(int)
    STATE_LABELS = {"done": "已完成", "now": "进行中", "ready": "就绪", "todo": "未开始"}

    def __init__(self, steps: Optional[Sequence[str]] = None,
                 states: Optional[Sequence[str]] = None,
                 parent: Optional[QtWidgets.QWidget] = None) -> None:
        super().__init__(parent)
        self.steps: List[str] = list(steps or ["导入", "解析", "校阅", "脱敏", "复核", "打码导出"])
        self.states: List[str] = list(states or ["todo"] * len(self.steps))
        self._rects: List[QtCore.QRectF] = []
        self._focus_idx = 0
        self.setMouseTracking(True)
        self.setCursor(QtCore.Qt.PointingHandCursor)
        self.setMinimumHeight(44)
        self.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Fixed)
        self.setFocusPolicy(QtCore.Qt.StrongFocus)
        self.setAccessibleName("处理流程阶段")
        self.setToolTip("←/→ 选择阶段，Enter 打开对应页面")
        self._sync_accessible()

    def _sync_accessible(self) -> None:
        parts = []
        for i, label in enumerate(self.steps):
            state = self.states[i] if i < len(self.states) else "todo"
            parts.append("%d %s（%s）" % (i + 1, label, self.STATE_LABELS.get(state, state)))
        self.setAccessibleDescription("；".join(parts))

    def set_states(self, states: Sequence[str]) -> None:
        self.states = list(states)
        self._sync_accessible()
        self.update()

    def set_state(self, index: int, state: str) -> None:
        if 0 <= index < len(self.states):
            self.states[index] = state
            self._sync_accessible()
            self.update()

    def sizeHint(self) -> QtCore.QSize:
        return QtCore.QSize(max(520, len(self.steps) * 118), 46)

    def _move_focus(self, index: int) -> None:
        if not self.steps:
            return
        self._focus_idx = max(0, min(len(self.steps) - 1, int(index)))
        self.setAccessibleDescription(
            "当前第 %d 阶段：%s" % (self._focus_idx + 1, self.steps[self._focus_idx]))
        self.update()

    def mousePressEvent(self, event) -> None:
        pos = event.position()
        for i, rect in enumerate(self._rects):
            if rect.contains(pos):
                self._focus_idx = i
                self.setFocus(QtCore.Qt.MouseFocusReason)
                self.stepClicked.emit(i)
                return
        super().mousePressEvent(event)

    def keyPressEvent(self, event) -> None:
        key = event.key()
        if key in (QtCore.Qt.Key_Left, QtCore.Qt.Key_Right,
                   QtCore.Qt.Key_Home, QtCore.Qt.Key_End):
            if key == QtCore.Qt.Key_Left:
                self._move_focus(self._focus_idx - 1)
            elif key == QtCore.Qt.Key_Right:
                self._move_focus(self._focus_idx + 1)
            elif key == QtCore.Qt.Key_Home:
                self._move_focus(0)
            else:
                self._move_focus(len(self.steps) - 1)
            event.accept()
            return
        if key in (QtCore.Qt.Key_Return, QtCore.Qt.Key_Enter, QtCore.Qt.Key_Space):
            if self.steps:
                self.stepClicked.emit(self._focus_idx)
            event.accept()
            return
        super().keyPressEvent(event)

    def paintEvent(self, _event) -> None:
        t = theme.active_tokens()
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.Antialiasing, True)
        n = len(self.steps)
        if n == 0:
            return
        w = self.width()
        gap = 14.0
        cell_w = max(64.0, (w - gap * (n - 1)) / n)
        self._rects = []
        f = self.font()
        f.setPixelSize(12)
        f.setWeight(QtGui.QFont.DemiBold)
        p.setFont(f)
        fm = QtGui.QFontMetrics(f)
        for i, label in enumerate(self.steps):
            x = i * (cell_w + gap)
            rect = QtCore.QRectF(x, 4, cell_w, 34)
            self._rects.append(rect)
            state = self.states[i] if i < len(self.states) else "todo"
            if state == "now":
                bg, border, fg, circle_bg, circle_fg = (
                    t["ACCENT_SOFT"], t["ACCENT"], t["ACCENT"], t["ACCENT"], t["ON_ACCENT"])
            elif state == "done":
                bg, border, fg, circle_bg, circle_fg = (
                    t["SUCCESS_SOFT"], t["SUCCESS_SOFT"], t["SUCCESS"], t["SUCCESS"], "#FFFFFF")
            elif state == "ready":
                bg, border, fg, circle_bg, circle_fg = (
                    t["CARD"], t["BORDER"], t["TEXT_SECONDARY"], t["CARD_ALT"], t["TEXT_SECONDARY"])
            else:
                bg, border, fg, circle_bg, circle_fg = (
                    "transparent", "transparent", t["MUTED"], t["TRACK_BG"], t["MUTED"])
            p.setPen(QtGui.QPen(QtGui.QColor(border), 1))
            p.setBrush(QtGui.QColor(bg) if bg != "transparent" else QtCore.Qt.NoBrush)
            p.drawRoundedRect(rect, 7, 7)
            circle = QtCore.QRectF(x + 8, 11, 20, 20)
            p.setPen(QtCore.Qt.NoPen)
            p.setBrush(QtGui.QColor(circle_bg))
            p.drawEllipse(circle)
            p.setPen(QtGui.QColor(circle_fg))
            num_font = QtGui.QFont(f)
            num_font.setPixelSize(11)
            num_font.setWeight(QtGui.QFont.Bold)
            p.setFont(num_font)
            p.drawText(circle, QtCore.Qt.AlignCenter,
                       "✓" if state == "done" else str(i + 1))
            p.setFont(f)
            p.setPen(QtGui.QColor(fg))
            text_rect = QtCore.QRectF(x + 33, 4, cell_w - 38, 34)
            elided = fm.elidedText(label, QtCore.Qt.ElideRight, int(text_rect.width()))
            p.drawText(text_rect, QtCore.Qt.AlignVCenter | QtCore.Qt.AlignLeft, elided)
            if i < n - 1:
                lx0 = x + cell_w + 3
                ly = 21.0
                p.setPen(QtGui.QPen(QtGui.QColor(t["BORDER"]), 1.5))
                p.drawLine(QtCore.QPointF(lx0, ly), QtCore.QPointF(x + cell_w + gap - 3, ly))
            if self.hasFocus() and i == self._focus_idx:
                p.setPen(QtGui.QPen(QtGui.QColor(t["FOCUS_RING"]), 1.5))
                p.setBrush(QtCore.Qt.NoBrush)
                p.drawRoundedRect(rect.adjusted(1.5, 1.5, -1.5, -1.5), 7, 7)
        p.end()


class StepList(QtWidgets.QWidget):
    """纵向步骤/检查清单：状态点 + 标题 + 说明。"""

    def __init__(self, parent: Optional[QtWidgets.QWidget] = None) -> None:
        super().__init__(parent)
        self._layout = QtWidgets.QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(8)
        self.rows: List[Tuple[QtWidgets.QWidget, str]] = []
        self._detail_labels: List[QtWidgets.QLabel] = []

    def add_item(self, title: str, detail: str = "", state: str = "todo") -> int:
        row = QtWidgets.QWidget()
        h = QtWidgets.QHBoxLayout(row)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(8)
        from .chips import StatusDot
        dot = StatusDot(state, 8)
        h.addWidget(dot, 0, QtCore.Qt.AlignTop)
        col = QtWidgets.QVBoxLayout()
        col.setSpacing(1)
        lbl = QtWidgets.QLabel(title)
        lbl.setProperty("role", "body")
        col.addWidget(lbl)
        desc = QtWidgets.QLabel(detail)
        desc.setProperty("role", "muted")
        desc.setWordWrap(True)
        desc.setVisible(bool(detail))
        col.addWidget(desc)
        h.addLayout(col, 1)
        self._layout.addWidget(row)
        self.rows.append((dot, state))
        self._detail_labels.append(desc)
        return len(self.rows) - 1

    def set_detail(self, index: int, detail: str) -> None:
        """更新某一步的说明文字（以前只更新状态点，说明一直停在初始值）。"""
        if 0 <= index < len(self._detail_labels):
            lbl = self._detail_labels[index]
            text = str(detail or "")
            if lbl.text() != text:
                lbl.setText(text)
            lbl.setVisible(bool(text))

    def set_state(self, index: int, state: str) -> None:
        if 0 <= index < len(self.rows):
            dot, _ = self.rows[index]
            dot.set_state(state)
            self.rows[index] = (dot, state)
