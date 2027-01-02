# -*- coding: utf-8 -*-
"""三工具窗公共基类（ToolWindowBase）：轮询/生命周期/状态/剪贴板/忙碌窗/主题回调。"""
from __future__ import annotations

import os
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

try:
    import PySide6  # noqa: F401
    from PySide6 import QtCore, QtWidgets
    HAS_QT = True
except Exception:
    HAS_QT = False


@unittest.skipUnless(HAS_QT, "未安装 PySide6")
class ToolWindowBaseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from ui_qt import app as qt_app
        cls.app = qt_app.create_application([sys.argv[0]], enable_exception_hook=False)

    def _dummy(self):
        from ui_qt.tool_window_base import ToolWindowBase

        class _Dummy(ToolWindowBase):
            def __init__(self):
                super().__init__()
                self.polls = []
                self.cleaned = 0
                self.themes = 0
                self.status_label = QtWidgets.QLabel("")
                self.table = QtWidgets.QWidget()
                self.clip = mock.Mock()
                self.table_was_enabled = None

            def _on_poll(self):
                self.polls.append(1)

            def _on_cleanup(self):
                self.cleaned += 1

            def _on_theme_changed(self):
                self.themes += 1

            def _clipboard_instance(self):
                return self.clip

        w = _Dummy()
        w.setAttribute(QtCore.Qt.WA_DontShowOnScreen, True)
        return w

    def test_poll_timer_guard_and_cleanup_once(self):
        w = self._dummy()
        timer = w._start_poll()
        self.assertIs(w._poll_timer, timer)
        self.assertTrue(timer.isActive())
        self.assertEqual(timer.interval(), 100)
        w._poll_events()
        w._poll_events()
        self.assertEqual(len(w.polls), 2)
        w._cleanup()
        self.assertTrue(w._destroyed)
        self.assertFalse(timer.isActive())
        self.assertEqual(w.cleaned, 1)
        w._poll_events()
        self.assertEqual(len(w.polls), 2, "销毁后轮询回调应为空操作")
        w._cleanup()
        self.assertEqual(w.cleaned, 1, "重复清理不重复执行")
        w.deleteLater()

    def test_status_and_clipboard_helpers(self):
        w = self._dummy()
        w._set_status("就绪")
        self.assertEqual(w.status_label.text(), "就绪")
        w._set_clipboard("摘录正文", "已复制 4 字")
        w.clip.setText.assert_called_once_with("摘录正文")
        self.assertEqual(w.status_label.text(), "已复制 4 字")
        w._cleanup()
        w.deleteLater()

    def test_busy_dialog_lifecycle_and_controls(self):
        from ui_qt.tool_window_base import BusyDialog
        w = self._dummy()
        btn = QtWidgets.QPushButton("导出")
        w._busy_controls = [btn]
        w._set_busy(True, "正在导出……")
        self.assertTrue(w.busy)
        self.assertIsInstance(w.wait_dialog, BusyDialog)
        self.assertFalse(btn.isEnabled())
        self.assertFalse(w.table.isEnabled())
        self.assertEqual(w.status_label.text(), "正在导出……")
        dlg = w.wait_dialog
        dlg.reject()
        self.assertFalse(dlg.closed, "等待窗只能由 _set_busy(False) 放行关闭")
        self.assertTrue(w.busy)
        w._set_busy(False)
        self.assertFalse(w.busy)
        self.assertIsNone(w.wait_dialog)
        self.assertTrue(dlg.closed)
        self.assertTrue(btn.isEnabled())
        self.assertTrue(w.table.isEnabled())
        w._cleanup()
        w.deleteLater()

    def test_theme_change_event_calls_hook(self):
        w = self._dummy()
        ev = QtCore.QEvent(QtCore.QEvent.StyleChange)
        w.changeEvent(ev)
        self.assertEqual(w.themes, 1)
        w._cleanup()
        w.deleteLater()

    def test_three_tool_windows_share_base_methods(self):
        from ui_qt.entity_review import EntityReviewWindow
        from ui_qt.ocr_review import OcrReviewWindow
        from ui_qt.quickfind import QuickFindWindow
        from ui_qt.tool_window_base import ToolWindowBase
        for cls in (EntityReviewWindow, OcrReviewWindow, QuickFindWindow):
            self.assertTrue(issubclass(cls, ToolWindowBase), cls.__name__)
            for name in ("_poll_events", "_cleanup", "_start_poll", "_set_status",
                         "_set_clipboard", "_set_busy"):
                self.assertIs(getattr(cls, name), getattr(ToolWindowBase, name),
                              "%s.%s 应复用基类实现" % (cls.__name__, name))
        self.assertIn("_on_poll", OcrReviewWindow.__dict__)
        self.assertIn("_on_poll", EntityReviewWindow.__dict__)
        # QuickFindWindow 的方法拆到了四个混入类（P2 ② Batch 20）：_on_poll 在壳层混入上
        from ui_qt.quickfind_window_shell import QuickFindWindowShellMixin
        self.assertIn("_on_poll", QuickFindWindowShellMixin.__dict__)
        self.assertIs(QuickFindWindow._on_poll, QuickFindWindowShellMixin._on_poll)


    def test_busydialog_message_tick_and_close_paths(self):
        from ui_qt.tool_window_base import BusyDialog
        dlg = BusyDialog(None, "处理中")
        dlg.update_message("新文案")
        self.assertEqual(dlg.message_label.text(), "新文案")
        dlg.update_message(None)
        self.assertEqual(dlg.message_label.text(), "")
        dlg._tick()
        self.assertIn("已等待", dlg.elapsed_label.text())
        # 未放行：close 被忽略（不置 closed）
        dlg.close()
        self.assertFalse(dlg.closed)
        # 放行后关闭：计时器停止，_tick 变空操作
        dlg.allow_close()
        dlg.close()
        self.assertTrue(dlg.closed)
        text = dlg.elapsed_label.text()
        dlg._tick()
        self.assertEqual(dlg.elapsed_label.text(), text)
        dlg.deleteLater()

    def test_busydialog_close_survives_timer_stop_failure(self):
        from ui_qt.tool_window_base import BusyDialog
        dlg = BusyDialog(None, "处理中")
        dlg._timer = mock.Mock()
        dlg._timer.stop.side_effect = RuntimeError("timer dead")
        dlg.allow_close()
        dlg.close()
        self.assertTrue(dlg.closed)
        dlg.deleteLater()

    def test_get_clipboard_cached_and_unavailable(self):
        from ui_qt import tool_window_base as twb
        app = QtWidgets.QApplication.instance()
        if hasattr(app, "_jj_clipboard"):
            delattr(app, "_jj_clipboard")
        try:
            clip = twb.get_clipboard()
            self.assertIsNotNone(clip)
            self.assertIs(twb.get_clipboard(), clip)
            self.assertIs(getattr(app, "_jj_clipboard", None), clip)
        finally:
            if hasattr(app, "_jj_clipboard"):
                delattr(app, "_jj_clipboard")
        with mock.patch.object(twb.QtWidgets.QApplication, "instance", return_value=None):
            self.assertIsNone(twb.get_clipboard())
        fake = mock.Mock()
        fake._jj_clipboard = None
        fake.clipboard.side_effect = RuntimeError("no clipboard")
        with mock.patch.object(twb.QtWidgets.QApplication, "instance", return_value=fake):
            self.assertIsNone(twb.get_clipboard())

    def test_poll_cleanup_status_and_clipboard_edge_paths(self):
        w = self._dummy()
        # _clipboard_instance：基类默认实现走系统剪贴板
        from ui_qt.tool_window_base import ToolWindowBase
        self.assertIsNotNone(ToolWindowBase._clipboard_instance(w))
        # _stop_poll 吞掉 timer.stop 异常
        w._poll_timer = mock.Mock()
        w._poll_timer.stop.side_effect = RuntimeError("x")
        w._stop_poll()
        # _poll_events 吞掉 _on_poll 异常
        w._on_poll = mock.Mock(side_effect=RuntimeError("poll boom"))
        w._poll_events()
        w._on_poll.assert_called_once()
        # _set_status：状态标签抛错被吞；标签缺失也安全
        bad_label = mock.Mock()
        bad_label.setText.side_effect = RuntimeError("label gone")
        w.status_label = bad_label
        w._set_status("忽略我")
        w.status_label = None
        w._set_status("没有标签也不抛")
        # _set_clipboard：无剪贴板 / 写剪贴板抛错 / 无 note
        w._set_status = mock.Mock()
        w.clip = None
        w._set_clipboard("正文", "提示")
        w._set_status.assert_not_called()
        w.clip = mock.Mock()
        w.clip.setText.side_effect = RuntimeError("clipboard locked")
        w._set_clipboard("正文", "提示")
        w._set_status.assert_not_called()
        w.clip = mock.Mock()
        w._set_clipboard("只有正文")
        w.clip.setText.assert_called_once_with("只有正文")
        w._set_status.assert_not_called()
        w._cleanup()
        w.deleteLater()

    def test_busy_control_errors_and_repeat_busy(self):
        w = self._dummy()
        # 控制件/表格没有 setEnabled：逐个吞掉
        w._busy_controls = [object()]
        w.table = object()
        w._apply_busy_controls(True)
        w._busy_controls = []
        w.table = QtWidgets.QWidget()
        # 重复进入忙碌：更新等待窗文案
        w._set_busy(True, "第一次")
        dlg = w.wait_dialog
        self.assertIsNotNone(dlg)
        w._set_busy(True, "第二次")
        self.assertIs(w.wait_dialog, dlg)
        self.assertEqual(dlg.message_label.text(), "第二次")
        # setCursor 抛错被吞
        with mock.patch.object(w, "setCursor", side_effect=RuntimeError("cursor")):
            w._set_busy(False)
        self.assertIsNone(w.wait_dialog)
        self.assertFalse(w.busy)
        dlg.deleteLater()
        # 退出忙碌时关闭等待窗抛错被吞
        w._set_busy(True, "再忙一次")
        dlg2 = w.wait_dialog
        dlg2.close = mock.Mock(side_effect=RuntimeError("close boom"))
        w._set_busy(False)
        self.assertIsNone(w.wait_dialog)
        # close 被打桩后等待窗的计时器还在跑：停掉并定向回收，避免进程退出时原生崩溃
        dlg2._timer.stop()
        dlg2.deleteLater()
        QtCore.QCoreApplication.sendPostedEvents(dlg2, QtCore.QEvent.DeferredDelete)
        w._cleanup()
        w.deleteLater()
        self.app.processEvents()

    def test_cleanup_closes_wait_dialog_and_swallows_errors(self):
        w = self._dummy()
        w._set_busy(True, "忙")
        dlg = w.wait_dialog
        w._cleanup()
        self.assertTrue(dlg.closed)
        self.assertIsNone(w.wait_dialog)
        self.assertEqual(w.cleaned, 1)
        w.deleteLater()
        # 异常：dlg.allow_close 抛错被吞，等待窗仍置空
        w2 = self._dummy()
        bad = mock.Mock()
        bad.allow_close.side_effect = RuntimeError("dlg gone")
        w2.wait_dialog = bad
        with mock.patch.object(w2, "setCursor", side_effect=RuntimeError("cursor")):
            w2._cleanup()
        self.assertIsNone(w2.wait_dialog)
        self.assertEqual(w2.cleaned, 1)
        w2.deleteLater()

    def test_theme_hook_exception_swallowed(self):
        w = self._dummy()
        w._on_theme_changed = mock.Mock(side_effect=RuntimeError("theme boom"))
        w.changeEvent(QtCore.QEvent(QtCore.QEvent.StyleChange))
        w._on_theme_changed.assert_called_once()
        self.assertFalse(w._theme_refreshing)
        w._cleanup()
        w.deleteLater()


if __name__ == "__main__":
    unittest.main()
