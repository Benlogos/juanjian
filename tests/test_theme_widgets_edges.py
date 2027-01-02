# -*- coding: utf-8 -*-
"""覆盖率尾数：theme 颜色/字体/ThemeManager 边角 + widgets(chrome/progress/table) 边角。

对应 ``docs/2027-01-02-ci-test-runtime-optimization.md`` 之后的覆盖率收尾批（Batch 27）：
- theme：_hex_to_rgb 3 位缩写与非法值、_available_families 异常、font/mono 回退、
  repolish 吞异常、ThemeManager(initial=None) 读取失败回退、tokens/color/toggle、
  apply(save=True) 写失败、apply(widget=...) 调 repolish；
- chrome：apply_brand_pixmap 异常、Sidebar 无品牌图时文字占位、version 导入失败、
  add_footer_section 无 footer_layout 兜底、refresh_theme 吞异常、active_key 空；
- progress：LinearProgress.set_variant、StagePipeline 空 steps（_move_focus/paintEvent）、
  鼠标未命中、键盘 ←/其它键、聚焦态 focus ring 绘制；
- table：TableModel.data 无效索引/越界行、DataTable.set_empty_text。
"""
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
    from PySide6 import QtCore, QtGui, QtWidgets
    HAS_QT = True
except Exception:  # pragma: no cover
    HAS_QT = False


class ThemeColorUtilsTests(unittest.TestCase):
    def test_hex_to_rgb_expands_three_digit_shorthand(self):
        from ui_qt import theme
        self.assertEqual(theme._hex_to_rgb("#0f8"), (0, 255, 136))
        self.assertEqual(theme._hex_to_rgb("abc"), (170, 187, 204))

    def test_hex_to_rgb_rejects_invalid_length(self):
        from ui_qt import theme
        with self.assertRaises(ValueError):
            theme._hex_to_rgb("")
        with self.assertRaises(ValueError):
            theme._hex_to_rgb("#12345")

    def test_wcag_pass_thresholds(self):
        from ui_qt import theme
        self.assertTrue(theme.wcag_pass("#000000", "#ffffff"))
        self.assertFalse(theme.wcag_pass("#cccccc", "#ffffff"))
        self.assertTrue(theme.wcag_pass("#000000", "#ffffff", large=True))
        self.assertFalse(theme.wcag_pass("#999999", "#ffffff", large=True, aa=False))


class _QtBase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from ui_qt import app as qt_app
        cls.app = qt_app.create_application([sys.argv[0]], enable_exception_hook=False)

    def setUp(self):
        from tests.qt_cleanup import snapshot_widgets
        self._qt_snapshot = snapshot_widgets()

    def tearDown(self):
        from tests.qt_cleanup import cleanup_new_widgets
        cleanup_new_widgets(self._qt_snapshot)


@unittest.skipUnless(HAS_QT, "未安装 PySide6")
class ThemeFontAndManagerEdgeTests(_QtBase):
    def test_available_families_returns_empty_on_error(self):
        from ui_qt import theme
        with mock.patch.object(theme.QtGui.QFontDatabase, "families",
                               side_effect=RuntimeError("boom")):
            self.assertEqual(theme._available_families(), set())

    def test_font_family_falls_back_when_no_known_family(self):
        from ui_qt import theme
        with mock.patch.object(theme, "_available_families", return_value=set()):
            self.assertEqual(theme.font_family(), theme.FONT_FAMILY)

    def test_mono_family_falls_back_when_no_known_family(self):
        from ui_qt import theme
        with mock.patch.object(theme, "_available_families", return_value=set()):
            self.assertEqual(theme.mono_family(), theme.MONO_FAMILY)

    def test_repolish_swallows_style_errors(self):
        from ui_qt import theme

        class _Bad:
            def style(self):
                raise RuntimeError("no style")

        theme.repolish(_Bad())          # 不应抛

    def test_manager_init_read_error_falls_back_to_light(self):
        from ui_qt import theme
        with mock.patch.object(theme.app_cfg, "read_theme_setting", side_effect=RuntimeError("x")):
            mgr = theme.ThemeManager(None, initial=None)
        self.assertEqual(mgr.theme, "light")
        self.addCleanup(theme.ThemeManager(None, initial="light").apply, "light")

    def test_manager_tokens_color_and_toggle(self):
        from ui_qt import theme
        mgr = theme.ThemeManager(None, initial="light")
        self.addCleanup(theme.ThemeManager(None, initial="light").apply, "light")
        self.assertEqual(mgr.tokens()["ACCENT"], theme.LIGHT["ACCENT"])
        self.assertEqual(mgr.color("ACCENT"), theme.LIGHT["ACCENT"])
        self.assertEqual(mgr.toggle(save=False), "dark")
        self.assertEqual(mgr.theme, "dark")

    def test_apply_swallows_write_error_and_repolishes_widget(self):
        from ui_qt import theme
        mgr = theme.ThemeManager(None, initial="light")
        self.addCleanup(theme.ThemeManager(None, initial="light").apply, "light")
        widget = mock.MagicMock()
        with mock.patch.object(theme.app_cfg, "write_theme_setting",
                               side_effect=RuntimeError("ro")):
            name = mgr.apply("light", save=True, widget=widget)
        self.assertEqual(name, "light")
        self.assertTrue(widget.style.called)
        self.assertTrue(widget.update.called)


@unittest.skipUnless(HAS_QT, "未安装 PySide6")
class ChromeEdgeTests(_QtBase):
    def test_apply_brand_pixmap_returns_false_on_error(self):
        from ui_qt.widgets import chrome
        label = QtWidgets.QLabel()
        with mock.patch.object(chrome.QtGui, "QIcon", side_effect=RuntimeError("boom")):
            self.assertFalse(chrome.apply_brand_pixmap(label, 28))
        label.deleteLater()

    def test_sidebar_text_logo_when_pixmap_missing(self):
        from ui_qt.widgets import chrome
        with mock.patch.object(chrome, "apply_brand_pixmap", return_value=False):
            sb = chrome.Sidebar()
        self.assertEqual(sb._logo.text(), "卷")
        self.assertGreaterEqual(len(sb._logo.styleSheet()), 0)
        sb.deleteLater()

    def test_sidebar_version_import_failure_leaves_empty_tag(self):
        from ui_qt.widgets import chrome
        with mock.patch.dict(sys.modules, {"version": None}):
            sb = chrome.Sidebar()
        self.assertEqual(sb.brand_tag.text(), "")
        sb.deleteLater()

    def test_add_footer_section_without_footer_layout(self):
        from ui_qt.widgets import chrome
        sb = chrome.Sidebar()
        del sb.footer_layout
        lab = sb.add_footer_section("其它")
        self.assertIsNotNone(lab)
        self.assertIn(lab, sb._section_labels)
        sb.deleteLater()

    def test_refresh_theme_swallows_stylesheet_error(self):
        from ui_qt.widgets import chrome
        sb = chrome.Sidebar()
        sb._logo_pixmap = False
        with mock.patch.object(sb._logo, "setStyleSheet", side_effect=RuntimeError("x")):
            sb.refresh_theme()          # 不应抛
        sb.deleteLater()

    def test_active_key_empty_without_active_button(self):
        from ui_qt.widgets import chrome
        sb = chrome.Sidebar()
        self.assertEqual(sb.active_key(), "")
        sb.deleteLater()


@unittest.skipUnless(HAS_QT, "未安装 PySide6")
class ProgressEdgeTests(_QtBase):
    def test_linear_progress_set_variant(self):
        from ui_qt.widgets.progress import LinearProgress
        bar = LinearProgress(30, "default")
        bar.set_variant("danger")
        self.assertEqual(bar.property("variant"), "danger")
        bar.deleteLater()

    def test_stage_pipeline_empty_steps(self):
        from ui_qt.widgets.progress import StagePipeline
        p = StagePipeline()
        p.steps = []
        p.states = []
        p._move_focus(0)                                  # 空步骤直接返回
        p.paintEvent(QtGui.QPaintEvent(QtCore.QRect(0, 0, 400, 46)))  # n==0 直接返回
        p.deleteLater()

    def test_stage_pipeline_mouse_miss_and_keys(self):
        from ui_qt.widgets.progress import StagePipeline
        p = StagePipeline(steps=["导入", "解析"], states=["done", "todo"])
        p.resize(600, 46)
        p.grab()
        ev = QtGui.QMouseEvent(QtCore.QEvent.MouseButtonPress, QtCore.QPointF(1, 1),
                               QtCore.QPointF(1, 1), QtCore.Qt.LeftButton,
                               QtCore.Qt.LeftButton, QtCore.Qt.NoModifier)
        p._rects = []
        p.mousePressEvent(ev)                               # 未命中 → super
        p.keyPressEvent(QtGui.QKeyEvent(QtCore.QEvent.KeyPress, QtCore.Qt.Key_Left,
                                        QtCore.Qt.NoModifier))          # ←
        p.keyPressEvent(QtGui.QKeyEvent(QtCore.QEvent.KeyPress, QtCore.Qt.Key_A,
                                        QtCore.Qt.NoModifier))          # 其它键 → super
        p.deleteLater()

    def test_stage_pipeline_focus_ring_drawn_when_focused(self):
        from ui_qt.widgets.progress import StagePipeline
        p = StagePipeline(steps=["导入", "解析"], states=["done", "todo"])
        p.resize(600, 46)
        with mock.patch.object(p, "hasFocus", return_value=True):
            p.grab()
        p.deleteLater()


@unittest.skipUnless(HAS_QT, "未安装 PySide6")
class TableEdgeTests(_QtBase):
    def test_model_data_invalid_index_and_out_of_bounds_row(self):
        from ui_qt.widgets.table import TableModel
        m = TableModel(["名称"], [["甲"]])
        self.assertIsNone(m.data(QtCore.QModelIndex()))          # 无效索引
        bad = mock.MagicMock()
        bad.isValid.return_value = True
        bad.row.return_value = 99
        bad.column.return_value = 0
        self.assertIsNone(m.data(bad))                           # 行越界

    def test_table_set_empty_text(self):
        from ui_qt.widgets.table import DataTable
        t = DataTable(columns=["名称"], rows=[["甲"]])
        t.set_empty_text("暂无数据")
        self.assertEqual(t._empty_text, "暂无数据")
        t.deleteLater()


if __name__ == "__main__":
    unittest.main()
