# -*- coding: utf-8 -*-
"""卷宗速查 · 壳层 / 阅读混入剩余分支单测（覆盖率尾数）。"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

try:
    import PySide6  # noqa: F401
    from PySide6 import QtCore, QtGui
    HAS_QT = True
except Exception:
    HAS_QT = False


@unittest.skipUnless(HAS_QT, "未安装 PySide6")
class QuickFindTailUnitsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from ui_qt import app as qt_app
        cls.app = qt_app.create_application([sys.argv[0]], enable_exception_hook=False)

    def setUp(self):
        import activity_log
        from ui_qt.quickfind import QuickFindWindow
        self._old_home = os.environ.get("MINERU_HOME")
        self.tmp = tempfile.mkdtemp(prefix="qf_tail_")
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

    # ------------------------------------------------------------ shell 支路
    def test_shell_state_load_save_and_schedule_edges(self):
        import ui_qt.quickfind_window_shell as sh
        win = self.win
        # 读状态异常 → 回默认，且留痕 gui 日志（P3-5）
        with open(win.state_path, "w", encoding="utf-8") as fh:
            fh.write("{}")
        with patch.object(sh.secure_store, "read_json", side_effect=OSError("bad")), \
                patch.object(sh.log_files, "append_log") as ap:
            st = win._load_state()
        self.assertEqual(st["main_split"], [0.18, 0.41, 0.41])
        ap.assert_called_once()
        self.assertIn("[速查状态] 读取失败", ap.call_args[0][1])
        # 无状态路径 → 保存直接返回
        saved_path = win.state_path
        win.state_path = ""
        win._save_state()
        win.state_path = saved_path
        # compare 属性缺失触发兜底 + 写入失败必须留痕（P3-5）
        win.compare = SimpleNamespace(_closing=False)
        try:
            with patch.object(sh.secure_store, "write_json", side_effect=OSError("disk")), \
                    patch.object(sh.log_files, "append_log") as ap:
                win._save_state()
            ap.assert_called_once()
            self.assertEqual(ap.call_args[0][0], "gui")
            self.assertIn("[速查状态] 保存失败", ap.call_args[0][1])
        finally:
            win.compare = None
        # 防抖延迟值非法 → 捕获后立刻落盘
        with patch.object(win, "_save_state") as save:
            win._schedule_save_state("not-a-number")
        self.assertTrue(save.called)

    def test_shell_refresh_recent_hide_failure(self):
        win = self.win

        class _BadWidget:
            def hide(self):
                raise RuntimeError("hide failed")

            def setParent(self, _p):
                pass

            def deleteLater(self):
                pass

        class _Item:
            def widget(self):
                return _BadWidget()

        class _Layout:
            def __init__(self):
                self._items = [_Item()]

            def count(self):
                return len(self._items)

            def takeAt(self, _i):
                return self._items.pop(0)

            def addWidget(self, *_a):
                pass

        old_layout = win.recent_layout
        old_roots = win.state.get("recent_roots", [])
        win.recent_layout = _Layout()
        win.state["recent_roots"] = []
        try:
            win._refresh_recent()
        finally:
            win.recent_layout = old_layout
            win.state["recent_roots"] = old_roots

    def test_shell_main_split_clamp_apply_and_moved(self):
        import ui_qt.quickfind_window_shell as sh
        win = self.win
        # 非法元素 → 回默认
        self.assertEqual(win._clamp_main_split(["x", "y", "z"]),
                         tuple(sh.DEFAULT_MAIN_SPLIT))
        # 全在下限（无余量可缩）→ 回默认
        self.assertEqual(win._clamp_main_split(list(sh.MIN_MAIN_RATIOS)),
                         tuple(sh.DEFAULT_MAIN_SPLIT))
        # _apply_main_split：宽度 <=240 直接返回
        stub = SimpleNamespace(main_splitter=SimpleNamespace(width=lambda: 100))
        sh.QuickFindWindowShellMixin._apply_main_split(stub)
        # _on_main_splitter_moved 守卫
        win._main_split_adjusting = True
        win._on_main_splitter_moved()
        win._main_split_adjusting = False
        win._closing = True
        win._on_main_splitter_moved()
        win._closing = False
        # 宽度过小 / 异常吞掉
        stub2 = SimpleNamespace(_closing=False,
                                main_splitter=SimpleNamespace(width=lambda: 100,
                                                              sizes=lambda: [1, 1, 1]))
        sh.QuickFindWindowShellMixin._on_main_splitter_moved(stub2)

        def boom_width():
            raise RuntimeError("no width")

        stub3 = SimpleNamespace(_closing=False,
                                main_splitter=SimpleNamespace(width=boom_width))
        sh.QuickFindWindowShellMixin._on_main_splitter_moved(stub3)
        # set_main_split 写回状态
        with patch.object(win, "_apply_main_split"), \
                patch.object(win, "_save_state") as save:
            got = win.set_main_split([0.2, 0.5, 0.3], save=True)
        self.assertEqual(got, (0.2, 0.5, 0.3))
        self.assertTrue(save.called)
        self.assertEqual(win.state["main_split"], [0.2, 0.5, 0.3])

    def test_shell_event_filter_keypress_and_drop(self):
        win = self.win
        ev = QtGui.QKeyEvent(QtCore.QEvent.KeyPress, QtCore.Qt.Key_Down,
                             QtCore.Qt.NoModifier)
        with patch.object(win, "_move_selection") as move:
            win.hits = [object()]
            self.assertTrue(win.eventFilter(win.query_input, ev))
            self.assertTrue(move.called)
            win.hits = []
            self.assertTrue(win.eventFilter(win.query_input, ev))
        # keyPressEvent：Down 选结果 / Left 翻页 / 其它键交给父类
        win.hits = [object()]
        win.current_hit = object()
        fake = SimpleNamespace(key=lambda: QtCore.Qt.Key_Down, accept=MagicMock())
        with patch.object(win, "_move_selection") as move:
            win.keyPressEvent(fake)
        self.assertTrue(move.called)
        fake_left = SimpleNamespace(key=lambda: QtCore.Qt.Key_Left, accept=MagicMock())
        with patch.object(win, "flip_page") as flip:
            win.keyPressEvent(fake_left)
        self.assertTrue(flip.called)
        other = QtGui.QKeyEvent(QtCore.QEvent.KeyPress, QtCore.Qt.Key_A,
                                QtCore.Qt.NoModifier)
        win.keyPressEvent(other)
        # dragEnter / drop
        mime = QtCore.QMimeData()
        mime.setUrls([QtCore.QUrl.fromLocalFile(self.tmp)])
        drag = QtGui.QDragEnterEvent(QtCore.QPoint(0, 0), QtCore.Qt.DropAction.CopyAction,
                                     mime, QtCore.Qt.MouseButton.LeftButton,
                                     QtCore.Qt.KeyboardModifier.NoModifier)
        win.dragEnterEvent(drag)
        empty = QtCore.QMimeData()
        drag2 = QtGui.QDragEnterEvent(QtCore.QPoint(0, 0), QtCore.Qt.DropAction.CopyAction,
                                      empty, QtCore.Qt.MouseButton.LeftButton,
                                      QtCore.Qt.KeyboardModifier.NoModifier)
        win.dragEnterEvent(drag2)
        drop = QtGui.QDropEvent(QtCore.QPointF(0, 0), QtCore.Qt.DropAction.CopyAction,
                                mime, QtCore.Qt.MouseButton.LeftButton,
                                QtCore.Qt.KeyboardModifier.NoModifier)
        with patch.object(win, "_on_drop_files") as on_drop:
            win.dropEvent(drop)
        self.assertTrue(on_drop.called)

    def test_shell_poll_guard_and_close_event_compare_failures(self):
        win = self.win
        win._closing = True
        with patch.object(win, "_drain_queue") as drain:
            win._on_poll()
        self.assertFalse(drain.called)
        win._closing = False
        # closeEvent：compare clamp / 关闭均抛异常 → 兜底吞掉
        win.compare = SimpleNamespace(
            _closing=False,
            _clamp_split=MagicMock(side_effect=AttributeError("no clamp")))
        ev = SimpleNamespace(accept=MagicMock(), ignore=MagicMock())
        with patch.object(win, "_cancel_all_jobs"), \
                patch.object(win, "_stop_poll"), \
                patch.object(win, "_close_con"), \
                patch.object(win, "_cleanup"), \
                patch.object(win, "_save_state"):
            win.closeEvent(ev)
        self.assertTrue(ev.accept.called)
        self.assertIsNone(win.compare)
        win._closing = False

    # ------------------------------------------------------------ reading 支路
    def test_reading_cancel_guard_warn_error_bodies(self):
        import ui_qt.quickfind_window_reading as rm
        win = self.win
        win._edit_mode = False
        win.cancel_edit_reading()
        with patch.object(rm.QtWidgets.QMessageBox, "warning") as warn, \
                patch.object(rm.QtWidgets.QMessageBox, "critical") as crit:
            win._warn("标题", "内容")
            win._error("标题", "内容")
        self.assertTrue(warn.called and crit.called)

    def _prep_save(self, blocks, text, doc, *, con=None):
        win = self.win
        win._edit_mode = True
        win._edit_doc_id = "d1"
        win._edit_blocks = blocks
        win.reading.setPlainText(text)
        win.docs = [doc]
        win.con = con
        win._warn = MagicMock()
        win._error = MagicMock()
        win._set_status = MagicMock()
        return win

    def test_reading_save_edit_guard_and_warning_branches(self):
        win = self.win
        win._edit_mode = False
        win._warn = MagicMock()
        win._error = MagicMock()
        win.save_reading_edits()                  # 非编辑态直接返回
        self.assertFalse(win._error.called)
        md = os.path.join(self.tmp, "卷.md")
        with open(md, "w", encoding="utf-8") as fh:
            fh.write("旧正文")
        block = {"chunk_id": "c1", "text": "旧正文"}
        base_doc = {"doc_id": "d1", "md_path": md, "md_source": "corrected"}
        # md 不存在
        self._prep_save([block], "新正文", {"doc_id": "d1", "md_path": ""})
        win.save_reading_edits()
        self.assertTrue(win._error.called)
        # 原 PDF 不在
        self._prep_save([block], "新正文", dict(base_doc, pdf_sha256="abc"))
        with patch.object(win, "_pdf_path", return_value=None), \
                patch.object(win, "_doc_by_id", return_value=dict(base_doc, pdf_sha256="abc")):
            win.save_reading_edits()
        self.assertTrue(win._warn.called)
        # 空行数量不匹配
        self._prep_save([block], "第一段\n\n第二段", base_doc)
        with patch.object(win, "_pdf_path", return_value=None), \
                patch.object(win, "_doc_by_id", return_value=base_doc):
            win.save_reading_edits()
        self.assertIn("无法写回校正稿", win._warn.call_args[0][0])
        # 没有改动
        self._prep_save([block], "旧正文", base_doc)
        with patch.object(win, "_pdf_path", return_value=None), \
                patch.object(win, "_doc_by_id", return_value=base_doc):
            win.save_reading_edits()
        self.assertIn("没有改动", win._set_status.call_args[0][0])
        # 读文件 OSError
        self._prep_save([block], "新正文", base_doc)
        with patch.object(win, "_pdf_path", return_value=None), \
                patch.object(win, "_doc_by_id", return_value=base_doc), \
                patch("builtins.open", side_effect=OSError("denied")):
            win.save_reading_edits()
        self.assertTrue(win._error.called)
        # md_sha256 与磁盘不一致
        self._prep_save([block], "新正文", dict(base_doc, md_sha256="deadbeef"))
        with patch.object(win, "_pdf_path", return_value=None), \
                patch.object(win, "_doc_by_id", return_value=dict(base_doc, md_sha256="deadbeef")):
            win.save_reading_edits()
        self.assertEqual(win._warn.call_args[0][0], "校正稿已变化")
        win._edit_mode = False

    def test_reading_save_edit_index_mismatch_and_apply_errors(self):
        import ui_qt.quickfind_window_reading as rm
        win = self.win
        md = os.path.join(self.tmp, "卷.md")
        with open(md, "w", encoding="utf-8") as fh:
            fh.write("旧正文")
        block = {"chunk_id": "c1", "text": "旧正文"}
        doc = {"doc_id": "d1", "md_path": md, "md_source": "corrected"}
        # con 执行抛异常 → row None → 索引已过期
        con = SimpleNamespace(execute=MagicMock(side_effect=RuntimeError("db fail")))
        self._prep_save([block], "新正文", doc, con=con)
        with patch.object(win, "_pdf_path", return_value=None), \
                patch.object(win, "_doc_by_id", return_value=doc):
            win.save_reading_edits()
        self.assertEqual(win._warn.call_args[0][0], "索引已过期")
        # 表格行不支持
        row_table = {"kind": "table", "char_start": 0, "char_end": 3, "text": "旧正文"}
        con2 = SimpleNamespace(execute=lambda *a, **k: SimpleNamespace(fetchone=lambda: row_table))
        self._prep_save([block], "新正文", doc, con=con2)
        with patch.object(win, "_pdf_path", return_value=None), \
                patch.object(win, "_doc_by_id", return_value=doc):
            win.save_reading_edits()
        self.assertIn("表格行", win._warn.call_args[0][0])
        # 索引文本对不上
        row_bad = {"kind": "para", "char_start": 0, "char_end": 3, "text": "别的文本"}
        con3 = SimpleNamespace(execute=lambda *a, **k: SimpleNamespace(fetchone=lambda: row_bad))
        self._prep_save([block], "新正文", doc, con=con3)
        with patch.object(win, "_pdf_path", return_value=None), \
                patch.object(win, "_doc_by_id", return_value=doc):
            win.save_reading_edits()
        self.assertEqual(win._warn.call_args[0][0], "索引已过期")
        # apply_preview_edits 抛 MdEditError
        row_ok = {"kind": "para", "char_start": 0, "char_end": 3, "text": "旧正文"}
        con4 = SimpleNamespace(execute=lambda *a, **k: SimpleNamespace(fetchone=lambda: row_ok))
        self._prep_save([block], "新正文", doc, con=con4)
        with patch.object(win, "_pdf_path", return_value=None), \
                patch.object(win, "_doc_by_id", return_value=doc), \
                patch.object(rm.qf, "apply_preview_edits",
                             side_effect=rm.qf.MdEditError("坏编辑")):
            win.save_reading_edits()
        self.assertEqual(win._warn.call_args[0][0], "无法写回校正稿")
        win._edit_mode = False

    def test_reading_save_edit_corrected_path_and_write_index_errors(self):
        import ui_qt.quickfind_window_reading as rm
        win = self.win
        md = os.path.join(self.tmp, "卷.md")
        with open(md, "w", encoding="utf-8") as fh:
            fh.write("旧正文")
        block = {"chunk_id": "c1", "text": "旧正文"}
        row_ok = {"kind": "para", "char_start": 0, "char_end": 3, "text": "旧正文"}
        con = SimpleNamespace(execute=lambda *a, **k: SimpleNamespace(fetchone=lambda: row_ok))
        doc = {"doc_id": "d1", "md_path": md, "md_source": "ocr"}

        def _run(doc_extra=None, *, md_candidates=None, corrected_path=None,
                 write_effect=None, index_effect=None, run_search=None):
            d = dict(doc)
            if doc_extra:
                d.update(doc_extra)
            win.lib = {"index_path": os.path.join(self.tmp, "index.db"), "root": self.tmp}
            self._prep_save([block], "新正文", d, con=con)
            patch_kw = [patch.object(win, "_pdf_path", return_value=os.path.join(self.tmp, "a.pdf")),
                        patch.object(win, "_doc_by_id", return_value=d),
                        patch.object(rm.qf, "apply_preview_edits", return_value="新正文"),
                        patch.object(win, "_leave_edit_ui"),
                        patch.object(win, "_close_con"),
                        patch.object(win, "_reload_docs"),
                        patch.object(win, "_refresh_lib_label"),
                        patch.object(win, "run_search",
                                     side_effect=run_search if run_search else None)]
            ctx = patch_kw
            if md_candidates is not None:
                ctx.append(patch.object(rm.qf, "md_candidates", side_effect=md_candidates))
            else:
                ctx.append(patch.object(rm.qf, "md_candidates", return_value=[]))
            if corrected_path is not None:
                ctx.append(patch.object(rm.qf, "corrected_md_path", side_effect=corrected_path))
            if write_effect is not None:
                ctx.append(patch.object(rm.fsutil, "atomic_write_text", side_effect=write_effect))
            if index_effect is not None:
                ctx.append(patch.object(rm.qf, "index_document", side_effect=index_effect))
            else:
                ctx.append(patch.object(rm.qf, "index_document", return_value=None))
            for p in ctx:
                p.start()
            try:
                win.save_reading_edits()
            finally:
                for p in reversed(ctx):
                    p.stop()

        # md_candidates 抛错 → existing=[]；corrected_md_path 抛 MdEditError → 提示
        _run(md_candidates=OSError("scan fail"),
             corrected_path=rm.qf.MdEditError("无法命名"))
        self.assertEqual(win._warn.call_args[0][0], "无法保存校正稿")
        # 写盘 OSError
        _run(corrected_path=lambda *a, **k: os.path.join(self.tmp, "修正.md"),
             write_effect=OSError("disk full"))
        self.assertEqual(win._error.call_args[0][0], "保存校正稿失败")
        # 重建索引异常
        _run(corrected_path=lambda *a, **k: os.path.join(self.tmp, "修正.md"),
             write_effect=None,
             index_effect=RuntimeError("index boom"))
        self.assertEqual(win._error.call_args[0][0], "校正稿已保存，但重建索引失败")
        # 成功但 run_search 抛错 → 校正稿已保存，但状态栏必须明说「刷新结果列表失败」（P3-5）
        target = os.path.join(self.tmp, "修正.md")
        _run(corrected_path=lambda *a, **k: target, write_effect=None,
             index_effect=None, run_search=RuntimeError("search fail"))
        status = win._set_status.call_args[0][0]
        self.assertIn("已保存到校正稿", status)
        self.assertIn("刷新结果列表失败", status)
        self.assertTrue(os.path.isfile(target))
        win._edit_mode = False

    def test_reading_show_page_image_display_failure(self):
        win = self.win
        win.current_hit = SimpleNamespace(doc_id="d1", page=1, page_end=1)
        win.current_query = "q"
        win.docs = [{"doc_id": "d1", "pages": 2}]
        with patch.object(win, "_pdf_path", return_value="x.pdf"), \
                patch.object(win, "page_view_data",
                             return_value=(object(), [], "text", "")), \
                patch.object(win.page_view, "show_image",
                             side_effect=RuntimeError("paint fail")), \
                patch.object(win.page_view, "show_empty") as show_empty, \
                patch.object(win, "_set_status"):
            win._show_page(1)
        show_empty.assert_any_call("（原页图显示失败）")


if __name__ == "__main__":
    unittest.main()
