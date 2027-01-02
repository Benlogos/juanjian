# -*- coding: utf-8 -*-
"""ui_qt/preview.py 单元覆盖补充（覆盖率尾数：摘要/对照/标记/菜单/点击定位分支）。"""
from __future__ import annotations

import os
import sys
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

import ui_qt.preview as P  # noqa: E402


def _res(**kw):
    data = dict(
        text="原告【姓名甲】，被告李四，手机【手机1】。",
        stats={"姓名": 1, "手机号": 1}, mode="redact",
        entities=[types.SimpleNamespace(alias="姓名甲", raw="张三", kind="person"),
                  types.SimpleNamespace(alias="手机1", raw="13800138000", kind="phone")],
        originals=[], leaks=[], residual_hard=[], kept=[], spans=[],
        suspects=[{"text": "李四", "count": 2, "why": "只出现 2 次"}],
    )
    data.update(kw)
    return types.SimpleNamespace(**data)


class PreviewPureFunctionsTests(unittest.TestCase):
    def test_summary_scope_import_failure_and_gaps(self):
        res = _res(stats={"姓名": 1})
        with mock.patch.dict(sys.modules, {"desensitize_core": None}):
            s = P.preview_summary(res)              # 导入失败兜底 gaps=[]
        self.assertEqual(s["selfcheck"], "ok")
        self.assertNotIn("范围未全覆盖", s["summary"])
        with mock.patch("desensitize_core.scope_gaps", return_value=["仅主体"]):
            s2 = P.preview_summary(res)
        self.assertEqual(s2["selfcheck_text"], "残留自检通过（仅限当前范围）")
        self.assertIn("范围未全覆盖", s2["summary"])
        self.assertEqual(s2["scope_gaps"], ["仅主体"])

    def test_suspects_lines_skips_bad_items(self):
        res = _res(suspects=[{"text": "张三", "count": 2, "why": "x"}, object()])
        lines = P.suspects_lines(res)
        self.assertEqual(lines, ["· 张三（2 次）— x"])

    def test_alias_rows_mark_fallbacks(self):
        res = _res(
            mode="mark",
            spans=[(0, 1, "a", "类型"), ("x", 3, "c", "类型", "")],
            originals=[object(), ("类型", ""), ("类型", "原文A"), ("类型", "原文A")],
        )
        headers, rows = P.alias_rows(res)
        self.assertEqual(headers, ["类型", "原文"])
        self.assertEqual(rows, [["类型", "原文A  ×2"]])

    def test_markers_skips_zero_width_and_duplicates(self):
        res = _res(leaks=[("c", "张三")], residual_hard=["张三"])
        got = P.preview_markers(res, "张三")
        self.assertEqual(got, [(0, 2, "leak")])

        class _Match:
            def start(self):
                return 1

            def end(self):
                return 1

        class _FakeRe:
            def finditer(self, _text):
                return [_Match()]

        with mock.patch.object(P, "ALIAS_TOKEN_RE", _FakeRe()):
            self.assertEqual(P.preview_markers(_res(leaks=[], residual_hard=[]), "甲乙"), [])

    def test_cell_text_tuple_nonempty(self):
        self.assertEqual(P.cell_text(("文本", "success")), "文本")
        self.assertEqual(P.cell_text(()), "")
        self.assertEqual(P.cell_text(None), "")

    @unittest.skipUnless(HAS_QT, "未安装 PySide6")
    def test_locate_in_edit_and_locate_any_guards(self):
        app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv[:1])
        edit = QtWidgets.QTextEdit()
        edit.setPlainText("甲乙丙甲")
        self.assertFalse(P.locate_in_edit(edit, ""))
        self.assertFalse(P.locate_any(edit, ["", "查无此词"]))
        self.assertTrue(P.locate_any(edit, ["", "甲"]))
        edit.deleteLater()
        self.assertIsNotNone(app)


@unittest.skipUnless(HAS_QT, "未安装 PySide6")
class PreviewDialogUnitsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from ui_qt import app as qt_app
        cls.app = qt_app.create_application([sys.argv[0]], enable_exception_hook=False)

    def setUp(self):
        self._qt_snapshot = snapshot_widgets()
        self._dialogs = []

    def tearDown(self):
        for dlg in self._dialogs:
            try:
                dlg.close()
            except Exception:
                pass
        self._dialogs = []
        cleanup_new_widgets(self._qt_snapshot)

    def _dlg(self, res=None, **kw):
        dlg = P.PreviewDialog(None, res or _res(), "卷宗.md", **kw)
        self._dialogs.append(dlg)
        return dlg

    def test_fill_suspects_non_dict_item(self):
        dlg = self._dlg(_res(suspects=["纯文本疑似"]))
        self.assertEqual(dlg.suspect_list.count(), 1)
        self.assertIn("纯文本疑似", dlg.suspect_list.item(0).text())

    def test_entity_and_suspect_selection_guards(self):
        dlg = self._dlg()
        self.assertEqual(dlg._needles_for_entity(-1), [])
        # 空表选中行 -1 → selected 早退
        dlg.entity_table.clearSelection()
        dlg._on_entity_selected()
        # 同一条目重复 selected 不再定位
        dlg.entity_table.select_row(0)
        dlg._last_entity_row = 0
        dlg._on_entity_selected()
        # clicked：无选中行早退
        dlg.entity_table.clearSelection()
        with mock.patch.object(dlg.entity_table, "selected_row", return_value=-1):
            dlg._on_entity_clicked()
        # clicked：换行（row != last）直接定位第一处
        dlg._last_entity_row = -1
        with mock.patch.object(dlg.entity_table, "selected_row", return_value=0), \
                mock.patch.object(dlg, "_locate_needles") as locate:
            dlg._on_entity_clicked()
        self.assertEqual(dlg._last_entity_row, 0)
        self.assertTrue(locate.called)
        # 疑似条目 raw 为空 → 早退
        item = QtWidgets.QListWidgetItem("空")
        item.setData(QtCore.Qt.UserRole, "")
        dlg._on_suspect_clicked(item)

    def test_apply_rule_action_empty_term(self):
        dlg = self._dlg()
        dlg.apply_rule_action("  ", "keep")
        self.assertIsNone(dlg.last_rule_action)

    def test_suspect_menu_at_branches(self):
        dlg = self._dlg()
        # suspect_list 为 None → 直接返回
        saved = dlg.suspect_list
        dlg.suspect_list = None
        dlg._suspect_menu_at(QtCore.QPoint(0, 0))
        dlg.suspect_list = saved
        # itemAt 为空 → 返回
        with mock.patch.object(dlg.suspect_list, "itemAt", return_value=None):
            dlg._suspect_menu_at(QtCore.QPoint(0, 0))
        # 词条为空 → 返回
        empty_item = QtWidgets.QListWidgetItem("x")
        empty_item.setData(QtCore.Qt.UserRole, "")
        with mock.patch.object(dlg.suspect_list, "itemAt", return_value=empty_item):
            dlg._suspect_menu_at(QtCore.QPoint(0, 0))
        # 正常：构建菜单 → exec → deleteLater
        real_item = dlg.suspect_list.item(0)
        fake_menu = mock.Mock()
        with mock.patch.object(dlg.suspect_list, "itemAt", return_value=real_item), \
                mock.patch.object(dlg, "build_suspect_menu", return_value=fake_menu):
            dlg._suspect_menu_at(QtCore.QPoint(1, 1))
        self.assertTrue(fake_menu.exec.called)
        self.assertTrue(fake_menu.deleteLater.called)
        self.assertIs(dlg._last_menu, fake_menu)

    def test_entity_menu_at_and_empty_raw(self):
        dlg = self._dlg()
        # raw 为空的行 → build_entity_menu 返回 None
        dlg._entity_rows = [("空", "", "")]
        self.assertIsNone(dlg.build_entity_menu(0))
        # indexAt 无效 → 返回
        with mock.patch.object(dlg.entity_table, "indexAt", return_value=types.SimpleNamespace(
                isValid=lambda: False)):
            dlg._entity_menu_at(QtCore.QPoint(0, 0))
        idx = types.SimpleNamespace(isValid=lambda: True, row=lambda: 0)
        # 菜单构建返回 None → 返回
        with mock.patch.object(dlg.entity_table, "indexAt", return_value=idx), \
                mock.patch.object(dlg, "build_entity_menu", return_value=None):
            dlg._entity_menu_at(QtCore.QPoint(0, 0))
        # 正常：选中行 → exec → deleteLater
        fake_menu = mock.Mock()
        with mock.patch.object(dlg.entity_table, "indexAt", return_value=idx), \
                mock.patch.object(dlg, "build_entity_menu", return_value=fake_menu):
            dlg._entity_menu_at(QtCore.QPoint(2, 2))
        self.assertTrue(fake_menu.exec.called)
        self.assertTrue(fake_menu.deleteLater.called)

    def test_edit_rules_callback(self):
        called = []
        dlg = self._dlg(on_edit_rules=lambda: called.append(1))
        dlg._edit_rules()
        self.assertEqual(called, [1])
        dlg2 = self._dlg()                       # 无回调也不抛
        dlg2._edit_rules()


if __name__ == "__main__":
    unittest.main()
