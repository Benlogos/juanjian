# -*- coding: utf-8 -*-
"""Qt 启动辅助 `ui_qt/app.py` 分支单测（覆盖率提升 / Batch 25）。

覆盖：错误日志落盘与失败吞吐、全局异常钩子（弹窗 / 环境变量静音 / 弹窗自身失败）、
DPI 策略设置及失败吞吐、应用标识（图标缺失 / setWindowIcon 失败）、
`create_application` 复用已有实例 + 异常钩子开关、单实例委托。
"""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

try:
    import PySide6  # noqa: F401
    from PySide6 import QtGui, QtWidgets
    HAS_QT = True
except Exception:  # pragma: no cover
    HAS_QT = False


@unittest.skipUnless(HAS_QT, "未安装 PySide6")
class UiAppStartupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from ui_qt import app as m
        cls.m = m
        cls.app = m.create_application([sys.argv[0]], enable_exception_hook=False)
        cls.tmp = tempfile.TemporaryDirectory()
        cls._old_home = os.environ.get("MINERU_HOME")
        os.environ["MINERU_HOME"] = cls.tmp.name

    @classmethod
    def tearDownClass(cls):
        if cls._old_home is None:
            os.environ.pop("MINERU_HOME", None)
        else:
            os.environ["MINERU_HOME"] = cls._old_home
        cls.tmp.cleanup()

    def test_error_log_path_and_append(self):
        m = self.m
        p = m._error_log_path()
        self.assertEqual(p, os.path.join(self.tmp.name, "logs", "gui_errors.log"))
        m.log_error("第一行错误")
        m.log_error("第二行错误")
        with open(p, encoding="utf-8") as fh:
            text = fh.read()
        self.assertIn("第一行错误", text)
        self.assertIn("第二行错误", text)
        self.assertIn("=====", text)
        # 目录不可建：吞掉异常不抛
        with mock.patch.object(m.os, "makedirs", side_effect=PermissionError("no")):
            m.log_error("不应抛出")

    def test_excepthook_dialog_env_and_failure(self):
        m = self.m
        old = os.environ.pop("JUANJIAN_QT_NO_DIALOG", None)
        try:
            with mock.patch.object(m, "log_error") as le, \
                    mock.patch.object(QtWidgets.QMessageBox, "critical") as crit:
                try:
                    raise ValueError("示例异常")
                except ValueError:
                    m._qt_excepthook(*sys.exc_info())
                le.assert_called_once()
                self.assertIn("ValueError", le.call_args[0][0])
                crit.assert_called_once()
                args = crit.call_args[0]
                self.assertIsNone(args[0])
                self.assertEqual(args[1], "界面操作出错")
                self.assertIn("ValueError: 示例异常", args[2])
                # 环境变量静音：只写日志，不弹窗
                crit.reset_mock()
                le.reset_mock()
                with mock.patch.dict(os.environ, {"JUANJIAN_QT_NO_DIALOG": "1"}):
                    try:
                        raise ValueError("静音")
                    except ValueError:
                        m._qt_excepthook(*sys.exc_info())
                le.assert_called_once()
                crit.assert_not_called()
                # 弹窗自身抛错也被吞
                with mock.patch.dict(os.environ, {"JUANJIAN_QT_NO_DIALOG": ""}), \
                        mock.patch.object(QtWidgets.QMessageBox, "critical",
                                          side_effect=RuntimeError("弹窗坏了")):
                    try:
                        raise RuntimeError("第二例")
                    except RuntimeError:
                        m._qt_excepthook(*sys.exc_info())
                le.assert_called()
                self.assertIn("RuntimeError", le.call_args[0][0])
        finally:
            if old is not None:
                os.environ["JUANJIAN_QT_NO_DIALOG"] = old

    def test_install_exception_hook_replaces_sys_hook(self):
        m = self.m
        prev = sys.excepthook
        try:
            m.install_exception_hook()
            self.assertIs(sys.excepthook, m._qt_excepthook)
        finally:
            sys.excepthook = prev

    def test_setup_high_dpi_and_failure_swallowed(self):
        m = self.m
        # 已有 QApplication 时真调 Qt 会打 "must be called before creating" 警告，打桩验路径
        with mock.patch.object(QtGui.QGuiApplication,
                               "setHighDpiScaleFactorRoundingPolicy") as hs:
            m.setup_high_dpi()
        hs.assert_called_once()
        with mock.patch.object(QtGui.QGuiApplication, "setHighDpiScaleFactorRoundingPolicy",
                               side_effect=RuntimeError("unsupported")):
            m.setup_high_dpi()  # 不抛

    def test_apply_app_identity_icon_branches(self):
        m = self.m
        real = QtWidgets.QApplication.instance()
        m.apply_app_identity(real)
        self.assertEqual(real.applicationName(), m.APP_NAME)
        self.assertEqual(real.organizationName(), m.ORG_NAME)
        # 图标不存在：跳过 setWindowIcon
        with mock.patch.object(m, "APP_ICON", os.path.join(self.tmp.name, "缺失.ico")):
            m.apply_app_identity(real)
        # setWindowIcon 抛错被吞
        with mock.patch.object(m, "APP_ICON", __file__), \
                mock.patch.object(real, "setWindowIcon", side_effect=RuntimeError("bad icon")):
            m.apply_app_identity(real)

    def test_create_application_reuse_and_hook_switch(self):
        m = self.m
        with mock.patch.object(m, "install_exception_hook") as ih:
            app = m.create_application([sys.argv[0]])
        self.assertIs(app, self.app)
        ih.assert_called_once()
        self.assertIsNotNone(getattr(app, "_theme_manager", None))

    def test_acquire_single_instance_delegates(self):
        m = self.m
        with mock.patch.object(m._single, "acquire", return_value=False) as acq:
            self.assertFalse(m.acquire_single_instance())
        acq.assert_called_once()
        with mock.patch.object(m._single, "acquire", return_value=True):
            self.assertTrue(m.acquire_single_instance())


if __name__ == "__main__":
    unittest.main()
