# -*- coding: utf-8 -*-
"""ui_qt/entity_review.py 单元覆盖补充（覆盖率尾数：弹窗/菜单/文件流/关闭/入口分支）。

全部使用合成演示数据与临时目录；弹窗（QMessageBox / QInputDialog / QFileDialog /
QMenu.exec）一律打桩，不阻塞、不弹真窗。
"""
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
from tests.qt_cleanup import snapshot_widgets, cleanup_new_widgets  # noqa: E402

try:
    import PySide6  # noqa: F401
    from PySide6 import QtCore, QtWidgets
    HAS_QT = True
except Exception:
    HAS_QT = False

import activity_log  # noqa: E402
from case_adapter import CaseDocument  # noqa: E402


class _FakeEvent:
    def __init__(self):
        self.accepted = None
        self.ignored = False

    def accept(self):
        self.accepted = True
        self.ignored = False

    def ignore(self):
        self.accepted = False
        self.ignored = True


@unittest.skipUnless(HAS_QT, "未安装 PySide6")
class QtEntityReviewUnitsTests(unittest.TestCase):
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

    # ---------------------------------------------------------------- 辅助
    def _make_window(self, controller=None):
        from ui_qt.entity_review import EntityReviewWindow
        w = EntityReviewWindow(controller)
        self._wins.append(w)
        return w

    def _review_candidate(self, win=None):
        win = win or self.win
        return next(c for c in win.candidates if c.get("status") == "review")

    def _select_candidate(self, win, candidate):
        idx = win.candidates.index(candidate)
        row = win._visible_indices.index(idx)
        win.table.select_row(row)
        win._on_table_selection()
        QtWidgets.QApplication.processEvents()
        return win.selected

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

    def _split_window(self):
        from review_controller import ReviewController
        from ui_qt.entity_review import EntityReviewWindow  # noqa: F401
        docs = [
            CaseDocument("卷一", "被告人：张某甲，身份证号：11010519491231002X。", {"level": "soft"}),
            CaseDocument("卷二", "证人：张某甲，身份证号：110105194912310037。", {"level": "soft"}),
        ]
        c = ReviewController()
        c.set_documents(docs)
        win = self._make_window(c)
        win.refresh()
        cand = next(x for x in win.candidates if x["status"] == "split_review")
        self._select_candidate(win, cand)
        return win, c, cand

    # ---------------------------------------------------------------- 早期守卫 / 详情
    def test_early_guard_methods_on_bare_object(self):
        from ui_qt.entity_review import EntityReviewWindow
        EntityReviewWindow._refresh_decision_buttons(types.SimpleNamespace())
        EntityReviewWindow._apply_filters(types.SimpleNamespace())

    def test_append_samples_html_edge_paths(self):
        win = self.win
        cand = self._review_candidate()
        self._select_candidate(win, cand)
        parts = []
        win._append_samples_html(parts, "标题", "张某甲", [])          # 无样本分支
        self.assertTrue(any("未找到可直接展示" in p for p in parts))
        # 偏移不符但能在上下文里找到 → 重新计算位置
        parts = []
        sample_ok = {"doc_id": "演示卷一", "raw": "张某甲", "start": 0, "end": 3,
                     "context_start": 0, "context": "前言张某甲后文",
                     "page": 1, "role": "被告人", "source": "x"}
        win._append_samples_html(parts, "标题", "张某甲", [sample_ok])
        self.assertTrue(any("occ:" in p and "前言" in p for p in parts))
        # 上下文里也找不到 → 链接附在末尾
        parts = []
        sample_bad = {"doc_id": "演示卷一", "raw": "张某甲", "start": 0, "end": 3,
                      "context_start": 0, "context": "完全不含姓名",
                      "page": 1, "role": "", "source": ""}
        win._append_samples_html(parts, "标题", "张某甲", [sample_bad])
        self.assertTrue(any("occ:" in p for p in parts))

    def test_show_candidate_suffix_trim_display(self):
        win = self.win
        cand = self._review_candidate()
        self._select_candidate(win, cand)
        self.controller.set_subject_trims([("org", "原告某某公司北京", "原告某某公司")])
        fake = {"left": "原告某某公司北京", "right": "另一公司", "kind": "org",
                "status": "review", "reason": "合成理由", "documents": ["演示卷一"],
                "left_samples": [], "right_samples": []}
        win.show_candidate(fake)
        self.assertIn("截掉后面", win.detail_view.toPlainText())

    def test_show_identifier_evidence_without_hint(self):
        with mock.patch("ui_qt.entity_review.QtWidgets.QMessageBox.information") as info:
            self.win.show_identifier_evidence()
        self.assertTrue(info.called)

    def test_on_anchor_clicked_valid_and_unknown_link(self):
        win = self.win
        cand = self._review_candidate()
        self._select_candidate(win, cand)
        sample = cand["left_samples"][0]
        win.occurrence_links = {"7": {"sample": sample, "candidate": cand}}
        fake_menu = mock.Mock()
        with mock.patch.object(win, "build_occurrence_menu", return_value=fake_menu):
            win._on_anchor_clicked("occ:7")
        self.assertTrue(fake_menu.exec.called)
        self.assertIs(win._last_menu, fake_menu)
        win._on_anchor_clicked("occ:不存在")            # 链接键未命中 → 直接返回

    # ---------------------------------------------------------------- 出现级改派
    def test_occurrence_override_menu_suggestions_and_error_paths(self):
        win = self.win
        cand = self._review_candidate()
        self._select_candidate(win, cand)
        sample = cand["left_samples"][0]
        win.busy = True
        win.apply_occurrence_override(sample, cand["right"])
        win.assign_independent_occurrence(sample, "S1")
        win.clear_occurrence_override(sample)
        win.busy = False
        # 同组名称确认文案
        with mock.patch.object(win.controller, "set_occurrence_override") as setter:
            setter.return_value = None
            win.apply_occurrence_override(sample, cand["left"])
        # 改派异常降级
        with mock.patch.object(win.controller, "set_occurrence_override",
                               side_effect=RuntimeError("boom")), \
                mock.patch("ui_qt.entity_review.QtWidgets.QMessageBox.warning") as warn:
            win.apply_occurrence_override(sample, cand["right"])
        self.assertTrue(warn.called)
        # 新建独立主体：确认取消 / 异常降级 / 成功
        with mock.patch("ui_qt.entity_review.ModalDialog.confirm", return_value=False):
            win.create_independent_occurrence(sample)
        self.assertIsNone(self.controller.occurrence_state(sample)["override"])
        with mock.patch("ui_qt.entity_review.ModalDialog.confirm", return_value=True), \
                mock.patch.object(win.controller, "create_independent_occurrence",
                                  side_effect=RuntimeError("boom")), \
                mock.patch("ui_qt.entity_review.QtWidgets.QMessageBox.warning") as warn2:
            win.create_independent_occurrence(sample)
        self.assertTrue(warn2.called)
        # 同组文案（真实走 controller：目标=自身写法 → same_group_name）
        with mock.patch("ui_qt.entity_review.ModalDialog.confirm", return_value=True):
            win.create_independent_occurrence(sample)
        # 独立主体：分配成功 / 异常
        subject = self.controller.create_independent_occurrence(cand["right_samples"][0])
        sid = self.controller.occurrence_subject_options(cand["right_samples"][0])[0]["subject_id"]
        self.assertIsNotNone(subject)
        win.assign_independent_occurrence(cand["right_samples"][0], sid)
        self.assertIn("已归入所选独立主体", win.status_label.text())
        with mock.patch.object(win.controller, "assign_occurrence_subject",
                               side_effect=RuntimeError("boom")), \
                mock.patch("ui_qt.entity_review.QtWidgets.QMessageBox.warning") as warn3:
            win.assign_independent_occurrence(cand["right_samples"][0], sid)
        self.assertTrue(warn3.called)
        with mock.patch.object(win.controller, "clear_occurrence_override",
                               side_effect=RuntimeError("boom")), \
                mock.patch("ui_qt.entity_review.QtWidgets.QMessageBox.warning") as warn4:
            win.clear_occurrence_override(sample)
        self.assertTrue(warn4.called)

    def test_same_group_override_status_text(self):
        win = self.win
        cand = self._review_candidate()
        self._select_candidate(win, cand)
        sample = cand["left_samples"][0]
        win.apply_occurrence_override(sample, cand["left"])
        self.assertIn("同属一组，代号不变", win.status_label.text())
        menu = win.build_occurrence_menu(sample, cand)
        self.assertIsNotNone(menu)

    def test_occurrence_menu_with_suggestions_and_existing_subject(self):
        win = self.win
        cand = self._review_candidate()
        self._select_candidate(win, cand)
        sample = cand["left_samples"][0]
        self.controller.create_independent_occurrence(sample)
        with mock.patch.object(win.controller, "name_suggestions", return_value=["张某丙"]):
            menu = win.build_occurrence_menu(sample, cand)
        texts = [a.text() for a in menu.actions() if a.text()]
        self.assertTrue(any("改归其他候选 C" in t for t in texts))
        self.assertTrue(any("改归已新建独立主体" == t for t in texts))

    # ---------------------------------------------------------------- 菜单 / 右键
    def test_build_candidate_menu_actions_and_no_selection(self):
        win = self.win
        win.selected = None
        self.assertEqual(win.build_candidate_menu().actions(), [])
        cand = self._review_candidate()
        self._select_candidate(win, cand)
        with mock.patch.object(win, "on_merge_a") as m_a, \
                mock.patch.object(win, "on_merge_b") as m_b, \
                mock.patch.object(win, "on_custom_name") as m_c, \
                mock.patch.object(win, "on_trim_subject") as m_t, \
                mock.patch.object(win, "on_separate") as m_s, \
                mock.patch.object(win.controller, "name_suggestions",
                                  return_value=["张某丙"]):
            menu = win.build_candidate_menu()
            acts = [a for a in menu.actions() if a.text()]
            by_text = {a.text(): a for a in acts}
            by_text["合并为 A：%s" % cand["left"]].trigger()
            by_text["合并为 B：%s" % cand["right"]].trigger()
            by_text["自定义确认名称…"].trigger()
            by_text["裁剪前缀 / 只留主体…"].trigger()
            by_text["保留冲突"].trigger()
            sub = next(a.menu() for a in acts if a.text() == "合并并确认其他近似名称")
            sub.actions()[0].trigger()
        self.assertTrue(m_a.called and m_b.called and m_s.called and m_t.called)
        self.assertTrue(m_c.called)
        m_c.assert_any_call("张某丙")

    def test_table_context_menu_guards_and_normal(self):
        win = self.win
        fake_menu = mock.Mock()
        with mock.patch.object(win, "build_candidate_menu", return_value=fake_menu):
            win.busy = True
            win._table_context_menu(QtCore.QPoint(5, 5))
            win.busy = False
            win._table_context_menu(QtCore.QPoint(-9999, -9999))    # 无有效行
            saved = win._visible_indices
            win._visible_indices = []
            win.table.show()
            QtWidgets.QApplication.processEvents()
            idx = win.table.model().index(0, 0)
            pos = win.table.visualRect(idx).center()
            win._table_context_menu(pos)                             # 行号越界守卫
            win._visible_indices = saved
            win._table_context_menu(pos)                             # 正常打开菜单
        self.assertTrue(fake_menu.exec.called)

    # ---------------------------------------------------------------- 批量
    def test_batch_separate_guards_skip_missing_and_error(self):
        win = self.win
        win.busy = True
        win.on_batch_separate()
        win.busy = False
        # 只选到证件核对待处理项 → 跳过并提示
        split_win, _c, _cand = self._split_window()
        split_win.table.selectAll()
        split_win.on_batch_separate()
        self.assertIn("证件核对待单独核验", split_win.status_label.text())
        # 候选已刷新消失 → continue（计数 0）
        win.table.selectAll()
        fake_cand = {"left": "甲", "right": "乙", "status": "review"}
        with mock.patch.object(win, "selected_candidates", return_value=[fake_cand]), \
                mock.patch("ui_qt.entity_review.ModalDialog.confirm", return_value=True):
            win.on_batch_separate()
        self.assertIn("已批量确认 0 项", win.status_label.text())
        # 单条决策抛异常 → 汇总失败数
        self._select_candidate(win, self._review_candidate(win))
        with mock.patch.object(win.controller, "decide", side_effect=RuntimeError("boom")), \
                mock.patch("ui_qt.entity_review.ModalDialog.confirm", return_value=True):
            win.on_batch_separate()
        self.assertIn("失败 1 项", win.status_label.text())

    # ---------------------------------------------------------------- 打开 / 载入 / 恢复 / 保存
    def test_open_files_guards_empty_and_worker_error(self):
        win = self.win
        win.busy = True
        win.on_open_files()
        win.busy = False
        with mock.patch("ui_qt.entity_review.ModalDialog.confirm", return_value=False):
            win.controller.dirty = True
            win.on_open_files()
        win.controller.dirty = False
        with mock.patch("ui_qt.entity_review.QtWidgets.QFileDialog.getOpenFileNames",
                        return_value=([], "")):
            win.on_open_files()
        with mock.patch("ui_qt.entity_review.QtWidgets.QFileDialog.getOpenFileNames",
                        return_value=([os.path.join(self.root, "x.md")], "")), \
                mock.patch.object(win.controller, "documents_from_paths",
                                  side_effect=RuntimeError("boom")), \
                mock.patch("ui_qt.entity_review.QtWidgets.QMessageBox.warning") as warn:
            win.on_open_files()
            self.assertTrue(self._wait(lambda: not win.busy
                                       and "操作失败" in win.status_label.text()))
        self.assertTrue(warn.called)

    def test_load_registry_guards_empty_and_worker_error(self):
        win = self.win
        win.busy = True
        win.on_load_registry()
        win.busy = False
        with mock.patch("ui_qt.entity_review.ModalDialog.confirm", return_value=False):
            win.controller.dirty = True
            win.on_load_registry()
        win.controller.dirty = False
        with mock.patch("ui_qt.entity_review.QtWidgets.QFileDialog.getOpenFileName",
                        return_value=("", "")):
            win.on_load_registry()
        with mock.patch("ui_qt.entity_review.QtWidgets.QFileDialog.getOpenFileName",
                        return_value=(os.path.join(self.root, "r.json"), "")), \
                mock.patch.object(win.controller, "load_registry",
                                  side_effect=RuntimeError("boom")), \
                mock.patch("ui_qt.entity_review.QtWidgets.QMessageBox.warning") as warn:
            win.on_load_registry()
            self.assertTrue(self._wait(lambda: not win.busy
                                       and "操作失败" in win.status_label.text()))
        self.assertTrue(warn.called)

    def test_restore_backup_all_dialog_paths(self):
        win = self.win
        win.busy = True
        win.on_restore_backup()
        win.busy = False
        # 无映射路径
        with mock.patch("ui_qt.entity_review.QtWidgets.QMessageBox.information") as info:
            win.controller.engine.registry_path = None
            win.on_restore_backup()
        self.assertTrue(info.called)
        # 有映射但无备份
        reg = os.path.join(self.root, "reg.json")
        win.controller.engine.registry_path = reg
        with mock.patch("ui_qt.entity_review.list_backups", return_value=[]), \
                mock.patch("ui_qt.entity_review.QtWidgets.QMessageBox.information") as info2:
            win.on_restore_backup()
        self.assertTrue(info2.called)
        # 有备份：取消选择
        b1 = os.path.join(self.root, "b1.json")
        b2 = os.path.join(self.root, "b2.json")
        for path in (b1, b2):
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("{}")
        captured = {}

        def fake_item(_parent, _title, _label, labels, _cur, _editable):
            captured["labels"] = list(labels)
            return ("", False)

        with mock.patch("ui_qt.entity_review.list_backups", return_value=[b1, b2]), \
                mock.patch("ui_qt.entity_review.QtWidgets.QInputDialog.getItem",
                           side_effect=fake_item):
            win.on_restore_backup()
        self.assertEqual(len(captured["labels"]), 2)
        # 备份列表 stat 失败走兜底标签；标签不在列表 → 忽略
        with mock.patch("ui_qt.entity_review.list_backups", return_value=[b1, b2]), \
                mock.patch("ui_qt.entity_review.os.stat", side_effect=OSError("denied")), \
                mock.patch("ui_qt.entity_review.QtWidgets.QInputDialog.getItem",
                           return_value=("不存在的标签", True)):
            win.on_restore_backup()
        self.assertFalse(win.busy)
        # 合法标签但确认取消
        with mock.patch("ui_qt.entity_review.list_backups", return_value=[b1, b2]), \
                mock.patch("ui_qt.entity_review.os.stat", side_effect=OSError("denied")), \
                mock.patch("ui_qt.entity_review.QtWidgets.QInputDialog.getItem",
                           return_value=("? · ? · b1.json", True)), \
                mock.patch("ui_qt.entity_review.ModalDialog.confirm", return_value=False):
            win.on_restore_backup()
        self.assertFalse(win.busy)
        # 确认恢复：worker 成功
        with mock.patch("ui_qt.entity_review.list_backups", return_value=[b1, b2]), \
                mock.patch("ui_qt.entity_review.QtWidgets.QInputDialog.getItem",
                           return_value=(captured["labels"][0], True)), \
                mock.patch("ui_qt.entity_review.ModalDialog.confirm", return_value=True), \
                mock.patch.object(win.controller, "restore_registry") as restore:
            win.on_restore_backup(b1)
            self.assertTrue(self._wait(lambda: not win.busy
                                       and "已恢复备份" in win.status_label.text()))
        self.assertTrue(restore.called)
        # worker 异常
        with mock.patch("ui_qt.entity_review.list_backups", return_value=[b1, b2]), \
                mock.patch("ui_qt.entity_review.ModalDialog.confirm", return_value=True), \
                mock.patch.object(win.controller, "restore_registry",
                                  side_effect=RuntimeError("boom")), \
                mock.patch("ui_qt.entity_review.QtWidgets.QMessageBox.warning") as warn:
            win.on_restore_backup(b1)
            self.assertTrue(self._wait(lambda: not win.busy
                                       and "操作失败" in win.status_label.text()))
        self.assertTrue(warn.called)

    def test_save_registry_guards_and_worker_error(self):
        from review_controller import ReviewController
        empty_win = self._make_window(ReviewController())
        with mock.patch("ui_qt.entity_review.QtWidgets.QMessageBox.information") as info:
            empty_win.on_save_registry()
        self.assertTrue(info.called)
        win = self.win
        with mock.patch("ui_qt.entity_review.QtWidgets.QFileDialog.getSaveFileName",
                        return_value=("", "")):
            win.on_save_registry()
        with mock.patch("ui_qt.entity_review.QtWidgets.QFileDialog.getSaveFileName",
                        return_value=(os.path.join(self.root, "r.json"), "")), \
                mock.patch("ui_qt.entity_review.ModalDialog.confirm", return_value=False):
            win.on_save_registry()
        with mock.patch("ui_qt.entity_review.QtWidgets.QFileDialog.getSaveFileName",
                        return_value=(os.path.join(self.root, "r.json"), "")), \
                mock.patch("ui_qt.entity_review.ModalDialog.confirm", return_value=True), \
                mock.patch.object(win.controller, "save_registry",
                                  side_effect=RuntimeError("boom")), \
                mock.patch("ui_qt.entity_review.QtWidgets.QMessageBox.warning") as warn:
            win.on_save_registry()
            self.assertTrue(self._wait(lambda: not win.busy
                                       and "操作失败" in win.status_label.text()))
        self.assertTrue(warn.called)

    # ---------------------------------------------------------------- 操作记录
    def test_record_oplog_override_unchanged_cancel_trim_and_failure(self):
        win = self.win
        cand = self._review_candidate()
        sample = cand["left_samples"][0]
        record = {"doc_id": sample["doc_id"], "start": sample["start"],
                  "end": sample["end"], "raw": sample["raw"], "kind": "person",
                  "target_variant": cand["right"], "target_subject_id": "",
                  "target_mode": "same_group_name"}
        self.controller.engine.registry.set_occurrence_override(record)
        win._record_oplog("改派")
        win._record_oplog()                     # 无变化且无动作 → 提前返回
        # 裁剪 → 取消裁剪
        self.controller.set_subject_trims([("org", "原告公司", "公司")])
        win._record_oplog("裁剪")
        self.controller.set_subject_trims([("org", "原告公司", "")])
        win._record_oplog("取消裁剪")
        with mock.patch("ui_qt.entity_review.oplog.record", side_effect=RuntimeError("boom")):
            win._record_oplog("写盘失败")       # 兜底吞掉
        # 快照里出现空 keep（防御分支）→ 记「取消裁剪」
        win._oplog_baseline = {"decisions": {}, "overrides": {}, "trims": {}}
        with mock.patch.object(win, "_entity_snapshot", return_value={
                "decisions": {}, "overrides": {}, "trims": {("org", "原告公司"): ""},
                "subjects": 0}), \
                mock.patch("ui_qt.entity_review.oplog.record") as rec:
            win._record_oplog()
        self.assertTrue(rec.called)

    # ---------------------------------------------------------------- 复核决定
    def test_identity_merge_custom_separate_guards_and_errors(self):
        win = self.win
        win.busy = True
        win.on_identity_same()
        win.on_custom_name()
        win._apply_decision("separate")
        win.on_trim_subject()
        win.on_preview()
        win.on_export()
        win.busy = False
        win.selected = None
        win.on_identity_same()
        win._apply_decision("separate")        # 无候选 → 直接返回

        split_win, _c, _split_cand = self._split_window()
        with mock.patch("ui_qt.entity_review.ModalDialog.confirm", return_value=False):
            split_win.on_identity_same()
        self.assertEqual(split_win.selected.get("decision"), None)
        split_win.on_custom_name()             # 证件核对项不允许自定义名称

        # 自定义名称：取消 / 空名 / 确认取消
        self._select_candidate(win, self._review_candidate(win))
        with mock.patch("ui_qt.entity_review.QtWidgets.QInputDialog.getText",
                        return_value=("", False)):
            win.on_custom_name()
        with mock.patch("ui_qt.entity_review.QtWidgets.QInputDialog.getText",
                        return_value=("", True)):
            win.on_custom_name()
        with mock.patch("ui_qt.entity_review.QtWidgets.QInputDialog.getText",
                        return_value=("张某丙", True)), \
                mock.patch("ui_qt.entity_review.ModalDialog.confirm", return_value=False):
            win.on_custom_name()

        # 合并后拆分确认取消
        with mock.patch("ui_qt.entity_review.ModalDialog.confirm", return_value=True):
            win.on_merge_a()
        self.assertEqual(win.selected.get("decision"), "merge")
        with mock.patch("ui_qt.entity_review.ModalDialog.confirm", return_value=False):
            win.on_separate()
        self.assertEqual(win.selected.get("decision"), "merge")

        # 决策异常降级
        with mock.patch.object(win.controller, "decide", side_effect=RuntimeError("boom")), \
                mock.patch("ui_qt.entity_review.QtWidgets.QMessageBox.warning") as warn:
            win._apply_decision("separate")
        self.assertTrue(warn.called)

    # ---------------------------------------------------------------- 裁剪前缀
    def test_trim_dialog_and_apply_branches(self):
        win = self.win
        cand = self._review_candidate(win)
        self._select_candidate(win, cand)
        # _ask_trim_dialog 本体（打桩对话框 exec/result_data）
        fake_dlg = types.SimpleNamespace(exec=mock.Mock(),
                                         result_data={"ok": True, "left": "甲",
                                                      "right": "乙", "merge": False})
        with mock.patch("ui_qt.entity_review.TrimSubjectDialog", return_value=fake_dlg):
            got = win._ask_trim_dialog(cand)
        self.assertEqual(got, fake_dlg.result_data)
        # 用户取消
        with mock.patch.object(win, "_ask_trim_dialog", return_value=None):
            win.on_trim_subject()
        # 只保存裁剪（不合并）
        keep_l, keep_r = cand["left"][-2:], cand["right"][-2:]
        with mock.patch.object(win, "_ask_trim_dialog",
                               return_value={"ok": True, "left": keep_l,
                                             "right": keep_r, "merge": False}):
            win.on_trim_subject()
        self.assertIn("已保存裁剪规则", win.status_label.text())
        # 合并分支：候选已刷新 → ValueError 降级
        with mock.patch.object(win, "_ask_trim_dialog",
                               return_value={"ok": True, "left": keep_l,
                                             "right": keep_r, "merge": True}), \
                mock.patch("ui_qt.entity_review.ReviewController.all_candidates",
                           new_callable=mock.PropertyMock, return_value=[]), \
                mock.patch("ui_qt.entity_review.QtWidgets.QMessageBox.warning") as warn:
            win.on_trim_subject()
        self.assertTrue(warn.called)
        # 保存裁剪抛异常 → 降级
        with mock.patch.object(win, "_ask_trim_dialog",
                               return_value={"ok": True, "left": keep_l,
                                             "right": keep_r, "merge": False}), \
                mock.patch.object(win.controller, "set_subject_trims",
                                  side_effect=RuntimeError("boom")), \
                mock.patch("ui_qt.entity_review.QtWidgets.QMessageBox.warning") as warn2:
            win.on_trim_subject()
        self.assertTrue(warn2.called)

    # ---------------------------------------------------------------- 预览 / 导出
    def test_preview_error_and_show_dialog_edge_paths(self):
        win = self.win
        with mock.patch.object(win.controller, "render",
                               side_effect=RuntimeError("boom")), \
                mock.patch("ui_qt.entity_review.QtWidgets.QMessageBox.warning") as warn:
            win.on_preview()
            self.assertTrue(self._wait(lambda: not win.busy
                                       and "操作失败" in win.status_label.text()))
        self.assertTrue(warn.called)
        # 旧预览窗关闭抛异常 + destroyed.connect 抛异常 → 都走兜底
        old = mock.Mock()
        win._preview_dialog = old

        class _FakeDlg:
            def __init__(self, *a, **k):
                self.destroyed = types.SimpleNamespace(
                    connect=mock.Mock(side_effect=RuntimeError("no signal")))

            def show(self):
                pass

            def raise_(self):
                pass

        with mock.patch("ui_qt.entity_review.PreviewResultDialog", return_value=_FakeDlg()):
            win._show_preview("演示卷一", types.SimpleNamespace())   # 旧窗正常关闭
        old.close.assert_called_once()
        old.deleteLater.assert_called_once()
        old2 = mock.Mock()
        old2.close.side_effect = RuntimeError("old gone")
        win._preview_dialog = old2
        with mock.patch("ui_qt.entity_review.PreviewResultDialog", return_value=_FakeDlg()):
            win._show_preview("演示卷一", types.SimpleNamespace())   # 旧窗关闭抛异常 → 兜底
        self.assertIsInstance(win._preview_dialog, _FakeDlg)

    def test_export_guards_and_force_worker_error(self):
        from review_export import ExportBlockedError
        from review_controller import ReviewController
        empty_win = self._make_window(ReviewController())
        with mock.patch("ui_qt.entity_review.ModalDialog.confirm") as confirm:
            empty_win.on_export()
        self.assertFalse(confirm.called)
        win = self.win
        with mock.patch("ui_qt.entity_review.ModalDialog.confirm", return_value=False):
            win.on_export()
        with mock.patch("ui_qt.entity_review.ModalDialog.confirm", return_value=True), \
                mock.patch("ui_qt.entity_review.QtWidgets.QFileDialog.getExistingDirectory",
                           return_value=""):
            win.controller.engine.registry_path = None
            win.on_export()
        self.assertFalse(win.busy)
        # 导出 worker 普通异常
        with mock.patch("ui_qt.entity_review.ModalDialog.confirm", return_value=True), \
                mock.patch("ui_qt.entity_review.QtWidgets.QFileDialog.getExistingDirectory",
                           return_value=self.root), \
                mock.patch("ui_qt.entity_review.export_case",
                           side_effect=RuntimeError("boom")), \
                mock.patch("ui_qt.entity_review.QtWidgets.QMessageBox.warning") as warn:
            win.on_export()
            self.assertTrue(self._wait(lambda: not win.busy
                                       and "操作失败" in win.status_label.text()))
        self.assertTrue(warn.called)
        # 预检阻断 → 确认强制导出 → 强制导出 worker 异常
        blocked = ExportBlockedError({"documents": [{"doc_id": "演示卷一",
                                                     "text": "疑似未脱敏 1 项"}],
                                      "total": {"suspects": 1}})
        with mock.patch("ui_qt.entity_review.ModalDialog.confirm", return_value=True), \
                mock.patch("ui_qt.entity_review.QtWidgets.QFileDialog.getExistingDirectory",
                           return_value=self.root), \
                mock.patch("ui_qt.entity_review.export_case",
                           side_effect=[blocked, RuntimeError("force boom")]), \
                mock.patch("ui_qt.entity_review.QtWidgets.QMessageBox.warning") as warn2:
            win.on_export()
            self.assertTrue(self._wait(lambda: not win.busy
                                       and "操作失败" in win.status_label.text()))
        self.assertTrue(warn2.called)

    def test_open_dir_branches_and_errors(self):
        win = self.win
        with mock.patch("ui_qt.entity_review.os.startfile",
                        create=True) as startfile:
            win._open_dir(self.root)
        self.assertTrue(startfile.called)
        fake_mod = types.SimpleNamespace(open_path=mock.Mock())
        with mock.patch("ui_qt.entity_review.os",
                        new=types.SimpleNamespace(name="posix")), \
                mock.patch.dict(sys.modules, {"mineru_core": fake_mod}):
            win._open_dir(self.root)
        self.assertTrue(fake_mod.open_path.called)
        with mock.patch("ui_qt.entity_review.os.startfile",
                        create=True, side_effect=OSError("denied")):
            win._open_dir(self.root)            # 兜底吞掉，不抛

    # ---------------------------------------------------------------- 关闭 / 清理
    def test_cleanup_recorder_failure_swallowed(self):
        from review_controller import ReviewController
        win = self._make_window(ReviewController())
        rec = mock.Mock()
        rec.finalize.side_effect = RuntimeError("boom")
        win.controller.recorder = rec
        win._on_cleanup()
        self.assertTrue(win._finalized)

    def test_close_event_branches(self):
        from review_controller import ReviewController
        win = self._make_window(ReviewController())
        win.busy = True
        ev = _FakeEvent()
        with mock.patch("ui_qt.entity_review.ModalDialog.confirm", return_value=False):
            win.closeEvent(ev)
        self.assertTrue(ev.ignored)
        win2 = self._make_window(ReviewController())
        win2.controller.dirty = True
        ev2 = _FakeEvent()
        with mock.patch("ui_qt.entity_review.ModalDialog.confirm", return_value=False):
            win2.closeEvent(ev2)
        self.assertTrue(ev2.ignored)
        win3 = self._make_window(ReviewController())
        win3.controller.dirty = True
        ev3 = _FakeEvent()
        with mock.patch("ui_qt.entity_review.ModalDialog.confirm", return_value=True):
            win3.closeEvent(ev3)
        self.assertTrue(ev3.accepted)

    # ---------------------------------------------------------------- 入口
    def test_build_controller_registry_and_trial_recorder(self):
        from ui_qt.entity_review import build_controller, build_parser
        from review_controller import ReviewController
        reg = os.path.join(self.root, "case.json")
        c = ReviewController()
        c.set_documents(_demo_docs())
        c.decide(c.candidates[0], "separate")
        c.save_registry(reg)
        args = build_parser().parse_args(["--registry", reg])
        c2 = build_controller(args)
        self.assertEqual(c2.registry_path, reg)
        trial = os.path.join(self.root, "trial")
        args2 = build_parser().parse_args(["--demo", "--trial-dir", trial])
        c3 = build_controller(args2)
        self.assertIsNotNone(c3.recorder)
        self.assertTrue(os.path.isdir(trial))

    def test_run_app_and_main_entry(self):
        import ui_qt.entity_review as M

        class _App:
            def __init__(self):
                self.ran = False

            def exec(self):
                self.ran = True
                return 7

        app = _App()

        class _Win:
            def __init__(self, controller):
                self.controller = controller
                self.shown = False
                self.refreshes = 0

            def show(self):
                self.shown = True

            def refresh(self, *a, **k):
                self.refreshes += 1

        win = _Win(types.SimpleNamespace(prepared=True))
        with mock.patch.object(M, "build_controller",
                               return_value=types.SimpleNamespace(prepared=True)), \
                mock.patch.object(M, "create_application", return_value=app), \
                mock.patch.object(M, "EntityReviewWindow", return_value=win):
            rc = M.run_app(["--demo"])
        self.assertEqual(rc, 7)
        self.assertTrue(app.ran and win.shown)
        self.assertEqual(win.refreshes, 1)
        with mock.patch.object(M, "run_app", return_value=5):
            self.assertEqual(M.main(["--demo"]), 5)


def _demo_docs():
    from ui_qt.entity_review import demo_documents
    return demo_documents()


if __name__ == "__main__":
    unittest.main()
