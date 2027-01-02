# -*- coding: utf-8 -*-
"""主窗壳层混入（ui_qt/main_window_shell.py）分支单测（覆盖率提升）。

在离屏真实 `MainWindow` 上直接调混入方法：导航/快捷键/主题/命令面板/菜单/其他窗口/自检，
对话框与后台任务全部打桩。缺 PySide6 时整文件跳过。
"""
from __future__ import annotations

import os
import sys
import tempfile
import time
import unittest
from types import SimpleNamespace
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


class _FakeDlg:
    def __init__(self, *a, **kw):
        self.exec_called = 0

    def exec(self):
        self.exec_called += 1
        return 0


@unittest.skipUnless(HAS_QT, "未安装 PySide6")
class MainWindowShellEdgeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from ui_qt import app as qt_app
        cls.app = qt_app.create_application([sys.argv[0]], enable_exception_hook=False)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        self._old_env_home = os.environ.get("MINERU_HOME")
        os.environ["MINERU_HOME"] = os.path.join(self.root, "home")
        self._state_patch = mock.patch.object(
            __import__("mineru_core"), "state",
            return_value={"running": False, "gpu_ready": None, "gpu_name": "", "mem_mb": 0})
        self._state_patch.start()
        self._windows = []

    def tearDown(self):
        for w in self._windows:
            try:
                w.shutdown_now()
                w.deleteLater()
                QtCore.QCoreApplication.sendPostedEvents(w, QtCore.QEvent.DeferredDelete)
            except Exception:
                pass
        self._windows.clear()
        self.app.processEvents()
        self._state_patch.stop()
        if self._old_env_home is None:
            os.environ.pop("MINERU_HOME", None)
        else:
            os.environ["MINERU_HOME"] = self._old_env_home
        self.tmp.cleanup()

    def _make_window(self, **kw):
        from ui_qt.main_window import MainWindow
        kw.setdefault("manual_rules_path", os.path.join(self.root, "user_keep.txt"))
        win = MainWindow(auto_engine_probe=False, **kw)
        self._windows.append(win)
        return win

    def _file(self, name, content="x"):
        p = os.path.join(self.root, name)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as fh:
            fh.write(content)
        return p

    # ---- 导航 / 快捷键 ----------------------------------------------------
    def test_navigation_and_handlers(self):
        win = self._make_window()
        win.show_view("不存在")                      # 未知视图直接忽略
        self.assertEqual(win._view_key, "home")
        win.show_view("home")                        # 同 key 不重复记历史
        win.show_view("parse")
        win.show_view("desens")
        self.assertTrue(win._nav_back())
        self.assertEqual(win._view_key, "parse")
        self.assertTrue(win._nav_forward())
        self.assertEqual(win._view_key, "desens")
        self.assertFalse(win._nav_forward())         # 已到末尾
        win._nav_pos = 0
        self.assertFalse(win._nav_back())
        # _on_nav 工具键
        calls = []
        for name in ("_launch_quickfind", "_start_ocr_review", "_start_entity_review",
                     "_open_pdf_redact", "_open_output_dir", "_open_selfcheck_dialog",
                     "_open_about_dialog"):
            setattr(win, name, (lambda n=name: calls.append(n)))
        for key in ("quickfind", "ocr_review", "entity_review", "pdf_redact",
                    "output_dir", "selfcheck", "about"):
            win._on_nav(key)
        self.assertEqual(len(calls), 7)
        win._on_nav("parse")
        self.assertEqual(win._view_key, "parse")
        # 全局添加入口按当前页分流
        win._view_key = "desens"
        with mock.patch.object(win, "_on_desens_add") as da, \
                mock.patch.object(win, "_on_parse_add") as pa:
            win._on_global_add()
            win._view_key = "parse"
            win._on_global_add()
        self.assertTrue(da.called and pa.called)
        # 刷新快捷键
        win._view_key = "history"
        with mock.patch.object(win, "_engine_tick") as et, \
                mock.patch.object(win, "_refresh_views") as rv, \
                mock.patch.object(win.history_view, "reload") as rl:
            win._on_refresh_shortcut()
        self.assertTrue(et.called and rv.called and rl.called)
        # 首页步骤
        with mock.patch.object(win, "show_view") as sv:
            win._on_home_step(0)
            win._on_home_step(2)
            win._on_home_step(3)
        self.assertEqual([c.args[0] for c in sv.call_args_list], ["parse", "desens"])

    def test_toggle_log_theme_and_log_dir(self):
        import ui_qt.main_window_shell as Sh
        win = self._make_window()
        # _toggle_log：显式 bool / 自动取反
        with mock.patch.object(win.log_panel, "setVisible") as vis, \
                mock.patch.object(win.log_panel, "isVisible", return_value=False), \
                mock.patch.object(win, "_flush_log") as fl:
            win._toggle_log(True)
            vis.assert_called_with(True)
            win._toggle_log(False)
            vis.assert_called_with(False)
            win._toggle_log()
            vis.assert_called_with(True)
        self.assertTrue(fl.called)
        # _toggle_theme：无 theme_mgr → 现造 ThemeManager
        fake_mgr = mock.MagicMock()
        fake_mgr.toggle.return_value = "dark"
        fake_qapp = SimpleNamespace(instance=lambda: SimpleNamespace(_theme_manager=None))
        with mock.patch.object(Sh, "ThemeManager", return_value=fake_mgr) as tm_cls, \
                mock.patch.object(Sh, "QtWidgets", SimpleNamespace(QApplication=fake_qapp)), \
                mock.patch.object(win, "_apply_theme_icons"), \
                mock.patch.object(win, "_repaint_preview_for_theme") as rp:
            win._toggle_theme()
        self.assertTrue(tm_cls.called)
        self.assertTrue(fake_mgr.toggle.called)
        self.assertTrue(rp.called)
        self.assertIn("外观主题已保存", win.status.left.text())
        # _repaint_preview_for_theme：无预览直接返回 / 有预览刷新
        win._last_preview = None
        win._repaint_preview_for_theme()
        win._last_preview = (SimpleNamespace(), "p.md")
        with mock.patch.object(Sh, "apply_preview_formats") as apf, \
                mock.patch.object(Sh, "preview_summary", return_value={"selfcheck": "ok"}):
            win._repaint_preview_for_theme()
        self.assertTrue(apf.called)
        self.assertIn("color", win.desens_badge.styleSheet())
        # _set_theme_name：成功 / 异常
        fake_mgr2 = mock.MagicMock()
        fake_mgr2.apply.return_value = "light"
        with mock.patch.object(win, "theme_mgr", fake_mgr2), \
                mock.patch.object(win, "_apply_theme_icons"), \
                mock.patch.object(win, "_repaint_preview_for_theme"):
            win._set_theme_name("light")
        self.assertIn("外观主题已保存", win.status.left.text())
        fake_mgr2.apply.side_effect = RuntimeError("no disk")
        with mock.patch.object(win, "theme_mgr", fake_mgr2):
            win._set_theme_name("dark")
        # 无 theme_mgr 且应用上也没有管理器 → 现造一个
        fresh_mgr = mock.MagicMock()
        fresh_mgr.apply.return_value = "dark"
        with mock.patch.object(win, "theme_mgr", None, create=True), \
                mock.patch.object(Sh, "ThemeManager", return_value=fresh_mgr), \
                mock.patch.object(Sh, "QtWidgets",
                                  SimpleNamespace(QApplication=fake_qapp)), \
                mock.patch.object(win, "_apply_theme_icons"), \
                mock.patch.object(win, "_repaint_preview_for_theme"):
            win._set_theme_name("dark")
        win._flush_log()
        self.assertIn("保存外观主题失败", win.log_panel.toPlainText())
        # _open_log_dir：空 / 正常 / 抛错
        with mock.patch.object(Sh.core, "LOG_DIR", ""):
            win._open_log_dir()
        self.assertIn("没有可打开的日志目录", win.status.left.text())
        d = os.path.join(self.root, "logs")
        with mock.patch.object(Sh.core, "LOG_DIR", d), \
                mock.patch.object(Sh.core, "open_path") as op:
            win._open_log_dir()
        self.assertTrue(op.called)
        self.assertIn("已打开日志目录", win.status.left.text())
        with mock.patch.object(Sh.core, "LOG_DIR", d), \
                mock.patch.object(Sh.core, "open_path", side_effect=OSError("denied")):
            win._open_log_dir()
        self.assertIn("打不开日志目录", win.status.left.text())
        # _clear_log
        win._clear_log()
        self.assertIn("已清空本次运行日志", win.status.left.text())
        # _apply_theme_icons 的 try/except 分支
        with mock.patch.object(win.log_panel, "setStyleSheet", side_effect=RuntimeError("x")):
            win._apply_theme_icons()

    # ---- 命令面板 ---------------------------------------------------------
    def test_palette_items_and_open_file(self):
        import ui_qt.main_window_shell as Sh
        win = self._make_window()
        a = self._file("案/a.md", "# x")
        with mock.patch.object(Sh.app_palette, "recent_files",
                               return_value=[{"label": "a.md", "path": a}]):
            items = win._palette_recent_items()
        self.assertEqual(len(items), 1)
        with mock.patch.object(win, "_open_file_path") as ofp:
            items[0]["callback"]()
        self.assertTrue(ofp.called)
        # 历史项：超过 5 条截断
        win._view_key = "home"
        win._nav_history = ["home", "parse", "desens", "history", "x1", "x2", "x3", "x4"]
        hist = win._palette_history_items()
        self.assertLessEqual(len(hist), 5)
        self.assertGreaterEqual(len(hist), 5)
        win._nav_history = ["home", "parse", "parse"]
        win._view_key = "parse"
        win._palette_history_items()
        base = win._palette_base_items()
        self.assertTrue(any(i.get("label") == "返回上一视图" for i in base))
        # _open_file_path：空 / 不存在 / 正常 / 异常
        win._open_file_path("")
        win._open_file_path(os.path.join(self.root, "没有.md"))
        with mock.patch.object(Sh.core, "open_path") as op:
            win._open_file_path(a)
        self.assertTrue(op.called)
        with mock.patch.object(Sh.core, "open_path", side_effect=RuntimeError("no")):
            win._open_file_path(a)
        win._flush_log()
        self.assertIn("打不开文件", win.log_panel.toPlainText())

    def test_save_state_and_window_size_failures_logged(self):
        """P3-5：工作现场/窗口尺寸保存失败不阻断，但必须写 gui_errors.log 留痕。"""
        import ui_qt.main_window as mwmod
        win = self._make_window()
        with mock.patch.object(mwmod.secure_store, "write_text",
                               side_effect=OSError("disk full")), \
                mock.patch.object(mwmod.log_files, "append_log") as ap:
            win._save_state(force=True)
        ap.assert_called_once()
        self.assertEqual(ap.call_args[0][0], "gui")
        self.assertIn("[工作现场] 保存失败", ap.call_args[0][1])
        self.assertIn("disk full", ap.call_args[0][1])
        with mock.patch.object(mwmod.app_cfg, "save_gui_config",
                               side_effect=OSError("ro")), \
                mock.patch.object(mwmod.log_files, "append_log") as ap2:
            win._save_window_size()
        ap2.assert_called_once()
        self.assertEqual(ap2.call_args[0][0], "gui")
        self.assertIn("[窗口尺寸] 保存失败", ap2.call_args[0][1])
        # 恢复工作现场失败 → 按空现场启动并留痕
        with open(win._state_path(), "w", encoding="utf-8") as fh:
            fh.write("坏数据")
        with mock.patch.object(mwmod.secure_store, "read_json", side_effect=OSError("bad json")), \
                mock.patch.object(mwmod.log_files, "append_log") as ap3:
            win._restore_state()
        ap3.assert_called()
        self.assertIn("[工作现场] 恢复失败", ap3.call_args[0][1])

    def test_bind_palette_search_and_show_palette(self):
        from ui_qt.widgets import CommandPalette
        import ui_qt.main_window_shell as Sh
        win = self._make_window()
        win._text_cache = None
        dlg = CommandPalette(win)
        state = win._bind_palette_search(dlg)
        self.assertIn("drain", state)
        self.assertEqual(state["cache"], {})
        # 空队列 drain 直接返回
        state["drain"]()
        # 短查询不开始搜索；长查询启动防抖（触发 timeout → 线程打桩）
        class _Sync:
            def __init__(self, target=None, args=(), kwargs=None, daemon=None, **kw):
                self._t, self._a, self._k = target, args, kwargs or {}

            def start(self):
                self._t(*self._a, **self._k)

        with mock.patch.object(Sh.threading, "Thread", _Sync), \
                mock.patch.object(Sh.app_palette, "search_candidates", return_value=[]), \
                mock.patch.object(Sh.app_palette, "search_worker") as sw:
            dlg.queryChanged.emit("a")
            state["debounce"].timeout.emit()
            dlg.queryChanged.emit("关键词")
            state["debounce"].timeout.emit()
        self.assertTrue(sw.called)
        # drain 收到当前代际结果 → 更新 last_hits 并 set_extra_items
        state["queue"].put((state["gen"], "关键词", [{"path": "p.md", "label": "p"}]))
        state["drain"]()
        self.assertEqual(len(state["last_hits"]), 1)
        # P3-5：检索线程回传 error 项 → 命令面板附加项里出现显式失败提示（不伪装成无命中）
        state["queue"].put((state["gen"], "关键词", [{"error": "RuntimeError: 检索坏了"}]))
        state["drain"]()
        labels = [str(it.get("label", "")) for it in dlg._extra]
        self.assertTrue(any("正文检索失败：RuntimeError: 检索坏了" in s for s in labels))
        # set_extra_items 抛错被吞（drain / on_query 两处）
        with mock.patch.object(dlg, "set_extra_items", side_effect=RuntimeError("x")):
            state["queue"].put((state["gen"], "关键词", [{"path": "p.md", "label": "p"}]))
            state["drain"]()
            dlg.queryChanged.emit("关键词2")
        state["stop"]()
        # _show_palette：CommandPalette 打桩
        fake = mock.MagicMock()
        with mock.patch.object(Sh, "CommandPalette", return_value=fake), \
                mock.patch.object(win, "_bind_palette_search",
                                  return_value={"stop": mock.MagicMock()}) as bind:
            win._show_palette()
        self.assertTrue(fake.set_items.called and fake.exec.called and bind.called)
        fake2 = mock.MagicMock()
        with mock.patch.object(Sh, "CommandPalette", return_value=fake2), \
                mock.patch.object(win, "_bind_palette_search", return_value=SimpleNamespace()):
            with self.assertRaises(TypeError):
                win._show_palette()

    # ---- 顶栏菜单 / 关闭行为 / 退出 ----------------------------------------
    def test_top_menu_close_action_and_quit(self):
        import ui_qt.main_window_shell as Sh
        win = self._make_window()
        menu = win._build_top_menu()
        self.assertIsNotNone(menu)
        fake_menu = mock.MagicMock()
        with mock.patch.object(win, "_build_top_menu", return_value=fake_menu):
            win._show_top_menu()
        self.assertTrue(fake_menu.exec.called and fake_menu.deleteLater.called)
        self.assertIsNone(win._last_menu)
        # _set_close_action
        with mock.patch.object(Sh.app_cfg, "set_close_action",
                               side_effect=lambda cfg, a: a), \
                mock.patch.object(Sh.app_cfg, "save_gui_config"):
            self.assertEqual(win._set_close_action("tray"), "tray")
            self.assertIn("隐藏到系统托盘", win.status.left.text())
            self.assertEqual(win._set_close_action("exit"), "exit")
            self.assertIn("直接退出程序", win.status.left.text())
        # _quit_app：确认拒绝 / 确认并退出
        with mock.patch.object(win, "_confirm_exit_busy", return_value=False), \
                mock.patch.object(win, "_shutdown") as sh:
            win._quit_app()
        self.assertFalse(sh.called)
        fake_app = mock.MagicMock()
        with mock.patch.object(win, "_confirm_exit_busy", return_value=True), \
                mock.patch.object(win, "_shutdown") as sh2, \
                mock.patch.object(Sh.QtWidgets, "QApplication",
                                  SimpleNamespace(instance=lambda: fake_app)):
            win._quit_app()
        self.assertTrue(sh2.called)
        self.assertTrue(fake_app.quit.called)
        self.assertTrue(win._force_quit)
        win._force_quit = False
        with mock.patch.object(win, "_confirm_exit_busy", return_value=True), \
                mock.patch.object(win, "_shutdown"), \
                mock.patch.object(Sh.QtWidgets, "QApplication",
                                  SimpleNamespace(instance=lambda: None)):
            win._quit_app()
        # _open_shortcuts
        with mock.patch.object(Sh, "ShortcutsDialog") as sd:
            win._open_shortcuts()
        self.assertTrue(sd.return_value.exec.called)

    def test_output_dir_privacy_about_guide_dialogs(self):
        import ui_qt.main_window_shell as Sh
        win = self._make_window()
        # _open_output_dir：override 为空 → custom_output_dir/OUTPUT_DIR
        win._output_dir_override = ""
        out_dir = os.path.join(self.root, "out")
        with mock.patch.object(Sh.core, "custom_output_dir", return_value=out_dir), \
                mock.patch.object(Sh.core, "open_path") as op:
            win._open_output_dir()
        self.assertTrue(op.called)
        self.assertIn("已打开输出目录", win.status.left.text())
        # custom_output_dir 抛错 → 回退 OUTPUT_DIR；打不开
        with mock.patch.object(Sh.core, "custom_output_dir", side_effect=RuntimeError("x")), \
                mock.patch.object(Sh.core, "OUTPUT_DIR", out_dir), \
                mock.patch.object(Sh.core, "open_path", side_effect=OSError("denied")):
            win._open_output_dir()
        self.assertIn("打不开输出目录", win.status.left.text())
        # 都为空 → 提示
        with mock.patch.object(Sh.core, "OUTPUT_DIR", ""), \
                mock.patch.object(Sh.core, "custom_output_dir", return_value=""):
            win._open_output_dir()
        self.assertIn("还没有可打开的输出目录", win.status.left.text())
        # _open_output_dir_dialog：未改 / 跟随原文件 / 指定目录
        dlg = SimpleNamespace(result_dir=None, exec=mock.MagicMock())
        with mock.patch.object(Sh, "OutputDirDialog", return_value=dlg):
            win._open_output_dir_dialog()
        dlg.result_dir = ""
        with mock.patch.object(Sh, "OutputDirDialog", return_value=dlg):
            win._open_output_dir_dialog()
        self.assertIn("跟随原文件", win.status.left.text())
        dlg.result_dir = out_dir
        with mock.patch.object(Sh, "OutputDirDialog", return_value=dlg):
            win._open_output_dir_dialog()
        self.assertIn("输出目录已更新", win.status.left.text())
        # _privacy_cache_roots
        f1 = self._file("卷/a.md", "# x")
        d2 = os.path.join(self.root, "卷")
        win.files = [{"path": f1}, None, {"path": d2}, {"path": os.path.join(self.root, "缺")}]
        win.d_files = [SimpleNamespace(get=mock.MagicMock(side_effect=RuntimeError("bad"))),
                       {"path": ""}]
        with mock.patch.object(Sh.core, "OUTPUT_DIR", d2), \
                mock.patch.object(Sh.core, "custom_output_dir", return_value=d2):
            roots = win._privacy_cache_roots()
        self.assertIn(os.path.abspath(d2), roots)
        self.assertEqual(roots.count(os.path.abspath(d2)), 1)
        # _open_privacy_dialog：有/无 last_message
        pd = SimpleNamespace(last_message="", exec=mock.MagicMock())
        with mock.patch.object(Sh, "PrivacyDialog", return_value=pd):
            win._open_privacy_dialog()
        pd.last_message = "已清理 1 项"
        with mock.patch.object(Sh, "PrivacyDialog", return_value=pd):
            win._open_privacy_dialog()
        self.assertIn("已清理 1 项", win.status.left.text())
        # _open_about_dialog：正常 / custom_output_dir 异常
        with mock.patch.object(Sh, "AboutDialog") as ad, \
                mock.patch.object(Sh.core, "custom_output_dir", return_value=out_dir):
            win._open_about_dialog()
        self.assertTrue(ad.return_value.exec.called)
        with mock.patch.object(Sh, "AboutDialog") as ad2, \
                mock.patch.object(Sh.core, "custom_output_dir", side_effect=RuntimeError("x")):
            win._open_about_dialog()
        self.assertTrue(ad2.called)
        # _open_guide_dialog：正常 / exec 抛错也要清 _guide_dialog
        with mock.patch.object(Sh, "GuideDialog"):
            win._open_guide_dialog()
        self.assertIsNone(win._guide_dialog)
        bad_guide = mock.MagicMock()
        bad_guide.exec.side_effect = RuntimeError("boom")
        with mock.patch.object(Sh, "GuideDialog", return_value=bad_guide):
            with self.assertRaises(RuntimeError):
                win._open_guide_dialog()
        self.assertIsNone(win._guide_dialog)

    def test_selfcheck_dialog_runs(self):
        import ui_qt.main_window_shell as Sh
        win = self._make_window()

        class _Sync:
            def __init__(self, target=None, args=(), kwargs=None, daemon=None, **kw):
                self._t = target

            def start(self):
                self._t()

        outer = self

        class _FakeQDialog(QtWidgets.QDialog):
            def exec(self):
                deadline = time.time() + 2.0
                while time.time() < deadline:
                    outer.app.processEvents()
                    time.sleep(0.02)
                    txt = self.findChildren(QtWidgets.QPlainTextEdit)
                    if txt and txt[0].toPlainText():
                        break
                return 0

        for effect in (("48 项通过", 0), ("1 项失败", 2),
                       RuntimeError("no selftest")):
            kwargs = {"side_effect": effect} if isinstance(effect, Exception) \
                else {"return_value": effect}
            with mock.patch.object(Sh.threading, "Thread", _Sync), \
                    mock.patch.object(Sh.app_selfcheck, "run_selfcheck", **kwargs), \
                    mock.patch.object(Sh.QtWidgets, "QDialog", _FakeQDialog):
                win._open_selfcheck_dialog()

    def test_selfcheck_poll_empty_and_stale_generation(self):
        """poll：队列空（worker 还没出结果）→ 直接返回；重跑后旧代际结果 → 丢弃。"""
        import threading
        import ui_qt.main_window_shell as Sh
        win = self._make_window()
        gates = []

        def slow_run():
            ev = threading.Event()
            gates.append(ev)
            ev.wait(3.0)
            return ("自检结果", 0)

        class _FakeQDialog(QtWidgets.QDialog):
            def exec(self):
                time.sleep(0.25)
                QtWidgets.QApplication.processEvents()      # tick：q 空 → except queue.Empty
                btn = [b for b in self.findChildren(QtWidgets.QPushButton)
                       if b.text() == "重新运行"][0]
                btn.click()                                  # 第二次 start_run → state.gen=2
                deadline = time.time() + 1.0
                while len(gates) < 2 and time.time() < deadline:
                    time.sleep(0.01)
                gates[0].set()                               # 先放行 gen1（旧代际）
                time.sleep(0.05)
                deadline = time.time() + 1.0
                while time.time() < deadline:
                    QtWidgets.QApplication.processEvents()   # 定时器取到 gen1 → 过期丢弃
                    time.sleep(0.02)
                if len(gates) > 1:
                    gates[-1].set()                          # 再放行 gen2（新代际）
                done = False
                deadline = time.time() + 2.0
                while time.time() < deadline:
                    QtWidgets.QApplication.processEvents()  # 取到 gen2 → 正常显示
                    if any(lab.text() == "全部通过"
                           for lab in self.findChildren(QtWidgets.QLabel)):
                        done = True
                        break
                    time.sleep(0.02)
                if not done:
                    raise AssertionError("第二次自检结果未在超时内显示")
                return 0

        with mock.patch.object(Sh.app_selfcheck, "run_selfcheck", side_effect=slow_run), \
                mock.patch.object(Sh.QtWidgets, "QDialog", _FakeQDialog):
            win._open_selfcheck_dialog()


if __name__ == "__main__":
    unittest.main(verbosity=2)
