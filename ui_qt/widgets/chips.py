# -*- coding: utf-8 -*-
"""状态 chip / pill 与状态点。"""
from __future__ import annotations

from typing import Optional

from PySide6 import QtCore, QtGui, QtWidgets

from .. import theme


class Pill(QtWidgets.QLabel):
    VARIANTS = ("neutral", "accent", "success", "warn", "danger")

    def __init__(self, text: str = "", variant: str = "neutral",
                 parent: Optional[QtWidgets.QWidget] = None) -> None:
        super().__init__(text, parent)
        self.setObjectName("Pill")
        self.setProperty("variant", variant if variant in self.VARIANTS else "neutral")
        self.setAlignment(QtCore.Qt.AlignCenter)
        self.setSizePolicy(QtWidgets.QSizePolicy.Maximum, QtWidgets.QSizePolicy.Fixed)

    def set_variant(self, variant: str) -> None:
        self.setProperty("variant", variant if variant in self.VARIANTS else "neutral")
        theme.repolish(self)


class StatusDot(QtWidgets.QWidget):
    def __init__(self, state: str = "idle", size: int = 8,
                 parent: Optional[QtWidgets.QWidget] = None) -> None:
        super().__init__(parent)
        self._state = state
        self._size = int(size)
        self.setFixedSize(self._size + 4, self._size + 4)

    def set_state(self, state: str) -> None:
        self._state = state
        self.update()

    def paintEvent(self, _event) -> None:
        t = theme.active_tokens()
        color = {"ok": t["SUCCESS"], "success": t["SUCCESS"], "done": t["SUCCESS"],
                 "run": t["SUCCESS"], "now": t["ACCENT"], "accent": t["ACCENT"],
                 "warn": t["WARN"], "err": t["DANGER"], "error": t["DANGER"],
                 "danger": t["DANGER"], "idle": t["MUTED"], "todo": t["MUTED"],
                 "ready": t["MUTED"]}.get(self._state, t["MUTED"])
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.Antialiasing, True)
        p.setPen(QtCore.Qt.NoPen)
        p.setBrush(QtGui.QColor(color))
        s = self._size
        p.drawEllipse(QtCore.QRectF(2, 2, s, s))
        p.end()
