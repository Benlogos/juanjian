# -*- coding: utf-8 -*-
"""Phase 5（二）：OCR 图文校阅台 Qt 版（ui_qt/ocr_review.py + ocr_review_qt.py）测试。

用合成文档 / FakeRenderer / FakeLayout 覆盖旧 Tk 版契约（test_ocr_review.py 19 项、
test_ocr_editor_commit.py 6 项、test_ocr_layout.py UI 高亮项）的核心行为：
列表/阅读区渲染、表头不猜首行、伪表格压平导出、元信息只读、内联单元格编辑
（Enter/Esc/Tab/FocusOut/翻页前提交）、接受本页/当前项/无法辨认/撤销、随机抽查、
质量线索（同步/异步）、收藏页签、视图状态、导出两次确认与结果窗、坐标层高亮、
关闭提交兜底、CLI 入口。不依赖真实卷宗 PDF。
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
from tests.qt_cleanup import snapshot_widgets, cleanup_new_widgets

try:
    import PySide6  # noqa: F401
    from PySide6 import QtCore, QtGui, QtWidgets
    HAS_QT = True
except Exception:
    HAS_QT = False

import activity_log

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

LAYOUT_SAMPLE_MD = (
    "<!-- page 1 of 1 -->\n"
    "第一段正文张三。\n"
    "\n"
    "| 姓名 | 金额 |\n| --- | --- |\n| 张三 | 100元 |\n"
    "\n"
    "<table><tr><td>备注</td></tr><tr><td>李四</td></tr></table>\n"
    "\n"
    "无关文字段落。\n"
)


def sample_layout() -> dict:
    return {
        "metadata": {"file_suffix": "pdf"},
        "extensions": {
            "mineru": {"tier": "standard"},
            "docvortex_layout": {"version": 1, "pages": [
                {"page_idx": 0, "width_pt": 595, "height_pt": 842}]},
        },
        "is_full_document": True,
        "pages": [{"page_idx": 0, "blocks": [
            {"type": "text", "bbox": [0.1, 0.1, 0.9, 0.2],
             "content": [{"type": "text", "content": "第一段正文张三。"}]},
            {"type": "table", "bbox": [0.1, 0.3, 0.9, 0.55],
             "content": [{"type": "table_body", "content":
                          "<table><tr><td>姓名</td><td>金额</td></tr>"
                          "<tr><td>张三</td><td>100元</td></tr></table>"}]},
            {"type": "table", "bbox": [0.1, 0.6, 0.9, 0.7],
             "content": [{"type": "table_body", "content":
                          "<table><tr><td>备注</td></tr><tr><td>李四</td></tr></table>"}]},
            {"type": "image", "bbox": [0.1, 0.8, 0.3, 0.9],
             "content": [{"type": "image_body", "content": ""}]},
        ]}],
    }


class FakeRenderer:
    def __init__(self, path: str) -> None:
        self.path = path

    def render(self, page: int) -> str:
        return self.path


@unittest.skipUnless(HAS_QT, "未安装 PySide6")
class QtOcrReviewTests(unittest.TestCase):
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

    # ------------------------------------------------------------ helpers
    def _make_window(self, sample: str = SAMPLE, *, layout=None, sub: str = "w",
                     store_name: str = "OCR校阅记录.json", outdir: str = None,
                     renderer=None):
        from ocr_reader import ReadableDocument, ReadableReviewController
        from ui_qt.ocr_review import OcrReviewWindow
        folder = os.path.join(self.root, sub)
        os.makedirs(folder, exist_ok=True)
        store = os.path.join(folder, store_name)
        controller = ReadableReviewController(ReadableDocument(sample), store)
        win = OcrReviewWindow(controller, renderer or FakeRenderer(self._image),
                              outdir or os.path.join(folder, "导出"), layout=layout)
        self._wins.append(win)
        return win, controller

    def _wait(self, pred, win, timeout: float = 5.0) -> bool:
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

    @staticmethod
    def _table(controller):
        return next(e for e in controller.document.pages[1] if e["type"] == "table")

    @staticmethod
    def _cell(table, display: str):
        return next(c for c in table["cells"] if c["display"] == display)

    @staticmethod
    def _key(editor, key, modifiers=QtCore.Qt.NoModifier) -> None:
        ev = QtGui.QKeyEvent(QtCore.QEvent.KeyPress, key, modifiers)
        QtWidgets.QApplication.sendEvent(editor, ev)

    def _open_editor(self, win, table, row_index: int, col_index: int, cell_id: str,
                     current: str):
        widget = win.tables[table["id"]]
        table_row = win._table_rows[table["id"]][row_index]
        rect = QtCore.QRect(10, 10, 120, 24)
        win._open_cell_editor(table["id"], widget, table_row, row_index, col_index,
                              cell_id, current, rect)
        return widget, win.cell_editor

    # ------------------------------------------------------------ 1. 核心解析（无窗口）
    def test_cell_edit_preserves_html_and_raw_source(self):
        from ocr_reader import ReadableDocument, ReadableReviewController
        with tempfile.TemporaryDirectory() as tmp:
            document = ReadableDocument(SAMPLE)
            table = next(e for e in document.pages[1] if e["type"] == "table")
            cell = next(c for c in table["cells"] if c["display"] == "张三")
            controller = ReadableReviewController(document, os.path.join(tmp, "review.json"))
            controller.decide(cell["id"], "corrected", "李四")
            corrected = document.corrected_text(controller.decisions)
            self.assertIn("<td>李四</td>", corrected)
            self.assertIn("<details>", corrected)
            self.assertEqual(document.base.raw_text, SAMPLE)
            self.assertFalse(any("<td>" in e["display"] or "<details>" in e["display"]
                                 for e in document.element_map.values()))

    def test_reader_scrolls_when_content_taller_than_viewport(self):
        """阅读区内容超高时必须有滚动条、表格不被压缩；换到短页后滚动条收回。"""
        long_md = (
            "<!-- page 1 of 2 -->\n"
            + "\n".join("第 %d 段较长的正文内容，用来把连续阅读区撑得比窗口视口更高。" % i
                        for i in range(1, 15))
            + "\n<table><tr><td>姓名</td><td>金额</td></tr>"
              "<tr><td>张三</td><td>100元</td></tr>"
              "<tr><td>李四</td><td>200元</td></tr></table>\n"
            "<!-- page 2 of 2 -->\n短页正文。\n"
        )
        win, controller = self._make_window(long_md, sub="scroll")
        win.resize(1380, 880)
        win.setAttribute(QtCore.Qt.WA_DontShowOnScreen, True)
        win.show()
        QtWidgets.QApplication.processEvents()
        win._sync_reader_size()
        QtWidgets.QApplication.processEvents()
        bar = win.reader_scroll.verticalScrollBar()
        self.assertGreater(bar.maximum(), 0)
        self.assertGreaterEqual(win.reader.height(), win.reader_layout.minimumSize().height())
        table = self._table(controller)
        widget = win.tables[table["id"]]
        self.assertEqual(widget.height(), widget.maximumHeight())
        self.assertEqual(widget.rowCount(), 3)
        # 换到短页：内容不超高 → 滚动条收回、内部 widget 回到视口大小
        win.goto_page(2)
        QtWidgets.QApplication.processEvents()
        self.assertEqual(bar.maximum(), 0)
        self.assertLessEqual(win.reader.height(), win.reader_scroll.viewport().height())

    def test_initial_reader_built_when_first_anomaly_on_first_page(self):
        """旧 Tk 版坑：首项就在当前页时 goto_element 不翻页 → 阅读区空白；Qt 版必须建好。"""
        sample = SAMPLE + "某某在某某有公司任职。\n"
        win, controller = self._make_window(sample, sub="initbuild")
        self.assertTrue(win.items)
        self.assertEqual(win._reader_page, 1)
        self.assertTrue(win.editors)
        self.assertTrue(win.tables)
        self.assertEqual(win.current_element, win.items[0]["element_id"])
        self.assertEqual(win.header_label.text(), "第 1 页 · 连续阅读与表格校阅")
        self.assertEqual(win.page_input.text(), "1")

    # ------------------------------------------------------------ 2. 表格：列号表头 / 首行可编辑 / 导出
    def test_table_headers_generic_and_first_row_editable_and_exports(self):
        win, controller = self._make_window(SAMPLE, sub="tbl")
        table = self._table(controller)
        widget = win.tables[table["id"]]
        self.assertEqual([widget.horizontalHeaderItem(i).text()
                          for i in range(widget.columnCount())], ["列1", "列2"])
        self.assertEqual(widget.rowCount(), 2)
        self.assertEqual(widget.item(0, 0).text(), "姓名")
        self.assertEqual(widget.item(0, 1).text(), "金额")
        self.assertEqual(widget.item(1, 0).text(), "张三")
        first_row_cell = self._cell(table, "姓名")
        win._apply_cell_edit(first_row_cell["id"], widget, 0, 0, "姓名（修）")
        self.assertEqual(widget.item(0, 0).text(), "姓名（修）")
        self.assertEqual(controller.decisions[first_row_cell["id"]]["corrected"], "姓名（修）")
        corrected = controller.document.corrected_text(controller.decisions)
        self.assertIn("<td>姓名（修）</td>", corrected)
        self.assertIn("<td>张三</td><td>100元</td>", corrected)
        self.assertIn("单元格修正已保存", win.status_label.text())

    def test_table_four_columns_keep_column_number_headers(self):
        cells = "".join("<td>%d-%d</td>" % (1, c) for c in range(1, 5))
        sample = "<!-- page 1 of 1 -->\n<table><tr>%s</tr><tr>%s</tr></table>\n" % (cells, cells)
        win, controller = self._make_window(sample, sub="tbl4")
        table = self._table(controller)
        widget = win.tables[table["id"]]
        self.assertEqual([widget.horizontalHeaderItem(i).text()
                          for i in range(4)], ["列1", "列2", "列3", "列4"])
        self.assertEqual(widget.rowCount(), 2)

    def test_wide_table_horizontal_scrollbar_and_shift_wheel(self):
        cells = "".join("<td>%d-%d</td>" % (1, c) for c in range(1, 13))
        row = "<tr>%s</tr>" % cells
        sample = "<!-- page 1 of 1 -->\n<table>\n%s\n%s\n</table>\n" % (row, row)
        win, controller = self._make_window(sample, sub="wide")
        table = self._table(controller)
        self.assertGreaterEqual(max(c["column"] for c in table["cells"]), 12)
        widget = win.tables[table["id"]]
        self.assertEqual(widget.columnCount(), 12)
        self.assertEqual(widget.horizontalScrollBarPolicy(), QtCore.Qt.ScrollBarAsNeeded)
        self.assertIs(win.table_hscrolls[table["id"]], widget.horizontalScrollBar())
        # 真实滚动：显示（离屏）后横向滚动条有范围，一格一列
        win.setAttribute(QtCore.Qt.WA_DontShowOnScreen, True)
        win.show()
        QtWidgets.QApplication.processEvents()
        bar = widget.horizontalScrollBar()
        self.assertGreater(bar.maximum(), 0)
        bar.setValue(0)
        widget.hscroll_by_columns(1)
        self.assertEqual(bar.value(), 130)
        widget.hscroll_by_columns(-1)
        self.assertEqual(bar.value(), 0)
        # Shift+滚轮：向下（angleDelta -120）→ 右滚一列；向上 → 左滚一列
        down = QtGui.QWheelEvent(QtCore.QPointF(10, 10), QtCore.QPointF(10, 10),
                                 QtCore.QPoint(0, 0), QtCore.QPoint(0, -120),
                                 QtCore.Qt.NoButton, QtCore.Qt.ShiftModifier,
                                 QtCore.Qt.NoScrollPhase, False)
        QtWidgets.QApplication.sendEvent(widget.viewport(), down)
        self.assertEqual(bar.value(), 130)
        up = QtGui.QWheelEvent(QtCore.QPointF(10, 10), QtCore.QPointF(10, 10),
                               QtCore.QPoint(0, 0), QtCore.QPoint(0, 120),
                               QtCore.Qt.NoButton, QtCore.Qt.ShiftModifier,
                               QtCore.Qt.NoScrollPhase, False)
        QtWidgets.QApplication.sendEvent(widget.viewport(), up)
        self.assertEqual(bar.value(), 0)
        # 不带 Shift 的滚轮不横滚
        with mock.patch.object(widget, "hscroll_by_columns") as hc:
            plain = QtGui.QWheelEvent(QtCore.QPointF(10, 10), QtCore.QPointF(10, 10),
                                      QtCore.QPoint(0, 0), QtCore.QPoint(0, -120),
                                      QtCore.Qt.NoButton, QtCore.Qt.NoModifier,
                                      QtCore.Qt.NoScrollPhase, False)
            QtWidgets.QApplication.sendEvent(widget.viewport(), plain)
            self.assertFalse(hc.called)
        # 旧口径辅助：_on_table_hwheel 方向映射
        with mock.patch.object(widget, "hscroll_by_columns") as hc:
            win._on_table_hwheel(widget, -120)
            win._on_table_hwheel(widget, 120)
        self.assertEqual([c.args[0] for c in hc.call_args_list], [1, -1])

    # ------------------------------------------------------------ 3. 伪表格 / 元信息
    def test_pseudo_table_rendered_as_prose_and_exported_plain(self):
        sample = (
            "<!-- page 1 of 1 -->\n"
            "<table>"
            "<tr><td>某县公安局<br>拘留证</td><td></td></tr>"
            "<tr><td>某公拘字〔2026〕1号</td><td></td></tr>"
            "<tr><td>根据《中华人民共和国刑事诉讼法》之规定，决定对犯罪嫌疑人执行拘留。</td><td></td></tr>"
            "</table>\n"
        )
        win, controller = self._make_window(sample, sub="pseudo")
        table = self._table(controller)
        self.assertTrue(table.get("pseudo"))
        self.assertNotIn(table["id"], win.tables)
        self.assertTrue(win.editors)
        first_id = table["cells"][0]["id"]
        self.assertEqual(win.editors[first_id].toPlainText(), "某县公安局\n拘留证")
        self.assertEqual(controller.stats()["tables"], 0)
        self.assertEqual(controller.stats()["cells"], 0)
        cell = next(c for c in table["cells"] if "拘留证" in c["display"])
        editor = win.editors[cell["id"]]
        editor.setPlainText("某县公安局\n拘留证（校正）")
        win._commit_all_editors()
        self.assertEqual(controller.decisions[cell["id"]]["corrected"], "某县公安局\n拘留证（校正）")
        corrected = controller.document.corrected_text(controller.decisions)
        self.assertNotIn("<table", corrected)
        self.assertNotIn("<td", corrected)
        self.assertIn("某县公安局\n拘留证（校正）", corrected)
        self.assertIn("根据《中华人民共和国刑事诉讼法》之规定", corrected)
        self.assertIn("<table", controller.document.base.raw_text)
        from ocr_reader import ReadableDocument
        raw_out = ReadableDocument(sample).corrected_text({})
        self.assertNotIn("<table", raw_out)
        self.assertIn("某县公安局\n拘留证", raw_out)

    def test_meta_format_lines_readonly_and_preserved_on_export(self):
        sample = (
            "<!-- page 1 of 1 -->\n"
            "正文第一段需要校阅。\n"
            "![Image block](doc:demo000/tier:standard/page:8/block:2)\n"
            "seal\n"
            "The image provided is a QR code. It does not contain any text, "
            "mathematical formulas, tables, or figures that can be processed "
            "according to the given instructions. Therefore, no OCR output can be generated.\n"
        )
        win, controller = self._make_window(sample, sub="meta")
        metas = [e for e in controller.document.pages[1] if e.get("meta")]
        self.assertEqual({e["meta"] for e in metas}, {"image_block", "seal", "image_note"})
        for el in metas:
            self.assertNotIn(el["id"], win.editors)
        self.assertEqual(len(win.editors), 1)
        self.assertEqual(controller.review_items(), [])
        self.assertEqual(controller.stats()["meta"], 3)
        win.accept_page()
        for el in metas:
            self.assertNotIn(el["id"], controller.decisions)
        corrected = controller.document.corrected_text(controller.decisions)
        self.assertIn("![Image block](doc:demo000/tier:standard/page:8/block:2)", corrected)
        self.assertIn("\nseal\n", corrected)
        self.assertIn("The image provided is a QR code", corrected)
        fake = {"original": metas[0]["raw"], "status": "corrected", "corrected": "破坏掉"}
        out = controller.document.corrected_text({metas[0]["id"]: fake})
        self.assertIn("![Image block](doc:demo000/tier:standard/page:8/block:2)", out)

    def test_meta_cell_in_table_not_editable(self):
        sample = ("<!-- page 1 of 1 -->\n<table>"
                  "<tr><td>甲</td><td>seal</td></tr>"
                  "<tr><td>乙</td><td>丙</td></tr></table>\n")
        win, controller = self._make_window(sample, sub="metacell")
        table = self._table(controller)
        seal = next(c for c in table["cells"] if c["display"].lower() == "seal")
        self.assertEqual(seal.get("meta"), "seal")
        widget = win.tables[table["id"]]
        win._apply_cell_edit(seal["id"], widget, 0, 1, "改坏了")
        self.assertNotIn(seal["id"], controller.decisions)
        self.assertIn("格式提示", win.status_label.text())
        # 双击元信息单元格：不开内联编辑框
        win.on_cell_edit(table, widget, 0, 1)
        self.assertIsNone(win.cell_editor)
        self.assertIn("格式提示", win.status_label.text())

    # ------------------------------------------------------------ 4. 内联单元格编辑状态机
    def test_inline_cell_editor_commits_enter_focusout_and_cancels_escape(self):
        win, controller = self._make_window(SAMPLE, sub="cell")
        table = self._table(controller)
        cell = self._cell(table, "张三")
        widget, editor = self._open_editor(win, table, 1, 0, cell["id"], "张三")
        self.assertIsNotNone(editor)
        self.assertEqual(editor.text(), "张三")
        editor.setText("李四")
        self._key(editor, QtCore.Qt.Key_Return)
        self.assertIsNone(win.cell_editor)
        self.assertEqual(controller.decisions[cell["id"]]["corrected"], "李四")
        self.assertEqual(widget.item(1, 0).text(), "李四")
        # Esc 取消：不落盘
        _w, editor2 = self._open_editor(win, table, 1, 0, cell["id"], "李四")
        editor2.setText("王五")
        self._key(editor2, QtCore.Qt.Key_Escape)
        self.assertIsNone(win.cell_editor)
        self.assertEqual(controller.decisions[cell["id"]]["corrected"], "李四")
        self.assertIn("已取消", win.status_label.text())
        # 失焦提交
        _w, editor3 = self._open_editor(win, table, 1, 0, cell["id"], "李四")
        editor3.setText("赵六")
        QtWidgets.QApplication.sendEvent(editor3, QtGui.QFocusEvent(QtCore.QEvent.FocusOut))
        self.assertIsNone(win.cell_editor)
        self.assertEqual(controller.decisions[cell["id"]]["corrected"], "赵六")
        # 翻页/导出前的统一提交：直接 _commit_all_editors 也会收口未回车的编辑框
        _w, editor4 = self._open_editor(win, table, 1, 0, cell["id"], "赵六")
        editor4.setText("钱七")
        self.assertTrue(win._has_unsaved_edits())
        self.assertTrue(win._commit_all_editors())
        self.assertIsNone(win.cell_editor)
        self.assertEqual(controller.decisions[cell["id"]]["corrected"], "钱七")
        self.assertFalse(win._has_unsaved_edits())

    def test_tab_moves_inline_editor_to_adjacent_column(self):
        win, controller = self._make_window(SAMPLE, sub="tab")
        table = self._table(controller)
        cell = self._cell(table, "张三")
        widget, editor = self._open_editor(win, table, 1, 0, cell["id"], "张三")
        editor.setText("张三改")
        self._key(editor, QtCore.Qt.Key_Tab)
        self.assertEqual(controller.decisions[cell["id"]]["corrected"], "张三改")
        self.assertIsNotNone(win.cell_editor)
        self.assertEqual(win.cell_editor_info["col_index"], 1)
        self.assertEqual(win.cell_editor_info["cell_id"], "p0001-t01-r002-c002")
        self.assertEqual(win.cell_editor.text(), "100元")
        # 最右一列再按 Tab 不越界（未改动的格按 decide 口径记为 accepted，不算 corrected）
        self._key(win.cell_editor, QtCore.Qt.Key_Tab)
        self.assertIsNone(win.cell_editor)
        self.assertIn("最后一列", win.status_label.text())
        unchanged = controller.decisions.get("p0001-t01-r002-c002", {})
        self.assertEqual(unchanged.get("status"), "accepted")
        self.assertEqual(unchanged.get("corrected"), "100元")
        # Shift+Tab 回到左一格，再 Shift+Tab 不越界
        money = self._cell(table, "100元")
        _w, editor2 = self._open_editor(win, table, 1, 1, money["id"], "100元")
        editor2.setText("100元改")
        self._key(editor2, QtCore.Qt.Key_Backtab, QtCore.Qt.ShiftModifier)
        self.assertEqual(controller.decisions[money["id"]]["corrected"], "100元改")
        self.assertIsNotNone(win.cell_editor)
        self.assertEqual(win.cell_editor_info["col_index"], 0)
        self.assertEqual(win.cell_editor.text(), "张三改")
        self._key(win.cell_editor, QtCore.Qt.Key_Backtab, QtCore.Qt.ShiftModifier)
        self.assertIsNone(win.cell_editor)
        self.assertIn("第一列", win.status_label.text())

    def test_on_cell_edit_falls_back_to_input_dialog_when_hidden(self):
        win, controller = self._make_window(SAMPLE, sub="fallback")
        table = self._table(controller)
        widget = win.tables[table["id"]]
        cell = self._cell(table, "张三")
        with mock.patch("ui_qt.ocr_review.QtWidgets.QInputDialog.getText",
                        return_value=("李四", True)) as ask:
            win.on_cell_edit(table, widget, 1, 0)
        self.assertTrue(ask.called)
        self.assertEqual(controller.decisions[cell["id"]]["corrected"], "李四")
        self.assertEqual(widget.item(1, 0).text(), "李四")
        # 取消对话框：不落盘、不报错
        with mock.patch("ui_qt.ocr_review.QtWidgets.QInputDialog.getText",
                        return_value=("", False)):
            win.on_cell_edit(table, widget, 1, 1)
        self.assertEqual(widget.item(1, 1).text(), "100元")

    # ------------------------------------------------------------ 5. 热键 / 接受 / 无法辨认
    def test_hotkeys_accept_current_and_stats(self):
        win, controller = self._make_window(SAMPLE, sub="hotkey")
        paragraph = next(e for e in controller.document.pages[1]
                         if e["type"] == "paragraph" and e["display"] == "正文第一段。")
        win.current_element = paragraph["id"]
        win._hotkey_accept_current()
        self.assertEqual(controller.decisions[paragraph["id"]]["status"], "accepted")
        for key in ("Ctrl+S", "Alt+Left", "Alt+Right", "Ctrl+Return", "Ctrl+Enter"):
            self.assertIn(key, win._shortcuts)
        text = win.stats_label.text()
        self.assertIn("已处理 1", text)
        self.assertIn("接受 1", text)

    def test_accept_current_advances_to_next_pending_and_illegible(self):
        sample = SAMPLE + "第一处某某有公司。\n第二处某某有公司。\n"
        win, controller = self._make_window(sample, sub="advance")
        pend = [it["element_id"] for it in controller.anomaly_items]
        self.assertGreaterEqual(len(pend), 2)
        win.current_element = pend[0]
        win._hotkey_accept_current()
        self.assertEqual(controller.decisions[pend[0]]["status"], "accepted")
        self.assertEqual(win.current_element, pend[1])
        self.assertIn("已跳到下一项待校阅", win.status_label.text())
        win.mark_illegible()
        self.assertEqual(controller.decisions[pend[1]]["status"], "illegible")
        self.assertIn("全部处理", win.status_label.text())
        # 撤销当前项：清掉决定
        win.current_element = pend[1]
        win.clear_current()
        self.assertNotIn(pend[1], controller.decisions)

    def test_accept_page_keeps_corrected_and_accepts_others(self):
        win, controller = self._make_window(COMMIT_SAMPLE, sub="acceptpage")
        paras = [e for e in controller.document.pages[1] if e["type"] == "paragraph"]
        p1, p2 = paras[0]["id"], paras[1]["id"]
        win.editors[p1].setPlainText("改过的第一段")
        win.accept_page()
        self.assertEqual(controller.decisions[p1]["status"], "corrected")
        self.assertEqual(controller.decisions[p1]["corrected"], "改过的第一段")
        self.assertEqual(controller.decisions[p2]["status"], "accepted")
        self.assertIn("本页已明确接受", win.status_label.text())

    def test_accept_current_hotkey_keeps_corrected_text(self):
        win, controller = self._make_window(COMMIT_SAMPLE, sub="acceptcur")
        paras = [e for e in controller.document.pages[1] if e["type"] == "paragraph"]
        p1 = paras[0]["id"]
        win.current_element = p1
        win.editors[p1].setPlainText("CtrlEnter 也保住")
        win._hotkey_accept_current()
        self.assertEqual(controller.decisions[p1]["status"], "corrected")
        self.assertEqual(controller.decisions[p1]["corrected"], "CtrlEnter 也保住")

    def test_mark_illegible_commits_other_edits_and_discards_current(self):
        win, controller = self._make_window(COMMIT_SAMPLE, sub="illegible")
        paras = [e for e in controller.document.pages[1] if e["type"] == "paragraph"]
        p1, p2 = paras[0]["id"], paras[1]["id"]
        win.editors[p1].setPlainText("别的段落改好了")
        win.current_element = p2
        win.editors[p2].setPlainText("这项看不清")
        win.mark_illegible()
        self.assertEqual(controller.decisions[p1]["status"], "corrected")
        self.assertEqual(controller.decisions[p1]["corrected"], "别的段落改好了")
        self.assertEqual(controller.decisions[p2]["status"], "illegible")
        self.assertEqual(win.editors[p2].toPlainText(),
                         controller.document.element_map[p2]["display"])

    # ------------------------------------------------------------ 6. 编辑提交（翻页 / 关窗 / 导出 / 改回原样）
    def test_edit_then_page_turn_and_back_keeps_text(self):
        win, controller = self._make_window(COMMIT_SAMPLE, sub="turn")
        paras = [e for e in controller.document.pages[1] if e["type"] == "paragraph"]
        self.assertGreaterEqual(len(paras), 2)
        pid = paras[0]["id"]
        win.editors[pid].setPlainText("第一段改好了")
        self.assertTrue(win._has_unsaved_edits())
        win.goto_page(2)
        self.assertFalse(win._has_unsaved_edits())
        self.assertEqual(controller.decisions[pid]["status"], "corrected")
        self.assertEqual(controller.decisions[pid]["corrected"], "第一段改好了")
        win.goto_page(1)
        self.assertEqual(win.editors[pid].toPlainText(), "第一段改好了")
        self.assertIsNotNone(controller.decisions.get(pid))
        # 改回原样：撤掉「已修正」，不让旧修正文本留在导出里
        win.editors[pid].setPlainText(paras[0]["display"])
        self.assertTrue(win._commit_all_editors())
        self.assertNotIn(pid, controller.decisions)

    def test_edit_then_close_is_persisted_for_reopen(self):
        win, controller = self._make_window(COMMIT_SAMPLE, sub="close")
        paras = [e for e in controller.document.pages[1] if e["type"] == "paragraph"]
        pid = paras[0]["id"]
        win.editors[pid].setPlainText("关窗也要保住")
        self.assertTrue(win._has_unsaved_edits())
        win._on_close()
        self.assertTrue(win._destroyed)
        win2, controller2 = self._make_window(COMMIT_SAMPLE, sub="close")
        self.assertEqual(controller2.decisions[pid]["status"], "corrected")
        self.assertEqual(controller2.decisions[pid]["corrected"], "关窗也要保住")
        self.assertEqual(win2.editors[pid].toPlainText(), "关窗也要保住")

    def test_close_commit_failure_asks_confirm(self):
        win, controller = self._make_window(COMMIT_SAMPLE, sub="closefail")
        with mock.patch.object(win, "_commit_all_editors",
                               side_effect=RuntimeError("disk full")), \
                mock.patch("ui_qt.ocr_review.ModalDialog.confirm", return_value=False) as cf:
            win.close()
        self.assertTrue(cf.called)
        self.assertFalse(win._destroyed)
        with mock.patch.object(win, "_commit_all_editors",
                               side_effect=RuntimeError("disk full")), \
                mock.patch("ui_qt.ocr_review.ModalDialog.confirm", return_value=True):
            win.close()
        self.assertTrue(win._destroyed)

    def test_export_commits_pending_editor_before_writing(self):
        win, controller = self._make_window(COMMIT_SAMPLE, sub="expcommit")
        paras = [e for e in controller.document.pages[1] if e["type"] == "paragraph"]
        pid = paras[0]["id"]
        win.editors[pid].setPlainText("导出前未点保存")
        win.on_export()
        with open(os.path.join(win.outdir, "OCR校正稿.md"), encoding="utf-8") as handle:
            exported = handle.read()
        self.assertIn("导出前未点保存", exported)
        self.assertEqual(controller.decisions[pid]["status"], "corrected")
        self.assertIsNotNone(win.export_dialog)
        self._dialogs.append(win.export_dialog)

    # ------------------------------------------------------------ 7. 导出确认 / 结果窗
    def test_export_warns_pending_anomalies_and_cancel_jumps_to_first(self):
        sample = SAMPLE + "某某在某某有公司任职。\n"
        win, controller = self._make_window(sample, sub="expwarn")
        self.assertGreaterEqual(controller.stats()["pending_anomalies"], 1)
        out = win.outdir
        main_path = os.path.join(out, "OCR校正稿.md")
        # 第一步「继续导出」+ 第二步「取消导出」→ 取消并跳回第一项
        with mock.patch("ui_qt.ocr_review.ModalDialog.confirm",
                        side_effect=[False, False]) as cf:
            win.on_export()
        self.assertEqual(cf.call_count, 2)
        self.assertIn("待校阅", cf.call_args_list[0].args[1])
        self.assertIn("确认导出", cf.call_args_list[1].args[1])
        self.assertFalse(os.path.exists(main_path))
        self.assertIn("已取消导出", win.status_label.text())
        first = next(it for it in win.items if it["status"] == "pending")
        self.assertEqual(win.current_element, first["element_id"])
        # 第一步「先回去处理」→ 直接取消并跳回第一项
        with mock.patch("ui_qt.ocr_review.ModalDialog.confirm",
                        side_effect=[True]) as cf2:
            win.on_export()
        self.assertEqual(cf2.call_count, 1)
        self.assertIn("先去处理", win.status_label.text())
        self.assertFalse(os.path.exists(main_path))
        # 第一步「继续导出」+ 二次确认「仍然导出」→ 导出
        with mock.patch("ui_qt.ocr_review.ModalDialog.confirm",
                        side_effect=[False, True]):
            win.on_export()
        self.assertTrue(os.path.exists(main_path))
        self.assertIn("校正稿、校阅记录和报告已导出", win.status_label.text())
        self.assertIsNotNone(win.export_dialog)
        self._dialogs.append(win.export_dialog)
        self.assertEqual(win.export_path_entry.text(), main_path)
        with mock.patch("ui_qt.ocr_review.os.startfile") as startfile:
            win.open_export_dir()
        startfile.assert_called_once_with(out)

    def test_export_result_dialog_and_open_dir(self):
        win, controller = self._make_window(SAMPLE, sub="expdlg")
        path = os.path.join(win.outdir, "OCR校正稿.md")
        win._show_export_result(path)
        dlg = win.export_dialog
        self._dialogs.append(dlg)
        self.assertEqual(dlg.windowTitle(), "导出完成")
        self.assertEqual(win.export_path_entry.text(), path)
        self.assertIn("本次校阅：页 1", dlg.lines[0].text())
        self.assertIn("已处理 0 项", dlg.lines[1].text())
        with mock.patch("ui_qt.ocr_review.os.startfile") as startfile:
            win.open_export_dir()
        startfile.assert_called_once_with(win.outdir)
        # 再次导出结果会替换旧窗
        win._show_export_result(path)
        self.assertIsNot(win.export_dialog, dlg)
        self._dialogs.append(win.export_dialog)

    # ------------------------------------------------------------ 8. 随机抽查 / 报告
    def test_sample_mode_toggles_between_random_items_and_anomalies(self):
        win, controller = self._make_window(SAMPLE, sub="sample")
        ids = list(controller.document.element_map)[:2]
        with mock.patch("ui_qt.ocr_review.random.sample", return_value=ids) as rs:
            win.on_sample(2)
        rs.assert_called_once()
        self.assertEqual(win._sample_ids, ids)
        self.assertEqual(len(win.items), 2)
        self.assertIn("随机抽查（2 项）", win.list_title.text())
        self.assertEqual(win.sample_btn.text(), "退出抽查")
        self.assertIn("随机抽查 2 项", win.status_label.text())
        win.on_sample()
        self.assertIsNone(win._sample_ids)
        self.assertEqual(win.list_title.text(), "高置信异常与校阅记录")
        self.assertEqual(win.sample_btn.text(), "随机抽查")

    def test_spot_check_results_go_into_report(self):
        win, controller = self._make_window(SAMPLE, sub="spot")
        table = self._table(controller)
        cell = self._cell(table, "张三")
        para = next(e for e in controller.document.pages[1]
                    if e["type"] == "paragraph" and e["display"] == "正文第一段。")
        with mock.patch("ui_qt.ocr_review.random.sample",
                        return_value=[cell["id"], para["id"]]):
            win.on_sample(2)
        widget = win.tables[table["id"]]
        win._apply_cell_edit(cell["id"], widget, 1, 0, "李四")
        win.current_element = para["id"]
        win._hotkey_accept_current()
        sc = win._spot_check_summary()
        self.assertEqual(sc["samples"], 2)
        self.assertEqual(sc["reviewed"], 2)
        self.assertEqual(sc["corrected"], 1)
        self.assertEqual(sc["correct"], 1)
        self.assertEqual(sc["illegible"], 0)
        self.assertEqual(sc["error_rate"], 0.5)
        win.on_export()
        self._dialogs.append(win.export_dialog)
        import secure_store
        report = secure_store.read_json(os.path.join(win.outdir, "OCR校阅报告.json"))
        self.assertEqual(report["spot_check"]["error_rate"], 0.5)
        self.assertEqual(report["spot_check"]["corrected"], 1)
        self.assertEqual(report["spot_check"]["samples"], 2)
        from ocr_reader import ReadableDocument, ReadableReviewController
        controller2 = ReadableReviewController(
            ReadableDocument(SAMPLE), os.path.join(self.root, "r2.json"))
        controller2.spot_check = None
        controller2.export(os.path.join(self.root, "out2"))
        report2 = secure_store.read_json(os.path.join(self.root, "out2", "OCR校阅报告.json"))
        self.assertNotIn("spot_check", report2)

    # ------------------------------------------------------------ 9. 质量线索
    def test_quality_hints_sync_and_async_merge_into_list(self):
        win, controller = self._make_window(SAMPLE, sub="qh")
        table = self._table(controller)
        cell_100 = self._cell(table, "100元")
        lines = [
            {"text": "表格", "score": 0.95},
            {"text": "正文第一段。", "score": 0.99},
            {"text": "姓名", "score": 0.95},
            {"text": "金额", "score": 0.95},
            {"text": "张三", "score": 0.95},
            {"text": "100元", "score": 0.5},
        ]
        with mock.patch("ui_qt.ocr_review._ocr_page_lines_for_quality",
                        return_value=lines):
            hints = win.run_quality_check(1)
        self.assertEqual(set(hints), {cell_100["id"]})
        self.assertEqual(hints[cell_100["id"]]["flags"], ["low_ocr_score"])
        self.assertEqual(hints[cell_100["id"]]["level"], "low")
        self.assertEqual(win._quality_hints[1], hints)
        self.assertIn("质量线索（第 1 页）：高优先 0 项 · 低置信 1 项", win.status_label.text())
        self.assertIn("仅作优先查看提示，不自动改字", win.status_label.text())
        self.assertIn("本页质量线索：高 0 / 低 1", win.list_title.text())
        item = next(it for it in win.items if it["element_id"] == cell_100["id"])
        self.assertEqual(item["severity"], "low")
        self.assertEqual(item["rules"], ["quality"])
        row = win.items.index(item)
        excerpt = win.table.model().data(win.table.model().index(row, 2))
        self.assertTrue(excerpt.startswith("【低置信】 100元"))

        # 异步版：后台线程计算 → 队列 → 主线程轮询刷新；按钮期间禁用
        win2, controller2 = self._make_window(SAMPLE, sub="qh2")
        para = next(e for e in controller2.document.pages[1]
                    if e["type"] == "paragraph" and e["display"] == "正文第一段。")
        hints2 = {para["id"]: {
            "flags": ["dual_mismatch"], "level": "high", "score": 0.9, "similarity": 0.2,
            "reasons": ["独立 OCR 置信度较高但与校阅稿差异较大（相似度 0.20），建议对照原页"]}}
        with mock.patch.object(win2, "_quality_compute", return_value=hints2):
            win2.run_quality_check_async(1)
            self.assertFalse(win2.quality_btn.isEnabled())
            self.assertTrue(self._wait(
                lambda: win2.quality_btn.isEnabled() and win2._quality_hints.get(1) == hints2,
                win2))
        self.assertIn("高优先 1 项 · 低置信 0 项（双读不一致 1", win2.status_label.text())
        self.assertIn("本页质量线索：高 1 / 低 0", win2.list_title.text())
        item2 = next(it for it in win2.items if it["element_id"] == para["id"])
        self.assertEqual(item2["severity"], "high")
        row2 = win2.items.index(item2)
        excerpt2 = win2.table.model().data(win2.table.model().index(row2, 2))
        self.assertTrue(excerpt2.startswith("【双读不一致】 正文第一段。"))

    def test_quality_flag_text_and_failure_status(self):
        from ui_qt.ocr_review import OcrReviewWindow
        self.assertEqual(OcrReviewWindow._quality_flag_text({"flags": ["dual_mismatch"]}),
                         "【双读不一致】")
        self.assertEqual(OcrReviewWindow._quality_flag_text({"flags": ["low_ocr_score"]}),
                         "【低置信】")
        self.assertEqual(OcrReviewWindow._quality_flag_text({"flags": ["ocr_missing"]}),
                         "【OCR未对上】")
        self.assertEqual(OcrReviewWindow._quality_flag_text({}), "【低置信】")
        win, controller = self._make_window(SAMPLE, sub="qhfail")
        with mock.patch.object(win, "_quality_compute", side_effect=RuntimeError("boom")):
            self.assertIsNone(win.run_quality_check(1))
        self.assertIn("质量线索生成失败：boom", win.status_label.text())
        self.assertIsNone(win.run_quality_check(99))
        # 异步失败：按钮恢复、状态提示失败
        with mock.patch.object(win, "_quality_compute", side_effect=RuntimeError("模型不可用")):
            win.run_quality_check_async(1)
            self.assertTrue(self._wait(
                lambda: win.quality_btn.isEnabled()
                and "质量线索生成失败：模型不可用" in win.status_label.text(), win))

    # ------------------------------------------------------------ 10. 收藏页签 / 视图状态
    def test_bookmark_tabs_jump_and_persist(self):
        win, controller = self._make_window(TWO_PAGE_SAMPLE, sub="bm")
        self.assertEqual(win.current_page, 1)
        win.toggle_bookmark_page()
        self.assertEqual(win.bookmarks, [1])
        self.assertIn("已收藏", win.bookmark_btn.text())
        win.goto_page(2)
        self.assertEqual(win.current_page, 2)
        win.toggle_bookmark_page()
        self.assertEqual(win.bookmarks, [1, 2])
        win._goto_bookmark(1)
        self.assertEqual(win.current_page, 1)
        self.assertIn("已收藏", win.bookmark_btn.text())
        with open(os.path.join(self.root, "bm", "校阅收藏页签.json"), encoding="utf-8") as f:
            saved = json.load(f)
        self.assertEqual(saved["pages"], [1, 2])
        win._remove_bookmark(2)
        self.assertEqual(win.bookmarks, [1])
        win2, _c2 = self._make_window(TWO_PAGE_SAMPLE, sub="bm")
        self.assertEqual(win2.bookmarks, [1])
        # 哈希不一致的旧页签文件不采用
        with open(os.path.join(self.root, "bm", "校阅收藏页签.json"), "w",
                  encoding="utf-8") as f:
            json.dump({"version": 1, "source_sha256": "deadbeef", "pages": [2]}, f)
        win3, _c3 = self._make_window(TWO_PAGE_SAMPLE, sub="bm")
        self.assertEqual(win3.bookmarks, [])

    def test_view_state_restores_page_and_zoom(self):
        win, controller = self._make_window(TWO_PAGE_SAMPLE, sub="vs")
        win.goto_page(2)
        win.change_zoom(0.2)
        self.assertAlmostEqual(win.zoom, 1.0)
        with open(os.path.join(self.root, "vs", "校阅视图状态.json"), encoding="utf-8") as f:
            saved = json.load(f)
        self.assertEqual(saved["page"], 2)
        self.assertAlmostEqual(saved["zoom"], 1.0)
        self.assertEqual(saved["source_sha256"], controller.document.sha256)
        win2, _c2 = self._make_window(TWO_PAGE_SAMPLE, sub="vs")
        self.assertEqual(win2.current_page, 2)
        self.assertAlmostEqual(win2.zoom, 1.0)
        self.assertIn("已恢复上次位置：第 2 页 · 缩放 1.0", win2.status_label.text())
        # 越界页 / 缩放 / 哈希不符：忽略并回默认
        from ocr_reader import ReadableDocument
        sha = ReadableDocument(TWO_PAGE_SAMPLE).sha256
        os.makedirs(os.path.join(self.root, "vs2"), exist_ok=True)
        with open(os.path.join(self.root, "vs2", "校阅视图状态.json"), "w",
                  encoding="utf-8") as f:
            json.dump({"version": 1, "source_sha256": sha, "page": 99, "zoom": 9.9}, f)
        win3, _c3 = self._make_window(TWO_PAGE_SAMPLE, sub="vs2")
        self.assertEqual(win3.current_page, 1)
        self.assertAlmostEqual(win3.zoom, 0.8)
        self.assertIn("未找到该 PDF 的解析坐标", win3.status_label.text())

    # ------------------------------------------------------------ 11. 跳页
    def test_on_jump_validates_and_navigates(self):
        win, controller = self._make_window(TWO_PAGE_SAMPLE, sub="jump")
        win.page_input.setText("abc")
        with mock.patch("ui_qt.ocr_review.QtWidgets.QMessageBox.warning") as warn:
            win.on_jump()
        self.assertTrue(warn.called)
        self.assertEqual(warn.call_args[0][1], "页码错误")
        self.assertEqual(win.current_page, 1)
        win.page_input.setText("2")
        win.on_jump()
        self.assertEqual(win.current_page, 2)
        self.assertEqual(win.header_label.text(), "第 2 页 · 连续阅读与表格校阅")
        self.assertEqual(win.page_input.text(), "2")
        win.goto_page(99)
        self.assertEqual(win.current_page, 2)

    # ------------------------------------------------------------ 12. 坐标层高亮 / 降级
    def test_layout_highlights_selected_element_and_degrades(self):
        from ocr_layout import LayoutDocument, bbox_to_pixels
        layout = LayoutDocument.from_dict(sample_layout())
        win, controller = self._make_window(LAYOUT_SAMPLE_MD, layout=layout, sub="lay")
        self.assertIn("坐标层已载入：1 页 · 4 个元素可定位", win.status_label.text())
        self.assertEqual(len(win.matches), 4)
        win.goto_element("p0001-x0001")
        self.assertEqual(win.highlight_rect,
                         bbox_to_pixels((0.1, 0.1, 0.9, 0.2), *win.image_size, pad=3))
        # 表格容器 id 不是校阅元素：不能设成「当前项」（否则后续动作 KeyError）
        win._focus_element("p0001-t01")
        self.assertEqual(win.current_element, "p0001-x0001")
        win._focus_element("p0001-t01-r001-c001")
        self.assertEqual(win.current_element, "p0001-t01-r001-c001")
        self.assertEqual(win.highlight_rect,
                         bbox_to_pixels((0.1, 0.6, 0.9, 0.7), *win.image_size, pad=3))
        # 表格单元格映射到所在表格块
        self.assertEqual(win._bbox_for("p0001-t01-r001-c001"), (0.1, 0.6, 0.9, 0.7))
        win._focus_element("p0001-x0005")
        self.assertIsNone(win.highlight_rect)
        # 无坐标层时照常工作、不画框
        win2, _c2 = self._make_window(LAYOUT_SAMPLE_MD, sub="lay2")
        self.assertIn("未找到该 PDF 的解析坐标", win2.status_label.text())
        win2.goto_element("p0001-x0001")
        self.assertIsNone(win2.highlight_rect)
        self.assertEqual(win2.current_element, "p0001-x0001")

    # ------------------------------------------------------------ 13. CLI / 入口
    def test_build_controller_cli_and_entry_script(self):
        from ui_qt.ocr_review import build_controller, build_parser
        md = os.path.join(self.root, "稿.md")
        with open(md, "w", encoding="utf-8") as fh:
            fh.write(SAMPLE)
        pdf = os.path.join(self.root, "原.pdf")
        with open(pdf, "wb") as fh:
            fh.write(b"%PDF-1.4 fake")
        layout_json = os.path.join(self.root, "layout.json")
        with open(layout_json, "w", encoding="utf-8") as fh:
            json.dump(sample_layout(), fh)
        store = os.path.join(self.root, "store.json")
        out = os.path.join(self.root, "out")
        cache = os.path.join(self.root, "cache")
        args = build_parser().parse_args([
            "--md", md, "--pdf", pdf, "--store", store, "--outdir", out,
            "--cache-dir", cache, "--layout", layout_json])
        controller, renderer, layout = build_controller(args)
        self.assertEqual(len(controller.document.pages), 1)
        self.assertEqual(renderer.cache_dir, cache)
        self.assertIsNotNone(layout)
        self.assertEqual(len(layout.pages), 1)
        # 不传 --layout：按 PDF sha256 找不到解析结果 → None（不影响校阅）
        args2 = build_parser().parse_args([
            "--md", md, "--pdf", pdf, "--store", store, "--outdir", out,
            "--cache-dir", cache])
        controller2, _r2, layout2 = build_controller(args2)
        self.assertIsNone(layout2)
        self.assertEqual(len(controller2.document.pages), 1)
        # 启动脚本存在且入口参数与旧 Tk 版一致
        script = os.path.join(ROOT, "ocr_review_qt.py")
        self.assertTrue(os.path.isfile(script))
        with open(script, encoding="utf-8") as fh:
            src = fh.read()
        self.assertIn("ui_qt.ocr_review", src)


    # ------------------------------------------------------------ 14. 第二轮审查回归（P1-7）
    def test_clear_current_discards_edit_and_does_not_resurrect(self):
        """撤销当前项：段落改字（已保存/未保存）都要撤销，翻页或提交不能复活。"""
        win, controller = self._make_window(COMMIT_SAMPLE, sub="undo")
        eid = "p0001-x0001"
        win.goto_element(eid)
        win.editors[eid].setPlainText("改后的文字")
        win.save_page()
        self.assertEqual(controller.decisions[eid]["status"], "corrected")
        self.assertEqual(controller.decisions[eid]["corrected"], "改后的文字")
        win.current_element = eid
        win.clear_current()
        self.assertNotIn(eid, controller.decisions)
        self.assertEqual(win.editors[eid].toPlainText(),
                         controller.document.element_map[eid]["display"])
        # 再提交 / 翻页都不能把改字复活
        win._commit_all_editors()
        self.assertNotIn(eid, controller.decisions)
        win.goto_page(2)
        self.assertNotIn(eid, controller.decisions)
        # 未保存的编辑直接撤销也要丢弃
        win.goto_page(1)
        win.goto_element(eid)
        win.editors[eid].setPlainText("又一次改字")
        win.current_element = eid
        win.clear_current()
        self.assertNotIn(eid, controller.decisions)
        win.goto_page(2)
        self.assertNotIn(eid, controller.decisions)

    def test_table_click_focuses_cell_not_table_container(self):
        """单击表格 → 当前项是具体单元格；表容器 id 不再被当成当前项（P1-7-2）。"""
        win, controller = self._make_window(SAMPLE, sub="cellclick")
        table = self._table(controller)
        win.current_element = ""
        # 表容器 id 不是元素：拒绝设成当前项
        win._focus_element(table["id"])
        self.assertEqual(win.current_element, "")
        win.goto_element(next(e for e in controller.document.pages[1]
                              if e["type"] == "paragraph")["id"])
        prev = win.current_element
        win._focus_element(table["id"])
        self.assertEqual(win.current_element, prev)
        # 点表格第 2 行首列 → 单元格 id（不是表 id）
        win._focus_cell(table["id"], 1, 0)
        cell_id = win.current_element
        self.assertIn(cell_id, [c["id"] for c in table["cells"]])
        self.assertNotEqual(cell_id, table["id"])
        # 之后「无法辨认」/「接受当前项」不再 KeyError
        win.mark_illegible()
        self.assertEqual(controller.decisions[cell_id]["status"], "illegible")
        win.goto_element(cell_id)
        win._hotkey_accept_current()
        self.assertEqual(controller.decisions[cell_id]["status"], "illegible")

    def test_accept_page_keeps_illegible_sample_result(self):
        """抽查样本已标「无法辨认」后点「接受本页」，不能被洗成 correct（P1-7-3）。"""
        win, controller = self._make_window(SAMPLE, sub="spotil")
        table = self._table(controller)
        cell = self._cell(table, "张三")
        para = next(e for e in controller.document.pages[1]
                    if e["type"] == "paragraph" and e["display"] == "正文第一段。")
        with mock.patch("ui_qt.ocr_review.random.sample",
                        return_value=[cell["id"], para["id"]]):
            win.on_sample(2)
        win.current_element = para["id"]
        win.mark_illegible()
        self.assertEqual(controller.decisions[para["id"]]["status"], "illegible")
        win.goto_page(1)
        win.accept_page()
        self.assertEqual(controller.decisions[para["id"]]["status"], "illegible")
        sc = win._spot_check_summary()
        self.assertEqual(sc["illegible"], 1)
        self.assertEqual(sc["correct"], 1)
        self.assertEqual(sc["error_rate"], 0.0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
