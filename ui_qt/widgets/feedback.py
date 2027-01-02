# -*- coding: utf-8 -*-
"""反馈组件：InfoBar / EmptyState / Toast / ModalDialog / Drawer / CommandPalette。"""
from __future__ import annotations

from typing import Any, Callable, Dict, Iterable, List, Optional

from PySide6 import QtCore, QtWidgets

from .. import icons, theme
from .buttons import AppButton


class InfoBar(QtWidgets.QFrame):
    def __init__(self, text: str = "", *, title: str = "", variant: str = "info",
                 parent: Optional[QtWidgets.QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("InfoBar")
        self._variant = variant
        self._theme_busy = False
        self.setProperty("variant", variant)
        row = QtWidgets.QHBoxLayout(self)
        row.setContentsMargins(10, 8, 10, 8)
        row.setSpacing(8)
        self._dot = QtWidgets.QLabel("i")
        self._dot.setAlignment(QtCore.Qt.AlignCenter)
        self._dot.setFixedSize(18, 18)
        self.refresh_theme()
        row.addWidget(self._dot, 0, QtCore.Qt.AlignTop)
        col = QtWidgets.QVBoxLayout()
        col.setSpacing(1)
        self._title = QtWidgets.QLabel(title)
        self._title.setProperty("role", "h3")
        self._title.setVisible(bool(title))
        self._text = QtWidgets.QLabel(text)
        self._text.setProperty("role", "secondary")
        self._text.setWordWrap(True)
        col.addWidget(self._title)
        col.addWidget(self._text)
        row.addLayout(col, 1)

    def refresh_theme(self) -> None:
        """圆点配色随主题刷新（文字用 ON_ACCENT：浅色白字 / 深色深字，都 ≥4.5:1）。"""
        t = theme.active_tokens()
        color = {"info": t["ACCENT"], "success": t["SUCCESS"], "warn": t["WARN"],
                 "danger": t["DANGER"]}.get(getattr(self, "_variant", "info"), t["ACCENT"])
        try:
            self._dot.setStyleSheet(
                "QLabel{background:%s;color:%s;border-radius:9px;font-size:11px;font-weight:700;}"
                % (color, t["ON_ACCENT"]))
        except (RuntimeError, AttributeError):  # 兜底：刷新/绘制失败不阻断响应
            pass

    def changeEvent(self, event) -> None:
        if (event.type() in (QtCore.QEvent.PaletteChange, QtCore.QEvent.StyleChange)
                and not getattr(self, "_theme_busy", False)):
            self._theme_busy = True
            try:
                self.refresh_theme()
            finally:
                self._theme_busy = False
        super().changeEvent(event)

    def set_text(self, text: str, title: Optional[str] = None) -> None:
        self._text.setText(text)
        if title is not None:
            self._title.setText(title)
            self._title.setVisible(bool(title))


class EmptyState(QtWidgets.QWidget):
    def __init__(self, title: str = "暂无内容", description: str = "",
                 icon_name: str = "file-text", parent: Optional[QtWidgets.QWidget] = None) -> None:
        super().__init__(parent)
        col = QtWidgets.QVBoxLayout(self)
        col.setAlignment(QtCore.Qt.AlignCenter)
        col.setSpacing(8)
        self._icon = QtWidgets.QLabel()
        self._icon.setAlignment(QtCore.Qt.AlignCenter)
        t = theme.active_tokens()
        self._icon.setPixmap(icons.pixmap(icon_name, t["MUTED"], 36, dpr=2.0))
        self._title = QtWidgets.QLabel(title)
        self._title.setProperty("role", "h3")
        self._title.setAlignment(QtCore.Qt.AlignCenter)
        self._desc = QtWidgets.QLabel(description)
        self._desc.setProperty("role", "muted")
        self._desc.setAlignment(QtCore.Qt.AlignCenter)
        self._desc.setWordWrap(True)
        col.addWidget(self._icon)
        col.addWidget(self._title)
        col.addWidget(self._desc)

    def _refresh_icon(self) -> None:
        try:
            self._icon.setPixmap(icons.pixmap("file-text", theme.active_tokens()["MUTED"], 36, dpr=2.0))
        except (RuntimeError, AttributeError):  # 兜底：刷新/绘制失败不阻断响应
            pass

    def changeEvent(self, event) -> None:
        if event.type() in (QtCore.QEvent.PaletteChange, QtCore.QEvent.StyleChange):
            self._refresh_icon()
        super().changeEvent(event)


class Toast(QtWidgets.QFrame):
    """浮在父窗口底部中间的轻提示；2 秒后自动隐藏。"""

    def __init__(self, parent: QtWidgets.QWidget, text: str, *,
                 variant: str = "info", ms: int = 2200) -> None:
        super().__init__(parent)
        self.setObjectName("Toast")
        self.setProperty("variant", variant)
        self.setAttribute(QtCore.Qt.WA_TransparentForMouseEvents, True)
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(14, 8, 14, 8)
        lab = QtWidgets.QLabel(text)
        lay.addWidget(lab)
        self.adjustSize()
        self._timer = QtCore.QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.close)
        self._timer.start(int(ms))

    @classmethod
    def show_message(cls, parent: QtWidgets.QWidget, text: str, *,
                     variant: str = "info", ms: int = 2200) -> "Toast":
        toast = cls(parent, text, variant=variant, ms=ms)
        toast.show()
        toast.raise_()
        x = max(0, (parent.width() - toast.width()) // 2)
        y = max(0, parent.height() - toast.height() - 28)
        toast.move(x, y)
        return toast


class ModalDialog(QtWidgets.QDialog):
    def __init__(self, parent: Optional[QtWidgets.QWidget] = None, *,
                 title: str = "", message: str = "", width: int = 440) -> None:
        super().__init__(parent)
        self.setObjectName("ModalDialog")
        self.setWindowTitle(title)
        self.setModal(True)
        self.setMinimumWidth(width)
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 16)
        root.setSpacing(10)
        self.title_label = QtWidgets.QLabel(title)
        self.title_label.setProperty("role", "h2")
        self.message_label = QtWidgets.QLabel(message)
        self.message_label.setProperty("role", "secondary")
        self.message_label.setWordWrap(True)
        root.addWidget(self.title_label)
        root.addWidget(self.message_label)
        self.body = QtWidgets.QVBoxLayout()
        self.body.setSpacing(8)
        root.addLayout(self.body)
        self.footer = QtWidgets.QHBoxLayout()
        self.footer.setSpacing(8)
        self.footer.addStretch(1)
        root.addLayout(self.footer)
        self.result_value: Any = None

    def add_action(self, text: str, *, variant: str = "default",
                   callback: Optional[Callable[[], None]] = None) -> AppButton:
        btn = AppButton(text, variant=variant, size="small")

        def _clicked(_=False) -> None:
            if callback:
                callback()
            self.accept()
        btn.clicked.connect(_clicked)
        self.footer.addWidget(btn)
        return btn

    @classmethod
    def confirm(cls, parent: Optional[QtWidgets.QWidget], title: str, message: str, *,
                ok_text: str = "确定", cancel_text: str = "取消", danger: bool = False) -> bool:
        dlg = cls(parent, title=title, message=message)
        dlg.add_action(cancel_text, variant="ghost", callback=lambda: setattr(dlg, "result_value", False))
        dlg.add_action(ok_text, variant="danger" if danger else "primary",
                       callback=lambda: setattr(dlg, "result_value", True))
        dlg.exec()
        return bool(dlg.result_value)


class Drawer(QtWidgets.QFrame):
    """右侧抽屉内容面板（定位/遮罩由使用方布局负责；本组件提供头/体/关闭）。"""

    closed = QtCore.Signal()

    def __init__(self, title: str = "", width: int = 360,
                 parent: Optional[QtWidgets.QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("Drawer")
        self.setFixedWidth(int(width))
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(10)
        head = QtWidgets.QHBoxLayout()
        self.title_label = QtWidgets.QLabel(title)
        self.title_label.setProperty("role", "h2")
        head.addWidget(self.title_label, 1)
        self.close_btn = QtWidgets.QPushButton("关闭")
        self.close_btn.setProperty("variant", "ghost")
        self.close_btn.setProperty("btnSize", "small")
        self.close_btn.clicked.connect(self._on_close)
        head.addWidget(self.close_btn)
        root.addLayout(head)
        self.body = QtWidgets.QVBoxLayout()
        self.body.setSpacing(8)
        root.addLayout(self.body, 1)

    def _on_close(self) -> None:
        self.closed.emit()
        self.hide()

    def add(self, widget: QtWidgets.QWidget) -> QtWidgets.QWidget:
        self.body.addWidget(widget)
        return widget


class CommandPalette(QtWidgets.QDialog):
    """Ctrl+K 命令面板：筛选 + ↑↓ + Enter 执行 + Esc 关闭。"""

    commandTriggered = QtCore.Signal(str, str)
    queryChanged = QtCore.Signal(str)

    def __init__(self, parent: Optional[QtWidgets.QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("CommandPalette")
        self.setWindowTitle("命令面板")
        self.setModal(True)
        self.setMinimumWidth(560)
        self._items: List[Dict[str, Any]] = []
        self._extra: List[Dict[str, Any]] = []
        self._filtered: List[Dict[str, Any]] = []
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 10)
        root.setSpacing(8)
        self.input = QtWidgets.QLineEdit()
        self.input.setPlaceholderText("输入命令、功能名或 2 字以上正文关键词…（Esc 关闭）")
        self.input.textChanged.connect(self._on_text_changed)
        self.input.installEventFilter(self)
        root.addWidget(self.input)
        self.list = QtWidgets.QListWidget()
        self.list.setMinimumHeight(260)
        self.list.itemActivated.connect(self._on_activated_item)
        root.addWidget(self.list)
        self.hint = QtWidgets.QLabel("↑↓ 选择 · Enter 执行 · Esc 关闭")
        self.hint.setProperty("role", "muted")
        root.addWidget(self.hint)

    def set_items(self, items: Iterable[Dict[str, Any]]) -> None:
        self._items = [dict(it) for it in items]
        self._filter("")

    def filter_items(self, text: str) -> List[Dict[str, Any]]:
        return self._filter(text)

    def set_extra_items(self, items: Iterable[Dict[str, Any]]) -> None:
        """动态结果（如正文搜索命中）：随当前输入追加在基础结果之后。"""
        self._extra = [dict(it) for it in items]
        row = self.list.currentRow()
        self._filter(self.input.text())
        if 0 <= row < self.list.count():
            self.list.setCurrentRow(row)

    def filtered_items(self) -> List[Dict[str, Any]]:
        return list(self._filtered)

    def _filter(self, text: str) -> List[Dict[str, Any]]:
        q = (text or "").strip().lower()
        self._filtered = [it for it in self._items
                          if not q or q in str(it.get("label", "")).lower()
                          or q in str(it.get("group", "")).lower()
                          or q in str(it.get("keywords", "")).lower()]
        if q and self._extra:
            self._filtered.extend(self._extra)
        self.list.clear()
        for it in self._filtered:
            group = it.get("group") or ""
            shortcut = it.get("shortcut") or ""
            text_disp = ("%s  ·  %s" % (group, it.get("label", ""))) if group else str(it.get("label", ""))
            if shortcut:
                text_disp += "    " + shortcut
            self.list.addItem(text_disp)
        if self._filtered:
            self.list.setCurrentRow(0)
        return list(self._filtered)

    def _on_text_changed(self, text: str) -> None:
        self.queryChanged.emit(text)
        self._filter(text)

    def _on_activated_item(self, item: QtWidgets.QListWidgetItem) -> None:
        row = self.list.row(item)
        if 0 <= row < len(self._filtered):
            self._run(self._filtered[row])

    def _run(self, it: Dict[str, Any]) -> None:
        self.commandTriggered.emit(str(it.get("group", "")), str(it.get("label", "")))
        cb = it.get("callback")
        if callable(cb):
            cb()
        self.accept()

    def eventFilter(self, obj, event) -> bool:
        if obj is self.input and event.type() == QtCore.QEvent.KeyPress:
            key = event.key()
            if key in (QtCore.Qt.Key_Down, QtCore.Qt.Key_Up):
                cnt = self.list.count()
                if cnt:
                    row = self.list.currentRow()
                    row = (row + 1) % cnt if key == QtCore.Qt.Key_Down else (row - 1) % cnt
                    self.list.setCurrentRow(row)
                return True
            if key in (QtCore.Qt.Key_Return, QtCore.Qt.Key_Enter):
                row = self.list.currentRow()
                if 0 <= row < len(self._filtered):
                    self._run(self._filtered[row])
                return True
            if key == QtCore.Qt.Key_Escape:
                self.reject()
                return True
        return super().eventFilter(obj, event)

    def exec(self) -> int:
        self._extra = []
        self.input.clear()
        self._filter("")
        self.input.setFocus()
        return super().exec()
