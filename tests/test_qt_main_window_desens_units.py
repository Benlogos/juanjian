# -*- coding: utf-8 -*-
"""主窗脱敏/模型混入（ui_qt/main_window_desens.py）分支单测（覆盖率提升）。

在离屏真实 `MainWindow` 上直接调混入方法：规则/手工清单/模型辅助/预览/队列事件全部打桩，
覆盖守卫、降级与出错分支。缺 PySide6 时整文件跳过。
"""
from __future__ import annotations

import os
import sys
import tempfile
import types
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


class _Sync:
    def __init__(self, target=None, args=(), kwargs=None, **kw):
        self._t, self._a, self._k = target, args, kwargs or {}

    def start(self):
        if self._t:
            self._t(*self._a, **self._k)


@unittest.skipUnless(HAS_QT, "未安装 PySide6")
class MainWindowDesensEdgeTests(unittest.TestCase):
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
        # 安全网：测试里真实的「用系统默认程序打开」（os.startfile）一律打桩——
        # 无 .md 关联的 Windows（如 CI runner）会弹「打开方式」对话框并阻塞（CI 偶发卡死根因）；
        # 个别用例再在自己的 with 里覆盖返回值。
        self._open_path_patch = mock.patch.object(
            __import__("mineru_core"), "open_path", return_value=False)
        self._open_path_patch.start()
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
        self._open_path_patch.stop()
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

    def _file(self, name, content="# x"):
        p = os.path.join(self.root, name)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        if isinstance(content, bytes):
            with open(p, "wb") as fh:
                fh.write(content)
        else:
            with open(p, "w", encoding="utf-8") as fh:
                fh.write(content)
        return p

    # ---- 档位 / 规则摘要 / 开关 -------------------------------------------
    def test_level_summary_and_toggles(self):
        win = self._make_window()
        # 索引越界 → 回落 soft
        with mock.patch.object(win.desens_level, "currentIndex", return_value=99):
            self.assertEqual(win._level_code_from_index(), "soft")
        # 无 label 属性 → 直接返回
        holder = win.desens_rule_label
        del win.desens_rule_label
        try:
            win._refresh_rule_summary()
        finally:
            win.desens_rule_label = holder
        old_meta = win._rule_meta
        win._rule_meta = []
        win._refresh_rule_summary()
        self.assertIn("规则元数据不可用", win.desens_rule_label.text())
        win._rule_meta = old_meta
        # 档位变化：抑制时不生效
        win._suppress_opts_change = True
        win._on_desens_level_changed(1)
        win._suppress_opts_change = False
        with mock.patch.object(win, "_on_desens_opts_changed") as oc:
            win._on_desens_level_changed(1)
        self.assertTrue(oc.called)
        # 映射表开关：批量中恢复原状态；空闲时更新警示
        win.desensing = True
        win.desens_map_switch.setChecked(False)
        win._on_map_toggled(True)
        self.assertFalse(win.desens_map_switch.isChecked())
        self.assertTrue(win.desens_map_warn.isHidden())
        win._on_map_toggled(False)
        self.assertFalse(win.desens_map_warn.isHidden())
        win.desensing = False
        with mock.patch.object(win, "_on_desens_opts_changed") as oc2:
            win._on_map_toggled(True)
        self.assertTrue(oc2.called)
        win._suppress_opts_change = True
        win._on_desens_opts_changed()
        win._suppress_opts_change = False
        # 选项变化后的预览重算分流
        win._pv_target_path = ""
        win._on_desens_opts_changed()                 # 无目标 → 直接返回
        win._pv_target_path = "x.md"
        win.desensing = True
        win._on_desens_opts_changed()
        self.assertTrue(win._pv_repreview_pending)
        win.desensing = False
        win.d_files = []
        win._on_desens_opts_changed()                 # 目标已不在列表 → 清空
        self.assertEqual(win._pv_target_path, "")
        win.d_files = [{"path": "x.md", "status": "待脱敏"}]
        win._pv_target_path = "x.md"
        with mock.patch.object(win, "on_desens_preview") as pv:
            win._on_desens_opts_changed()
        self.assertTrue(pv.called)

    def test_manual_rules_and_apply_state(self):
        import ui_qt.main_window_desens as D
        win = self._make_window()
        with mock.patch.object(D.manual_rules, "save_rules", return_value=False):
            self.assertFalse(win._save_manual_rules())
        win._flush_log()
        self.assertIn("手工清单保存失败", win.log_panel.toPlainText())
        self.assertFalse(win._set_manual_rule("  ", "mask"))
        win.d_terms = ["待改名"]
        with mock.patch.object(win, "_on_desens_opts_changed"), \
                mock.patch.object(D.manual_rules, "save_rules", return_value=True):
            self.assertTrue(win._set_manual_rule("待改名", "mask"))
        self.assertNotIn("待改名", win.d_terms)
        self.assertTrue(any(m.get("term") == "待改名" for m in win.d_keep))
        with mock.patch.object(win, "_set_manual_rule") as smr:
            win._remove_manual_rule("待改名")
        smr.assert_called_with("待改名", "auto")
        # _apply_rule_state：非法 level 回落 soft；keep 变化触发保存；model 开关
        with mock.patch.object(win, "_on_desens_opts_changed"), \
                mock.patch.object(win, "_save_manual_rules") as save:
            win._apply_rule_state({
                "level": "不存在的档", "enable": {"r1": 1, "r2": 0},
                "judicial": True, "gov": True, "terms": ["甲", "", "乙"],
                "keep": [{"term": "甲", "action": "mask"}], "model": True})
        self.assertEqual(win.d_level, "soft")
        self.assertTrue(win.d_judicial and win.d_gov and win.d_model)
        self.assertEqual(win.d_terms, ["甲", "乙"])
        self.assertTrue(save.called)
        # 同 keep 不再保存
        with mock.patch.object(win, "_on_desens_opts_changed"), \
                mock.patch.object(win, "_save_manual_rules") as save2:
            win._apply_rule_state({"level": "soft", "keep": win.d_keep})
        self.assertFalse(save2.called)

    # ---- 模型提示 / 估算 --------------------------------------------------
    def test_model_prompt_eta_and_should_prompt(self):
        import ui_qt.main_window_desens as D
        win = self._make_window()
        with mock.patch.object(D.app_cfg, "get_model_prompt", side_effect=RuntimeError("x")):
            self.assertEqual(win._model_prompt_mode(), "ask")
        with mock.patch.object(D.app_cfg, "get_model_prompt", return_value="never"):
            self.assertEqual(win._model_prompt_mode(), "never")
        with mock.patch.object(D.app_cfg, "set_model_prompt"), \
                mock.patch.object(D.app_cfg, "save_gui_config"), \
                mock.patch.object(D.app_cfg, "get_model_prompt", return_value="never"):
            win._set_model_prompt("never")
        with mock.patch.object(D.app_cfg, "set_model_prompt"), \
                mock.patch.object(D.app_cfg, "save_gui_config", side_effect=OSError("ro")):
            win._set_model_prompt("never")
        # _model_eta_text
        self.assertEqual(win._model_eta_text(os.path.join(self.root, "无.md")), "")
        small = self._file("小.md", "汉字" * 10)
        big = self._file("大.md", "x" * 40000)
        fake_db = types.ModuleType("detars_bridge")
        fake_db.runtime_label = lambda: "GPU 加速（DirectML）"
        with mock.patch.dict(sys.modules, {"detars_bridge": fake_db}):
            txt = win._model_eta_text(small)
        self.assertIn("GPU 加速", txt)
        fake_db2 = types.ModuleType("detars_bridge")
        fake_db2.runtime_label = lambda: "CPU"
        with mock.patch.dict(sys.modules, {"detars_bridge": fake_db2}):
            self.assertIn("CPU", win._model_eta_text(small))
            self.assertIn("分钟", win._model_eta_text(big))
        fake_db3 = types.ModuleType("detars_bridge")
        fake_db3.runtime_label = lambda: (_ for _ in ()).throw(RuntimeError("x"))
        with mock.patch.dict(sys.modules, {"detars_bridge": fake_db3}):
            self.assertIn("CPU", win._model_eta_text(small))
        # _should_prompt_model
        self.assertFalse(win._should_prompt_model(""))
        win.d_model = True
        self.assertFalse(win._should_prompt_model(small))
        win.d_model = False
        with mock.patch.object(win, "_model_running", return_value=True):
            self.assertFalse(win._should_prompt_model(small))
        with mock.patch.object(win, "_model_running", return_value=False), \
                mock.patch.object(win, "_model_prompt_mode", return_value="never"):
            self.assertFalse(win._should_prompt_model(small))
        win._model_asked = {win._file_key(small)}
        with mock.patch.object(win, "_model_prompt_mode", return_value="ask"):
            self.assertFalse(win._should_prompt_model(small))
        win._model_asked = set()
        with mock.patch.object(D.app_detars, "candidate_info", side_effect=RuntimeError("x")):
            self.assertFalse(win._should_prompt_model(small))
        with mock.patch.object(D.app_detars, "candidate_info",
                               return_value={"has_bridge": True, "env_ok": False}):
            self.assertFalse(win._should_prompt_model(small))
        with mock.patch.object(D.app_detars, "candidate_info",
                               return_value={"has_bridge": True, "env_ok": True,
                                             "has_candidates": True}):
            self.assertFalse(win._should_prompt_model(small))
        with mock.patch.object(D.app_detars, "candidate_info",
                               return_value={"has_bridge": True, "env_ok": True,
                                             "has_candidates": False}):
            self.assertTrue(win._should_prompt_model(small))
        # _ask_model_assist
        with mock.patch.object(D.ModelAssistPromptDialog, "ask",
                               return_value=(True, False, True)):
            self.assertEqual(win._ask_model_assist(small), (True, False, True))
        with mock.patch.object(D.ModelAssistPromptDialog, "ask",
                               side_effect=RuntimeError("boom")):
            self.assertEqual(win._ask_model_assist(small), (True, False, False))

    # ---- 预览 / 脱敏 主流程 ------------------------------------------------
    def test_on_preview_clicked_and_preview(self):
        import ui_qt.main_window_desens as D
        win = self._make_window()
        win.desensing = True
        win._on_preview_clicked()
        self.assertTrue(win._pv_repreview_pending)
        win._pv_repreview_pending = False
        win.desensing = False
        win.d_files = []
        win._on_preview_clicked()
        self.assertIn("先添加并选中一个 Markdown", win.status.left.text())
        md = self._file("案/卷.md")
        win.d_files = [{"path": md, "status": "待脱敏"}]
        win.desens_table.set_rows([["卷.md", "待脱敏"]])
        # 询问拒绝 → 不预览
        with mock.patch.object(win, "_should_prompt_model", return_value=True), \
                mock.patch.object(win, "_ask_model_assist", return_value=(False, False, False)), \
                mock.patch.object(win, "on_desens_preview") as pv:
            win._on_preview_clicked()
        self.assertFalse(pv.called)
        # 询问同意：用模型 + 永不再问 → 记住设置并后台生成
        with mock.patch.object(win, "_should_prompt_model", return_value=True), \
                mock.patch.object(win, "_ask_model_assist", return_value=(True, True, True)), \
                mock.patch.object(win, "_set_model_prompt") as smp, \
                mock.patch.object(win, "on_desens_preview") as pv2, \
                mock.patch.object(win, "_set_model_enabled") as sme, \
                mock.patch.object(win, "_start_model_generation") as smg:
            win._on_preview_clicked()
        self.assertTrue(pv2.called and smp.called and sme.called and smg.called)
        # on_desens_preview：批量中挂起 / 无文件提示 / 正常启动线程
        win.desensing = True
        win.on_desens_preview()
        self.assertTrue(win._pv_repreview_pending)
        win.desensing = False
        win.d_files = []
        win.on_desens_preview()
        self.assertIn("先添加并选中一个 Markdown", win.status.left.text())
        win.d_files = [{"path": md, "status": "待脱敏"}]
        win._pv_repreview_pending = False
        with mock.patch.object(D.threading, "Thread", _Sync), \
                mock.patch.object(D.app_desens, "run_preview_worker") as worker:
            win.on_desens_preview()
        self.assertTrue(worker.called)
        self.assertTrue(win.desensing)
        self.assertEqual(win._pv_target_path, md)
        win.desensing = False

    def test_on_desens_run_and_confirm_model(self):
        import ui_qt.main_window_desens as D
        win = self._make_window()
        win.desensing = True
        win.on_desens_run()
        win.desensing = False
        win.d_files = [{"path": "a.md", "status": "完成"}]
        win.on_desens_run()
        self.assertIn("没有待脱敏的文件", win.status.left.text())
        md = self._file("案/卷.md")
        win.d_files = [{"path": md, "status": "待脱敏"}]
        with mock.patch.object(win, "_confirm_model_running", return_value=False):
            win.on_desens_run()
        # 正常：选项读取一个成功一个失败 + 映射表开关提示
        md2 = self._file("案/卷2.md")
        win.d_files = [{"path": md, "status": "待脱敏"}, {"path": md2, "status": "待脱敏"}]
        win.desens_map_switch.setChecked(True)
        calls = {"n": 0}

        def fake_opts(p):
            calls["n"] += 1
            if calls["n"] == 2:
                raise RuntimeError("bad opts")
            return {"mode": "redact"}

        with mock.patch.object(win, "_confirm_model_running", return_value=True), \
                mock.patch.object(win, "_desens_opts", side_effect=fake_opts), \
                mock.patch.object(D.core, "custom_output_dir", return_value=""), \
                mock.patch.object(D.threading, "Thread", _Sync), \
                mock.patch.object(D.app_desens, "run_desens_worker") as worker:
            win.on_desens_run()
        self.assertTrue(worker.called)
        self.assertTrue(win.desensing)
        win._flush_log()
        self.assertIn("读取脱敏选项失败", win.log_panel.toPlainText())
        win.desensing = False
        # _confirm_model_running
        self.assertTrue(win._confirm_model_running(win.d_files))
        with mock.patch.object(win, "_model_running", return_value=True), \
                mock.patch.object(win, "_model_path", md2):
            self.assertTrue(win._confirm_model_running([{"path": md}]))   # 别的文件在跑
            with mock.patch.object(D.app_detars, "candidate_info",
                                   return_value={"has_candidates": True}):
                self.assertTrue(win._confirm_model_running([{"path": md2}]))
            with mock.patch.object(D.app_detars, "candidate_info",
                                   side_effect=RuntimeError("x")):
                self.assertTrue(win._confirm_model_running([{"path": md2}]))
            with mock.patch.object(D.app_detars, "candidate_info",
                                   return_value={"has_candidates": False}), \
                    mock.patch.object(QtWidgets.QMessageBox, "question",
                                      return_value=QtWidgets.QMessageBox.Yes):
                self.assertTrue(win._confirm_model_running([{"path": md2}]))
            with mock.patch.object(D.app_detars, "candidate_info",
                                   return_value={"has_candidates": False}), \
                    mock.patch.object(QtWidgets.QMessageBox, "question",
                                      return_value=QtWidgets.QMessageBox.No):
                self.assertFalse(win._confirm_model_running([{"path": md2}]))

    def test_preview_needs_recompute_and_resume(self):
        import ui_qt.main_window_desens as D
        win = self._make_window()
        self.assertFalse(win._preview_needs_recompute())
        win._pv_target_path = "a.md"
        win._last_preview = (object(), "a.md")
        win._pv_repreview_pending = True
        self.assertTrue(win._preview_needs_recompute())
        win._pv_repreview_pending = False
        win._last_preview = (object(), "b.md")
        self.assertTrue(win._preview_needs_recompute())
        win._last_preview = (object(), "a.md")
        with mock.patch.object(D.app_desens, "opts_fingerprint", side_effect=RuntimeError("x")):
            self.assertFalse(win._preview_needs_recompute())
        win._pv_opts_sig = "sig"
        with mock.patch.object(win, "_desens_opts", return_value={}), \
                mock.patch.object(D.app_desens, "opts_fingerprint", return_value="new"):
            self.assertTrue(win._preview_needs_recompute())
        with mock.patch.object(win, "_desens_opts", return_value={}), \
                mock.patch.object(D.app_desens, "opts_fingerprint", return_value="sig"):
            self.assertFalse(win._preview_needs_recompute())
        # _resume_pending_preview
        win.desensing = True
        win._resume_pending_preview()
        win.desensing = False
        win._pv_repreview_pending = True
        win._last_preview = (object(), "b.md")
        with mock.patch.object(win, "on_desens_preview") as pv:
            win._resume_pending_preview()
        self.assertTrue(pv.called)
        self.assertFalse(win._pv_repreview_pending)

    # ---- 文件行 / 右键菜单 -------------------------------------------------
    def test_desens_rows_and_menus(self):
        import ui_qt.main_window_desens as D
        win = self._make_window()
        md = self._file("案/卷.md")
        win.d_files = [{"path": md, "status": "待脱敏"}]
        win.desens_table.set_rows([["卷.md", "待脱敏"]])
        win.desens_table.select_row(0)
        # 双击：越界返回 / 空路径返回 / 打开成功失败
        win._on_desens_item_double_clicked()
        win.d_files = [{"path": "", "status": "待脱敏"}]
        win._on_desens_item_double_clicked()
        win.d_files = [{"path": md, "status": "待脱敏"}]
        with mock.patch.object(D.core, "open_path", return_value=True):
            win._on_desens_item_double_clicked()
        self.assertIn("已用默认程序打开", win.status.left.text())
        with mock.patch.object(D.core, "open_path", return_value=False):
            win._on_desens_item_double_clicked()
        self.assertIn("打不开文件", win.status.left.text())
        bad_idx = SimpleNamespace(isValid=lambda: True,
                                  row=lambda: (_ for _ in ()).throw(ValueError("x")))
        win._on_desens_item_double_clicked(bad_idx)
        out_idx = SimpleNamespace(isValid=lambda: True, row=lambda: 99)
        win._on_desens_item_double_clicked(out_idx)     # 行越界 → 直接返回（不打开）
        # _open_desens_file_dir
        win._open_desens_file_dir(99)
        with mock.patch.object(D.core, "open_path", return_value=True):
            win._open_desens_file_dir(0)
        self.assertIn("已打开所在目录", win.status.left.text())
        with mock.patch.object(D.core, "open_path", return_value=False):
            win._open_desens_file_dir(0)
        self.assertIn("所在目录打不开", win.status.left.text())
        with mock.patch.object(D.core, "open_path", return_value=True):
            win._open_desens_file_dir(0)
        # _on_desens_review_row / _on_desens_preview_row
        win._on_desens_review_row(-1)
        win._on_desens_preview_row(-1)
        with mock.patch.object(win, "_on_desens_entity_review") as er, \
                mock.patch.object(win, "_on_preview_clicked") as pv, \
                mock.patch.object(win.desens_table, "select_row") as sel:
            win._on_desens_review_row(0)
            win._on_desens_preview_row(0)
        self.assertTrue(er.called and pv.called and sel.call_count == 2)
        # _on_desens_model_assist_row
        win._on_desens_model_assist_row(-1)
        win.d_files = [{"path": "", "status": "待脱敏"}]
        win._on_desens_model_assist_row(0)
        win.d_files = [{"path": md, "status": "待脱敏"}]
        with mock.patch.object(win, "_model_running", return_value=True):
            win._on_desens_model_assist_row(0)
        with mock.patch.object(win, "_model_running", return_value=False), \
                mock.patch.object(D.app_detars, "candidate_info",
                                  side_effect=RuntimeError("boom")):
            win._on_desens_model_assist_row(0)
        self.assertIn("模型辅助不可用", win.status.left.text())
        with mock.patch.object(win, "_model_running", return_value=False), \
                mock.patch.object(D.app_detars, "candidate_info",
                                  return_value={"has_candidates": True}), \
                mock.patch.object(win, "_set_model_enabled") as sme, \
                mock.patch.object(win, "_on_desens_opts_changed") as oc:
            win._pv_target_path = md
            win._on_desens_model_assist_row(0)
        self.assertTrue(sme.called and oc.called)
        with mock.patch.object(win, "_model_running", return_value=False), \
                mock.patch.object(D.app_detars, "candidate_info",
                                  return_value={"has_candidates": False,
                                                "has_bridge": True, "env_ok": True}), \
                mock.patch.object(win, "_set_model_enabled"), \
                mock.patch.object(win, "_start_model_generation") as smg:
            win._on_desens_model_assist_row(0)
        self.assertTrue(smg.called)
        # build_desens_menu / _desens_menu_at
        self.assertIsNone(win.build_desens_menu(-1))
        win.d_files = [{"path": md, "status": "完成"}]
        m_done = win.build_desens_menu(0)
        self.assertEqual(len([a for a in m_done.actions() if not a.isSeparator()]), 1)
        win.d_files = [{"path": md, "status": "待脱敏"}]
        win.desensing = True
        m_busy = win.build_desens_menu(0)
        self.assertGreater(len(m_busy.actions()), 1)
        win.desensing = False
        # _desens_menu_at：无行 / 菜单 None / 正常
        with mock.patch.object(win.desens_table, "indexAt",
                               return_value=SimpleNamespace(isValid=lambda: False)):
            win._desens_menu_at(QtCore.QPoint(1, 1))
        with mock.patch.object(win.desens_table, "indexAt",
                               return_value=SimpleNamespace(isValid=lambda: True, row=lambda: 0)), \
                mock.patch.object(win, "build_desens_menu", return_value=None):
            win._desens_menu_at(QtCore.QPoint(1, 1))
        fake_menu = mock.MagicMock()
        with mock.patch.object(win.desens_table, "indexAt",
                               return_value=SimpleNamespace(isValid=lambda: True, row=lambda: 0)), \
                mock.patch.object(win, "build_desens_menu", return_value=fake_menu), \
                mock.patch.object(win.desens_table, "select_row"):
            win._desens_menu_at(QtCore.QPoint(1, 1))
        self.assertTrue(fake_menu.exec.called and fake_menu.deleteLater.called)

    # ---- 模型状态 / 生成 / 停止 --------------------------------------------
    def test_model_ui_generation_and_stop(self):
        import ui_qt.main_window_desens as D
        win = self._make_window()
        md = self._file("案/卷.md")
        win.d_files = [{"path": md, "status": "待脱敏"}]
        # _model_running
        self.assertFalse(win._model_running())
        fake_proc = SimpleNamespace(poll=lambda: None)
        win._model_proc = fake_proc
        self.assertTrue(win._model_running())
        bad_proc = SimpleNamespace(poll=lambda: (_ for _ in ()).throw(RuntimeError("x")))
        win._model_proc = bad_proc
        self.assertFalse(win._model_running())
        win._model_proc = None
        # _refresh_model_ui：无控件属性直接返回
        holder = win.desens_model_status
        del win.desens_model_status
        try:
            win._refresh_model_ui()
        finally:
            win.desens_model_status = holder
        # 正在运行：目标与运行文件不同 / 相同
        win._model_proc = fake_proc
        win._model_path = md
        win._model_progress = 40
        other = self._file("案/其他.md")
        win.d_files = [{"path": other, "status": "待脱敏"}]
        win.desens_table.set_rows([["其他.md", "待脱敏"]])
        win._refresh_model_ui()
        self.assertIn("正在为", win.desens_model_status.text())
        win.d_files = [{"path": md, "status": "待脱敏"}]
        win._model_message = ""
        win._refresh_model_ui()
        self.assertIn("正在后台补候选", win.desens_model_status.text())
        win._model_proc = None
        # 未运行：无目标 / 环境不可用 / 有候选 / 有历史进度 / 全新
        win.d_files = []
        win._refresh_model_ui()
        self.assertIn("先在左侧选中", win.desens_model_status.text())
        md2 = self._file("案/卷2.md")
        win.d_files = [{"path": md2, "status": "待脱敏"}]
        win.desens_table.set_rows([["卷2.md", "待脱敏"]])
        with mock.patch.object(D.app_detars, "candidate_info",
                               return_value={"has_bridge": False, "env_ok": False,
                                             "env_msg": "缺环境"}):
            win._refresh_model_ui()
        self.assertEqual(win.desens_model_status.text(), "缺环境")
        with mock.patch.object(D.app_detars, "candidate_info",
                               return_value={"has_bridge": True, "env_ok": True,
                                             "has_candidates": True, "auto_n": 2,
                                             "review_n": 0}):
            win._refresh_model_ui()
        self.assertIn("已有候选", win.desens_model_status.text())
        with mock.patch.object(D.app_detars, "candidate_info",
                               return_value={"has_bridge": True, "env_ok": True,
                                             "has_candidates": False, "progress_pct": 30}):
            win._refresh_model_ui()
        self.assertIn("继续生成", win.desens_model_status.text())
        with mock.patch.object(D.app_detars, "candidate_info",
                               return_value={"has_bridge": True, "env_ok": True,
                                             "has_candidates": False, "progress_pct": 0}):
            win._refresh_model_ui()
        self.assertIn("还没跑过模型", win.desens_model_status.text())
        # _on_model_toggled：忙时恢复 / 关闭 / 开启并自动生成
        win.desensing = True
        win.desens_model_switch.setChecked(False)
        win._on_model_toggled(True)
        self.assertFalse(win.desens_model_switch.isChecked())
        win.desensing = False
        win._pv_target_path = md2
        with mock.patch.object(win, "_on_desens_opts_changed") as oc:
            win._on_model_toggled(False)
        self.assertTrue(oc.called)
        with mock.patch.object(win, "_maybe_auto_generate") as mag, \
                mock.patch.object(win, "_on_desens_opts_changed"):
            win._on_model_toggled(True)
        self.assertTrue(mag.called)
        # _maybe_auto_generate 分支
        self.assertFalse(win._maybe_auto_generate(""))
        with mock.patch.object(win, "_model_running", return_value=True):
            self.assertFalse(win._maybe_auto_generate(md2))
        with mock.patch.object(D.app_detars, "candidate_info", side_effect=RuntimeError("x")):
            self.assertFalse(win._maybe_auto_generate(md2))
        with mock.patch.object(D.app_detars, "candidate_info",
                               return_value={"has_candidates": True}):
            self.assertFalse(win._maybe_auto_generate(md2))
        with mock.patch.object(D.app_detars, "candidate_info",
                               return_value={"has_candidates": False, "has_bridge": True,
                                             "env_ok": True}), \
                mock.patch.object(win, "_start_model_generation", return_value=True):
            self.assertTrue(win._maybe_auto_generate(md2))
        # _start_model_generation
        self.assertFalse(win._start_model_generation("", auto=False))
        self.assertFalse(win._start_model_generation("", auto=True))
        with mock.patch.object(D.app_detars, "start_generation", return_value=(None, "启动失败")):
            self.assertFalse(win._start_model_generation(md2, auto=True))
        self.assertIn("模型候选自动生成失败", win.status.left.text())
        with mock.patch.object(D.app_detars, "start_generation",
                               return_value=(fake_proc, "")):
            self.assertTrue(win._start_model_generation(md2, auto=False))
        self.assertIs(win._model_proc, fake_proc)
        self.assertEqual(win._model_path, md2)
        # 运行中再次调用 → False
        self.assertFalse(win._start_model_generation(md2, auto=True))
        # _on_model_generate
        win._model_proc = None
        with mock.patch.object(win, "_start_model_generation") as smg2:
            win._on_model_generate()
        self.assertTrue(smg2.called)
        win._model_proc = fake_proc
        with mock.patch.object(win, "_start_model_generation") as smg3:
            win._on_model_generate()
        self.assertFalse(smg3.called)
        # _on_model_stop
        win._model_proc = None
        win._on_model_stop()
        win._flush_log()
        self.assertIn("模型没在跑", win.log_panel.toPlainText())
        win._model_proc = fake_proc
        with mock.patch.object(D.app_detars, "stop_process", return_value=True):
            win._on_model_stop()
        with mock.patch.object(D.app_detars, "stop_process", return_value=False):
            win._on_model_stop()
        win._flush_log()
        self.assertIn("终止失败", win.log_panel.toPlainText())
        win._model_proc = None

    def test_drain_model_events(self):
        import ui_qt.main_window_desens as D
        win = self._make_window()
        md = self._file("案/卷.md")
        win._model_path = md
        win._pv_target_path = ""
        fake_proc = SimpleNamespace(poll=lambda: None)
        win._model_proc = fake_proc
        win._model_q.put(("model_progress", {"pct": "bad"}))
        win._model_q.put(("model_progress", {"pct": 55}))
        win._model_q.put(("model_line", ""))
        win._model_q.put(("model_line", "日志行"))
        win._drain_model()
        self.assertEqual(win._model_progress, 55)
        win._flush_log()
        self.assertIn("日志行", win.log_panel.toPlainText())
        # model_ok：有候选并触发预览刷新
        win._pv_target_path = md
        with mock.patch.object(D.app_detars, "candidate_info",
                               return_value={"auto_n": 2, "review_n": 1}), \
                mock.patch.object(win, "_on_desens_opts_changed") as oc:
            win._model_q.put(("model_ok", None))
            win._drain_model()
        self.assertTrue(oc.called)
        self.assertTrue(win.d_model)
        # model_err + model_exit（payload 非法）
        win._model_q.put(("model_err", None))
        win._model_q.put(("model_exit", "not-int"))
        win._drain_model()
        win._flush_log()
        self.assertIn("模型生成失败", win.log_panel.toPlainText())
        self.assertIsNone(win._model_proc)
        # 正常退出码 0
        win._model_q.put(("model_exit", 0))
        win._drain_model()

    # ---- 预览上屏 / 别名表 / 预览窗 ----------------------------------------
    def test_show_preview_and_alias_handling(self):
        import ui_qt.main_window_desens as D
        win = self._make_window()
        res = SimpleNamespace(suspects=[{"text": "疑似甲"}, {"text": "疑似乙"}])
        path = self._file("卷.md")

        def fake_summary(r):
            return {"selfcheck": "ok", "selfcheck_text": "通过", "is_mark": False,
                    "stats": {"姓名": 2}, "total": 2}

        with mock.patch.object(D, "apply_preview_formats"), \
                mock.patch.object(D, "preview_summary", side_effect=fake_summary), \
                mock.patch.object(D, "alias_rows", return_value=(["代号", "原文"], [["a", "b"]])):
            win._show_preview(res, path)
        self.assertIn("预览完成", win.status.left.text())
        self.assertNotIn("仅标注", win.desens_status.text())
        # 仅标注模式 + 预览窗刷新失败被吞
        def fake_summary2(r):
            return {"selfcheck": "ok", "selfcheck_text": "通过", "is_mark": True,
                    "stats": {}, "total": 1}

        dlg = mock.MagicMock()
        dlg.isVisible.return_value = True
        dlg.update_result.side_effect = RuntimeError("boom")
        win._preview_dialog = dlg
        with mock.patch.object(D, "apply_preview_formats"), \
                mock.patch.object(D, "preview_summary", side_effect=fake_summary2), \
                mock.patch.object(D, "alias_rows", return_value=([], [])):
            win._show_preview(res, path)
        self.assertIn("仅标注", win.desens_status.text())
        win._preview_dialog = None
        # 无 suspects 分支
        with mock.patch.object(D, "apply_preview_formats"), \
                mock.patch.object(D, "preview_summary", side_effect=fake_summary), \
                mock.patch.object(D, "alias_rows", return_value=([], [])):
            win._show_preview(SimpleNamespace(suspects=[]), path)
        # _locate_alias_row / _on_alias_selected / _on_alias_clicked
        win._last_preview = None
        win._locate_alias_row(0)
        win._on_alias_selected()
        win._on_alias_clicked()
        win._last_preview = (res, path)
        fake_table = mock.MagicMock()
        fake_table._model.row.return_value = []
        old_table = win.desens_alias_table
        win.desens_alias_table = fake_table
        try:
            win._locate_alias_row(0)                     # 空行 → 返回
            fake_table._model.row.return_value = ["别名甲", "原名甲"]
            with mock.patch.object(D, "preview_summary", side_effect=fake_summary), \
                    mock.patch.object(D, "cell_text", side_effect=lambda x: str(x)), \
                    mock.patch.object(D, "entity_needles", return_value=["甲"]), \
                    mock.patch.object(D, "locate_any") as la:
                win._locate_alias_row(0)
                win._locate_alias_row(0, advance=True)
            self.assertTrue(la.called)
            # 选中 / 点击逻辑
            fake_table.selected_row.return_value = -1
            win._on_alias_selected()
            fake_table.selected_row.return_value = 3
            win._alias_located_row = 3
            with mock.patch.object(win, "_locate_alias_row") as loc:
                win._on_alias_selected()
            self.assertFalse(loc.called)
            fake_table.selected_row.return_value = 2
            win._alias_located_row = -1
            with mock.patch.object(win, "_locate_alias_row") as loc2:
                win._on_alias_selected()
            self.assertTrue(loc2.called)
            fake_table.selected_row.return_value = -1
            win._on_alias_clicked()
            fake_table.selected_row.return_value = 4
            win._alias_located_row = 1
            with mock.patch.object(win, "_locate_alias_row") as loc3:
                win._on_alias_clicked()
            self.assertTrue(loc3.called)
            win._alias_located_row = 4
            win._alias_press_prev_row = 4
            with mock.patch.object(win, "_locate_alias_row") as loc4:
                win._on_alias_clicked()
            self.assertEqual(loc4.call_args.kwargs, {"advance": True})
            win._alias_press_prev_row = 0
            with mock.patch.object(win, "_locate_alias_row") as loc5:
                win._on_alias_clicked()
            self.assertFalse(loc5.called)
        finally:
            win.desens_alias_table = old_table
        # _build_preview_dialog / _open_preview_dialog
        win._last_preview = None
        self.assertIsNone(win._build_preview_dialog())
        win._open_preview_dialog()
        self.assertIn("先点「预览改动」", win.status.left.text())
        win._last_preview = (res, path)
        fake_pv = mock.MagicMock()
        with mock.patch.object(D, "PreviewDialog", return_value=fake_pv) as pv_cls:
            win._open_preview_dialog()
        self.assertTrue(pv_cls.called and fake_pv.exec.called and fake_pv.deleteLater.called)
        self.assertIsNone(win._preview_dialog)

    # ---- 队列事件 / 刷新表 -------------------------------------------------
    def test_drain_desens_events(self):
        import ui_qt.main_window_desens as D
        win = self._make_window()
        md = self._file("案/卷.md")
        win.d_files = [{"path": md, "status": "待脱敏"}]
        win._pv_req_id = 5
        win.desensing = True
        # preview_fail：过期请求忽略 / 当前请求 + 可见预览窗报错
        win.desens_q.put(("preview_fail", "过期错误", 4))
        win._drain_desens()
        self.assertTrue(win.desensing)
        dlg = mock.MagicMock()
        dlg.isVisible.return_value = True
        dlg.set_status.side_effect = RuntimeError("x")
        win._preview_dialog = dlg
        win.desens_q.put(("preview_fail", "坏了", 5))
        win._drain_desens()
        self.assertFalse(win.desensing)
        self.assertIn("预览失败：坏了", win.desens_preview.toPlainText())
        win._preview_dialog = None
        # status 事件
        win.desens_q.put(("status", md, "完成"))
        win._drain_desens()
        self.assertEqual(win.d_files[0]["status"], "完成")
        # stat 事件：oplog 抛错被吞
        out = {"main": os.path.join(self.root, "导出/卷.md"), "stats": {"姓名": 1}}
        with mock.patch.object(D.app_desens, "format_stat_messages",
                               return_value=[("完成", "ok")]), \
                mock.patch.object(D.app_desens, "stat_summary", return_value="统计"), \
                mock.patch.object(D.oplog, "record", side_effect=RuntimeError("db")):
            win.desens_q.put(("stat", "卷.md", out))
            win._drain_desens()
        self.assertIn("脱敏完成", win.status.left.text())
        # preview 事件：stale → recompute → 正常 + 挂起重算
        win.desensing = True
        with mock.patch.object(D.app_desens, "preview_result_decision",
                               return_value=("stale", None)):
            win.desens_q.put(("preview", {}))
            win._drain_desens()
        self.assertFalse(win.desensing)
        win.desensing = True
        with mock.patch.object(D.app_desens, "preview_result_decision",
                               return_value=("recompute", None)), \
                mock.patch.object(win, "on_desens_preview") as pv:
            win.desens_q.put(("preview", {}))
            win._drain_desens()
        self.assertTrue(pv.called)
        win.desensing = True
        win._pv_repreview_pending = True
        with mock.patch.object(D.app_desens, "preview_result_decision",
                               return_value=("show", (SimpleNamespace(), md))), \
                mock.patch.object(win, "_show_preview") as sp, \
                mock.patch.object(win, "on_desens_preview") as pv2:
            win.desens_q.put(("preview", {}))
            win._drain_desens()
        self.assertTrue(sp.called and pv2.called)
        # done 事件：部分成功 + 恢复挂起预览
        win.desensing = True
        with mock.patch.object(win, "_resume_pending_preview") as rp:
            win.desens_q.put(("done", 0, 2))
            win._drain_desens()
        self.assertTrue(rp.called)
        win._flush_log()
        self.assertIn("脱敏结束：成功 0 / 共 2", win.log_panel.toPlainText())
        with mock.patch.object(win, "_resume_pending_preview"):
            win.desens_q.put(("done", 2, 2))
            win._drain_desens()
        # idle 事件：过期忽略 / 当前恢复
        win.desensing = True
        win.desens_q.put(("idle", 1))
        win._drain_desens()
        self.assertTrue(win.desensing)
        with mock.patch.object(win, "_resume_pending_preview") as rp2:
            win.desens_q.put(("idle", 5))
            win._drain_desens()
        self.assertFalse(win.desensing)
        self.assertTrue(rp2.called)
        # _reload_history_if_visible：非历史页 / 历史页 + reload 抛错
        win._view_key = "home"
        win._reload_history_if_visible()
        win._view_key = "history"
        with mock.patch.object(win.history_view, "reload", side_effect=RuntimeError("x")):
            win._reload_history_if_visible()

    def test_refresh_parse_table_keeps_selection(self):
        win = self._make_window()
        md = self._file("a.pdf", b"%PDF-1.4")
        win.files = [{"path": md, "status": "待解析", "out": ""}]
        win.parse_table.set_rows([[os.path.basename(md), "待解析", "—"]])
        with mock.patch.object(win.parse_table, "selected_row", return_value=0):
            win._refresh_parse_table()
        self.assertEqual(win.parse_ins_name.text(), os.path.basename(md))


if __name__ == "__main__":
    unittest.main(verbosity=2)
