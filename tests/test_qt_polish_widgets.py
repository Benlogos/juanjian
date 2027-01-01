# -*- coding: utf-8 -*-
"""第二轮审查 Qt P2 补丁批：hover 对比度、主题跟随、键盘可达、StepList 说明刷新。"""
from __future__ import annotations

import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

try:
    import PySide6  # noqa: F401
    from PySide6 import QtCore, QtGui, QtWidgets, QtTest
    HAS_QT = True
except Exception:
    HAS_QT = False


@unittest.skipUnless(HAS_QT, "未安装 PySide6")
class QtPolishWidgetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from ui_qt import app as qt_app
        cls.app = qt_app.create_application([sys.argv[0]], enable_exception_hook=False)

    def tearDown(self):
        mgr = getattr(QtWidgets.QApplication.instance(), "_theme_manager", None)
        if mgr is not None:
            try:
                mgr.apply("light", save=False)
            except Exception:
                pass
        self.app.processEvents()

    def _mgr(self):
        mgr = getattr(QtWidgets.QApplication.instance(), "_theme_manager", None)
        if mgr is None:
            from ui_qt import theme
            mgr = theme.ThemeManager(QtWidgets.QApplication.instance(), initial="light")
        return mgr

    def test_hover_and_dot_tokens_contrast_aa(self):
        from ui_qt import theme
        for name in ("light", "dark"):
            t = theme.tokens(name)
            pairs = [("ACCENT_SOFT_HOVER_FG", "ACCENT_SOFT_HOVER"), ("DANGER_ON", "DANGER")]
            for color_key in ("ACCENT", "SUCCESS", "WARN", "DANGER"):
                pairs.append(("ON_ACCENT", color_key))
            for fg, bg in pairs:
                ratio = theme.contrast_ratio(t[fg], t[bg])
                self.assertGreaterEqual(
                    ratio, 4.5, "%s %s on %s = %.2f" % (name, fg, bg, ratio))
            qss = theme.build_qss(name)
            self.assertIn(
                'QPushButton[variant="soft"]:hover { background: %s; color: %s; }'
                % (t["ACCENT_SOFT_HOVER"], t["ACCENT_SOFT_HOVER_FG"]), qss)
            self.assertIn(
                'QPushButton[variant="danger"]:hover { background: %s; color: %s; }'
                % (t["DANGER"], t["DANGER_ON"]), qss)

    def test_sidebar_logo_and_infobar_dot_follow_theme(self):
        from ui_qt import theme
        from ui_qt.widgets import InfoBar
        from ui_qt.widgets.chrome import Sidebar
        mgr = self._mgr()
        mgr.apply("light", save=False)
        self.app.processEvents()
        sidebar = Sidebar()
        bar = InfoBar("映射表包含原文", variant="danger")
        # 侧栏品牌标 = 真应用图标（juanjian.ico 位图），不再是强调色文字块
        self.assertTrue(sidebar._logo_pixmap)
        self.assertFalse(sidebar._logo.pixmap().isNull())
        self.assertEqual(sidebar._logo.styleSheet(), "")
        self.assertIn(theme.LIGHT["ON_ACCENT"], bar._dot.styleSheet())
        mgr.apply("dark", save=False)
        self.app.processEvents()
        self.assertFalse(sidebar._logo.pixmap().isNull(), "切主题后品牌图标仍在")
        self.assertIn(theme.DARK["ON_ACCENT"], bar._dot.styleSheet())
        self.assertNotIn("#FFFFFF", bar._dot.styleSheet(),
                         "深色主题 danger 圆点不能再用白字（对比度不足）")
        # 图标文件缺失时退回文字占位：刷新主题时仍随 token 着色
        sidebar._logo_pixmap = False
        sidebar._logo.setText("卷")
        mgr.apply("light", save=False)
        bar.refresh_theme()
        sidebar.refresh_theme()
        self.assertIn(theme.LIGHT["ON_ACCENT"], bar._dot.styleSheet())
        self.assertIn(theme.LIGHT["ACCENT"], sidebar._logo.styleSheet())
        bar.deleteLater()
        sidebar.deleteLater()

    def test_stage_pipeline_keyboard_and_accessible(self):
        from ui_qt.widgets import StagePipeline
        pipe = StagePipeline(steps=["导入", "解析", "校阅", "脱敏"],
                             states=["done", "now", "todo", "todo"])
        self.assertEqual(pipe.focusPolicy(), QtCore.Qt.StrongFocus)
        self.assertTrue(pipe.accessibleName())
        self.assertIn("导入", pipe.accessibleDescription())
        pipe.setAttribute(QtCore.Qt.WA_DontShowOnScreen, True)
        pipe.resize(640, 44)
        pipe.show()
        pipe.setFocus()
        self.app.processEvents()
        got = []
        pipe.stepClicked.connect(got.append)
        QtTest.QTest.keyClick(pipe, QtCore.Qt.Key_Right)
        QtTest.QTest.keyClick(pipe, QtCore.Qt.Key_Right)
        self.assertEqual(pipe._focus_idx, 2)
        QtTest.QTest.keyClick(pipe, QtCore.Qt.Key_Return)
        self.assertEqual(got, [2])
        self.assertIn("第 3 阶段", pipe.accessibleDescription())
        QtTest.QTest.keyClick(pipe, QtCore.Qt.Key_Home)
        self.assertEqual(pipe._focus_idx, 0)
        QtTest.QTest.keyClick(pipe, QtCore.Qt.Key_End)
        self.assertEqual(pipe._focus_idx, 3)
        QtTest.QTest.keyClick(pipe, QtCore.Qt.Key_Space)
        self.assertEqual(got[-1], 3)
        pipe.grab()               # 聚焦态绘制不抛
        pipe.close()
        pipe.deleteLater()

    def test_step_list_detail_updates(self):
        from ui_qt.widgets import StepList
        sl = StepList()
        idx = sl.add_item("导入", "旧说明", "todo")
        self.assertEqual(sl._detail_labels[idx].text(), "旧说明")
        sl.set_detail(idx, "新说明")
        self.assertEqual(sl._detail_labels[idx].text(), "新说明")
        self.assertFalse(sl._detail_labels[idx].isHidden())
        sl.set_detail(idx, "")
        self.assertTrue(sl._detail_labels[idx].isHidden())
        sl.deleteLater()

    def test_clickable_widgets_keyboard_activation(self):
        from ui_qt.ocr_review import ClickableCard, ClickableLabel
        from ui_qt.quickfind import ClickableFrame, ResultItem
        for factory in (ClickableCard, ClickableLabel, ClickableFrame, ResultItem):
            w = factory("提示") if factory is ClickableLabel else factory()
            got = []
            w.clicked.connect(lambda got=got: got.append(1))
            self.assertEqual(w.focusPolicy(), QtCore.Qt.StrongFocus)
            for key in (QtCore.Qt.Key_Return, QtCore.Qt.Key_Space):
                ev = QtGui.QKeyEvent(QtCore.QEvent.KeyPress, key, QtCore.Qt.NoModifier)
                w.keyPressEvent(ev)
            self.assertEqual(got, [1, 1], factory.__name__)
            w.deleteLater()


if __name__ == "__main__":
    unittest.main()
