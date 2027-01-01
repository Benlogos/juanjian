# -*- coding: utf-8 -*-
"""数据表格：QTableView + 轻量 TableModel + 空态绘制。"""
from __future__ import annotations

from typing import Any, Iterable, List, Optional, Sequence

from PySide6 import QtCore, QtGui, QtWidgets

from .. import theme


class TableModel(QtCore.QAbstractTableModel):
    def __init__(self, columns: Optional[Sequence[str]] = None,
                 rows: Optional[Iterable[Sequence[Any]]] = None,
                 parent: Optional[QtCore.QObject] = None) -> None:
        super().__init__(parent)
        self._columns: List[str] = list(columns or [])
        self._rows: List[List[Any]] = [list(r) for r in (rows or [])]

    def rowCount(self, parent: Optional[QtCore.QModelIndex] = None) -> int:
        return 0 if (parent is not None and parent.isValid()) else len(self._rows)

    def columnCount(self, parent: Optional[QtCore.QModelIndex] = None) -> int:
        return 0 if (parent is not None and parent.isValid()) else len(self._columns)

    def headerData(self, section: int, orientation: QtCore.Qt.Orientation,
                   role: int = QtCore.Qt.DisplayRole) -> Any:
        if role == QtCore.Qt.DisplayRole and orientation == QtCore.Qt.Horizontal:
            if 0 <= section < len(self._columns):
                return self._columns[section]
        return None

    def data(self, index: QtCore.QModelIndex, role: int = QtCore.Qt.DisplayRole) -> Any:
        if not index.isValid():
            return None
        row, col = index.row(), index.column()
        if row < 0 or row >= len(self._rows) or col < 0:
            return None
        cells = self._rows[row]
        val = cells[col] if col < len(cells) else ""
        if role == QtCore.Qt.DisplayRole:
            if isinstance(val, (tuple, list)) and val:
                return str(val[0])
            return "" if val is None else str(val)
        if role == QtCore.Qt.TextAlignmentRole:
            return int(QtCore.Qt.AlignVCenter | QtCore.Qt.AlignLeft)
        if role == QtCore.Qt.ForegroundRole and isinstance(val, (tuple, list)) and len(val) > 1:
            t = theme.active_tokens()
            c = {"muted": t["MUTED"], "accent": t["ACCENT"], "success": t["SUCCESS"],
                 "warn": t["WARN"], "danger": t["DANGER"]}.get(str(val[1]))
            if c:
                return QtGui.QColor(c)
        return None

    def set_columns(self, columns: Sequence[str]) -> None:
        self.beginResetModel()
        self._columns = list(columns)
        self.endResetModel()

    def set_rows(self, rows: Iterable[Sequence[Any]]) -> None:
        self.beginResetModel()
        self._rows = [list(r) for r in rows]
        self.endResetModel()

    def row(self, row: int) -> List[Any]:
        return list(self._rows[row]) if 0 <= row < len(self._rows) else []


class DataTable(QtWidgets.QTableView):
    def __init__(self, columns: Optional[Sequence[str]] = None,
                 rows: Optional[Iterable[Sequence[Any]]] = None,
                 empty_text: str = "暂无数据",
                 parent: Optional[QtWidgets.QWidget] = None) -> None:
        super().__init__(parent)
        self._model = TableModel(columns, rows, self)
        self._empty_text = empty_text
        self.setModel(self._model)
        self.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.setSelectionMode(QtWidgets.QAbstractItemView.SingleSelection)
        self.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.setShowGrid(False)
        self.setAlternatingRowColors(False)
        self.verticalHeader().setVisible(False)
        self.verticalHeader().setDefaultSectionSize(34)
        self.horizontalHeader().setHighlightSections(False)
        self.horizontalHeader().setStretchLastSection(True)
        self.horizontalHeader().setSectionResizeMode(QtWidgets.QHeaderView.Stretch)
        self.setFocusPolicy(QtCore.Qt.StrongFocus)

    def set_columns(self, columns: Sequence[str]) -> None:
        self._model.set_columns(columns)

    def set_rows(self, rows: Iterable[Sequence[Any]]) -> None:
        self._model.set_rows(rows)
        self.viewport().update()

    def row_count(self) -> int:
        return self._model.rowCount()

    def set_multi_select(self, enabled: bool = True) -> None:
        self.setSelectionMode(
            QtWidgets.QAbstractItemView.ExtendedSelection if enabled
            else QtWidgets.QAbstractItemView.SingleSelection)

    def selected_row(self) -> int:
        rows = self.selectionModel().selectedRows()
        return rows[0].row() if rows else -1

    def selected_rows(self) -> List[int]:
        rows = sorted(idx.row() for idx in self.selectionModel().selectedRows())
        return [r for r in rows if 0 <= r < self._model.rowCount()]

    def select_row(self, row: int) -> None:
        if 0 <= row < self._model.rowCount():
            self.selectRow(row)

    def set_empty_text(self, text: str) -> None:
        self._empty_text = text
        self.viewport().update()

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        if self._model.rowCount() == 0 and self._empty_text:
            p = QtGui.QPainter(self.viewport())
            p.setPen(QtGui.QColor(theme.active_tokens()["MUTED"]))
            f = self.font()
            f.setPixelSize(12)
            p.setFont(f)
            p.drawText(self.viewport().rect(), QtCore.Qt.AlignCenter, self._empty_text)
            p.end()
