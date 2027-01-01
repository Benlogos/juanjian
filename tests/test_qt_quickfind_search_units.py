# -*- coding: utf-8 -*-
"""卷宗速查 · 检索混入（quickfind_window_search.py）分支单测（覆盖率提升）。

在真实（离屏）`QuickFindWindow` 上直接调混入方法：核心检索引擎/近似词/选择/分页全部打桩。
缺 PySide6 时整文件跳过。
"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

try:
    import PySide6  # noqa: F401
    from PySide6 import QtCore
    HAS_QT = True
except Exception:
    HAS_QT = False


@unittest.skipUnless(HAS_QT, "未安装 PySide6")
class QuickFindSearchEdgeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from ui_qt import app as qt_app
        cls.app = qt_app.create_application([sys.argv[0]], enable_exception_hook=False)

    def setUp(self):
        import activity_log
        from ui_qt.quickfind import QuickFindWindow
        self._old_home = os.environ.get("MINERU_HOME")
        self.tmp = tempfile.mkdtemp(prefix="qf_search_")
        os.environ["MINERU_HOME"] = os.path.join(self.tmp, "home")
        os.makedirs(os.environ["MINERU_HOME"], exist_ok=True)
        old = activity_log.ENABLED
        activity_log.ENABLED = False
        try:
            self.win = QuickFindWindow(state_path=os.path.join(self.tmp, "state.json"))
        finally:
            activity_log.ENABLED = old
        self.addCleanup(self._cleanup)

    def _cleanup(self):
        try:
            self.win._allow_close = True
            self.win.close()
            self.win.deleteLater()
            QtCore.QCoreApplication.sendPostedEvents(self.win, QtCore.QEvent.DeferredDelete)
            self.app.processEvents()
        except Exception:
            pass
        shutil.rmtree(self.tmp, ignore_errors=True)
        if self._old_home is None:
            os.environ.pop("MINERU_HOME", None)
        else:
            os.environ["MINERU_HOME"] = self._old_home

    def _hit(self, **kw):
        base = dict(doc_id="d1", chunk_id="c1", text="命中文本", page=2, page_end=2,
                    kind="text", section="一、事实", doc_name="示例卷", doc_title="")
        base.update(kw)
        return SimpleNamespace(**base)

    def test_selected_docs_and_clear_selection_edit_mode(self):
        win = self.win
        combo = win.doc_combo
        combo.clear()
        combo.addItem("全部卷", None)
        combo.setCurrentIndex(0)
        self.assertIsNone(win._selected_doc_ids())
        combo.addItem("卷A", "d1")
        combo.setCurrentIndex(1)
        self.assertEqual(win._selected_doc_ids(), ["d1"])
        # 旧式无 itemData：按显名匹配 docs
        combo.clear()
        combo.addItem("全部卷", None)
        combo.addItem("卷A")
        combo.setCurrentIndex(1)
        win.docs = [{"doc_id": "d9", "title": "卷A"}]
        self.assertEqual(win._selected_doc_ids(), ["d9"])
        win.docs = []
        self.assertIsNone(win._selected_doc_ids())
        # 编辑态清理选中 → 顺带离开编辑
        win._edit_mode = True
        with mock.patch.object(win, "_leave_edit_ui") as lui:
            win._clear_selection_display()
        self.assertTrue(lui.called)
        self.assertEqual(win.current_index, -1)
        self.assertIsNone(win.current_hit)
        self.assertIn("选一条结果", win.where_label.text())
        self.assertEqual(win.reading.toPlainText(), "")
        win._edit_mode = False

    def test_run_search_error_and_edit_guard(self):
        import ui_qt.quickfind_window_search as S
        win = self.win
        win.hits = [self._hit()]
        win._edit_mode = True
        with mock.patch.object(win, "_confirm_leave_edit", return_value=False):
            self.assertEqual(win.run_search("关键词"), win.hits)
        self.assertTrue(win._edit_mode)
        with mock.patch.object(win, "_confirm_leave_edit", return_value=True), \
                mock.patch.object(win, "_leave_edit_ui") as lui, \
                mock.patch.object(win, "_clear_results_list"), \
                mock.patch.object(win, "_clear_selection_display"), \
                mock.patch.object(win, "_set_status") as st:
            out = win.run_search("p:1-2")
        self.assertTrue(lui.called)
        self.assertEqual(out, [])
        self.assertIn("页码范围", st.call_args[0][0])
        win._edit_mode = False
        # 检索异常分支
        win.con = object()
        win.query_input.setText("关键词")
        with mock.patch.object(S.qf, "extract_page_range", return_value=("关键词", None, None)), \
                mock.patch.object(S.qf, "search", side_effect=RuntimeError("db broken")):
            out = win.run_search("关键词")
        self.assertEqual(out, [])
        self.assertIn("检索出错", win.meta_label.text())
        self.assertIn("检索出错", win.status_label.text())

    def test_run_search_hits_with_near_banner_and_page_range(self):
        import ui_qt.quickfind_window_search as S
        win = self.win
        win.con = object()
        win.query_input.setText("关键词")
        hit = self._hit()
        res = SimpleNamespace(hits=[hit], total=5, mode="or", elapsed_ms=3.5)
        with mock.patch.object(S.qf, "extract_page_range", return_value=("关键词", 1, 3)), \
                mock.patch.object(S.qf, "search", return_value=res), \
                mock.patch.object(win, "_selected_doc_ids", return_value=None), \
                mock.patch.object(win, "_near_probe", return_value=("近似词", [hit])) as np, \
                mock.patch.object(win, "_attach_near_banner") as ab, \
                mock.patch.object(win, "_render_results") as rr, \
                mock.patch.object(win, "select_hit") as sh:
            out = win.run_search("关键词", auto_select=True, log_activity=False)
        self.assertEqual(out, [hit])
        self.assertTrue(rr.called and ab.called and sh.called)
        self.assertIn("p:1-3", win.meta_label.text())
        self.assertIn("近似", win.meta_label.text())
        self.assertIn("近似", win.status_label.text())
        self.assertTrue(np.called)
        # 无命中分支 → 走 _suggest_near
        res_empty = SimpleNamespace(hits=[], total=0, mode="and", elapsed_ms=1.0)
        with mock.patch.object(S.qf, "extract_page_range", return_value=("关键词", None, None)), \
                mock.patch.object(S.qf, "search", return_value=res_empty), \
                mock.patch.object(win, "_render_results"), \
                mock.patch.object(win, "_suggest_near") as sn:
            self.assertEqual(win.run_search("关键词", log_activity=False), [])
        self.assertTrue(sn.called)
        self.assertIn("未命中", win.meta_label.text())
        self.assertIn("未找到", win.status_label.text())

    def test_near_probe_and_suggestions(self):
        import ui_qt.quickfind_window_search as S
        win = self.win
        with mock.patch.object(S.qf, "near_hits", side_effect=RuntimeError("x")), \
                mock.patch.object(win, "_selected_doc_ids", return_value=None):
            self.assertEqual(win._near_probe("关键词", None, None, None), (None, []))
        h = self._hit()
        with mock.patch.object(S.qf, "near_hits", return_value=([h], "近似词")), \
                mock.patch.object(win, "_selected_doc_ids", return_value=None):
            self.assertEqual(win._near_probe("关键词", None, None, None), ("近似词", [h]))
        with mock.patch.object(S.qf, "near_hits", return_value=([], "近似词")), \
                mock.patch.object(win, "_selected_doc_ids", return_value=None):
            self.assertEqual(win._near_probe("关键词", None, None, None), (None, []))
        # _suggest_near：无近似直接返回 / 有近似渲染
        with mock.patch.object(win, "_near_probe", return_value=(None, [])):
            win._suggest_near("关键词", None, None, None)
        with mock.patch.object(win, "_near_probe", return_value=("近似词", [h])), \
                mock.patch.object(win, "_render_near_suggestions") as rns:
            win._suggest_near("关键词", None, None, None)
        self.assertTrue(rns.called)
        self.assertIn("未命中原句", win.meta_label.text())
        self.assertIn("近似写法", win.status_label.text())
        # _render_near_suggestions 真实控件
        win.docs = [{"doc_id": "d1", "title": "示例卷"}]
        win._render_near_suggestions("近似词", [h, self._hit(doc_id="d2", doc_name="", doc_title="")])
        self.assertEqual(win.results_layout.count(), 1)
        win._clear_results_list()

    def test_find_next_paging_and_keyboard(self):
        win = self.win
        # find_next：空结果 / 前进 / 越界循环 / 后退回首
        with mock.patch.object(win, "select_hit") as sh:
            win.find_next(1)
        self.assertFalse(sh.called)
        win.hits = [self._hit(chunk_id="c%d" % i) for i in range(3)]
        with mock.patch.object(win, "select_hit") as sh:
            win.current_index = -1
            win.find_next(1)
            self.assertEqual(sh.call_args[0][0], 0)
            win.current_index = 2
            win.find_next(1)
            self.assertEqual(sh.call_args[0][0], 0)
            win.current_index = -1
            win.find_next(-1)
            self.assertEqual(sh.call_args[0][0], 2)
        # _turn_page
        win.hits = []
        with mock.patch.object(win, "_render_result_page") as rr:
            win._turn_page(1)
        self.assertFalse(rr.called)
        win.hits = [self._hit(chunk_id="c%d" % i) for i in range(30)]
        win._result_page = 0
        with mock.patch.object(win, "_render_result_page") as rr, \
                mock.patch.object(win, "select_hit") as sh:
            win._turn_page(0)               # 页码不变 → 直接返回
            self.assertFalse(rr.called)
            win._turn_page(1)               # 翻到第 2 页
            self.assertTrue(rr.called and sh.called)
        # _on_result_click：无项 / frame.setFocus 抛错被吞
        with mock.patch.object(win, "select_hit") as sh, \
                mock.patch.object(win, "_result_item_for", return_value=None):
            win._on_result_click(1)
        self.assertTrue(sh.called)
        bad_frame = mock.MagicMock()
        bad_frame.setFocus.side_effect = RuntimeError("x")
        with mock.patch.object(win, "_result_item_for",
                               return_value={"frame": bad_frame}), \
                mock.patch.object(win, "select_hit"):
            win._on_result_click(1)
        # _on_result_key 四向 + 其它
        with mock.patch.object(win, "_move_selection") as ms, \
                mock.patch.object(win, "flip_page") as fp:
            win._on_result_key(QtCore.Qt.Key_Down)
            win._on_result_key(QtCore.Qt.Key_Up)
            win._on_result_key(QtCore.Qt.Key_Left)
            win._on_result_key(QtCore.Qt.Key_Right)
            win._on_result_key(QtCore.Qt.Key_A)
        self.assertEqual([c.args[0] for c in ms.call_args_list], [1, -1])
        self.assertEqual([c.args[0] for c in fp.call_args_list], [-1, 1])
        # _move_selection：空 / 未选中 / 移动并聚焦 / 聚焦异常被吞 / 无项
        win.hits = []
        with mock.patch.object(win, "select_hit") as sh:
            win._move_selection(1)
        self.assertFalse(sh.called)
        win.hits = [self._hit(chunk_id="c%d" % i) for i in range(3)]
        with mock.patch.object(win, "select_hit") as sh:
            win.current_index = -1
            win._move_selection(1)
        self.assertEqual(sh.call_args[0][0], 0)
        frame = mock.MagicMock()
        win._result_widgets = [{"frame": mock.MagicMock()}, {"frame": frame}]
        win._result_page_start = 0
        win.current_index = 0
        with mock.patch.object(win, "select_hit") as sh:
            win._move_selection(1)
        self.assertTrue(sh.called)
        self.assertTrue(frame.setFocus.called)
        frame.setFocus.side_effect = RuntimeError("x")
        win.current_index = 0
        with mock.patch.object(win, "select_hit"):
            win._move_selection(1)
        # 结果项不存在
        win._result_widgets = []
        win.current_index = 0
        with mock.patch.object(win, "select_hit"):
            win._move_selection(1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
