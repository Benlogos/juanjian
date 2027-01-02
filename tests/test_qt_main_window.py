# -*- coding: utf-8 -*-
"""Qt 主窗（Phase 3）合成冒烟：三视图、解析/脱敏队列、主题、入口切换、关闭协议。"""
from __future__ import annotations

import os
import sys
import tempfile
import time
import types
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
from tests.qt_cleanup import snapshot_widgets, cleanup_new_widgets

try:
    import PySide6  # noqa: F401
    from PySide6 import QtWidgets
    HAS_QT = True
except Exception:
    HAS_QT = False


@unittest.skipUnless(HAS_QT, "未安装 PySide6")
class QtMainWindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from ui_qt import app as qt_app
        cls.app = qt_app.create_application([sys.argv[0]], enable_exception_hook=False)

    def setUp(self):
        self._qt_snapshot = snapshot_widgets()
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        self.pdf = os.path.join(self.root, "sample.pdf")
        with open(self.pdf, "wb") as fh:
            fh.write(b"%PDF-1.4 fake")
        self.old_state = mock.patch.object(__import__("mineru_core"), "state",
                                           return_value={"running": False, "gpu_ready": None,
                                                         "gpu_name": "", "mem_mb": 0})
        self.old_state.start()
        self.state = self.old_state
        self._old_env_home = os.environ.get("MINERU_HOME")
        os.environ["MINERU_HOME"] = os.path.join(self.root, "home")
        self._windows = []

    def tearDown(self):
        for w in self._windows:
            try:
                w.shutdown_now()
            except Exception:
                pass
        self.old_state.stop()
        if self._old_env_home is None:
            os.environ.pop("MINERU_HOME", None)
        else:
            os.environ["MINERU_HOME"] = self._old_env_home
        self.tmp.cleanup()
        cleanup_new_widgets(self._qt_snapshot)

    def _make_window(self, **kw):
        from ui_qt.main_window import MainWindow
        kw.setdefault("manual_rules_path", os.path.join(self.root, "user_keep.txt"))
        win = MainWindow(auto_engine_probe=False, **kw)
        self._windows.append(win)
        return win

    def _wait(self, pred, timeout=5.0):
        from PySide6 import QtWidgets
        deadline = time.time() + timeout
        while time.time() < deadline:
            QtWidgets.QApplication.processEvents()
            win = self._windows[-1] if self._windows else None
            if win is not None:
                win._poll()
            if pred():
                return True
            time.sleep(0.01)
        return False

    def test_navigation_and_theme_toggle(self):
        win = self._make_window()
        self.assertEqual(win._view_key, "home")
        win.show_view("parse")
        self.assertEqual(win.stack.currentIndex(), 1)
        self.assertEqual(win.sidebar.active_key(), "parse")
        self.assertIn("文档解析", win.topbar.crumb.text())
        win.show_view("desens")
        self.assertEqual(win.stack.currentIndex(), 2)
        win.show_view("home")
        # 主题切换立即生效且持久化到隔离 home
        mgr = getattr(QtWidgets.QApplication.instance(), "_theme_manager", None)
        self.assertIsNotNone(mgr)
        mgr.apply("light", save=False)
        win._toggle_theme()
        self.assertEqual(mgr.theme, "dark")
        self.assertIn("#0F1115", QtWidgets.QApplication.instance().styleSheet())
        self.assertIn("主题", win.status.left.text())
        mgr.apply("light", save=False)
        win._apply_theme_icons()

    def test_parse_flow_with_fake_parser_and_dashboard_status(self):
        calls = []

        def fake_parse(path, out_md, tier, log, cancel, progress):
            calls.append((path, tier))
            log("fake parse log", "dim")
            progress({"percent": 50, "phase": "版面分析", "done": 1, "total": 2, "elapsed": 1.0})
            os.makedirs(os.path.dirname(out_md), exist_ok=True)
            with open(out_md, "w", encoding="utf-8") as fh:
                fh.write("原告张三，男，1990 年生。\n")
            return True, "1.0s"

        win = self._make_window(parse_fn=fake_parse)
        self.assertEqual(win.add_parse_files([self.pdf, self.pdf, "not-a-file.pdf"]), 1)
        self.assertEqual(len(win.files), 1)
        win.show_view("parse")
        self.assertEqual(win.parse_table.row_count(), 1)
        self.assertTrue(win.parse_start_btn.isEnabled())
        win.on_parse()
        self.assertTrue(win.parsing)
        self.assertFalse(win.parse_add_btn.isEnabled())
        self.assertTrue(self._wait(lambda: not win.parsing))
        self.assertEqual(calls[0][1], "basic")
        self.assertTrue(win.files[0]["status"].startswith("完成"))
        self.assertTrue(os.path.isfile(win.files[0]["out"]))
        self.assertEqual(win.parse_table.row_count(), 1)
        self.assertIn("完成", str(win.parse_table._model._rows[0][1]))
        self.assertIn("全部完成", win.log_panel.toPlainText())
        # 今日书案最近文书 + 流水线推进
        self.assertEqual(win.home_table.row_count(), 1)
        self.assertEqual(win.home_pipeline.states[0], "done")
        self.assertEqual(win.home_pipeline.states[1], "done")
        # 再次点开始 → 没有待解析文件，不重复调用
        win.on_parse()
        self.assertEqual(len(calls), 1)

    def test_parse_cancel_marks_cancelled(self):
        def slow_parse(path, out_md, tier, log, cancel, progress):
            for _ in range(300):
                if cancel.is_set():
                    return False, "已取消"
                time.sleep(0.01)
            return True, "x"

        win = self._make_window(parse_fn=slow_parse)
        win.add_parse_files([self.pdf])
        win.on_parse()
        self.assertTrue(self._wait(lambda: any(f["status"] == "解析中" for f in win.files)))
        win.on_parse_cancel()
        self.assertTrue(self._wait(lambda: not win.parsing))
        self.assertIn("已取消", win.files[0]["status"])
        self.assertIn("解析已取消", win.log_panel.toPlainText())

    def test_desens_preview_and_run_flow(self):
        md = os.path.join(self.root, "卷宗.md")
        with open(md, "w", encoding="utf-8") as fh:
            fh.write("原告张三，被告李四。")

        class FakeDes:
            @staticmethod
            def desensitize(txt, opts):
                return types.SimpleNamespace(
                    text=txt.replace("张三", "【姓名甲】").replace("李四", "【姓名乙】"),
                    stats={"姓名": 2}, mode="redact", total=2, originals=[("姓名", "张三")],
                    leaks=[], residual_hard=[], suspects=[], kept=[])

            @staticmethod
            def run_file(path, opts=None, outdir=None):
                return {"total": 2, "mode": "redact", "tag": "标准", "stats": {"姓名": 2},
                        "main": os.path.join(outdir or os.path.dirname(path), "out.脱敏-标准.md"),
                        "map": "", "leaks": 0, "residual_hard": 0, "suspects": 0, "kept": 0}

        win = self._make_window(desens_module=FakeDes)
        self.assertEqual(win.add_desens_files([md]), 1)
        win.show_view("desens")
        win.on_desens_preview()
        self.assertTrue(win.desensing)
        self.assertTrue(self._wait(lambda: not win.desensing))
        self.assertIn("【姓名甲】", win.desens_preview.toPlainText())
        self.assertIn("预览", win.desens_status.text())
        win.on_desens_run()
        self.assertTrue(win.desensing)
        self.assertTrue(self._wait(lambda: not win.desensing))
        self.assertEqual(win.d_files[0]["status"], "完成")
        self.assertIn("全部完成", win.log_panel.toPlainText())
        self.assertIn("脱敏完成", win.status.left.text())
        self.assertEqual(win.home_table.row_count(), 1)

    def test_parse_failure_logs_and_home_reflects(self):
        def bad_parse(path, out_md, tier, log, cancel, progress):
            raise RuntimeError("boom")

        win = self._make_window(parse_fn=bad_parse)
        win.add_parse_files([self.pdf])
        win.on_parse()
        self.assertTrue(self._wait(lambda: not win.parsing))
        self.assertTrue(win.files[0]["status"].startswith("失败"))
        self.assertIn("解析结束", win.log_panel.toPlainText())

    def test_close_protocol_tray_and_exit(self):
        win = self._make_window()
        win._cfg = {"close_action": "tray"}
        win._ensure_tray = lambda: True
        hidden = []
        win.hide = lambda: hidden.append(1)

        class Ev:
            def __init__(self):
                self.accepted = False
                self.ignored = False
            def accept(self):
                self.accepted = True
            def ignore(self):
                self.ignored = True

        ev = Ev()
        win.closeEvent(ev)
        self.assertTrue(ev.ignored)
        self.assertEqual(hidden, [1])
        # exit 模式：空闲 → 进入后台收尾（界面不卡），收尾完成才真正退出
        win._cfg = {"close_action": "exit"}
        stopped = []
        quit_called = []
        win._finish_quit = lambda: quit_called.append(1)
        ev2 = Ev()
        with mock.patch.object(__import__("mineru_core"), "stop", side_effect=lambda *a, **k: stopped.append(1)), \
                mock.patch("juanjian_app.lifecycle.cleanup_for_close",
                           side_effect=lambda app, stop_tools=True: stopped.append("cleanup") or []):
            win.closeEvent(ev2)
            deadline = time.time() + 5
            while time.time() < deadline and not quit_called:
                QtWidgets.QApplication.processEvents()
                time.sleep(0.01)
        self.assertTrue(win._force_quit)
        # 不再在 closeEvent 里同步 accept/同步收尾：收尾挪到后台线程，完成后 quit
        self.assertFalse(ev2.accepted)
        self.assertIn("cleanup", stopped)
        self.assertEqual(quit_called, [1])

    def test_desens_switches_locked_while_busy_and_pending_preview_resumes(self):
        win = self._make_window()
        md = os.path.join(self.root, "卷宗.md")
        with open(md, "w", encoding="utf-8") as fh:
            fh.write("原告张三。")
        self.assertEqual(win.add_desens_files([md]), 1)
        # 运行中：映射表/模型开关与「生成候选」全禁用；硬改开关也会被还原
        win.desensing = True
        win._set_desens_controls()
        self.assertFalse(win.desens_map_switch.isEnabled())
        self.assertFalse(win.desens_model_switch.isEnabled())
        self.assertFalse(win.desens_model_gen_btn.isEnabled())
        win.desens_map_switch.setChecked(True)
        win._on_map_toggled(True)
        self.assertFalse(win.desens_map_switch.isChecked())
        win.desens_model_switch.setChecked(True)
        win._on_model_toggled(True)
        self.assertFalse(win.desens_model_switch.isChecked())
        self.assertFalse(win.d_model)
        win.desensing = False
        win._set_desens_controls()
        self.assertTrue(win.desens_map_switch.isEnabled())
        self.assertTrue(win.desens_model_switch.isEnabled())
        # 选项在任务期间变化 / 预览过期：任务结束后自动重算预览（desensing 中不重入）
        win._pv_target_path = md
        win._last_preview = (object(), md)
        win._pv_repreview_pending = True
        called = []
        win.on_desens_preview = lambda: called.append("p")
        win.desensing = True
        win._resume_pending_preview()
        self.assertEqual(called, [])
        win.desensing = False
        win._resume_pending_preview()
        self.assertEqual(called, ["p"])
        self.assertFalse(win._pv_repreview_pending)
        # 没有 pending 且选项没变时不重复预览
        win._resume_pending_preview()
        self.assertEqual(called, ["p"])

    def test_preview_dialog_and_top_menu_are_released(self):
        from PySide6 import QtCore
        import shiboken6
        win = self._make_window()
        app = QtWidgets.QApplication.instance()

        class _FakePreview(QtWidgets.QDialog):
            def exec(self):
                return 0

        fake = _FakePreview(win)
        destroyed = []
        fake.destroyed.connect(lambda *_: destroyed.append(1))
        win._build_preview_dialog = lambda: fake
        win._open_preview_dialog()
        self.assertIsNone(win._preview_dialog)
        QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.DeferredDelete)
        app.processEvents()
        self.assertTrue(destroyed, "预览窗 exec 结束后应 deleteLater 释放")
        self.assertFalse(shiboken6.isValid(fake))

        class _Menu(QtWidgets.QMenu):
            def exec(self, *a, **k):
                return 0

        made = []

        def build_menu():
            m = _Menu(win)
            m.addAction("测试项")
            made.append(m)
            return m

        win._build_top_menu = build_menu
        for _ in range(3):
            win._show_top_menu()
        self.assertIsNone(win._last_menu)
        QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.DeferredDelete)
        app.processEvents()
        self.assertTrue(made)
        self.assertTrue(all(not shiboken6.isValid(m) for m in made),
                        "顶层菜单用完应释放，不能每次打开都累计")

    def test_theme_button_label_matches_active_theme_on_startup(self):
        mgr = getattr(QtWidgets.QApplication.instance(), "_theme_manager", None)
        self.assertIsNotNone(mgr)
        try:
            mgr.apply("dark", save=False)
            win = self._make_window()
            self.assertEqual(win.topbar.theme_btn.text(), "浅色")
            mgr.apply("light", save=False)
            win._apply_theme_icons()
            self.assertEqual(win.topbar.theme_btn.text(), "深色")
        finally:
            mgr.apply("light", save=False)

    def test_entry_qt_only_and_no_tk_fallback(self):
        import main
        # 旧 Tk 入口已退役：--ui tk / JUANJIAN_UI=tk / JUANJIAN_TOOL_UI=tk 一律被忽略
        self.assertEqual(main.choose_ui(["--ui", "qt"]), "qt")
        self.assertEqual(main.choose_ui(["--ui=qt"]), "qt")
        self.assertEqual(main.choose_ui(["--ui", "tk"]), "qt")
        with mock.patch.dict(os.environ, {"JUANJIAN_UI": "tk", "JUANJIAN_TOOL_UI": "tk"}):
            self.assertEqual(main.choose_ui([]), "qt")
            self.assertTrue(main.legacy_tk_requested(["--ui", "tk"]))
            self.assertTrue(main.legacy_tk_requested([]))
        with mock.patch.dict(os.environ, {"JUANJIAN_UI": "", "JUANJIAN_TOOL_UI": ""}):
            self.assertEqual(main.choose_ui([]), "qt")
            self.assertFalse(main.legacy_tk_requested([]))
            self.assertFalse(main.legacy_tk_requested(["--ui", "qt"]))
        # Qt 启动失败：写日志/提示，返回 1，不再回退旧 Tk
        with mock.patch.object(main, "_run_qt", side_effect=RuntimeError("PySide6 损坏")), \
                mock.patch.object(main, "_show_boot_failure") as fail:
            code = main.run(["main.py"])
        self.assertEqual(code, 1)
        self.assertTrue(fail.called)
        self.assertIn("Qt 界面启动失败", fail.call_args[0][0])
        with open(os.path.join(ROOT, "main.py"), encoding="utf-8") as fh:
            self.assertNotIn("import mineru_gui", fh.read())


if __name__ == "__main__":
    unittest.main()
