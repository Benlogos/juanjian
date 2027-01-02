# -*- coding: utf-8 -*-
"""Qt 展示层（ui_qt）Phase 2 无头/离屏冒烟测试。

缺 PySide6 时整文件跳过（CI 静态任务不安装 Qt）；本机与发布环境会跑。
注意：不用 QT_QPA_PLATFORM=offscreen 做视觉断言（Windows offscreen 不加载
msyh.ttc 中文字体）；组件行为测试用默认 windows 平台且不显示窗口。
"""
from __future__ import annotations

import ast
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
    from PySide6 import QtCore, QtGui, QtWidgets
    HAS_QT = True
except Exception:
    HAS_QT = False

import paths


@unittest.skipUnless(HAS_QT, "未安装 PySide6（CI 静态任务不跑 Qt 测试）")
class QtThemeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from ui_qt import app as qt_app
        cls.app = qt_app.create_application([sys.argv[0]], enable_exception_hook=False)

    def test_no_tkinter_import_in_qt_or_services(self):
        for folder in ("ui_qt", "juanjian_app"):
            base = os.path.join(ROOT, folder)
            for cur, _dirs, files in os.walk(base):
                for name in files:
                    if not name.endswith(".py"):
                        continue
                    path = os.path.join(cur, name)
                    with open(path, encoding="utf-8") as fh:
                        tree = ast.parse(fh.read(), filename=path)
                    for node in ast.walk(tree):
                        mods = []
                        if isinstance(node, ast.Import):
                            mods = [a.name for a in node.names]
                        elif isinstance(node, ast.ImportFrom) and node.module:
                            mods = [node.module]
                        for mod in mods:
                            if mod in ("tkinter", "mineru_gui", "workbench_ui",
                                       "ui_theme", "ui_kit"):
                                self.fail("%s 不应导入 %s" % (path, mod))
                            if mod == "tkinter" or mod.startswith("tkinter."):
                                self.fail("%s 不应导入 tkinter" % path)
                            if folder == "juanjian_app" and (mod == "PySide6" or mod.startswith("PySide6.")):
                                self.fail("%s（服务层）不应导入 PySide6" % path)

    def test_tokens_contrast_aa_light_and_dark(self):
        from ui_qt import theme
        pairs = [("TEXT", "BG"), ("TEXT", "CARD"), ("TEXT_SECONDARY", "CARD"),
                 ("TEXT_SECONDARY", "BG"), ("MUTED", "CARD"), ("MUTED", "BG"),
                 ("ON_ACCENT", "ACCENT"), ("ACCENT", "ACCENT_SOFT"),
                 ("SUCCESS", "SUCCESS_SOFT"), ("WARN", "WARN_SOFT"),
                 ("DANGER", "DANGER_SOFT"), ("SUCCESS", "CARD"),
                 ("WARN", "CARD"), ("DANGER", "CARD")]
        for name in ("light", "dark"):
            t = theme.tokens(name)
            for fg, bg in pairs:
                ratio = theme.contrast_ratio(t[fg], t[bg])
                self.assertGreaterEqual(ratio, 4.5, "%s %s on %s = %.2f" % (name, fg, bg, ratio))
            self.assertIn("QPushButton[variant=\"primary\"]", theme.build_qss(name))
            self.assertIn("QFrame#Card", theme.build_qss(name))

    def test_theme_manager_apply_switch_and_persist(self):
        from ui_qt import theme
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(paths, "home_dir", return_value=tmp):
                mgr = theme.ThemeManager(None, initial="light")
                got = []
                mgr.themeChanged.connect(got.append)
                self.assertEqual(mgr.apply("dark", save=True), "dark")
                self.assertEqual(theme.active_theme(), "dark")
                self.assertIn("#0F1115", self.app.styleSheet())
                self.assertEqual(mgr.toggle(save=False), "light")
                self.assertEqual(got, ["dark", "light"])
                from juanjian_app import config as app_cfg
                self.assertEqual(app_cfg.read_theme_setting(), "dark")
                with self.assertRaises(ValueError):
                    mgr.apply("neon")

    def test_icons_assets_valid(self):
        from ui_qt import icons
        names = icons.icon_names()
        self.assertGreaterEqual(len(names), 10)
        for name in ("home", "file-text", "shield", "search", "check", "lock", "history", "info"):
            self.assertIn(name, names)
            pm = icons.pixmap(name, "#4F46E5", 16)
            self.assertFalse(pm.isNull(), name)
            self.assertGreater(pm.width(), 0)

    def test_fonts_resolve_to_yahei_ui(self):
        from ui_qt import theme
        self.assertEqual(theme.font_family(), "Microsoft YaHei UI")
        fm = QtGui.QFontMetrics(theme.app_font(13))
        self.assertGreater(fm.horizontalAdvance("今日书案"), 20)

    def test_apply_same_theme_skips_setstylesheet(self):
        """幂等短路：QSS 与 app 上已一致时不再 setStyleSheet（重复设样式表代价 ∝ 存活 widget 数）。"""
        from ui_qt import theme
        app = self.app
        mgr = theme.ThemeManager(None, initial="light")
        mgr.apply("light", save=False)
        self.assertEqual(app.styleSheet(), theme.build_qss("light"))
        with mock.patch.object(app, "setStyleSheet") as ss:
            mgr.apply("light", save=False)
        self.assertFalse(ss.called, "同主题重复 apply 不应重设样式表")
        with mock.patch.object(app, "setStyleSheet") as ss2:
            mgr.apply("dark", save=False)
        self.assertEqual(ss2.call_count, 1, "切主题必须真正重设样式表")
        mgr.apply("light", save=False)


@unittest.skipUnless(HAS_QT, "未安装 PySide6")
class QtWidgetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from ui_qt import app as qt_app
        cls.app = qt_app.create_application([sys.argv[0]], enable_exception_hook=False)

    def setUp(self):
        mgr = getattr(QtWidgets.QApplication.instance(), "_theme_manager", None)
        if mgr is not None:
            mgr.apply("light", save=False)

    def test_buttons_card_and_pill(self):
        from ui_qt.widgets import AppButton, Card, Pill
        b = AppButton("开始解析", variant="primary", icon_name="check", icon_color="#FFFFFF")
        self.assertEqual(b.property("variant"), "primary")
        b.set_variant("danger")
        self.assertEqual(b.property("variant"), "danger")
        clicked = []
        b.clicked.connect(lambda: clicked.append(1))
        b.click()
        self.assertEqual(clicked, [1])
        card = Card("标题", "说明", pad=12)
        self.assertEqual(card.objectName(), "Card")
        self.assertEqual(card._title.text(), "标题")
        card.set_title("新标题")
        self.assertEqual(card._title.text(), "新标题")
        p = Pill("已完成", "success")
        self.assertEqual(p.property("variant"), "success")
        p.set_variant("danger")
        self.assertEqual(p.property("variant"), "danger")

    def test_inputs_toggle_and_progress(self):
        from ui_qt.widgets import (CheckBox, Input, LinearProgress, Select,
                                   StagePipeline, StepList, ToggleSwitch)
        inp = Input("搜索")
        inp.setText("张三")
        self.assertEqual(inp.text(), "张三")
        inp.set_invalid(True)
        self.assertEqual(inp.property("invalid"), "true")
        sel = Select(["基础", "精细"])
        self.assertEqual(sel.count(), 2)
        sel.setCurrentIndex(1)
        self.assertEqual(sel.currentText(), "精细")
        tg = ToggleSwitch("自动打开", checked=False)
        toggles = []
        tg.toggled.connect(toggles.append)
        tg.click()
        self.assertTrue(tg.isChecked())
        self.assertEqual(toggles, [True])
        cb = CheckBox("保留机构", checked=True)
        self.assertTrue(cb.isChecked())
        prog = LinearProgress(42)
        self.assertEqual(prog.value(), 42)
        prog.set_value(180)
        self.assertEqual(prog.value(), 100)
        prog.set_value(-5)
        self.assertEqual(prog.value(), 0)
        pipe = StagePipeline(states=["done", "done", "now", "ready", "todo", "todo"])
        self.assertEqual(len(pipe.steps), 6)
        pipe.set_state(3, "now")
        self.assertEqual(pipe.states[3], "now")
        piped = []
        pipe.stepClicked.connect(piped.append)
        pipe.resize(700, 44)
        pipe.grab()  # 触发 paintEvent 生成命中区域
        self.assertTrue(pipe._rects)
        from PySide6 import QtTest
        QtTest.QTest.mouseClick(pipe, QtCore.Qt.LeftButton,
                                pos=pipe._rects[2].center().toPoint())
        self.assertEqual(piped, [2])
        sl = StepList()
        idx = sl.add_item("导入", "已完成", "done")
        sl.set_state(idx, "now")
        self.assertEqual(sl.rows[idx][1], "now")

    def test_table_model_and_selection(self):
        from ui_qt.widgets import DataTable
        t = DataTable(["文书", "状态"], [["A.pdf", ("已完成", "success")],
                                        ["B.pdf", ("需注意", "warn")]])
        self.assertEqual(t.row_count(), 2)
        self.assertEqual(t._model.data(t._model.index(0, 0)), "A.pdf")
        self.assertEqual(t._model.data(t._model.index(1, 1)), "需注意")
        self.assertIsNotNone(t._model.data(t._model.index(1, 1), QtCore.Qt.ForegroundRole))
        t.resize(420, 200)
        t.select_row(1)
        self.assertEqual(t.selected_row(), 1)
        t.set_rows([])
        self.assertEqual(t.row_count(), 0)
        self.assertEqual(t.selected_row(), -1)
        t.grab()  # 空态 paintEvent 不崩

    def test_command_palette_filter_and_enter(self):
        from ui_qt.widgets import CommandPalette
        dlg = CommandPalette()
        called = []
        dlg.set_items([
            {"group": "视图", "label": "今日书案", "callback": lambda: called.append("home")},
            {"group": "文档解析", "label": "添加文件", "keywords": "add file",
             "callback": lambda: called.append("add")},
            {"group": "工具", "label": "打开卷宗速查", "callback": lambda: called.append("qf")},
        ])
        self.assertEqual(len(dlg.filter_items("文档")), 1)
        self.assertEqual(len(dlg.filter_items("")), 3)
        self.assertEqual(len(dlg.filter_items("nothing")), 0)
        self.assertEqual(len(dlg.filter_items("今日书案")), 1)
        dlg._run(dlg._filtered[0])
        self.assertIn("home", called)
        dlg2 = CommandPalette()
        called2 = []
        dlg2.set_items([{"group": "视图", "label": "今日书案", "callback": lambda: called2.append(1)}])
        dlg2.setAttribute(QtCore.Qt.WA_DontShowOnScreen, True)
        dlg2.show()
        from PySide6 import QtTest
        dlg2.input.setText("今日")
        QtTest.QTest.keyClick(dlg2.input, QtCore.Qt.Key_Return)
        self.app.processEvents()
        self.assertEqual(called2, [1])
        dlg2.close()

    def test_modal_dialog_and_gallery_shot(self):
        from ui_qt.widgets import ModalDialog
        dlg = ModalDialog(None, title="确认", message="确定执行？")
        res = []
        dlg.add_action("取消", variant="ghost", callback=lambda: res.append("cancel"))
        ok = dlg.add_action("确定", variant="primary", callback=lambda: res.append("ok"))
        ok.click()
        self.assertEqual(res, ["ok"])
        from tools import qt_gallery
        with tempfile.TemporaryDirectory() as tmp:
            shot = os.path.join(tmp, "gallery.png")
            info = qt_gallery.run_gallery("light", shot, 1000, 760)
            self.assertTrue(info["saved"])
            self.assertTrue(os.path.isfile(shot))
            self.assertGreater(os.path.getsize(shot), 5000)
            self.assertEqual(info["platform"], "windows")


if __name__ == "__main__":
    unittest.main()
