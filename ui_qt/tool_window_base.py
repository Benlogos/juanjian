# -*- coding: utf-8 -*-
"""三个工具窗（主体复核台 / OCR 校阅台 / 卷宗速查）的公共基类。

抽出来的都是三窗真正同构的部分（第二轮审查「同构三窗抽公共基类」）：
- 后台事件轮询定时器（100ms，基类守护 ``_destroyed`` 并在 ``_on_poll`` 派发）；
- 关闭/销毁生命周期（``_cleanup`` 统一置 ``_destroyed``、停定时器、关等待窗、
  恢复光标，子类只需实现 ``_on_cleanup``）；
- 状态栏文案 ``_set_status`` 与剪贴板 ``_set_clipboard``；
- 忙碌等待窗 ``BusyDialog`` 与 ``_set_busy``（等待窗只能由 ``_set_busy(False)``
  放行关闭；子类用 ``_on_busy_changed`` / ``_busy_controls`` 接自己的控件）；
- 主题切换回调（``changeEvent`` 统一触发 ``_on_theme_changed``，防重入）。

业务逻辑（复核/校阅/速查各自的模型、快捷键、关闭前确认）仍留在各窗，不强行合并。
"""
from __future__ import annotations

import time
from typing import Optional

from PySide6 import QtCore, QtWidgets


class BusyDialog(QtWidgets.QDialog):
    """无精确百分比时的等待窗：动态进度条 + 已用时间（不伪造进度）。"""

    def __init__(self, parent: Optional[QtWidgets.QWidget], message: str) -> None:
        super().__init__(parent)
        self.setObjectName("ModalDialog")
        self.setWindowTitle("后台处理中")
        self.setModal(False)
        self.setWindowModality(QtCore.Qt.WindowModality.WindowModal)
        self.setFixedWidth(400)
        self.started = time.monotonic()
        self.closed = False
        self._allow_close = False
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 16)
        lay.setSpacing(10)
        self.message_label = QtWidgets.QLabel(message)
        self.message_label.setProperty("role", "h3")
        self.message_label.setWordWrap(True)
        lay.addWidget(self.message_label)
        self.bar = QtWidgets.QProgressBar()
        self.bar.setRange(0, 0)  # 不确定模式
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(10)
        lay.addWidget(self.bar)
        self.elapsed_label = QtWidgets.QLabel("")
        self.elapsed_label.setProperty("role", "muted")
        lay.addWidget(self.elapsed_label)
        hint = QtWidgets.QLabel("后台线程正在工作；完成后此窗口会自动关闭。")
        hint.setProperty("role", "muted")
        hint.setWordWrap(True)
        lay.addWidget(hint)
        self._timer = QtCore.QTimer(self)
        self._timer.setInterval(100)
        self._timer.timeout.connect(self._tick)
        self._timer.start()
        self._tick()

    def update_message(self, message: str) -> None:
        self.message_label.setText(str(message or ""))

    def _tick(self) -> None:
        if self.closed:
            return
        elapsed = time.monotonic() - self.started
        self.elapsed_label.setText("已等待 %.1f 秒 · 不是界面死机" % elapsed)

    def allow_close(self) -> None:
        """只有创建方（_set_busy(False)）能关掉等待窗；用户点 X / Esc 不再假关。"""
        self._allow_close = True

    def reject(self) -> None:
        if not self._allow_close:
            return
        super().reject()

    def closeEvent(self, event) -> None:
        if not self._allow_close:
            # 关掉等待窗会让 busy 仍为 True 而主窗恢复可交互（P1-9 探针），一律拦住
            event.ignore()
            return
        self.closed = True
        try:
            self._timer.stop()
        except (RuntimeError, AttributeError):  # 兜底：关闭时停轮询定时器失败不影响关闭
            pass
        super().closeEvent(event)


def get_clipboard() -> Optional[QtWidgets.QClipboard]:
    """取系统剪贴板并缓存包装对象（临时包装被 GC 后 Windows 上剪贴板内容会被清掉）。"""
    app = QtWidgets.QApplication.instance()
    if app is None:
        return None
    clip = getattr(app, "_jj_clipboard", None)
    if clip is None:
        try:
            clip = app.clipboard()
            app._jj_clipboard = clip  # type: ignore[attr-defined]
        except (RuntimeError, AttributeError):  # 兜底：取系统剪贴板失败 → 当作不可用
            return None
    return clip


class ToolWindowBase(QtWidgets.QMainWindow):
    """三工具窗公共基类（轮询 / 生命周期 / 状态栏 / 剪贴板 / 忙碌窗 / 主题回调）。"""

    POLL_INTERVAL_MS = 100

    def __init__(self, parent: Optional[QtWidgets.QWidget] = None) -> None:
        super().__init__(parent)
        self.busy = False
        self.wait_dialog: Optional[BusyDialog] = None
        self._busy_controls: list = []
        self._destroyed = False
        self._allow_close = False
        self._poll_timer: Optional[QtCore.QTimer] = None
        self._theme_refreshing = False

    # ------------------------------------------------------------ 轮询
    def _start_poll(self, interval_ms: Optional[int] = None) -> QtCore.QTimer:
        timer = QtCore.QTimer(self)
        timer.setInterval(int(interval_ms or self.POLL_INTERVAL_MS))
        timer.timeout.connect(self._poll_events)
        timer.start()
        self._poll_timer = timer
        return timer

    def _stop_poll(self) -> None:
        timer = getattr(self, "_poll_timer", None)
        if timer is not None:
            try:
                timer.stop()
            except (RuntimeError, AttributeError):  # 兜底：销毁时停轮询定时器失败不影响退出
                pass

    def _poll_events(self) -> None:
        if getattr(self, "_destroyed", False):
            return
        try:
            self._on_poll()
        except (RuntimeError, AttributeError):  # 兜底：轮询回调异常不打断事件循环
            pass

    def _on_poll(self) -> None:
        """子类重写：消费自己的后台事件队列（定时器每 100ms 调用）。"""

    # ------------------------------------------------------------ 生命周期
    def _cleanup(self) -> None:
        if getattr(self, "_destroyed", False):
            return
        self._destroyed = True
        self._stop_poll()
        dlg = getattr(self, "wait_dialog", None)
        if dlg is not None:
            try:
                dlg.allow_close()
                dlg.close()
            except (RuntimeError, AttributeError):  # 兜底：关闭等待对话框失败（即将销毁）
                pass
            self.wait_dialog = None
        try:
            self.setCursor(QtCore.Qt.ArrowCursor)
        except (RuntimeError, AttributeError):  # 兜底：恢复鼠标指针失败
            pass
        self._on_cleanup()

    def _on_cleanup(self) -> None:
        """子类重写：释放自己的线程/连接/对话框（基类已置 _destroyed 并停轮询）。"""

    # ------------------------------------------------------------ 状态 / 剪贴板
    def _set_status(self, text: str) -> None:
        label = getattr(self, "status_label", None)
        if label is not None:
            try:
                label.setText(str(text or ""))
            except (RuntimeError, AttributeError):  # 兜底：更新状态栏文字失败（控件可能已销毁）
                pass

    def _clipboard_instance(self) -> Optional[QtWidgets.QClipboard]:
        return get_clipboard()

    def _set_clipboard(self, text: str, note: str = "") -> None:
        try:
            clip = self._clipboard_instance()
            if clip is None:
                return
            clip.setText(str(text or ""))
        except (RuntimeError, AttributeError):  # 兜底：写系统剪贴板失败
            return
        if note:
            self._set_status(note)

    # ------------------------------------------------------------ 忙碌等待窗
    def _apply_busy_controls(self, busy: bool) -> None:
        for control in getattr(self, "_busy_controls", []) or []:
            try:
                control.setEnabled(not busy)
            except (RuntimeError, AttributeError):  # 兜底：切换忙碌态控件 enabled 失败（控件已销毁）
                pass
        table = getattr(self, "table", None)
        if table is not None:
            try:
                table.setEnabled(not busy)
            except (RuntimeError, AttributeError):  # 兜底：切换表格 enabled 失败（控件已销毁）
                pass

    def _on_busy_changed(self, busy: bool) -> None:
        """子类重写：忙碌状态变化后刷新自己的按钮/菜单可用性。"""

    def _set_busy(self, value: bool, message: str = "") -> None:
        self.busy = bool(value)
        self._apply_busy_controls(self.busy)
        if message:
            self._set_status(message)
        if self.busy:
            if self.wait_dialog is None:
                self.wait_dialog = BusyDialog(self, message or "后台正在处理，请稍候……")
            elif message:
                self.wait_dialog.update_message(message)
            if not self.wait_dialog.isVisible():
                self.wait_dialog.show()
                self.wait_dialog.raise_()
        elif self.wait_dialog is not None:
            try:
                self.wait_dialog.allow_close()
                self.wait_dialog.close()
            except (RuntimeError, AttributeError):  # 兜底：关闭忙碌等待对话框失败（即将销毁）
                pass
            self.wait_dialog = None
        try:
            self.setCursor(QtCore.Qt.WaitCursor if self.busy else QtCore.Qt.ArrowCursor)
        except (RuntimeError, AttributeError):  # 兜底：设置忙碌鼠标指针失败
            pass
        self._on_busy_changed(self.busy)

    # ------------------------------------------------------------ 主题
    def _on_theme_changed(self) -> None:
        """子类重写：主题切换后刷新内联样式/自绘控件。"""

    def changeEvent(self, event) -> None:
        if (event.type() in (QtCore.QEvent.PaletteChange, QtCore.QEvent.StyleChange)
                and not getattr(self, "_theme_refreshing", False)):
            self._theme_refreshing = True
            try:
                self._on_theme_changed()
            except (RuntimeError, AttributeError):  # 兜底：主题刷新回调失败不向外冒
                pass
            finally:
                self._theme_refreshing = False
        super().changeEvent(event)
