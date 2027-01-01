# -*- coding: utf-8 -*-
"""容器组件：Card / SectionHeader / Divider。"""
from __future__ import annotations

from typing import Optional

from PySide6 import QtWidgets


class Card(QtWidgets.QFrame):
    def __init__(self, title: str = "", description: str = "", *,
                 pad: int = 14, spacing: int = 10, flat: bool = False,
                 parent: Optional[QtWidgets.QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("Card")
        self.setProperty("flat", bool(flat))
        self._root = QtWidgets.QVBoxLayout(self)
        self._root.setContentsMargins(pad, pad, pad, pad)
        self._root.setSpacing(spacing)
        self._header = QtWidgets.QHBoxLayout()
        self._header.setSpacing(8)
        self._title = QtWidgets.QLabel(title)
        self._title.setProperty("role", "h2")
        self._desc = QtWidgets.QLabel(description)
        self._desc.setProperty("role", "muted")
        self._desc.setWordWrap(True)
        text_col = QtWidgets.QVBoxLayout()
        text_col.setSpacing(2)
        text_col.addWidget(self._title)
        text_col.addWidget(self._desc)
        self._header.addLayout(text_col, 1)
        self._actions = QtWidgets.QHBoxLayout()
        self._actions.setSpacing(6)
        self._header.addLayout(self._actions)
        self._root.addLayout(self._header)
        if not title and not description:
            self._title.hide()
            self._desc.hide()
        self.body = QtWidgets.QVBoxLayout()
        self.body.setSpacing(8)
        self._root.addLayout(self.body, 1)

    def add_action(self, widget: QtWidgets.QWidget) -> QtWidgets.QWidget:
        self._actions.addWidget(widget)
        return widget

    def add(self, widget: QtWidgets.QWidget, stretch: int = 0) -> QtWidgets.QWidget:
        self.body.addWidget(widget, stretch)
        return widget

    def set_title(self, text: str) -> None:
        self._title.setText(text)
        self._title.setVisible(bool(text))

    def set_description(self, text: str) -> None:
        self._desc.setText(text)
        self._desc.setVisible(bool(text))


class SectionHeader(QtWidgets.QWidget):
    def __init__(self, title: str, description: str = "",
                 parent: Optional[QtWidgets.QWidget] = None) -> None:
        super().__init__(parent)
        row = QtWidgets.QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(10)
        col = QtWidgets.QVBoxLayout()
        col.setSpacing(2)
        self.title = QtWidgets.QLabel(title)
        self.title.setProperty("role", "h2")
        self.description = QtWidgets.QLabel(description)
        self.description.setProperty("role", "muted")
        self.description.setWordWrap(True)
        col.addWidget(self.title)
        col.addWidget(self.description)
        row.addLayout(col, 1)
        self.actions = QtWidgets.QHBoxLayout()
        self.actions.setSpacing(6)
        row.addLayout(self.actions)
        if not description:
            self.description.hide()

    def add_action(self, widget: QtWidgets.QWidget) -> QtWidgets.QWidget:
        self.actions.addWidget(widget)
        return widget


class Divider(QtWidgets.QFrame):
    def __init__(self, parent: Optional[QtWidgets.QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("Divider")
        self.setFixedHeight(1)
        self.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Fixed)
