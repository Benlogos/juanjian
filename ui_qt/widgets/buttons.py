# -*- coding: utf-8 -*-
"""按钮组件：AppButton（primary/default/soft/ghost/subtle/danger + 尺寸）。"""
from __future__ import annotations

from typing import Optional

from PySide6 import QtCore, QtWidgets

from .. import icons
from ..theme import repolish


class AppButton(QtWidgets.QPushButton):
    """统一风格按钮；动态属性 variant / size 对应主题 QSS。"""

    VARIANTS = ("default", "primary", "soft", "ghost", "subtle", "danger")
    SIZES = ("small", "medium", "large")

    def __init__(self, text: str = "", *, variant: str = "default",
                 size: str = "medium", icon_name: Optional[str] = None,
                 icon_color: Optional[str] = None, parent: Optional[QtWidgets.QWidget] = None) -> None:
        super().__init__(text, parent)
        self.setProperty("variant", variant if variant in self.VARIANTS else "default")
        # 动态属性名不能叫 size：QWidget 自带 size 属性（QSize），setProperty 会静默
        # 失败（返回 False），QSS ``[size="small"]`` 永远匹配不上。改用 btnSize。
        self.setProperty("btnSize", size if size in self.SIZES else "medium")
        self.setCursor(QtCore.Qt.PointingHandCursor)
        self.setFocusPolicy(QtCore.Qt.StrongFocus)
        if icon_name:
            color = icon_color or ("#FFFFFF" if self.property("variant") == "primary" else "#4F46E5")
            self.setIcon(icons.icon(icon_name, color, 14))

    def set_variant(self, variant: str) -> None:
        self.setProperty("variant", variant if variant in self.VARIANTS else "default")
        repolish(self)

    def set_size(self, size: str) -> None:
        self.setProperty("btnSize", size if size in self.SIZES else "medium")
        repolish(self)


class IconButton(QtWidgets.QToolButton):
    """纯图标小按钮（顶栏/抽屉/分页）。"""

    def __init__(self, icon_name: str, tooltip: str = "", *,
                 color: str = "#374151", size: int = 16,
                 parent: Optional[QtWidgets.QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("IconButton")
        self.setIcon(icons.icon(icon_name, color, size))
        self.setToolTip(tooltip)
        self.setCursor(QtCore.Qt.PointingHandCursor)
        self.setAutoRaise(True)
        self.setFixedSize(30, 30)
        self.setStyleSheet("QToolButton{border:none;border-radius:6px;background:transparent;}"
                           "QToolButton:hover{background:rgba(127,127,127,0.12);}")
