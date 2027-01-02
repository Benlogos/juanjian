# -*- coding: utf-8 -*-
"""Phase 5：主体复核台 Qt 版（ui_qt/entity_review.py + entity_review_qt.py）测试。

使用合成演示数据（与旧 Tk 测试同一套 demo_documents），覆盖：
候选/详情/筛选、合并/拆分/自定义名/证件核对、出现级改派与恢复、批量保留、
裁剪前缀对话框与应用、预览/导出/阻断转待复核导出、映射保存/恢复备份、
打开卷宗/载入映射、未保存关闭确认、命令行入口构建。
"""
from __future__ import annotations

import os
import sys
import tempfile
import time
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
from case_adapter import CaseDocument


@unittest.skipUnless(HAS_QT, "未安装 PySide6")
class QtEntityReviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from ui_qt import app as qt_app
        cls.app = qt_app.create_application([sys.argv[0]], enable_exception_hook=False)

    def setUp(self):
        self._qt_snapshot = snapshot_widgets()
        from review_controller import ReviewController
        from ui_qt.entity_review import demo_documents
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        self._old_home = os.environ.get("MINERU_HOME")
        os.environ["MINERU_HOME"] = os.path.join(self.root, "home")
        os.makedirs(os.environ["MINERU_HOME"], exist_ok=True)
        self._old_enabled = activity_log.ENABLED
        activity_log.ENABLED = True
        self._wins = []
        self._dialogs = []
        self.controller = ReviewController()
        self.controller.set_documents(demo_documents())
        self.win = self._make_window(self.controller)
        self.win.refresh()

    def tearDown(self):
        for d in self._dialogs:
            try:
                d.close()
            except Exception:
                pass
        for w in self._wins:
            try:
                w.shutdown(force=True)
            except Exception:
                pass
        activity_log.ENABLED = self._old_enabled
        if self._old_home is None:
            os.environ.pop("MINERU_HOME", None)
        else:
            os.environ["MINERU_HOME"] = self._old_home
        self.tmp.cleanup()
        cleanup_new_widgets(self._qt_snapshot)

    def _make_window(self, controller=None):
        from ui_qt.entity_review import EntityReviewWindow
        w = EntityReviewWindow(controller)
        self._wins.append(w)
        return w

    def _track(self, dlg):
        self._dialogs.append(dlg)
        return dlg

    def _wait(self, pred, win=None, timeout=5.0):
        win = win or self.win
        deadline = time.time() + timeout
        while time.time() < deadline:
            QtWidgets.QApplication.processEvents()
            try:
                win._poll_events()
            except Exception:
                pass
            if pred():
                return True
            time.sleep(0.01)
        return False

    def _review_candidate(self, win=None):
        win = win or self.win
        return next(c for c in win.candidates if c.get("status") == "review")

    def _select_candidate(self, win, candidate):
        idx = win.candidates.index(candidate)
        row = win._visible_indices.index(idx)
        win.table.select_row(row)
        win._on_table_selection()
        QApplicationProcess()
        return win.selected

    # ------------------------------------------------------------ 1. 候选 / 详情 / 筛选
    def test_demo_candidates_detail_and_filters(self):
        self.assertEqual(len(self.win.candidates), 2)
        self.assertEqual({c["status"] for c in self.win.candidates}, {"review", "blocked"})
        self.assertEqual(self.win.table.row_count(), 2)
        self.assertIn("卷宗 2", self.win.stats_label.text())
        self.assertIn("待复核 2", self.win.stats_label.text())
        self.assertIn("冲突 1", self.win.stats_label.text())
        cand = self._review_candidate()
        self._select_candidate(self.win, cand)
        self.assertEqual(self.win.selected["left"], cand["left"])
        self.assertIn("↔", self.win.header_label.text())
        self.assertIn("当前代号", self.win.code_label.text())
        detail = self.win.detail_view.toPlainText()
        self.assertIn("出现证据", detail)
        self.assertIn("第1页", detail)
        self.assertIn("候选依据", detail)
        self.assertTrue(self.win.occurrence_links)
        self.assertIn('<a href="occ:', self.win.detail_view.toHtml())
        # 状态筛选
        self.win.status_filter.setCurrentText("待复核")
        self.assertEqual(self.win.table.row_count(), 1)
        self.win.status_filter.setCurrentText("全部")
        self.assertEqual(self.win.table.row_count(), 2)
        # 搜索筛选
        self.win.search_input.setText(cand["left"][:2])
        self.assertGreaterEqual(self.win.table.row_count(), 1)
        self.win.search_input.setText("绝对不存在的词xyz")
        self.assertEqual(self.win.table.row_count(), 0)
        self.assertEqual(self.win.detail_view.toPlainText(), "")
        self.win.search_input.setText("")
        self.assertEqual(self.win.table.row_count(), 2)
        # 清除选择
        self.win.on_clear_selection()
        self.assertIsNone(self.win.selected)

    # ------------------------------------------------------------ 2. 合并 / 拆分
    def test_merge_cancel_confirm_and_split_again(self):
        cand = self._review_candidate()
        self._select_candidate(self.win, cand)
        before = self.controller.decision_count
        with mock.patch("ui_qt.entity_review.ModalDialog.confirm", return_value=False):
            self.win.on_merge()
        self.assertEqual(self.controller.decision_count, before)
        self.assertEqual(len(self.win.candidates), 2)

        left_code = self.controller.code_for("演示卷一", cand["left"])
        right_code = self.controller.code_for("演示卷一", cand["right"])
        with mock.patch("ui_qt.entity_review.ModalDialog.confirm", return_value=True) as cf:
            self.win.on_merge()
        self.assertTrue(cf.called)
        self.assertEqual(self.controller.code_for("演示卷一", cand["left"]), left_code)
        self.assertEqual(len(self.win.candidates), 2)
        self.assertEqual(len(self.controller.candidates), 1)
        self.assertEqual(len(self.controller.confirmed_candidates), 1)
        self.assertEqual(self.win.selected["status"], "confirmed")
        self.assertIn("复核为", self.win.selected["confirmation"])
        self.assertEqual(self.win.separate_btn.text(), "拆分为原写法")
        btn_text = self.win.merge_a_btn.text() + " / " + self.win.merge_b_btn.text()
        self.assertIn(cand["left"], btn_text)
        self.assertIn(cand["right"], btn_text)

        with mock.patch("ui_qt.entity_review.ModalDialog.confirm", return_value=True):
            self.win.on_separate()
        self.assertEqual(self.win.selected["decision"], "separate")
        self.assertEqual(self.controller.code_for("演示卷一", cand["left"]), left_code)
        self.assertEqual(self.controller.code_for("演示卷一", cand["right"]), right_code)

    def test_merge_b_and_custom_name(self):
        cand = self._review_candidate()
        self._select_candidate(self.win, cand)
        with mock.patch("ui_qt.entity_review.ModalDialog.confirm", return_value=True):
            self.win.on_merge_b()
        self.assertEqual(self.win.selected.get("canonical"), cand["right"])
        self.assertEqual(self.controller.code_for("演示卷一", cand["left"]),
                         self.controller.code_for("演示卷一", cand["right"]))

        # 自定义确认名称 C（新控制器，避免上一窗已合并掉待复核项）
        from review_controller import ReviewController
        from ui_qt.entity_review import demo_documents
        c2 = ReviewController()
        c2.set_documents(demo_documents())
        win2 = self._make_window(c2)
        win2.refresh()
        cand2 = self._review_candidate(win2)
        self._select_candidate(win2, cand2)
        with mock.patch("ui_qt.entity_review.QtWidgets.QInputDialog.getText",
                        return_value=("张某丙", True)), \
                mock.patch("ui_qt.entity_review.ModalDialog.confirm", return_value=True):
            win2.on_custom_name()
        self.assertEqual(win2.selected.get("canonical"), "张某丙")
        self.assertEqual(c2.code_for("演示卷一", cand2["left"]),
                         c2.code_for("演示卷一", cand2["right"]))
        # 非法名称拒绝
        c3 = ReviewController()
        c3.set_documents(demo_documents())
        win3 = self._make_window(c3)
        win3.refresh()
        cand3 = self._review_candidate(win3)
        self._select_candidate(win3, cand3)
        with mock.patch("ui_qt.entity_review.QtWidgets.QInputDialog.getText",
                        return_value=("a", True)), \
                mock.patch.object(win3, "_error") as err:
            win3.on_custom_name()
        self.assertTrue(err.called)
        self.assertIn("格式不正确", err.call_args[0][0])

    # ------------------------------------------------------------ 3. 证件核对 / 出现级改派
    def _load_identifier_controller(self):
        from review_controller import ReviewController
        docs = [
            CaseDocument("卷一", "被告人：张某甲，身份证号：11010519491231002X。", {"level": "soft"}),
            CaseDocument("卷二", "证人：张某甲，身份证号：110105194912310037。", {"level": "soft"}),
        ]
        c = ReviewController()
        c.set_documents(docs)
        return c

    def test_identifier_review_and_independent_occurrence(self):
        c = self._load_identifier_controller()
        win = self._make_window(c)
        win.refresh()
        cand = next(x for x in win.candidates if x["status"] == "split_review")
        self._select_candidate(win, cand)
        self.assertIn("关联证件证据", win.detail_view.toPlainText())
        self.assertFalse(win.identity_btn.isHidden())
        self.assertFalse(win.identity_top_btn.isHidden())
        self.assertFalse(win.identity_evidence_btn.isHidden())
        self.assertFalse(win.merge_a_btn.isEnabled())
        self.assertFalse(win.trim_btn.isEnabled())
        menu = win.build_candidate_menu()
        self.assertEqual(menu.actions()[0].text(), "核验证件并确认同一主体")
        self.assertIn("查看关联证件证据", [a.text() for a in menu.actions()])
        win.show_identifier_evidence()
        self.assertIn("已定位", win.status_label.text())
        with mock.patch("ui_qt.entity_review.ModalDialog.confirm", return_value=True):
            win.on_identity_same()
        self.assertEqual(win.selected["decision"], "identity_same")
        # identity_same 后仍显示证件证据按钮，且合并按钮禁用
        self.assertFalse(win.identity_evidence_btn.isHidden())
        self.assertFalse(win.merge_a_btn.isEnabled())

        # 出现级：独立为新主体
        c2 = self._load_identifier_controller()
        win2 = self._make_window(c2)
        win2.refresh()
        cand2 = next(x for x in win2.candidates if x["status"] == "split_review")
        self._select_candidate(win2, cand2)
        sample = cand2["left_samples"][0]
        with mock.patch("ui_qt.entity_review.ModalDialog.confirm", return_value=True):
            win2.create_independent_occurrence(sample)
        state = c2.occurrence_state(sample)
        self.assertEqual(state["override"]["target_mode"], "new_independent_subject")
        self.assertTrue(state.get("target_code"))
        # 已新建独立主体的归并菜单
        cand_now = win2.selected or next(x for x in win2.candidates if x["status"] == "split_review")
        menu2 = win2.build_occurrence_menu(sample, cand_now)
        texts = [a.text() for a in menu2.actions()]
        self.assertTrue(any("改归已新建独立主体" == t for t in texts))
        self.assertTrue(any("恢复这一次出现的组级决定" == t for t in texts))

    def test_occurrence_override_and_restore(self):
        cand = self._review_candidate()
        self._select_candidate(self.win, cand)
        self.assertTrue(self.win.occurrence_links)
        key, link = next(iter(self.win.occurrence_links.items()))
        sample = link["sample"]
        self.assertIn(sample["raw"], self.win.detail_view.toPlainText())
        menu = self.win.build_occurrence_menu(sample, cand)
        texts = [a.text() for a in menu.actions() if a.text()]
        self.assertIn("本次出现独立为新主体", texts)
        self.assertTrue(any(t.startswith("本次出现改归 A：") for t in texts))
        target_act = [a for a in menu.actions()
                      if a.text().startswith("本次出现改归 B：")][0]
        target = target_act.text().split("：", 1)[1]
        target_act.trigger()
        state = self.controller.occurrence_state(sample)
        self.assertEqual(state["override"]["target_variant"], target)
        self.assertIn("已只改派这一次出现到", self.win.status_label.text())
        # 恢复
        self.win.clear_occurrence_override(sample)
        self.assertIsNone(self.controller.occurrence_state(sample)["override"])
        self.assertIn("已恢复组级决定", self.win.status_label.text())
        # 非 occ: 链接忽略
        self.win._on_anchor_clicked("https://example.invalid/x")

    # ------------------------------------------------------------ 4. 批量保留
    def test_batch_separate(self):
        self.win.table.selectAll()
        chosen = self.win.selected_candidates()
        self.assertEqual(len(chosen), 2)
        with mock.patch("ui_qt.entity_review.ModalDialog.confirm", return_value=False):
            self.win.on_batch_separate()
        self.assertEqual(len(self.win.candidates), 2)
        with mock.patch("ui_qt.entity_review.ModalDialog.confirm", return_value=True) as cf:
            self.win.on_batch_separate()
        self.assertTrue(cf.called)
        self.assertIn("已批量确认 2 项：保留为不同主体", self.win.status_label.text())
        self.assertEqual(len(self.win.candidates), 2)
        # 空选择提示
        self.win.on_clear_selection()
        self.win.on_batch_separate()
        self.assertIn("请先在左侧选中", self.win.status_label.text())

    # ------------------------------------------------------------ 5. 裁剪前缀
    def test_trim_dialog_validation_and_apply(self):
        from ui_qt.entity_review import TrimSubjectDialog
        cand = self._review_candidate()
        self._select_candidate(self.win, cand)
        dlg = self._track(TrimSubjectDialog(self.win, cand, self.controller))
        self.assertIsNotNone(dlg.left_input)
        self.assertIsNotNone(dlg.right_input)
        # 非法：太短/不在原写法里
        dlg.left_input.setText("x")
        self.assertIn("必须是原写法里的连续片段", dlg.previews["left"].text())
        self.assertFalse(dlg.confirm())
        self.assertIn("保留写法必须是", dlg.error_label.text())
        # 合法：保留后两字
        keep_l = cand["left"][-2:]
        keep_r = cand["right"][-2:]
        dlg.left_input.setText(keep_l)
        dlg.right_input.setText(keep_r)
        self.assertIn("只替换", dlg.previews["left"].text())
        self.assertTrue(dlg.merge_cb.isChecked())
        self.assertTrue(dlg.confirm())
        self.assertEqual(dlg.result_data, {"ok": True, "left": keep_l,
                                           "right": keep_r, "merge": True})

        # 主窗应用：写入裁剪规则并合并
        with mock.patch.object(self.win, "_ask_trim_dialog", return_value=dlg.result_data):
            self.win.on_trim_subject()
        kind = cand.get("kind") or "person"
        self.assertEqual(self.controller.subject_trim(kind, cand["left"])["keep"], keep_l)
        confirmed = next(c for c in self.win.candidates
                         if {c["left"], c["right"]} == {cand["left"], cand["right"]})
        self.assertEqual(confirmed.get("decision"), "merge")
        self.assertEqual(confirmed.get("canonical"), keep_l)
        self.assertIn("已裁剪前缀", self.win.detail_view.toPlainText())

    # ------------------------------------------------------------ 6. 预览 / 导出
    def test_busy_dialog_and_preview_flow(self):
        self.win._set_busy(True, "正在生成当前卷脱敏预览……")
        self.assertTrue(self.win.busy)
        wd = self.win.wait_dialog
        self.assertIsNotNone(wd)
        self.assertEqual((wd.bar.minimum(), wd.bar.maximum()), (0, 0))
        wd.started -= 2.0
        wd._tick()
        self.assertIn("2.", wd.elapsed_label.text())
        self.assertIn("不是界面死机", wd.elapsed_label.text())
        self.win._set_busy(False)
        self.assertIsNone(self.win.wait_dialog)
        self.assertFalse(self.win.busy)

        self.win.on_preview()
        self.assertTrue(self.win.busy)
        self.assertIsNotNone(self.win.wait_dialog)
        self.assertTrue(self._wait(lambda: not self.win.busy and self.win.last_preview_result is not None))
        self.assertIsNotNone(self.win._preview_dialog)
        pd = self._track(self.win._preview_dialog)
        self.assertIn("实验脱敏预览", pd.windowTitle())
        self.assertTrue(pd.text_edit.toPlainText().strip())
        self.assertIn("实体", pd.summary_label.text())
        self.assertIn("脱敏预览已生成，未写入文件", self.win.status_label.text())
        pd.close()

    def test_export_confirm_and_blocked_force_flow(self):
        from review_export import ExportBlockedError
        base = os.path.join(self.root, "导出基目录")
        os.makedirs(base, exist_ok=True)
        calls = []
        manifests = [
            {"status": "verified", "forced_unverified": False,
             "sensitive_mapping": os.path.join(base, "导出", "案件级敏感映射.md")},
        ]

        def fake_export(controller, outdir, force_unverified=False):
            calls.append((outdir, bool(force_unverified)))
            return manifests[min(len(calls) - 1, len(manifests) - 1)]

        with mock.patch("ui_qt.entity_review.QtWidgets.QFileDialog.getExistingDirectory",
                        return_value=base), \
                mock.patch("ui_qt.entity_review.ModalDialog.confirm", return_value=True), \
                mock.patch.object(self.win, "_open_dir") as opened, \
                mock.patch("ui_qt.entity_review.export_case", side_effect=fake_export):
            self.win.on_export()
            self.assertTrue(self._wait(lambda: opened.called))
        self.assertEqual(calls, [(os.path.join(base, "导出"), False)])
        self.assertIn("复核结果已导出", self.win.status_label.text())
        opened.assert_called_with(os.path.join(base, "导出"))

        # 预检未通过 → 阻断正式导出 → 确认后强制导出（待复核版本）
        calls2 = []
        state = {"n": 0}

        def fake_export2(controller, outdir, force_unverified=False):
            calls2.append((outdir, bool(force_unverified)))
            state["n"] += 1
            if state["n"] == 1:
                raise ExportBlockedError({
                    "documents": [{"doc_id": "demo", "text": "存在疑似未脱敏 1 项"}],
                    "total": {"suspects": 1}})
            return {"status": "blocked", "forced_unverified": True,
                    "warning": "存在未通过自检项",
                    "sensitive_mapping": os.path.join(outdir, "案件级敏感映射.md")}

        with mock.patch("ui_qt.entity_review.QtWidgets.QFileDialog.getExistingDirectory",
                        return_value=base), \
                mock.patch("ui_qt.entity_review.ModalDialog.confirm", return_value=True), \
                mock.patch.object(self.win, "_open_dir") as opened2, \
                mock.patch("ui_qt.entity_review.export_case", side_effect=fake_export2):
            self.win.on_export()
            self.assertTrue(self._wait(lambda: opened2.called))
        self.assertEqual(len(calls2), 2)
        self.assertFalse(calls2[0][1])
        self.assertTrue(calls2[1][1])
        self.assertTrue(calls2[1][0].endswith(os.sep + "待复核导出") or "待复核" in calls2[1][0])
        self.assertIn("未通过自检导出（仅限本机）", self.win.status_label.text())
        opened2.assert_called_once()

    # ------------------------------------------------------------ 7. 打开 / 载入 / 保存 / 备份
    def test_open_files_load_and_save_restore_registry(self):
        # 打开卷宗 MD（后台线程 + 事件轮询）
        md = os.path.join(self.root, "演示卷.md")
        with open(md, "w", encoding="utf-8") as fh:
            fh.write("被告人：张某甲，男。\n证人：李某甲。\n第三人：李某乙。\n"
                     "李某甲与李某乙分别陈述。\n被讯问人：张某乙，男。\n张某甲供述后，张某乙补充。")
        with mock.patch("ui_qt.entity_review.QtWidgets.QFileDialog.getOpenFileNames",
                        return_value=([md], "")), \
                mock.patch("ui_qt.entity_review.ModalDialog.confirm", return_value=True):
            self.win.on_open_files()
            self.assertTrue(self.win.busy)
            self.assertTrue(self._wait(lambda: not self.win.busy
                                       and self.controller.prepared
                                       and len(self.win.candidates) >= 1))
        self.assertIn("已载入 1 份卷宗", self.win.status_label.text())
        self.assertIn("卷宗 1", self.win.stats_label.text())

        # 保存映射（两次以上才会生成备份）：后台线程执行，完成后事件回调刷新
        reg = os.path.join(self.root, "案件级实体映射.json")
        with mock.patch("ui_qt.entity_review.QtWidgets.QFileDialog.getSaveFileName",
                        return_value=(reg, "")), \
                mock.patch("ui_qt.entity_review.ModalDialog.confirm", return_value=True):
            self.win.on_save_registry()
            self.assertTrue(self.win.busy, "保存映射应在后台线程执行（不阻塞界面）")
            self.assertTrue(self._wait(lambda: not self.win.busy
                                       and "实验映射已保存" in self.win.status_label.text()))
        self.assertTrue(os.path.isfile(reg))
        self.assertIn("实验映射已保存", self.win.status_label.text())
        self.assertEqual(self.win.controller.registry_path, reg)
        with mock.patch("ui_qt.entity_review.QtWidgets.QFileDialog.getSaveFileName",
                        return_value=(reg, "")), \
                mock.patch("ui_qt.entity_review.ModalDialog.confirm", return_value=True):
            self.win.on_save_registry()
            self.assertTrue(self._wait(lambda: not self.win.busy
                                       and "实验映射已保存" in self.win.status_label.text()))
        backups = __import__("entity_resolution").list_backups(reg)
        self.assertTrue(backups)
        with mock.patch("ui_qt.entity_review.ModalDialog.confirm", return_value=True):
            self.win.on_restore_backup(backups[0])
            self.assertTrue(self.win.busy, "恢复备份应在后台线程执行（不阻塞界面）")
            self.assertTrue(self._wait(lambda: not self.win.busy
                                       and "已恢复备份" in self.win.status_label.text()))
        self.assertIn("已恢复备份", self.win.status_label.text())

        # 载入映射
        with mock.patch("ui_qt.entity_review.QtWidgets.QFileDialog.getOpenFileName",
                        return_value=(reg, "")), \
                mock.patch("ui_qt.entity_review.ModalDialog.confirm", return_value=True):
            self.win.on_load_registry()
            self.assertTrue(self._wait(lambda: not self.win.busy
                                       and "映射已载入" in self.win.status_label.text()))
        self.assertIn("映射已载入", self.win.status_label.text())

    # ------------------------------------------------------------ 8. 关闭 / 录制 / 入口
    def test_shutdown_unsaved_confirm_and_recorder(self):
        cand = self._review_candidate()
        self._select_candidate(self.win, cand)
        with mock.patch("ui_qt.entity_review.ModalDialog.confirm", return_value=True):
            self.win.on_merge_a()
        self.assertTrue(self.controller.dirty)
        with mock.patch("ui_qt.entity_review.ModalDialog.confirm", return_value=False):
            self.assertFalse(self.win.shutdown())
        self.assertFalse(self.win._destroyed)
        with mock.patch("ui_qt.entity_review.ModalDialog.confirm", return_value=True):
            self.assertTrue(self.win.shutdown())
        self.assertTrue(self.win._destroyed)
        self.assertFalse(self.win._poll_timer.isActive())

        # 录制器 finalize 口径
        class DummyRecorder:
            def __init__(self):
                self.calls = []

            def record(self, *a, **k):
                self.calls.append(("record", a, k))

            def record_prepared(self, controller, reason=""):
                self.calls.append(("record_prepared", reason))

            def finalize(self, controller, reason):
                self.calls.append(("finalize", reason))

        from review_controller import ReviewController
        rec = DummyRecorder()
        c2 = ReviewController(recorder=rec)
        c2.set_documents(__import__("ui_qt.entity_review", fromlist=["demo_documents"]).demo_documents())
        w2 = self._make_window(c2)
        w2.refresh()
        self.assertTrue(w2.shutdown(force=False))
        self.assertEqual(rec.calls[-1], ("finalize", "closed"))

    def test_build_controller_cli(self):
        from ui_qt.entity_review import build_controller, build_parser
        args = build_parser().parse_args(["--demo"])
        self.assertTrue(args.demo)
        c = build_controller(args)
        self.assertTrue(c.prepared)
        self.assertEqual(len(c.all_candidates), 2)
        md = os.path.join(self.root, "卷.md")
        with open(md, "w", encoding="utf-8") as fh:
            fh.write("被告人：张某甲，男。\n证人：李某甲。\n第三人：李某乙。\n")
        args2 = build_parser().parse_args(["--md", md, "--recall-v2"])
        c2 = build_controller(args2)
        self.assertTrue(c2.prepared)
        self.assertEqual(c2.documents[0].opts.get("recall_v2"), True)
        # 启动脚本存在且入口参数与旧 Tk 版一致
        script = os.path.join(ROOT, "entity_review_qt.py")
        self.assertTrue(os.path.isfile(script))
        with open(script, encoding="utf-8") as fh:
            src = fh.read()
        self.assertIn("ui_qt.entity_review", src)


    # ------------------------------------------------------------ 第二轮审查 P1-9
    def test_busy_blocks_decisions_menu_and_busy_dialog_cannot_be_clicked_away(self):
        win = self.win
        cand = self._review_candidate(win)
        self._select_candidate(win, cand)
        win._set_busy(True, "后台处理中……")
        try:
            menu = win.build_candidate_menu()
            self.assertTrue(menu.actions())
            self.assertTrue(all(not a.isEnabled() for a in menu.actions()))
            before = len(win.controller.engine.registry.data.get("review_decisions") or [])
            with mock.patch("ui_qt.entity_review.ModalDialog.confirm", return_value=True):
                win.on_merge_a()
                win.on_merge_b()
                win.on_separate()
            after = len(win.controller.engine.registry.data.get("review_decisions") or [])
            self.assertEqual(before, after, "忙碌态下不允许插入决策")
            # BusyDialog 不能被 X / Esc 关掉（只能由 _set_busy(False) 放行）
            dlg = win.wait_dialog
            self.assertIsNotNone(dlg)
            dlg.reject()
            dlg.close()
            self.assertFalse(dlg._allow_close)
            self.assertFalse(dlg.closed)
            self.assertIs(win.wait_dialog, dlg)
        finally:
            win._set_busy(False)
        self.assertIsNone(win.wait_dialog)


    def test_trim_dialog_accepts_bracket_org_name_as_canonical(self):
        """维护者反馈：裁剪前后缀对话框，带全角括号的机构主写法点确定没反应。"""
        from ui_qt.entity_review import TrimSubjectDialog
        cand = {"kind": "org", "left": "某甲北京例癸（广州）律师事务所",
                "right": "北京例癸（广州）律师事务所"}
        dlg = TrimSubjectDialog(self.win, cand, self.controller)
        self._dialogs.append(dlg)
        dlg.left_input.setText("北京例癸（广州）律师事务所")
        dlg.right_input.setText("北京例癸（广州）律师事务所")
        dlg.merge_cb.setChecked(True)
        self.assertTrue(dlg.confirm(), dlg.error_label.text())
        self.assertEqual(dlg.result_data["left"], "北京例癸（广州）律师事务所")
        self.assertTrue(dlg.result_data["merge"])
        # 合法子串但含不允许的字符 → 仍拦住并给出新提示
        bad = {"kind": "org", "left": "北京#例壬有限公司", "right": "北京例壬有限公司"}
        dlg2 = TrimSubjectDialog(self.win, bad, self.controller)
        self._dialogs.append(dlg2)
        dlg2.left_input.setText("北京#例壬")
        dlg2.merge_cb.setChecked(True)
        self.assertFalse(dlg2.confirm())
        self.assertIn("2–40", dlg2.error_label.text())


def QApplicationProcess():
    QtWidgets.QApplication.processEvents()


if __name__ == "__main__":
    unittest.main()
