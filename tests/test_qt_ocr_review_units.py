# -*- coding: utf-8 -*-
"""ui_qt/ocr_review.py 单元覆盖补充（覆盖率尾数：弹窗/菜单/事件过滤器/清理/入口分支）。

合成 Markdown + FakeRenderer + FakeLayout，不依赖真实卷宗 PDF；所有消息框/输入框打桩。
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import types
import unittest
from unittest import mock

from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
from tests.qt_cleanup import snapshot_widgets, cleanup_new_widgets  # noqa: E402

try:
    import PySide6  # noqa: F401
    from PySide6 import QtCore, QtGui, QtWidgets
    HAS_QT = True
except Exception:
    HAS_QT = False

import activity_log  # noqa: E402

SAMPLE = (
    "<!-- page 1 of 1 -->\n<details>\n<summary>表格</summary>\n"
    "<table><tr><td>姓名</td><td>金额</td></tr><tr><td>张三</td><td>100元</td></tr></table>\n"
    "</details>\n正文第一段。\n"
)
COMMIT_SAMPLE = (
    "<!-- page 1 of 2 -->\n"
    "第一段原始文字内容，需要订正。\n"
    "第二段原始文字内容，保持不动。\n"
    "<!-- page 2 of 2 -->\n"
    "第二页正文。\n"
)
TWO_PAGE_SAMPLE = (
    "<!-- page 1 of 2 -->\n第一页正文。\n<!-- page 2 of 2 -->\n第二页正文。\n"
)
PSEUDO_SAMPLE = (
    "<!-- page 1 of 1 -->\n"
    "<table><tr><td>![Image block](doc:x)</td></tr><tr><td>正文格</td></tr></table>\n"
    "普通段落。\n"
)


class FakeRenderer:
    def __init__(self, path: str) -> None:
        self.path = path

    def render(self, page: int) -> str:
        return self.path


@unittest.skipUnless(HAS_QT, "未安装 PySide6")
class QtOcrReviewUnitsTests(unittest.TestCase):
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
        os.makedirs(os.environ["MINERU_HOME"], exist_ok=True)
        self._old_enabled = activity_log.ENABLED
        activity_log.ENABLED = True
        self._wins = []
        self._dialogs = []
        self._image = os.path.join(self.root, "page.png")
        Image.new("RGB", (100, 140), "white").save(self._image)

    def tearDown(self):
        for d in self._dialogs:
            try:
                d.close()
            except Exception:
                pass
        for w in self._wins:
            try:
                w._allow_close = True
                w.close()
            except Exception:
                pass
            try:
                w._cleanup()
            except Exception:
                pass
        activity_log.ENABLED = self._old_enabled
        if self._old_home is None:
            os.environ.pop("MINERU_HOME", None)
        else:
            os.environ["MINERU_HOME"] = self._old_home
        self.tmp.cleanup()
        cleanup_new_widgets(self._qt_snapshot)

    def _make_window(self, sample=SAMPLE, *, layout=None, sub="w"):
        from ocr_reader import ReadableDocument, ReadableReviewController
        from ui_qt.ocr_review import OcrReviewWindow
        folder = os.path.join(self.root, sub)
        os.makedirs(folder, exist_ok=True)
        store = os.path.join(folder, "OCR校阅记录.json")
        controller = ReadableReviewController(ReadableDocument(sample), store)
        win = OcrReviewWindow(controller, FakeRenderer(self._image),
                              os.path.join(folder, "导出"), layout=layout)
        self._wins.append(win)
        return win, controller

    def _table(self, controller):
        return next(e for e in controller.document.pages[1] if e["type"] == "table")

    def _cell(self, table, display):
        return next(c for c in table["cells"] if c["display"] == display)

    # ------------------------------------------------------------ 模块级工具
    def test_ocr_page_lines_for_quality_wraps_redact_scan(self):
        from ui_qt.ocr_review import _ocr_page_lines_for_quality
        with mock.patch("redact_scan._get_engine", return_value=object()), \
                mock.patch("redact_scan._ocr_image",
                           return_value=[((0.1, 0.2, 0.3, 0.4), "文", 0.9)]):
            rows = _ocr_page_lines_for_quality(self._image)
        self.assertEqual(rows, [{"bbox": [0.1, 0.2, 0.3, 0.4], "text": "文", "score": 0.9}])

    def test_small_widgets_mouse_and_key_events(self):
        from ui_qt.ocr_review import ClickableCard, ClickableLabel, OcrTextEdit
        card = ClickableCard()
        label = ClickableLabel("x")
        hits = []
        card.clicked.connect(lambda: hits.append("card"))
        label.clicked.connect(lambda: hits.append("label"))
        import warnings
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", DeprecationWarning)
            mouse = QtGui.QMouseEvent(QtCore.QEvent.MouseButtonPress,
                                      QtCore.QPointF(1, 1),
                                      QtCore.Qt.LeftButton, QtCore.Qt.LeftButton,
                                      QtCore.Qt.NoModifier)
        card.mousePressEvent(mouse)
        label.mousePressEvent(mouse)
        self.assertEqual(hits, ["card", "label"])
        key = QtGui.QKeyEvent(QtCore.QEvent.KeyPress, QtCore.Qt.Key_A,
                              QtCore.Qt.NoModifier)
        card.keyPressEvent(key)                 # 非确认键 → 交给父类
        label.keyPressEvent(key)
        confirm = QtGui.QKeyEvent(QtCore.QEvent.KeyPress, QtCore.Qt.Key_Return,
                                  QtCore.Qt.NoModifier)
        card.keyPressEvent(confirm)             # Return/Enter/Space → 触发 clicked
        label.keyPressEvent(confirm)
        self.assertEqual(hits, ["card", "label", "card", "label"])
        edit = OcrTextEdit()
        focused = []
        edit.focused.connect(lambda: focused.append(1))
        edit.focusInEvent(QtGui.QFocusEvent(QtCore.QEvent.FocusIn))
        self.assertEqual(focused, [1])
        edit.deleteLater()
        card.deleteLater()
        label.deleteLater()

    # ------------------------------------------------------------ 列表 / 视图状态 / 质量线索 / 收藏
    def test_collect_items_sample_and_quality_hints_edge_paths(self):
        win, controller = self._make_window(SAMPLE)
        real_id = next(iter(controller.document.element_map))
        win._sample_ids = ["missing-id", real_id]
        items = win._collect_items()
        self.assertEqual([it["element_id"] for it in items], [real_id])
        win._sample_ids = None
        fake_review = [{"element_id": real_id, "page": 1, "status": "pending",
                        "excerpt": "x", "reasons": ["r"]}]
        win._quality_hints = {1: {
            real_id: {"level": "high", "reasons": ["已存在应跳过"]},
            "ghost-id": {"level": "low", "reasons": ["元素不存在"]},
        }}
        with mock.patch.object(controller, "review_items", return_value=fake_review):
            items2 = win._collect_items()
        self.assertEqual(len(items2), 1)

    def test_view_state_mismatch_and_save_failure(self):
        win, controller = self._make_window(SAMPLE)
        path = win._view_state_path()
        with open(path, "w", encoding="utf-8") as fh:
            json.dump({"source_sha256": "不同摘要", "page": 1, "zoom": 0.8}, fh)
        self.assertEqual(win._load_view_state(), {})
        with mock.patch("ui_qt.ocr_review.fsutil.atomic_write_text",
                        side_effect=OSError("denied")):
            win._save_view_state()
        # 保存状态成功路径（每秒页脚）正常
        win._save_view_state()
        self.assertTrue(os.path.isfile(path))

    def test_quality_apply_no_hints_and_async_edge_paths(self):
        win, _controller = self._make_window(SAMPLE)
        win._quality_apply(1, {})
        self.assertIn("未发现低置信线索", win.status_label.text())
        win.run_quality_check_async(999)             # 页不存在 → 直接返回
        # 取消事件一开始就置位 → worker 立即返回
        class _CancelEvent:
            def is_set(self):
                return True

            def set(self):
                pass

        fake_th = types.SimpleNamespace(Event=lambda: _CancelEvent(), Thread=threading.Thread)
        with mock.patch("ui_qt.ocr_review.threading", new=fake_th), \
                mock.patch.object(win, "_quality_compute") as compute:
            win.run_quality_check_async(1)
            if win._quality_thread is not None:
                win._quality_thread.join(timeout=2)
        self.assertFalse(compute.called)
        # 计算完发现已取消 → 不回写事件
        class _SeqEvent:
            def __init__(self):
                self.n = 0

            def is_set(self):
                self.n += 1
                return self.n >= 2

            def set(self):
                pass

        fake_th2 = types.SimpleNamespace(Event=lambda: _SeqEvent(), Thread=threading.Thread)
        with mock.patch("ui_qt.ocr_review.threading", new=fake_th2), \
                mock.patch.object(win, "_quality_compute", return_value={}):
            win.run_quality_check_async(1)
            if win._quality_thread is not None:
                win._quality_thread.join(timeout=2)
        self.assertTrue(win.events.empty())
        win._quality_pending = 0

    def test_bookmark_edges(self):
        win, controller = self._make_window(TWO_PAGE_SAMPLE)
        path = win._bookmark_path()
        with open(path, "w", encoding="utf-8") as fh:
            json.dump({"source_sha256": controller.document.sha256,
                       "pages": ["不是数字", 1, 2, 99]}, fh)
        win._load_bookmarks()
        self.assertEqual(win.bookmarks, [1, 2])
        with mock.patch("ui_qt.ocr_review.fsutil.atomic_write_text",
                        side_effect=OSError("denied")):
            win._save_bookmarks()
        win.current_page = 1
        win.toggle_bookmark_page()                   # 取消收藏
        self.assertNotIn(1, win.bookmarks)
        self.assertIn("已取消收藏", win.status_label.text())
        # 无布局属性 → 早退（unbound 桩对象）
        from ui_qt.ocr_review import OcrReviewWindow
        OcrReviewWindow._render_bookmarks(types.SimpleNamespace())

        class _BadWidget:
            def hide(self):
                raise RuntimeError("hide failed")

            def setParent(self, _p):
                pass

            def deleteLater(self):
                pass

        class _Item:
            def __init__(self):
                self._w = _BadWidget()

            def widget(self):
                return self._w

        class _FakeLayout:
            def __init__(self):
                self._items = [_Item()]

            def count(self):
                return len(self._items)

            def takeAt(self, _i):
                return self._items.pop(0)

            def addStretch(self, *_a):
                pass

            def addWidget(self, *_a):
                pass

        stub = types.SimpleNamespace(_bookmark_tabs_layout=_FakeLayout(), bookmarks=[],
                                     current_page=1, bookmark_btn=None)
        OcrReviewWindow._render_bookmarks(stub)

    def test_select_list_row_invalid_and_table_selection_guard(self):
        win, controller = self._make_window(SAMPLE)
        win._select_list_row(-1)
        win._select_list_row(999)
        real_id = next(iter(controller.document.element_map))
        win.items = [{"element_id": real_id, "page": 1}]
        with mock.patch.object(win.table, "selected_row", return_value=0), \
                mock.patch.object(win, "goto_element") as goto:
            win._on_table_selection()
        goto.assert_called_once_with(real_id)

    # ------------------------------------------------------------ 阅读区构建 / 清理
    def test_clear_reader_hide_failure_and_sync_reader_exception(self):
        from ui_qt.ocr_review import OcrReviewWindow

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

        class _Lay:
            def __init__(self):
                self._items = [_Item()]

            def count(self):
                return len(self._items)

            def takeAt(self, _i):
                return self._items.pop(0)

        OcrReviewWindow._clear_reader(types.SimpleNamespace(reader_layout=_Lay()))

        class _BadActivate:
            def activate(self):
                raise RuntimeError("no layout")

        OcrReviewWindow._sync_reader_size(
            types.SimpleNamespace(reader_layout=_BadActivate()))

    def test_build_table_corrected_cell_and_pseudo_meta_cell(self):
        win, controller = self._make_window(SAMPLE)
        table = self._table(controller)
        cell = self._cell(table, "张三")
        controller.decide(cell["id"], "corrected", "李四改")
        win._build_reader(1)
        widget = win.tables[table["id"]]
        texts = [widget.item(r, c).text() for r in range(widget.rowCount())
                 for c in range(widget.columnCount())]
        self.assertIn("李四改", texts)

        pwin, pcontroller = self._make_window(PSEUDO_SAMPLE, sub="pseudo")
        meta_ids = [eid for eid, el in pcontroller.document.element_map.items()
                    if el.get("meta")]
        self.assertTrue(meta_ids)
        self.assertNotIn(meta_ids[0], pwin.editors)

    def test_table_header_labels_and_hwheel_zero(self):
        from ui_qt.ocr_review import OcrReviewWindow
        self.assertEqual(OcrReviewWindow._table_header_labels({}, 2), ["列1", "列2"])
        fake = types.SimpleNamespace(hscroll_by_columns=mock.Mock())
        OcrReviewWindow._on_table_hwheel(fake, 0)
        self.assertFalse(fake.hscroll_by_columns.called)
        OcrReviewWindow._on_table_hwheel(fake, -1)
        fake.hscroll_by_columns.assert_called_once_with(1)

    # ------------------------------------------------------------ 单元格编辑状态机
    def test_on_cell_edit_guards_and_inline_branch(self):
        win, controller = self._make_window(SAMPLE)
        table = self._table(controller)
        wid = table["id"]
        win.on_cell_edit(table, win.tables[wid], -1, 0)      # 行越界
        win._table_rows["ghost-table"] = [1]
        win.on_cell_edit("ghost-table", types.SimpleNamespace(), 0, 0)  # 单元格不存在
        cell = self._cell(table, "张三")
        row_idx = win._table_rows[wid].index(cell["row"])
        col_idx = cell["column"] - 1

        class _FakeWidget:
            def __init__(self):
                self.viewport_value = QtWidgets.QWidget()

            def item(self, r, c):
                return object()

            def visualItemRect(self, _item):
                return QtCore.QRect(2, 2, 80, 20)

            def isVisible(self):
                return True

            def viewport(self):
                return self.viewport_value

        fake_widget = _FakeWidget()
        win.on_cell_edit(table, fake_widget, row_idx, col_idx)
        self.assertIsNotNone(win.cell_editor)
        self.assertEqual(win.current_element, cell["id"])
        win._destroy_cell_editor()
        fake_widget.viewport_value.deleteLater()

    def test_event_filter_and_editor_stale_callbacks(self):
        win, _controller = self._make_window(SAMPLE)
        watcher = QtCore.QObject()
        self.assertFalse(win.eventFilter(watcher,
                                         QtCore.QEvent(QtCore.QEvent.Type.KeyPress)))
        editor = QtWidgets.QLineEdit(win)
        win.cell_editor = None
        win._commit_cell_editor_from(editor)
        win._cancel_cell_editor_from(editor)
        win._commit_and_move_from(editor, 1)
        # info 为空时提交移动直接返回（但销毁编辑框）
        win.cell_editor = editor
        win.cell_editor_info = {}
        win._commit_and_move_from(editor, 1)
        editor.deleteLater()

    def test_open_adjacent_cell_missing_and_empty_rect(self):
        win, controller = self._make_window(SAMPLE)
        table = self._table(controller)
        wid = table["id"]
        cell2 = next(c for c in table["cells"] if c["column"] == 2 and not c.get("meta"))

        class _FakeWidget:
            def __init__(self):
                self.viewport_value = QtWidgets.QWidget()

            def columnCount(self):
                return 2

            def item(self, _r, _c):
                return object()

            def visualItemRect(self, _item):
                return QtCore.QRect()

            def viewport(self):
                return self.viewport_value

        fake = _FakeWidget()
        # 目标列存在但元素不在 element_map → 早退
        win._open_adjacent_cell("no-such-table", fake, 1, 0, 0, 1)
        row_idx = win._table_rows[wid].index(cell2["row"])
        win._open_adjacent_cell(wid, fake, cell2["row"], row_idx, 0, 1)
        self.assertIsNotNone(win.cell_editor)
        self.assertEqual(win.current_element, cell2["id"])
        win._destroy_cell_editor()
        fake.viewport_value.deleteLater()

    def test_destroy_cell_editor_exception_paths(self):
        win, _controller = self._make_window(SAMPLE)

        class _BadEditor:
            def removeEventFilter(self, _obj):
                raise RuntimeError("rf")

            def hide(self):
                raise RuntimeError("hide")

        win.cell_editor = _BadEditor()
        win.cell_editor_info = {"cell_id": "x"}
        win._destroy_cell_editor()
        self.assertIsNone(win.cell_editor)
        self.assertIsNone(win.cell_editor_info)

    def test_finish_cell_editor_normal_and_text_failure(self):
        win, controller = self._make_window(SAMPLE)
        table = self._table(controller)
        cell = self._cell(table, "张三")

        class _Editor:
            def __init__(self, text):
                self._text = text

            def text(self):
                if isinstance(self._text, Exception):
                    raise self._text
                return self._text

            def removeEventFilter(self, _obj):
                pass

            def hide(self):
                pass

            def setParent(self, _p):
                pass

            def deleteLater(self):
                pass

        class _Widget:
            def item(self, _r, _c):
                return None

        info = {"cell_id": cell["id"], "widget": _Widget(),
                "row_index": 0, "col_index": 0}
        win.cell_editor = _Editor(RuntimeError("读取失败"))
        win.cell_editor_info = info
        win._finish_cell_editor(commit=True)     # text 失败 → 丢弃
        self.assertNotIn(cell["id"], controller.decisions)
        win.cell_editor = _Editor("新值")
        win.cell_editor_info = info
        win._finish_cell_editor(commit=True)
        self.assertEqual(controller.decisions[cell["id"]]["corrected"], "新值")

    def test_apply_cell_edit_revert_and_illegible_branches(self):
        win, controller = self._make_window(SAMPLE)
        table = self._table(controller)
        cell = self._cell(table, "张三")

        class _Widget:
            def item(self, _r, _c):
                return None

        controller.decide(cell["id"], "corrected", "改后")
        win._apply_cell_edit(cell["id"], _Widget(), 0, 0, cell["display"])
        self.assertNotIn(cell["id"], controller.decisions)
        self.assertIn("改回原稿", win.status_label.text())
        controller.decide(cell["id"], "illegible")
        win._apply_cell_edit(cell["id"], _Widget(), 0, 0, cell["display"])
        self.assertEqual(controller.decisions[cell["id"]]["status"], "illegible")
        self.assertIn("已标记无法辨认", win.status_label.text())

    def test_commit_all_editors_edge_cases(self):
        win, controller = self._make_window(SAMPLE)
        table = self._table(controller)
        cell = self._cell(table, "张三")
        real_id = next(eid for eid, el in controller.document.element_map.items()
                       if el["type"] == "paragraph")

        class _BadText:
            def text(self):
                raise RuntimeError("read fail")

            def removeEventFilter(self, _obj):
                pass

            def hide(self):
                pass

            def setParent(self, _p):
                pass

            def deleteLater(self):
                pass

        win.cell_editor = _BadText()
        win.cell_editor_info = {"cell_id": cell["id"], "widget": types.SimpleNamespace(),
                                "row_index": 0, "col_index": 0}
        win._commit_all_editors()                # 单元格编辑框读取失败 → 丢弃

        # 单元格：已修正但改回原稿 → clear
        controller.decide(cell["id"], "corrected", "改后")
        win.cell_editor = types.SimpleNamespace(
            text=lambda: cell["display"], removeEventFilter=lambda _o: None,
            hide=lambda: None, setParent=lambda _p: None, deleteLater=lambda: None)
        win.cell_editor_info = {"cell_id": cell["id"], "widget": types.SimpleNamespace(
            item=lambda _r, _c: None), "row_index": 0, "col_index": 0}
        win._commit_all_editors()
        self.assertNotIn(cell["id"], controller.decisions)

        # 正文：元素不存在 / toPlainText 抛异常 → 跳过
        win.editors = {"ghost-id": types.SimpleNamespace(toPlainText=lambda: "x"),
                       real_id: types.SimpleNamespace(
                           toPlainText=mock.Mock(side_effect=RuntimeError("boom")))}
        win._commit_all_editors()

    def test_has_unsaved_edits_edge_cases(self):
        win, controller = self._make_window(SAMPLE)
        cell = self._cell(self._table(controller), "张三")
        real_id = next(eid for eid, el in controller.document.element_map.items()
                       if el["type"] == "paragraph")
        win.cell_editor = types.SimpleNamespace(text=mock.Mock(
            side_effect=RuntimeError("read fail")))
        win.cell_editor_info = {"cell_id": cell["id"]}
        win.editors = {"ghost-id": types.SimpleNamespace(toPlainText=lambda: "x"),
                       real_id: types.SimpleNamespace(
                           toPlainText=mock.Mock(side_effect=RuntimeError("boom")))}
        self.assertFalse(win._has_unsaved_edits())

    # ------------------------------------------------------------ 热键 / 定位 / 抽查
    def test_hotkey_accept_current_guards(self):
        win, _controller = self._make_window(SAMPLE)
        win.current_element = ""
        win._hotkey_accept_current()
        win.current_element = "ghost-id"
        win._hotkey_accept_current()
        self.assertEqual(win.current_element, "")
        self.assertIn("先在中间点选", win.status_label.text())

    def test_cell_id_at_guards_and_fallback(self):
        win, controller = self._make_window(SAMPLE)
        table = self._table(controller)
        wid = table["id"]
        self.assertEqual(win._cell_id_at(wid, -1, 0), "")
        win._table_rows["ghost-table"] = [1]
        self.assertEqual(win._cell_id_at("ghost-table", 0, 0), "")
        self.assertEqual(win._cell_id_at(wid, 0, 99), "")

    def test_focus_element_meta_and_same_element(self):
        win, controller = self._make_window(PSEUDO_SAMPLE, sub="pseudo")
        meta_id = next(eid for eid, el in controller.document.element_map.items()
                       if el.get("meta"))
        win._focus_element(meta_id)
        self.assertIn("格式提示", win.status_label.text())
        real_id = next(eid for eid, el in controller.document.element_map.items()
                       if not el.get("meta"))
        win.current_element = real_id
        win._focus_element(real_id)              # 同一元素 → 直接返回
        self.assertEqual(win.current_element, real_id)

    def test_advance_and_goto_first_pending_branches(self):
        win, controller = self._make_window(TWO_PAGE_SAMPLE)
        page2_id = next(eid for eid, el in controller.document.element_map.items()
                        if el["page"] == 2)
        page1_id = next(eid for eid, el in controller.document.element_map.items()
                        if el["page"] == 1)
        win.items = [{"page": 2, "element_id": page2_id, "status": "pending"}]
        win.current_page = 1
        with mock.patch.object(win, "goto_page") as gp, \
                mock.patch.object(win, "goto_element") as ge, \
                mock.patch.object(win, "_select_list_row",
                                  side_effect=RuntimeError("row gone")):
            self.assertTrue(win._advance_to_next_pending(page1_id))
        self.assertTrue(gp.called and ge.called)

        win.items = []
        win._goto_first_pending()                # 无 pending → 返回
        win.items = [{"page": 2, "element_id": page2_id, "status": "pending"}]
        win.current_page = 1
        with mock.patch.object(win, "goto_page") as gp2, \
                mock.patch.object(win, "goto_element") as ge2, \
                mock.patch.object(win, "_select_list_row",
                                  side_effect=RuntimeError("row gone")):
            win._goto_first_pending()
        self.assertTrue(gp2.called and ge2.called)

    def test_update_list_title_edges(self):
        from ui_qt.ocr_review import OcrReviewWindow
        OcrReviewWindow._update_list_title(types.SimpleNamespace())
        win, _controller = self._make_window(SAMPLE)
        win._quality_hints = {1: {}}
        win._update_list_title()
        self.assertIn("未发现", win.list_title.text())

    def test_on_sample_no_elements_and_goto_element(self):
        win, controller = self._make_window(TWO_PAGE_SAMPLE)
        win.goto_element("ghost-id")             # 元素不存在 → 返回
        self.assertNotEqual(win.current_element, "ghost-id")
        page2_id = next(eid for eid, el in controller.document.element_map.items()
                        if el["page"] == 2)
        win.goto_element(page2_id)               # 跨页 → goto_page(2)
        self.assertEqual(win.current_page, 2)
        controller.document.element_map = {}
        win._sample_ids = None
        win.on_sample()                          # 无可抽元素 → 返回
        self.assertIsNone(win._sample_ids)

    def test_note_sample_initializes_results_and_stats_failure(self):
        win, controller = self._make_window(SAMPLE)
        real_id = next(iter(controller.document.element_map))
        win._sample_ids = [real_id]
        win._sample_results = None
        win._note_sample(real_id, "correct")
        self.assertEqual(win._sample_results, {real_id: "correct"})
        with mock.patch.object(win, "_update_stats_label",
                               side_effect=RuntimeError("boom")):
            win._note_sample(real_id, "corrected")
        self.assertEqual(win._sample_results[real_id], "corrected")
        # 「接受」不能把已修正的抽查结论洗成 correct
        win._note_sample(real_id, "correct")
        self.assertEqual(win._sample_results[real_id], "corrected")

    def test_mark_illegible_guards(self):
        win, controller = self._make_window(PSEUDO_SAMPLE, sub="pseudo")
        win.current_element = "ghost-id"
        win.mark_illegible()
        self.assertEqual(win.current_element, "")
        meta_id = next(eid for eid, el in controller.document.element_map.items()
                       if el.get("meta"))
        win.current_element = meta_id
        win.mark_illegible()
        self.assertIn("格式提示", win.status_label.text())

    def test_clear_current_guards_and_editor_failures(self):
        win, controller = self._make_window(SAMPLE)
        win.current_element = ""
        win.clear_current()
        win.current_element = "ghost-id"
        win.clear_current()
        self.assertEqual(win.current_element, "")
        cell = self._cell(self._table(controller), "张三")
        win.current_element = cell["id"]
        win.cell_editor_info = {"cell_id": cell["id"]}
        win.cell_editor = object()
        with mock.patch.object(win, "_finish_cell_editor",
                               side_effect=RuntimeError("cleanup fail")):
            win.clear_current()
        win.cell_editor = None
        # 正文编辑框恢复原稿时抛异常 → 兜底继续
        real_id = next(eid for eid, el in controller.document.element_map.items()
                       if el["type"] == "paragraph")
        win.current_element = real_id
        win.editors[real_id] = types.SimpleNamespace(
            blockSignals=lambda _b: None,
            setPlainText=mock.Mock(side_effect=RuntimeError("restore fail")))
        win.clear_current()
        self.assertEqual(win.current_element, real_id)

    # ------------------------------------------------------------ 导出 / 清理 / 入口
    def test_record_oplog_unchanged_illegible_and_failure(self):
        win, controller = self._make_window(SAMPLE)
        table = self._table(controller)
        cell = self._cell(table, "张三")
        controller.decide(cell["id"], "illegible")
        with mock.patch("ui_qt.ocr_review.oplog.record") as rec:
            win._record_oplog()
        self.assertTrue(rec.called)
        details = rec.call_args[0][3]
        self.assertEqual(details["无法辨认"], 1)
        self.assertTrue(any("标记无法辨认" in line for line in details["修改明细"]))
        with mock.patch("ui_qt.ocr_review.oplog.record") as rec2:
            win._record_oplog()                  # 无变化且未导出 → 不写记录
        self.assertFalse(rec2.called)
        with mock.patch("ui_qt.ocr_review.oplog.record",
                        side_effect=RuntimeError("disk full")):
            win._record_oplog(exported=True)

    def test_show_export_result_old_dialog_close_failure(self):
        win, _controller = self._make_window(SAMPLE)
        old = mock.Mock()
        old.close.side_effect = RuntimeError("gone")
        win.export_dialog = old

        class _FakeDlg:
            def __init__(self, *a, **k):
                self.open_dir_btn = types.SimpleNamespace(
                    clicked=types.SimpleNamespace(connect=mock.Mock()))
                self.close_btn = types.SimpleNamespace(
                    clicked=types.SimpleNamespace(connect=mock.Mock()))
                self.path_entry = object()
                self.shown = False
                self.raised = False

            def show(self):
                self.shown = True

            def raise_(self):
                self.raised = True

            def close(self):
                pass

        with mock.patch("ui_qt.ocr_review.ExportResultDialog",
                        side_effect=lambda *a, **k: _FakeDlg(*a, **k)):
            win._show_export_result(os.path.join(self.root, "out", "main.md"))
        self.assertIsInstance(win.export_dialog, _FakeDlg)
        self.assertEqual(win.export_result_path, os.path.join(self.root, "out", "main.md"))

    def test_open_export_dir_fallback_and_failure(self):
        win, _controller = self._make_window(SAMPLE)
        target = os.path.join(self.root, "导出", "主稿.md")
        win.export_result_path = target
        fake_mod = types.SimpleNamespace(open_path=mock.Mock())
        with mock.patch("ui_qt.ocr_review.os",
                        new=types.SimpleNamespace(path=os.path)), \
                mock.patch.dict(sys.modules, {"mineru_core": fake_mod}):
            win.open_export_dir()
        self.assertTrue(fake_mod.open_path.called)
        with mock.patch("ui_qt.ocr_review.os.startfile",
                        create=True, side_effect=OSError("denied")):
            win.open_export_dir()                # 兜底吞掉

    def test_poll_quality_button_failure_and_cleanup_exceptions(self):
        win, _controller = self._make_window(SAMPLE)
        real_btn = win.quality_btn
        win.quality_btn = types.SimpleNamespace(
            setEnabled=mock.Mock(side_effect=RuntimeError("deleted")))
        win._quality_pending = 1
        win.events.put(("quality_ok", 1, {}))
        win._poll_events()
        self.assertTrue(win.events.empty())
        win.quality_btn = real_btn

        # 关闭：质量线程 join 抛异常 + 旧导出窗关闭抛异常
        win._quality_cancel = threading.Event()
        win._quality_thread = types.SimpleNamespace(
            is_alive=lambda: True,
            join=mock.Mock(side_effect=RuntimeError("join fail")))
        win.export_dialog = mock.Mock()
        win.export_dialog.close.side_effect = RuntimeError("close fail")
        win._on_cleanup()
        self.assertIsNone(win.export_dialog)

    def test_build_controller_layout_failure_and_entries(self):
        import ui_qt.ocr_review as M
        md = os.path.join(self.root, "doc.md")
        pdf = os.path.join(self.root, "doc.pdf")
        cache = os.path.join(self.root, "cache")
        os.makedirs(cache, exist_ok=True)
        with open(md, "w", encoding="utf-8") as fh:
            fh.write(SAMPLE)
        Image.new("RGB", (100, 140), "white").save(pdf, "PDF")
        args = M.build_parser().parse_args(["--md", md, "--pdf", pdf, "--store",
                                            os.path.join(self.root, "s.json"),
                                            "--outdir", os.path.join(self.root, "out"),
                                            "--cache-dir", cache])
        with mock.patch.object(M.LayoutDocument, "load_for_pdf",
                               side_effect=RuntimeError("bad layout")):
            controller, renderer, layout = M.build_controller(args)
        self.assertIsNone(layout)
        self.assertIsNotNone(controller)
        self.assertIsNotNone(renderer)

        class _App:
            def __init__(self):
                self.ran = False

            def exec(self):
                self.ran = True
                return 9

        class _Win:
            def __init__(self, *a, **k):
                self.shown = False

            def show(self):
                self.shown = True

        app, win = _App(), _Win()
        with mock.patch.object(M, "build_controller",
                               return_value=(controller, renderer, None)), \
                mock.patch.object(M, "create_application", return_value=app), \
                mock.patch.object(M, "OcrReviewWindow", return_value=win):
            rc = M.run_app(["--md", md, "--pdf", pdf, "--store", "s",
                            "--outdir", "o", "--cache-dir", "c"])
        self.assertEqual(rc, 9)
        self.assertTrue(app.ran and win.shown)
        with mock.patch.object(M, "run_app", return_value=4):
            self.assertEqual(M.main(["--md", md]), 4)


if __name__ == "__main__":
    unittest.main()
