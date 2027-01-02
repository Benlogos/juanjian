# -*- coding: utf-8 -*-
"""Qt 主窗 Phase 4 测试：富文本预览/规则抽屉/操作记录/设置弹窗/工具入口/PDF 打码。

- 纯函数部分（desens_service.rule_state）不依赖 PySide6，静态 CI 也会跑；
- Qt 部分缺少 PySide6 时整类跳过（同 test_qt_ui / test_qt_main_window）。
"""
from __future__ import annotations

import json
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

import activity_log
import mineru_core as core
import paths
from juanjian_app import desens_service as app_desens


class RuleStateServiceTests(unittest.TestCase):
    """脱敏模式 × 规则档位 → (enabled, interactive)，与旧 Tk _sync_rules 对齐。"""

    LEVELS = {"idcard": "hard", "phone": "hard", "email": "hard",
              "caseno": "soft", "postcode": "keep"}

    def test_soft_standard(self):
        st = app_desens.rule_state("soft", self.LEVELS)
        self.assertTrue(st["idcard"]["enabled"])
        self.assertTrue(st["idcard"]["interactive"])
        self.assertTrue(st["caseno"]["enabled"])
        self.assertFalse(st["postcode"]["enabled"])
        self.assertFalse(st["postcode"]["interactive"])

    def test_hard_light(self):
        st = app_desens.rule_state("hard", self.LEVELS)
        self.assertTrue(st["idcard"]["enabled"])
        self.assertFalse(st["caseno"]["enabled"])
        self.assertTrue(st["caseno"]["interactive"])
        self.assertFalse(st["postcode"]["interactive"])

    def test_keep_strict(self):
        st = app_desens.rule_state("keep", self.LEVELS)
        self.assertTrue(all(v["enabled"] for v in st.values()))
        self.assertTrue(all(v["interactive"] for v in st.values()))

    def test_mark_and_entity_disable_numbers(self):
        for lv in ("mark", "entity"):
            st = app_desens.rule_state(lv, self.LEVELS)
            self.assertTrue(all(not v["enabled"] for v in st.values()))
            self.assertTrue(all(not v["interactive"] for v in st.values()))

    def test_manual_all_editable(self):
        st = app_desens.rule_state("manual", self.LEVELS)
        self.assertTrue(all(v["enabled"] and v["interactive"] for v in st.values()))
        self.assertEqual(app_desens.default_rule_enables("soft", self.LEVELS),
                         {k: v["enabled"] for k, v in app_desens.rule_state(
                             "soft", self.LEVELS).items()})


@unittest.skipUnless(HAS_QT, "未安装 PySide6")
class QtPhase4Tests(unittest.TestCase):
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
        self._old_enabled = activity_log.ENABLED
        activity_log.ENABLED = True
        self._old_out_file = core._OUT_FILE
        os.makedirs(os.path.join(self.root, "home"), exist_ok=True)
        core._OUT_FILE = os.path.join(self.root, "home", "output_dir.txt")
        self._old_core_home = getattr(core, "MINERU_HOME", None)
        core.MINERU_HOME = os.path.join(self.root, "home")
        self._old_force_secure = None
        try:
            import secure_store
            self._old_force_secure = secure_store.FORCE_ENABLED
        except Exception:
            pass
        self.old_state = mock.patch.object(core, "state", return_value={
            "running": False, "gpu_ready": None, "gpu_name": "", "mem_mb": 0})
        self.old_state.start()
        self._windows = []
        self._dialogs = []

    def tearDown(self):
        for w in self._windows:
            try:
                w.shutdown_now()
            except Exception:
                pass
        for d in self._dialogs:
            try:
                d.close()
            except Exception:
                pass
        self.old_state.stop()
        core._OUT_FILE = self._old_out_file
        if self._old_core_home is not None:
            core.MINERU_HOME = self._old_core_home
        activity_log.ENABLED = self._old_enabled
        try:
            import secure_store
            secure_store.FORCE_ENABLED = self._old_force_secure
        except Exception:
            pass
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
        self._windows.append(win)
        return win

    def _track(self, dlg):
        self._dialogs.append(dlg)
        return dlg

    def _wait(self, pred, timeout=5.0):
        deadline = time.time() + timeout
        while time.time() < deadline:
            QtWidgets.QApplication.processEvents()
            for w in self._windows:
                try:
                    w._poll()
                except Exception:
                    pass
            for d in self._dialogs:
                try:
                    if hasattr(d, "_poll") and hasattr(d, "_poll_timer") and d._poll_timer.isActive():
                        d._poll()
                except Exception:
                    pass
            if pred():
                return True
            time.sleep(0.01)
        return False

    # ------------------------------------------------------------ 1. 富文本预览
    @staticmethod
    def _fake_redact_res():
        return types.SimpleNamespace(
            text="原告【姓名甲】，身份证号【证号1】，手机号13800138000，住址【地址甲】，收款行某某银行。",
            stats={"姓名": 1, "身份证号": 1, "手机号": 1, "地址": 1},
            mode="redact",
            entities=[types.SimpleNamespace(alias="姓名甲", raw="张三", kind="person"),
                      types.SimpleNamespace(alias="地址甲", raw="北京市东城区1号", kind="addr")],
            originals=[("姓名", "张三"), ("手机号", "13800138000")],
            leaks=[("手机号", "13800138000")], residual_hard=[],
            suspects=[{"text": "李四", "count": 1, "why": "全文只出现 1 次，未自动替换"},
                      {"text": "某某银行", "count": 1, "why": "机构名未自动替换，请确认"}],
            kept=["某某银行"], spans=[])

    def test_desens_preview_rich_highlights_and_dialog(self):
        from ui_qt import preview as pv
        res = self._fake_redact_res()
        summary = pv.preview_summary(res)
        self.assertEqual(summary["selfcheck"], "fail")
        self.assertEqual(summary["leaks_n"], 1)
        self.assertEqual(summary["kept_n"], 1)
        self.assertIn("点名保留 1 条", summary["summary"])
        markers = pv.preview_markers(res, res.text)
        kinds = {k for _s, _e, k in markers}
        self.assertIn("alias", kinds)
        self.assertIn("leak", kinds)
        self.assertIn("kept", kinds)
        headers, rows = pv.alias_rows(res)
        self.assertEqual(headers, ["代号", "原文"])
        self.assertEqual([r[0] for r in rows], ["姓名甲", "地址甲"])
        self.assertIn("残留自检未通过", summary["selfcheck_text"])
        self.assertNotIn("！", summary["selfcheck_text"])

        class FakeDes:
            @staticmethod
            def desensitize(txt, opts):
                return res

        md = os.path.join(self.root, "卷宗.md")
        with open(md, "w", encoding="utf-8") as fh:
            fh.write("原告张三，手机13800138000，收款行某某银行。")
        win = self._make_window(desens_module=FakeDes)
        win.add_desens_files([md])
        win.show_view("desens")
        win.on_desens_preview()
        self.assertTrue(self._wait(lambda: not win.desensing and win._last_preview is not None))
        self.assertIn("【姓名甲】", win.desens_preview.toPlainText())
        self.assertIn("13800138000", win.desens_preview.toPlainText())
        self.assertIn("残留自检未通过", win.desens_badge.text())
        self.assertEqual(win.desens_alias_table.row_count(), 2)
        self.assertFalse(win.desens_badge.isHidden())
        self.assertFalse(win.desens_alias_table.isHidden())
        self.assertFalse(win.desens_suspect_bar.isHidden())
        self.assertIn("疑似未脱敏 2 条", win.desens_suspect_bar._text.text())
        self.assertTrue(win.desens_zoom_btn.isEnabled())
        html = win.desens_preview.document().toHtml()
        self.assertIn("【姓名甲】", html)
        # 对照表选中第二行 → 在预览里定位到对应代号
        win.desens_alias_table.select_row(1)
        self.assertEqual(win.desens_preview.textCursor().selectedText(), "地址甲")

        dlg = self._track(win._build_preview_dialog())
        self.assertIsNotNone(dlg)
        self.assertIn("脱敏预览", dlg.windowTitle())
        self.assertIn("共替换", dlg.summary_label.text())
        self.assertIn("残留自检未通过", dlg.selfcheck_label.text())
        self.assertEqual(dlg.alias_title.text(), "代号 ← 原文")
        self.assertEqual(dlg.entity_table.row_count(), 2)
        self.assertIsNotNone(dlg.suspect_list)
        self.assertEqual(dlg.suspect_list.count(), 2)
        self.assertIn("李四", dlg.suspect_list.item(0).text())
        # 点疑似条 → 在预览正文中定位
        dlg.suspect_list.itemClicked.emit(dlg.suspect_list.item(1))
        self.assertEqual(dlg.text_edit.textCursor().selectedText(), "某某银行")
        dlg.entity_table.select_row(0)
        self.assertEqual(dlg.text_edit.textCursor().selectedText(), "姓名甲")

    def test_mark_mode_preview_rows_and_dialog_title(self):
        from ui_qt.preview import PreviewDialog, alias_rows, preview_markers, preview_summary
        res = types.SimpleNamespace(
            text="**110101199001011234** 与 **13800138000** 原文未改",
            stats={"身份证号": 1, "手机号": 1}, mode="mark",
            entities=[], originals=[], leaks=[], residual_hard=[], suspects=[],
            kept=[], spans=[(0, 1, "", "身份证号", "110101199001011234"),
                            (5, 6, "", "手机号", "13800138000")])
        summary = preview_summary(res)
        self.assertTrue(summary["is_mark"])
        self.assertEqual(summary["selfcheck"], "mark")
        self.assertIn("仅标注", summary["selfcheck_text"])
        headers, rows = alias_rows(res)
        self.assertEqual(headers, ["类型", "原文"])
        self.assertEqual(rows[0][0], "身份证号")
        self.assertIn("13800138000", rows[1][1])
        markers = preview_markers(res, res.text)
        self.assertTrue(any(k == "alias" for _s, _e, k in markers))
        win = self._make_window()
        dlg = self._track(PreviewDialog(win, res, "标注稿.md"))
        self.assertIn("标注预览", dlg.windowTitle())
        self.assertEqual(dlg.alias_title.text(), "标出内容（类型 · 原文）")
        self.assertEqual(dlg.entity_table.row_count(), 2)
        dlg.entity_table.select_row(1)
        self.assertEqual(dlg.text_edit.textCursor().selectedText(), "13800138000")

    # ------------------------------------------------------------ 2. 规则抽屉与重算
    def test_rule_editor_dialog_and_apply_recompute(self):
        from ui_qt.dialogs import RuleEditorDialog
        win = self._make_window()
        meta = win._rule_meta
        self.assertGreaterEqual(len(meta), 10)
        snapshot = {"level": "soft", "enable": dict(win.d_rule_enable),
                    "judicial": False, "gov": False, "terms": []}
        dlg = self._track(RuleEditorDialog(win, snapshot, rules=meta))
        self.assertEqual(len(dlg.rule_checks), len(meta))
        # 标准档：postcode（keep 档）灰显，身份证号等硬规则可用且勾选
        self.assertFalse(dlg.rule_checks["postcode"].isEnabled())
        self.assertFalse(dlg.rule_checks["postcode"].isChecked())
        self.assertTrue(dlg.rule_checks["idcard"].isEnabled())
        self.assertTrue(dlg.rule_checks["idcard"].isChecked())
        # 切到轻度：软规则不勾但可手动勾（与旧 Tk 一致）
        dlg.set_level("hard")
        self.assertTrue(dlg.rule_checks["idcard"].isChecked())
        self.assertFalse(dlg.rule_checks["caseno"].isChecked())
        self.assertTrue(dlg.rule_checks["caseno"].isEnabled())
        # 切到自定义：全部放开
        dlg.set_level("manual")
        self.assertTrue(all(cb.isEnabled() for cb in dlg.rule_checks.values()))
        self.assertTrue(all(cb.isChecked() for cb in dlg.rule_checks.values()))
        dlg.rule_checks["email"].setChecked(False)
        dlg.judicial_cb.setChecked(True)
        dlg.gov_cb.setChecked(True)
        dlg.term_input.setText("某公司")
        dlg.add_term_from_input()
        dlg.add_term("某公司")  # 重复不加
        dlg.add_term("某项目")
        state = dlg.collect_state()
        self.assertEqual(state["level"], "manual")
        self.assertFalse(state["enable"]["email"])
        self.assertTrue(state["judicial"] and state["gov"])
        self.assertEqual(state["terms"], ["某公司", "某项目"])

        # 在主窗应用：重算预览时带上新选项
        seen_opts = []

        class FakeDes:
            @staticmethod
            def desensitize(txt, opts):
                seen_opts.append(dict(opts))
                return types.SimpleNamespace(
                    text="【姓名甲】在【某公司】", stats={"姓名": 1, "自定义词条": 1},
                    mode="redact", entities=[], originals=[], leaks=[], residual_hard=[],
                    suspects=[], kept=[], spans=[])

        md = os.path.join(self.root, "a.md")
        with open(md, "w", encoding="utf-8") as fh:
            fh.write("张三在某公司")
        win = self._make_window(desens_module=FakeDes)
        win.add_desens_files([md])
        win.on_desens_preview()
        self.assertTrue(self._wait(lambda: not win.desensing and len(seen_opts) >= 1))
        win._apply_rule_state({"level": "mark", "enable": {"idcard": False},
                               "judicial": True, "gov": False, "terms": ["某公司"]})
        self.assertTrue(self._wait(lambda: not win.desensing and len(seen_opts) >= 2))
        opts = seen_opts[-1]
        self.assertEqual(opts["mode"], "mark")
        self.assertEqual(opts["level"], "soft")
        self.assertTrue(opts["mask_judicial"])
        self.assertFalse(opts["mask_gov"])
        self.assertIn({"term": "某公司", "action": "mask", "repl": ""}, opts["manual"])
        self.assertEqual(win.desens_level.currentIndex(), 3)  # 仅标注
        self.assertIn("仅标注", win.desens_rule_label.text())
        self.assertIn("裁判/调解机构", win.desens_rule_label.text())

        # 通过下拉切换回标准 → 规则默认值恢复
        win.desens_level.setCurrentIndex(0)
        self.assertEqual(win.d_level, "soft")
        self.assertTrue(win.d_rule_enable["idcard"])
        self.assertTrue(self._wait(lambda: not win.desensing and len(seen_opts) >= 3))

    def test_open_rule_editor_wiring(self):
        win = self._make_window()
        captured = {}

        class FakeDlg:
            def __init__(self, parent, snapshot, *, rules=None, on_apply=None):
                captured["snapshot"] = snapshot
                captured["rules"] = rules
                captured["on_apply"] = on_apply

            def exec(self):
                captured["on_apply"]({
                    "level": "keep", "enable": {"postcode": True},
                    "judicial": False, "gov": True, "terms": ["某单位"]})
                return 1

        with mock.patch("ui_qt.main_window_desens.RuleEditorDialog", FakeDlg):
            win._open_rule_editor()
        self.assertEqual(captured["snapshot"]["level"], "soft")
        self.assertEqual(captured["rules"], win._rule_meta)
        self.assertEqual(win.d_level, "keep")
        self.assertTrue(win.d_gov)
        self.assertFalse(win.d_judicial)
        self.assertEqual(win.d_terms, ["某单位"])
        self.assertEqual(win.desens_level.currentIndex(), 4)  # 最严
        self.assertIn("最严", win.desens_rule_label.text())

    # ------------------------------------------------------------ 3. 操作记录页
    def test_history_view_filters_export_delete_clear(self):
        from ui_qt.history_view import HistoryView
        activity_log.record("解析", "甲案.pdf", "完成", {"源文件": "C:/cases/甲案.pdf"}, case="甲案")
        activity_log.record("脱敏", "甲案.md", "脱敏完成 · 残留自检通过",
                            {"产物": "C:/cases/out/甲案.脱敏-标准.md"}, case="甲案")
        activity_log.record("主体复核", "乙案.md", "已确认 3 项",
                            {"产物": "C:/cases2/乙案.md"}, case="乙案")
        view = self._track(HistoryView())
        self.assertEqual(len(view.records), 3)
        self.assertEqual(view.table.row_count(), 3)
        self.assertIn("共 3 条", view.count_label.text())
        self.assertIn("乙案", view.detail_text.toPlainText())
        # 类型筛选
        view.set_filters(kind="脱敏")
        self.assertEqual(len(view.records), 1)
        self.assertEqual(view.records[0]["title"], "甲案.md")
        # 清除后按案件筛选
        view.reset_filters()
        self.assertEqual(len(view.records), 3)
        view.set_filters(case="甲案")
        self.assertEqual(len(view.records), 2)
        # 日期筛选：未来日期 → 0 条 + 空态提示
        view.set_filters(case="", date_from="2099-01-01")
        self.assertEqual(len(view.records), 0)
        self.assertIn("没有符合当前筛选条件", view.detail_text.toPlainText())
        view.reset_filters()
        self.assertEqual(len(view.records), 3)

        msgs = []
        view.statusMessage.connect(msgs.append)
        out_path = os.path.join(self.root, "oplog_export.json")
        n = view.export_to_path(out_path)
        self.assertEqual(n, 3)
        with open(out_path, encoding="utf-8") as fh:
            data = json.load(fh)
        self.assertEqual(len(data), 3)
        self.assertTrue(any("已导出 3 条" in m for m in msgs))

        # 删除选中
        view.table.select_row(0)
        with mock.patch("ui_qt.history_view.ModalDialog.confirm", return_value=True):
            view._delete_selected()
        self.assertEqual(len(view.records), 2)
        self.assertEqual(len(activity_log.load_records(limit=0)), 2)
        # 清空
        with mock.patch("ui_qt.history_view.ModalDialog.confirm", return_value=True):
            view._clear_all()
        self.assertEqual(len(view.records), 0)
        self.assertEqual(activity_log.load_records(limit=0), [])
        self.assertIn("还没有操作记录", view.detail_text.toPlainText())

    def test_history_view_load_failure_is_visible(self):
        """P3-5：读不出操作记录时显示「读取失败」+ 原因，不能伪装成「共 0 条」。"""
        from ui_qt.history_view import HistoryView

        class _BadLog:
            KINDS = ()

            def list_cases(self):
                raise RuntimeError("案件列表坏了")

            def load_records(self, **_kw):
                raise RuntimeError("记录文件解密失败")

        view = self._track(HistoryView(log_module=_BadLog()))
        view.reload()
        self.assertEqual(view.count_label.text(), "读取失败")
        detail = view.detail_text.toPlainText()
        self.assertIn("操作记录读取失败", detail)
        self.assertIn("RuntimeError: 记录文件解密失败", detail)
        self.assertIn("oplog_errors.log", detail)
        view.deleteLater()

    def test_history_nav_and_view_history(self):
        win = self._make_window()
        win._on_nav("history")
        self.assertEqual(win._view_key, "history")
        self.assertEqual(win.stack.currentIndex(), 3)
        self.assertEqual(win.sidebar.active_key(), "history")
        self.assertIn("操作记录", win.topbar.crumb.text())
        win.show_view("desens")
        win.show_view("parse")
        self.assertTrue(win._nav_back())
        self.assertEqual(win._view_key, "desens")
        self.assertTrue(win._nav_back())
        self.assertEqual(win._view_key, "history")
        self.assertTrue(win._nav_forward())
        self.assertEqual(win._view_key, "desens")
        self.assertTrue(win._nav_forward())
        self.assertEqual(win._view_key, "parse")
        self.assertFalse(win._nav_forward())
        # 新导航截断前进历史
        win.show_view("home")
        self.assertFalse(win._nav_forward())
        self.assertTrue(win._nav_back())
        self.assertEqual(win._view_key, "parse")
        # 历史的侧栏快捷键/命令面板项
        labels = [c["label"] for c in win._commands()]
        self.assertIn("操作记录", labels)
        for must in ("编辑规则…", "隐私与缓存…", "快捷键帮助", "PDF 打码",
                     "OCR 校阅台", "主体复核台", "输出目录设置…",
                     "关闭窗口时：隐藏到系统托盘", "关闭窗口时：直接退出程序"):
            self.assertIn(must, labels)

    # ------------------------------------------------------------ 4. 设置弹窗
    def test_output_dir_dialog(self):
        from ui_qt.dialogs import OutputDirDialog
        win = self._make_window()
        dlg = self._track(OutputDirDialog(win, core_module=core))
        self.assertEqual(dlg.mode_select.currentIndex(), 0)  # 默认跟随原文件
        dlg.mode_select.setCurrentIndex(1)
        dlg.path_input.setText("")
        dlg.save()
        self.assertIsNone(dlg.result_dir)
        self.assertIn("不能为空", dlg.msg_label.text())
        custom = os.path.join(self.root, "固定输出")
        dlg.path_input.setText(custom)
        dlg.save()
        self.assertEqual(dlg.result_dir, os.path.abspath(custom))
        self.assertEqual(core.custom_output_dir(), os.path.abspath(custom))
        # 选回默认
        dlg2 = self._track(OutputDirDialog(win, core_module=core))
        self.assertEqual(dlg2.mode_select.currentIndex(), 1)
        self.assertEqual(dlg2.path_input.text(), os.path.abspath(custom))
        dlg2.mode_select.setCurrentIndex(0)
        dlg2.save()
        self.assertEqual(dlg2.result_dir, "")
        self.assertEqual(core.custom_output_dir(), "")

    def test_privacy_dialog_dpapi_and_cache_clean(self):
        from ui_qt.dialogs import PrivacyDialog
        win = self._make_window()
        case_dir = os.path.join(self.root, "case")
        cache_dir = os.path.join(case_dir, "校阅", "文书", "页面缓存")
        os.makedirs(cache_dir, exist_ok=True)
        old_file = os.path.join(cache_dir, "old.png")
        new_file = os.path.join(cache_dir, "new.png")
        for p in (old_file, new_file):
            with open(p, "wb") as fh:
                fh.write(b"x" * 100)
        old_ts = time.time() - 10 * 86400
        os.utime(old_file, (old_ts, old_ts))

        class FakeSecure:
            available = True
            enabled = False

            def dpapi_available(self):
                return self.available

            def is_enabled(self):
                return self.enabled and self.available

            def set_enabled(self, flag):
                self.enabled = bool(flag)
                return True

        fake = FakeSecure()
        dlg = self._track(PrivacyDialog(win, lambda: [case_dir], secure_module=fake))
        self.assertEqual(len(dlg.cache_dirs()), 1)
        self.assertIn("2 个文件", dlg.cache_label.text())
        self.assertFalse(dlg.dpapi_check.isChecked())
        self.assertIn("已关闭", dlg.state_label.text())
        dlg.dpapi_check.setChecked(True)
        dlg._on_dpapi_clicked()
        self.assertTrue(fake.enabled)
        self.assertIn("已开启", dlg.state_label.text())
        self.assertIn("开启", dlg.last_message)
        dlg.dpapi_check.setChecked(False)
        dlg._on_dpapi_clicked()
        self.assertFalse(fake.enabled)
        # 清理过期文件：只删 7 天前的 old.png
        res = dlg.clean_expired()
        self.assertEqual(res["removed"], 1)
        self.assertTrue(os.path.isfile(new_file))
        self.assertFalse(os.path.isfile(old_file))
        self.assertIn("清理 1 个文件", dlg.last_message)
        # 全部清理（需确认）
        with mock.patch("ui_qt.dialogs.ModalDialog.confirm", return_value=False):
            self.assertIsNone(dlg.clean_all())
        self.assertTrue(os.path.isfile(new_file))
        with mock.patch("ui_qt.dialogs.ModalDialog.confirm", return_value=True):
            res2 = dlg.clean_all()
        self.assertEqual(res2["removed"], 1)
        self.assertFalse(os.path.isfile(new_file))
        self.assertIsNone(dlg.clean_expired())
        self.assertIn("没有可清理", dlg.cache_label.text())

    def test_shortcuts_about_and_menu_close_action(self):
        from ui_qt.dialogs import AboutDialog, ShortcutsDialog
        win = self._make_window()
        dlg = self._track(ShortcutsDialog(win))
        self.assertTrue(dlg.entries)
        texts = [e[1] for e in dlg.entries]
        self.assertIn("Ctrl+K", texts)
        self.assertTrue(any("F1" in t for t in texts))
        about = self._track(AboutDialog(win, version="0.10.0",
                                        home_dir=paths.home_dir(), out_dir=""))
        body = about.text_view.toPlainText()
        for must in ("卷见", "0.10.0", "Apache-2.0", "LGPL", "第三方组件"):
            self.assertIn(must, body)
        self.assertTrue(about.text_view.isReadOnly())

        win._cfg = {}
        menu = win._build_top_menu()
        sub = None
        for act in menu.actions():
            if act.text() == "关闭窗口时":
                sub = act.menu()
                break
        self.assertIsNotNone(sub)
        acts = {a.text().split("（")[0]: a for a in sub.actions()}
        self.assertTrue(acts["隐藏到系统托盘"].isChecked())
        self.assertFalse(acts["直接退出程序"].isChecked())
        acts["直接退出程序"].trigger()
        self.assertEqual(win._cfg.get("close_action"), "exit")
        self.assertEqual(app_cfg_loaded().get("close_action"), "exit")
        menu2 = win._build_top_menu()
        sub2 = [a.menu() for a in menu2.actions() if a.text() == "关闭窗口时"][0]
        by_text = {a.text().split("（")[0]: a for a in sub2.actions()}
        self.assertTrue(by_text["直接退出程序"].isChecked())
        self.assertFalse(by_text["隐藏到系统托盘"].isChecked())
        # 非法值归一化为 tray
        self.assertEqual(win._set_close_action("bogus"), "tray")
        self.assertEqual(win._cfg["close_action"], "tray")
        # 快捷键安装齐全
        for key in ("Ctrl+K", "F1", "Ctrl+/", "Ctrl+O", "F5", "Alt+Left", "Alt+Right"):
            self.assertIn(key, win._shortcuts)

    def test_command_palette_commands(self):
        win = self._make_window()
        win._open_privacy_dialog = mock.Mock()
        win._open_rule_editor = mock.Mock()
        cmds = win._commands()
        by_label = {c["label"]: c for c in cmds}
        by_label["隐私与缓存…"]["callback"]()
        win._open_privacy_dialog.assert_called_once()
        by_label["编辑规则…"]["callback"]()
        win._open_rule_editor.assert_called_once()
        from ui_qt.widgets import CommandPalette
        pal = self._track(CommandPalette(win))
        pal.set_items(cmds)
        hits = pal.filter_items("隐私")
        self.assertTrue(any(h["label"] == "隐私与缓存…" for h in hits))
        hits2 = pal.filter_items("history")
        self.assertTrue(any(h["label"] == "操作记录" for h in hits2))
        hits3 = pal.filter_items("pdf")
        self.assertTrue(any(h["label"] == "PDF 打码" for h in hits3))

    # ------------------------------------------------------------ 5. 工具窗入口
    def test_ocr_and_entity_review_launch_flows(self):
        win = self._make_window()
        win._launch_tool = mock.Mock(return_value=None)
        win._check_pdf_openable = lambda p: ""
        md = os.path.join(self.root, "卷宗.md")
        pdf = os.path.join(self.root, "卷宗.pdf")
        for p in (md, pdf):
            with open(p, "wb") as fh:
                fh.write(b"x")
        with mock.patch("ui_qt.main_window.QtWidgets.QFileDialog.getOpenFileName",
                        side_effect=[(md, ""), (pdf, "")]):
            win._on_nav("ocr_review")
        win._launch_tool.assert_called_once()
        args = win._launch_tool.call_args[0]
        self.assertEqual(args[0], "ocr_review_qt.py")
        self.assertIn("--md", args[1])
        self.assertIn(md, args[1])
        self.assertIn(pdf, args[1])
        self.assertTrue(any("校阅" in a for a in args[1]))
        self.assertEqual(args[2], "OCR 校阅台")
        # 旧 Tk 工具窗入口已退役：JUANJIAN_TOOL_UI=tk 被忽略，仍拉起 Qt 版
        win._launch_tool.reset_mock()
        with mock.patch.dict(os.environ, {"JUANJIAN_TOOL_UI": "tk"}), \
                mock.patch("ui_qt.main_window.QtWidgets.QFileDialog.getOpenFileName",
                           side_effect=[(md, ""), (pdf, "")]):
            win._on_nav("ocr_review")
        self.assertEqual(win._launch_tool.call_args[0][0], "ocr_review_qt.py")
        # 取消
        win._launch_tool.reset_mock()
        with mock.patch("ui_qt.main_window.QtWidgets.QFileDialog.getOpenFileName",
                        return_value=("", "")):
            win._on_nav("ocr_review")
        win._launch_tool.assert_not_called()
        self.assertIn("取消", win.status.left.text())

        # 主体复核台：多选，过滤非 md
        md2 = os.path.join(self.root, "卷宗2.md")
        with open(md2, "w", encoding="utf-8") as fh:
            fh.write("第二卷")
        other = os.path.join(self.root, "note.txt")
        with open(other, "w", encoding="utf-8") as fh:
            fh.write("x")
        win._launch_tool.reset_mock()
        with mock.patch("ui_qt.main_window.QtWidgets.QFileDialog.getOpenFileNames",
                        return_value=([md, other, md2], "")):
            win._on_nav("entity_review")
        win._launch_tool.assert_called_once()
        args = win._launch_tool.call_args[0]
        self.assertEqual(args[0], "entity_review_qt.py")
        self.assertEqual(args[1][0], "--md")
        self.assertIn(md, args[1])
        self.assertIn(md2, args[1])
        self.assertNotIn(other, args[1])
        self.assertIn("--recall-v2", args[1])
        self.assertTrue(any(a.endswith("复核") for a in args[1]))
        self.assertEqual(args[2], "主体复核台")

        # 脱敏页「主体复核」按钮：用选中的 d_files 直接拉起
        win._launch_tool.reset_mock()
        win.add_desens_files([md])
        win.desens_table.select_row(0)
        win._on_desens_entity_review()
        win._launch_tool.assert_called_once()
        self.assertEqual(win._launch_tool.call_args[0][0], "entity_review_qt.py")
        # JUANJIAN_TOOL_UI=tk 已退役被忽略，仍拉起 Qt 版
        win._launch_tool.reset_mock()
        with mock.patch.dict(os.environ, {"JUANJIAN_TOOL_UI": "tk"}), \
                mock.patch("ui_qt.main_window.QtWidgets.QFileDialog.getOpenFileNames",
                           return_value=([md], "")):
            win._on_nav("entity_review")
        self.assertEqual(win._launch_tool.call_args[0][0], "entity_review_qt.py")
        # 没有待脱敏文件时提示（新窗不恢复上一窗工作现场）
        win2 = self._make_window(persist_state=False)
        win2._launch_tool = mock.Mock()
        win2._on_desens_entity_review()
        win2._launch_tool.assert_not_called()
        self.assertIn("还没有待脱敏", win2.status.left.text())

    def test_quickfind_launch_qt_and_tk_flag_ignored(self):
        """卷宗速查：拉起 Qt 版 quickfind_qt.py（无参数）；JUANJIAN_TOOL_UI=tk 已退役被忽略。"""
        win = self._make_window()
        win._launch_tool = mock.Mock(return_value=None)
        win._on_nav("quickfind")
        win._launch_tool.assert_called_once_with("quickfind_qt.py", [], "卷宗速查")
        # 命令面板里的「卷宗速查」走同一入口
        win._launch_tool.reset_mock()
        by_label = {c["label"]: c for c in win._commands()}
        by_label["卷宗速查"]["callback"]()
        win._launch_tool.assert_called_once_with("quickfind_qt.py", [], "卷宗速查")
        # 旧 Tk 开关不再生效，仍拉起 Qt 版
        win._launch_tool.reset_mock()
        with mock.patch.dict(os.environ, {"JUANJIAN_TOOL_UI": "tk"}):
            win._on_nav("quickfind")
        win._launch_tool.assert_called_once_with("quickfind_qt.py", [], "卷宗速查")

    # ------------------------------------------------------------ 6. PDF 打码
    @staticmethod
    def _make_fake_redact(*, safe=True, msg="", raises_no_text=False, calls=None):
        calls = calls if calls is not None else []

        class NoTextLayer(Exception):
            pass

        class FakeRedact:
            def candidates(self, src, opts=None):
                if raises_no_text:
                    raise NoTextLayer("没有文字层")
                return [{"raw": "张三", "label": "姓名", "kind": "person", "count": 2},
                        {"raw": "某公司", "label": "单位名称", "kind": "org", "count": 1}]

            def redact_pdf(self, src, opts=None, **kw):
                calls.append(("redact_pdf", dict(opts or {})))
                return {"pdf": src + ".打码.pdf", "note": src + "_说明.md",
                        "safe": safe, "msg": msg,
                        "pages": [{"rects": [1, 2], "wm": [1, 2]}, {"rects": [3]}],
                        "res": types.SimpleNamespace(spans=[1, 2, 3])}

        inst = FakeRedact()
        inst.NoTextLayer = NoTextLayer
        return inst, NoTextLayer

    @staticmethod
    def _make_fake_scan(*, calls=None, guide=False):
        calls = calls if calls is not None else []

        class FakeScan:
            def needs_parse_guide(self, path):
                return guide

            def scan_candidates(self, src, opts=None):
                return [{"raw": "扫描甲", "label": "姓名", "kind": "person", "count": 2}]

            def redact_scan(self, src, opts=None, **kw):
                calls.append(("redact_scan", dict(opts or {})))
                return {"pdf": src + ".扫描打码.pdf", "note": "", "safe": True, "msg": "",
                        "pages": [{"rects": [1], "wm": [1]}],
                        "res": types.SimpleNamespace(spans=[1])}

        return FakeScan()

    def test_pdf_redact_dialog_pick_keep_render_and_selfcheck(self):
        from ui_qt.pdf_redact_dialog import PdfRedactDialog
        calls = []
        fake_mod, _ = self._make_fake_redact(safe=True, calls=calls)
        pdf = os.path.join(self.root, "材料.pdf")
        with open(pdf, "wb") as fh:
            fh.write(b"%PDF-1.4")
        win = self._make_window()
        done = []
        dlg = self._track(PdfRedactDialog(
            win, pdf, {"manual": [{"term": "甲", "action": "mask", "repl": ""}]},
            redact_module=fake_mod, on_done=done.append))
        self.assertTrue(self._wait(lambda: len(dlg.candidates) == 2 and not dlg.busy))
        self.assertEqual(dlg.table.row_count(), 2)
        self.assertTrue(dlg.start_btn.isEnabled())
        self.assertIn("共 2 条候选", dlg.status_label.text())
        # 第一行设为保留不动
        dlg.table.select_row(0)
        dlg.toggle_selected_keep()
        self.assertEqual(dlg.kept_terms, {"张三"})
        self.assertEqual(dlg.table._model.row(0)[3][0], "保留不动（不打码）")
        self.assertIn("已保留 1 条", dlg.kept_label.text())
        dlg.start_redact(confirm=False)
        self.assertTrue(self._wait(lambda: dlg.result is not None and not dlg.busy))
        self.assertEqual(done and done[0], dlg.result)
        kind, opts = calls[0]
        self.assertEqual(kind, "redact_pdf")
        manual = {m["term"]: m["action"] for m in opts["manual"]}
        self.assertEqual(manual.get("张三"), "keep")
        self.assertEqual(manual.get("甲"), "mask")
        self.assertIn("自检通过", dlg.result_label.text())
        self.assertIn("命中 3 处涉敏内容", dlg.status_label.text())
        self.assertIn("盖了 3 个块", dlg.status_label.text())
        self.assertIn("擦除斜排水印 2 处", dlg.status_label.text())
        self.assertIn("成品：", dlg.result_label.text())
        self.assertNotIn("！", dlg.result_label.text())

    def test_pdf_redact_dialog_selfcheck_failed_copy(self):
        from ui_qt.pdf_redact_dialog import PdfRedactDialog
        fake_mod, _ = self._make_fake_redact(safe=False, msg="遮挡块未落全：应有 3 处，实际 2 处")
        pdf = os.path.join(self.root, "材料.pdf")
        with open(pdf, "wb") as fh:
            fh.write(b"%PDF-1.4")
        win = self._make_window()
        dlg = self._track(PdfRedactDialog(win, pdf, {}, redact_module=fake_mod))
        self.assertTrue(self._wait(lambda: len(dlg.candidates) == 2 and not dlg.busy))
        dlg.start_redact(confirm=False)
        self.assertTrue(self._wait(lambda: dlg.result is not None and not dlg.busy))
        text = dlg.result_label.text()
        self.assertIn("自检未通过——", text)
        self.assertIn("遮挡块未落全", text)
        self.assertNotIn("！", text)
        self.assertNotIn("⚠", text)
        self.assertNotIn("自检通过", dlg.result_bar._text.text())

    def test_pdf_redact_dialog_scan_path_and_guide(self):
        from ui_qt.pdf_redact_dialog import PdfRedactDialog
        from ui_qt import main_window_tools as mw
        calls = []
        fake_mod, _ = self._make_fake_redact(raises_no_text=True)
        fake_scan = self._make_fake_scan(calls=calls)
        pdf = os.path.join(self.root, "扫描.pdf")
        with open(pdf, "wb") as fh:
            fh.write(b"%PDF-1.4")
        win = self._make_window()
        dlg = self._track(PdfRedactDialog(win, pdf, {}, redact_module=fake_mod,
                                          scan_module=fake_scan))
        self.assertTrue(self._wait(lambda: dlg.scan_mode and len(dlg.candidates) == 1))
        self.assertIn("扫描件", dlg.status_label.text())
        self.assertIn("OCR 行级坐标", dlg.status_label.text())
        dlg.start_redact(confirm=False)
        self.assertTrue(self._wait(lambda: dlg.result is not None and not dlg.busy))
        self.assertEqual(calls[0][0], "redact_scan")
        self.assertIn("自检通过", dlg.result_label.text())

        # 主窗入口：未解析扫描件先引导去解析
        guide_scan = self._make_fake_scan(guide=True)
        win2 = self._make_window(redact_module=fake_mod, redact_scan_module=guide_scan)
        with mock.patch.object(mw.ModalDialog, "confirm", return_value=False) as cf:
            win2._open_pdf_redact(pdf)
        self.assertTrue(cf.called)
        self.assertIn("已取消：扫描件需先解析再打码", win2.status.left.text())
        with mock.patch.object(mw.ModalDialog, "confirm", return_value=True):
            win2._open_pdf_redact(pdf)
        self.assertIn(os.path.abspath(pdf), [f["path"] for f in win2.files])
        self.assertEqual(win2._view_key, "parse")

    def test_pdf_redacted_callback_updates_home_pipeline(self):
        win = self._make_window()
        res = {"pdf": os.path.join(self.root, "x.打码.pdf"), "note": os.path.join(self.root, "x_说明.md"),
               "safe": True, "msg": "",
               "pages": [{"rects": [1, 2], "wm": [1]}],
               "res": types.SimpleNamespace(spans=[1])}
        win._on_pdf_redacted(res)
        win._flush_log()
        self.assertTrue(win._last_redact["safe"])
        self.assertEqual(win.home_pipeline.states[5], "done")
        log = win.log_panel.toPlainText()
        self.assertIn("自检通过：文字层已清空", log)
        self.assertIn("擦除斜排水印 1 处", log)
        self.assertIn("自检通过", win.status.left.text())
        # 自检未通过 → 红字日志、流水线停在做（not done）、文案不带感叹号/警告符
        res2 = dict(res, safe=False,
                    msg="遮挡块未落全：应有 2 处，实际 1 处；如未人工核对请勿外发")
        win._on_pdf_redacted(res2)
        win._flush_log()
        self.assertEqual(win.home_pipeline.states[5], "now")
        log = win.log_panel.toPlainText()
        self.assertIn("自检未通过——", log)
        self.assertIn("未人工核对请勿外发", log.replace("\n", ""))
        self.assertNotIn("！", log)
        self.assertIn("自检未通过", win.status.left.text())


def app_cfg_loaded():
    from juanjian_app import config as app_cfg
    return app_cfg.load_gui_config()


if __name__ == "__main__":
    unittest.main()
