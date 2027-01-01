# -*- coding: utf-8 -*-
"""输入组件：Input / Select / ToggleSwitch / CheckBox。"""
from __future__ import annotations

from typing import Iterable, Optional

from PySide6 import QtCore, QtGui, QtWidgets

from .. import theme


class Input(QtWidgets.QLineEdit):
    def __init__(self, placeholder: str = "", text: str = "",
                 parent: Optional[QtWidgets.QWidget] = None) -> None:
        super().__init__(parent)
        self.setPlaceholderText(placeholder)
        if text:
            self.setText(text)
        self.setClearButtonEnabled(False)

    def set_invalid(self, flag: bool) -> None:
        self.setProperty("invalid", "true" if flag else "false")
        theme.repolish(self)


class Select(QtWidgets.QComboBox):
    def __init__(self, items: Optional[Iterable[str]] = None, *,
                 placeholder: str = "", parent: Optional[QtWidgets.QWidget] = None) -> None:
        super().__init__(parent)
        self.setCursor(QtCore.Qt.PointingHandCursor)
        if placeholder:
            self.addItem(placeholder)
        for item in items or []:
            self.addItem(item)

    def set_items(self, items: Iterable[str], keep_index: int = 0) -> None:
        self.clear()
        self.addItems(list(items))
        if 0 <= keep_index < self.count():
            self.setCurrentIndex(keep_index)


class ToggleSwitch(QtWidgets.QAbstractButton):
    """无图开关：自绘胶囊轨道 + 圆钮（跟随主题调色板）。"""

    def __init__(self, text: str = "", checked: bool = False,
                 parent: Optional[QtWidgets.QWidget] = None) -> None:
        super().__init__(parent)
        self.setCheckable(True)
        self.setChecked(checked)
        self.setText(text)
        self.setCursor(QtCore.Qt.PointingHandCursor)
        self.setFocusPolicy(QtCore.Qt.StrongFocus)
        self.setFixedSize(40, 22)
        if text:
            self.setFixedSize(40 + 8 + self.fontMetrics().horizontalAdvance(text), 22)

    def sizeHint(self) -> QtCore.QSize:
        base = 40
        if self.text():
            base += 8 + self.fontMetrics().horizontalAdvance(self.text())
        return QtCore.QSize(base, 22)

    def paintEvent(self, _event) -> None:
        t = theme.active_tokens()
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.Antialiasing, True)
        track = QtCore.QRectF(0, 1, 40, 20)
        radius = 10.0
        if self.isChecked():
            p.setPen(QtCore.Qt.NoPen)
            p.setBrush(QtGui.QColor(t["ACCENT"]))
            p.drawRoundedRect(track, radius, radius)
            knob = QtCore.QRectF(21, 3, 16, 16)
            p.setBrush(QtGui.QColor("#FFFFFF"))
            p.drawEllipse(knob)
        else:
            p.setPen(QtGui.QPen(QtGui.QColor(t["BORDER"]), 1))
            p.setBrush(QtGui.QColor(t["TRACK_BG"]))
            p.drawRoundedRect(track, radius, radius)
            knob = QtCore.QRectF(3, 3, 16, 16)
            p.setPen(QtCore.Qt.NoPen)
            p.setBrush(QtGui.QColor(t["CARD"]))
            p.drawEllipse(knob)
        if self.hasFocus():
            p.setPen(QtGui.QPen(QtGui.QColor(t["FOCUS_RING"]), 1.5))
            p.setBrush(QtCore.Qt.NoBrush)
            p.drawRoundedRect(track.adjusted(-1, -1, 1, 1), radius + 1, radius + 1)
        if self.text():
            p.setPen(QtGui.QColor(t["TEXT"]))
            f = self.font()
            f.setPixelSize(12)
            p.setFont(f)
            rect = QtCore.QRect(48, 0, self.width() - 48, self.height())
            p.drawText(rect, QtCore.Qt.AlignVCenter | QtCore.Qt.AlignLeft, self.text())
        p.end()

    def hitButton(self, pos: QtCore.QPoint) -> bool:
        return self.rect().contains(pos)


class CheckBox(QtWidgets.QCheckBox):
    def __init__(self, text: str = "", checked: bool = False,
                 parent: Optional[QtWidgets.QWidget] = None) -> None:
        super().__init__(text, parent)
        self.setChecked(checked)
        self.setCursor(QtCore.Qt.PointingHandCursor)
