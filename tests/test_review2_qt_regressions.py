# -*- coding: utf-8 -*-
"""第二轮审查 Qt 回归：托盘恢复再关窗、日志按钮、规则开关回显、打码窗取消语义、退出口径。"""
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


class _Ev:
    def __init__(self):
        self.accepted = False
        self.ignored = False

    def accept(self):
        self.accepted = True

    def ignore(self):
        self.ignored = True


@unittest.skipUnless(HAS_QT, "未安装 PySide6")
class QtMainWindowReview2Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from ui_qt import app as qt_app
        cls.app = qt_app.create_application([sys.argv[0]], enable_exception_hook=False)

    def setUp(self):
        self._qt_snapshot = snapshot_widgets()
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        self._old_home = os.environ.get("MINERU_HOME")
        os.environ["MINERU_HOME"] = os.path.join(self.root, "home")
        self._state = mock.patch.object(
            __import__("mineru_core"), "state",
            return_value={"running": False, "gpu_ready": None, "gpu_name": "", "mem_mb": 0})
        self._state.start()
        self._wins = []

    def tearDown(self):
        for w in self._wins:
            try:
                w.shutdown_now()
            except Exception:
                pass
        self._state.stop()
        if self._old_home is None:
            os.environ.pop("MINERU_HOME", None)
        else:
            os.environ["MINERU_HOME"] = self._old_home
        self.tmp.cleanup()
        cleanup_new_widgets(self._qt_snapshot)

    def _make_window(self, **kw):
        from ui_qt.main_window import MainWindow
        kw.setdefault("manual_rules_path", os.path.join(self.root, "user_keep.txt"))
        win = MainWindow(auto_engine_probe=False, **kw)
        self._wins.append(win)
        return win

    def _wait(self, pred, timeout=5.0):
        deadline = time.time() + timeout
        while time.time() < deadline:
            QtWidgets.QApplication.processEvents()
            if pred():
                return True
            time.sleep(0.01)
        return False

    # ------------------------------------------------------------ 维护者 21:44 五项
    def test_sidebar_brand_version_and_other_section_at_bottom(self):
        import version
        win = self._make_window()
        tag = win.sidebar.brand_tag.text()
        self.assertEqual(tag, version.__version__)
        self.assertNotIn("本地", tag)
        # 「其他」分组标题应贴着底部项（footer 第一项），不在导航区尾部
        footer = [win.sidebar.footer_layout.itemAt(i).widget()
                  for i in range(win.sidebar.footer_layout.count())]
        footer_labels = [w.text() for w in footer if isinstance(w, QtWidgets.QLabel)]
        self.assertIn("其他", footer_labels)
        self.assertEqual(footer_labels.index("其他"), 0)
        # 标题后面紧跟着四个底栏按钮
        widgets = [w for w in footer if isinstance(w, QtWidgets.QPushButton)]
        self.assertGreaterEqual(len(widgets), 4)
        nav_labels = [win.sidebar._nav_layout.itemAt(i).widget().text()
                      for i in range(win.sidebar._nav_layout.count())
                      if isinstance(win.sidebar._nav_layout.itemAt(i).widget(),
                                    QtWidgets.QLabel)]
        self.assertNotIn("其他", nav_labels)

    def test_about_dialog_has_author_and_github_link(self):
        import version
        from ui_qt.dialogs import AboutDialog
        win = self._make_window()
        dlg = AboutDialog(win, version=version.__version__,
                          home_dir=os.path.join(self.root, "home"), out_dir="")
        try:
            body = dlg.text_view.toPlainText()
            self.assertIn("张清斌律师（Benlogos）", body)
            self.assertIn("https://github.com/Benlogos/juanjian", body)
            html = dlg.text_view.toHtml()
            self.assertIn('href="https://github.com/Benlogos/juanjian"', html)
            with mock.patch("webbrowser.open") as wb:
                AboutDialog._open_link("javascript:alert(1)")
                wb.assert_not_called()
                AboutDialog._open_link("https://github.com/Benlogos/juanjian")
                wb.assert_called_once()
        finally:
            dlg.deleteLater()

    def test_top_menu_and_palette_have_guide_dialog_with_content(self):
        from ui_qt.dialogs import GuideDialog
        win = self._make_window()
        menu = win._build_top_menu()
        acts = {a.text(): a for a in menu.actions()}
        self.assertIn("操作指南", acts)
        with mock.patch.object(win, "_open_guide_dialog") as og:
            acts["操作指南"].trigger()
            og.assert_called_once()
        with mock.patch.object(win, "_open_guide_dialog") as og2:
            cmds = {c["label"]: c for c in win._commands()}
            self.assertIn("操作指南", cmds)
            cmds["操作指南"]["callback"]()
            og2.assert_called_once()
        dlg = GuideDialog(win)
        try:
            body = dlg.plain_text()
            for kw in ("整体流程", "文档解析", "信息脱敏", "OCR 校阅台",
                       "主体复核台", "PDF 打码", "卷宗速查", "隐私与缓存"):
                self.assertIn(kw, body)
        finally:
            dlg.deleteLater()

    # ------------------------------------------------------------ P1-4
    def test_log_button_click_toggles_log_panel(self):
        win = self._make_window()
        win.show()
        QtWidgets.QApplication.processEvents()
        try:
            self.assertFalse(win.log_panel.isVisible())
            win.log_btn.click()
            self.assertTrue(win.log_panel.isVisible(), "点「日志」必须打开日志面板")
            win.log_btn.click()
            self.assertFalse(win.log_panel.isVisible())
        finally:
            win.hide()

    def test_tray_is_shown_again_after_restore_then_close(self):
        win = self._make_window()
        win._cfg = {"close_action": "tray"}
        shows, hides = [], []

        class _Sig:
            def connect(self, *a, **k):
                pass

        class FakeTray:
            activated = _Sig()

            def __init__(self, *a, **k):
                self.visible = False

            def setToolTip(self, *a):
                pass

            def setContextMenu(self, *a):
                pass

            def isVisible(self):
                return self.visible

            def show(self):
                self.visible = True
                shows.append(1)

            def hide(self):
                self.visible = False
                hides.append(1)

            @staticmethod
            def isSystemTrayAvailable():
                return True

        with mock.patch("ui_qt.main_window.QtWidgets.QSystemTrayIcon", FakeTray):
            ev = _Ev()
            win.closeEvent(ev)
            self.assertTrue(ev.ignored)
            self.assertTrue(win._tray.isVisible())
            # 托盘 → 打开主窗（此时托盘图标隐藏）
            win._restore_from_tray()
            self.assertFalse(win._tray.isVisible())
            # 再次关闭：托盘必须重新出现，不能窗口和图标一起消失
            ev2 = _Ev()
            win.closeEvent(ev2)
            self.assertTrue(ev2.ignored)
            self.assertTrue(win._tray.isVisible(), "第二次关闭后托盘图标必须可见")
            self.assertGreaterEqual(len(shows), 2)

    def test_busy_description_covers_desensing_engine_busy_and_model_proc(self):
        from juanjian_app import lifecycle

        class Proc:
            def poll(self):
                return None

        app = types.SimpleNamespace(
            parsing=False, desensing=True, busy=True, _model_proc=Proc(),
            active_review_windows=lambda: [])
        desc = lifecycle.busy_description(app)
        self.assertIn("脱敏", desc)
        self.assertIn("引擎", desc)
        self.assertIn("DeTars", desc)
        app.desensing = False
        desc2 = lifecycle.busy_description(app)
        self.assertNotIn("脱敏", desc2)
        self.assertIn("引擎", desc2)

    # ------------------------------------------------------------ P1-5
    def test_rule_editor_restores_saved_enables(self):
        import desensitize_core as core
        from juanjian_app import desens_service as app_desens
        from ui_qt.dialogs import RuleEditorDialog
        levels = {r["id"]: r["level"] for r in core.RULES}
        enables = app_desens.default_rule_enables("soft", levels)
        interactive = [rid for rid, st in app_desens.rule_state("soft", levels).items()
                       if st.get("interactive")]
        off = interactive[:2]
        for rid in off:
            enables[rid] = False
        dlg = RuleEditorDialog(None, {"level": "soft", "enable": dict(enables)})
        try:
            for rid in off:
                self.assertFalse(dlg.rule_checks[rid].isChecked(), rid)
            collected = dlg.collect_state()
            for rid in off:
                self.assertFalse(collected["enable"][rid], rid)
            # 切档仍取档位默认（不该被旧开关挡住）
            dlg.set_level("keep")
            self.assertTrue(all(dlg.rule_checks[rid].isChecked()
                                for rid in dlg.rule_checks))
        finally:
            dlg.deleteLater()


@unittest.skipUnless(HAS_QT, "未安装 PySide6")
class PdfRedactDialogCancelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from ui_qt import app as qt_app
        cls.app = qt_app.create_application([sys.argv[0]], enable_exception_hook=False)

    def setUp(self):
        self._qt_snapshot = snapshot_widgets()
        self.tmp = tempfile.TemporaryDirectory()
        self.pdf = os.path.join(self.tmp.name, "材料.pdf")
        with open(self.pdf, "wb") as handle:
            handle.write(b"%PDF-1.4")

    def tearDown(self):
        self.tmp.cleanup()
        cleanup_new_widgets(self._qt_snapshot)

    def _wait(self, pred, timeout=5.0):
        deadline = time.time() + timeout
        while time.time() < deadline:
            QtWidgets.QApplication.processEvents()
            if pred():
                return True
            time.sleep(0.01)
        return False

    def _fake_mod(self, gate):
        class NoTextLayer(Exception):
            pass

        class Mod:
            @staticmethod
            def candidates(path, opts):
                return [{"raw": "张三", "label": "姓名", "kind": "person", "count": 1}]

            @staticmethod
            def redact_pdf(path, opts=None):
                gate.wait(5.0)
                return {"pdf": path + ".打码.pdf", "note": "", "safe": True, "msg": "",
                        "pages": [{"rects": [1]}],
                        "res": types.SimpleNamespace(spans=[1])}
        Mod.NoTextLayer = NoTextLayer
        return Mod

    def test_render_busy_disables_cancel_and_close_keeps_delivering_result(self):
        import threading
        from ui_qt import pdf_redact_dialog as pd
        from ui_qt.pdf_redact_dialog import PdfRedactDialog
        gate = threading.Event()
        done = []
        dlg = PdfRedactDialog(None, self.pdf, {}, redact_module=self._fake_mod(gate),
                              on_done=done.append,
                              on_edit_rules=lambda _p: None)
        self.assertTrue(self._wait(lambda: dlg.candidates and not dlg.busy))
        dlg.start_redact(confirm=False)
        self.assertTrue(dlg._rendering)
        self.assertFalse(dlg.cancel_btn.isEnabled(), "渲染中禁用取消按钮")
        self.assertFalse(dlg.edit_rules_btn.isEnabled())

        # 渲染中关窗：确认框选「继续等待」→ 窗口不关
        with mock.patch.object(pd.ModalDialog, "confirm", return_value=False) as cf:
            dlg.show()
            dlg.close()
            self.assertTrue(cf.called)
            self.assertFalse(dlg._hide_on_done)
        # 确认「关闭窗口（后台继续）」→ 隐藏，但后台结果仍回传 on_done
        with mock.patch.object(pd.ModalDialog, "confirm", return_value=True):
            dlg.close()
        self.assertTrue(dlg._hide_on_done)
        self.assertTrue(dlg.isHidden())
        gate.set()
        self.assertTrue(self._wait(lambda: len(done) == 1))
        self.assertEqual(done[0].get("pdf"), self.pdf + ".打码.pdf")
        self.assertTrue(done[0].get("safe"))
        # 窗口最终收尾关闭（done 已被调用）
        self.assertEqual(dlg.result, done[0])


@unittest.skipUnless(HAS_QT, "未安装 PySide6")
class QtSmokeEntryTests(unittest.TestCase):
    def test_qt_smoke_runs_main_case_in_subprocess(self):
        """tools/qt_smoke.py 能在独立进程里跑完一个场景（真事件循环 + 离屏）。"""
        import subprocess
        with tempfile.TemporaryDirectory() as tmp:
            proc = subprocess.run(
                [sys.executable, os.path.join(ROOT, "tools", "qt_smoke.py"),
                 "--case", "main", "--out", tmp],
                capture_output=True, text=True, encoding="utf-8", errors="replace",
                timeout=120)
        self.assertEqual(proc.returncode, 0, (proc.stdout or "") + (proc.stderr or ""))
        self.assertIn("CASE main:", proc.stdout or "")
        self.assertIn("passed", proc.stdout or "")


if __name__ == "__main__":
    unittest.main(verbosity=2)
