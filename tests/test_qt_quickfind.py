# -*- coding: utf-8 -*-
"""Phase 5（三）：卷宗速查 Qt 版（ui_qt/quickfind.py + quickfind_qt.py）测试。

用合成文档 / fake_parser / 合成 3 页 PDF / 合成坐标层覆盖旧 Tk 版契约
（test_quickfind_ui.py 20 项、test_quickfind_v12.py UI 项、test_quickfind_b1.py 切库隔离）的核心行为：
空态与打开库入库、搜索/过滤/排序/分页、整行可点与键盘/复制/引用、原页定位框/翻页/清晰度档位、
独立对比窗（跟随/置顶/分栏/缩放/原页同步）、预览直接改校正稿并重建索引、带框截图、
页码范围/近似错字/F3、状态持久化与最近库、切库隔离与取消、拖放只入队、CLI 与入口脚本。
不依赖真实卷宗。
"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

try:
    import PySide6  # noqa: F401
    from PySide6 import QtCore, QtGui, QtWidgets
    HAS_QT = True
except Exception:
    HAS_QT = False

import activity_log
import quickfind as qf
import secure_store
from tests.qt_cleanup import snapshot_widgets, cleanup_new_widgets
from ocr_layout import LayoutDocument

class _FakeClipboard:
    """测试用内存剪贴板替身：记录 setText / setImage 的内容。"""

    def __init__(self):
        self.text_value = ""
        self.image = None

    def setText(self, text):
        self.text_value = text or ""

    def text(self):
        return self.text_value

    def setImage(self, image):
        self.image = image


DOC_A = """<!-- page 1 of 3 -->
# 讯问笔录（卷一）

问：你那天几点到的茶楼？
答：下午两点左右，张某某在三楼包厢里等我。

<!-- page 2 of 3 -->
## 第二节

茶楼位于街口，二楼是厨房，三楼有雅间。

## 走廊

张某某于当日下午在三楼走廊徘徊，随后进入包厢。

<!-- page 3 of 3 -->
| 时间 | 金额 | 备注 |
| --- | --- | --- |
| 2026-01-02 | 680元 | 三楼包厢消费 |
| 2026-01-03 | 320元 | 茶叶一盒 |
"""

DOC_B = """<!-- page 1 of 1 -->
# 流水摘录

## 记录一
张三 680元 转账给茶楼。

## 记录二
张三当日消费 680 元，没有其他记录。
"""

DOC_C = """<!-- page 1 of 2 -->
# 补充说明

## 经过
第一段文字讲的是茶楼的情况，内容较长一些以便合并测试。

第二段文字继续说明包厢的位置和走廊的方向。

<!-- page 2 of 2 -->
第三段文字提到木棍的来源与去向，供核对使用。
"""


def fake_parser(mapping):
    """替身「现场 OCR」：按 PDF 文件名写对应合成稿；支持进度回调。"""
    def parse(pdf, out_md, tier="basic", log=None, progress=None, cancel=None):
        stem = os.path.splitext(os.path.basename(pdf))[0]
        text = mapping.get(stem)
        if text is None:
            return False, "没有对应的合成稿"
        if progress:
            progress({"phase": "版面分析", "done": 1, "total": 3, "percent": 30,
                      "elapsed": 1.0, "sub_done": 0, "sub_total": 0})
        os.makedirs(os.path.dirname(out_md), exist_ok=True)
        with open(out_md, "w", encoding="utf-8") as handle:
            handle.write(text)
        if progress:
            progress({"phase": "生成 Markdown", "done": 3, "total": 3, "percent": 99,
                      "elapsed": 2.0, "sub_done": 0, "sub_total": 0})
        return True, "解析完成"
    return parse


def layout_a():
    """DOC_A 的合成坐标层（与合成 PDF 的页/块对应）。"""
    doc = {
        "extensions": {"mineru": {"tier": "basic"},
                       "docvortex_layout": {"version": 1, "pages": [
                           {"page_idx": i, "width_pt": 595, "height_pt": 842} for i in range(3)]}},
        "is_full_document": True,
        "pages": [
            {"page_idx": 0, "blocks": [
                {"type": "text", "bbox": [0.10, 0.20, 0.90, 0.34],
                 "content": [{"type": "text", "content":
                              "问：你那天几点到的茶楼？\n答：下午两点左右，张某某在三楼包厢里等我。"}]}]},
            {"page_idx": 1, "blocks": [
                {"type": "text", "bbox": [0.10, 0.25, 0.90, 0.32],
                 "content": [{"type": "text", "content": "茶楼位于街口，二楼是厨房，三楼有雅间。"}]},
                {"type": "text", "bbox": [0.10, 0.40, 0.90, 0.47],
                 "content": [{"type": "text", "content": "张某某于当日下午在三楼走廊徘徊，随后进入包厢。"}]}]},
            {"page_idx": 2, "blocks": [
                {"type": "table", "bbox": [0.08, 0.15, 0.92, 0.45],
                 "content": [{"type": "table_body", "content":
                              "<table><tr><td>时间</td><td>金额</td><td>备注</td></tr>"
                              "<tr><td>2026-01-02</td><td>680元</td><td>三楼包厢消费</td></tr>"
                              "<tr><td>2026-01-03</td><td>320元</td><td>茶叶一盒</td></tr></table>"}]}]},
        ],
    }
    return LayoutDocument.from_dict(doc)


@unittest.skipUnless(HAS_QT, "未安装 PySide6")
class QtQuickFindBase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from ui_qt import app as qt_app
        cls.app = qt_app.create_application([sys.argv[0]], enable_exception_hook=False)

    def setUp(self):
        self._qt_snapshot = snapshot_widgets()
        self._old_oplog_enabled = activity_log.ENABLED
        activity_log.ENABLED = False      # 合成测试不写真实操作记录
        self._old_home = os.environ.get("MINERU_HOME")
        self.tmp = tempfile.mkdtemp(prefix="qf_qt_")
        os.environ["MINERU_HOME"] = os.path.join(self.tmp, "home")
        os.makedirs(os.environ["MINERU_HOME"], exist_ok=True)
        # 系统剪贴板在自动化/沙箱环境里可能被外部占用（OpenClipboard 失败），
        # 测试用内存替身验证「写进剪贴板的内容与提示」这一层契约。
        self._fake_clip = _FakeClipboard()
        self._clip_patch = mock.patch("ui_qt.quickfind_window_reading._clipboard",
                                      return_value=self._fake_clip)
        self._clip_patch.start()
        self.root_dir = os.path.join(self.tmp, "案卷")
        os.makedirs(self.root_dir)
        self.state_path = os.path.join(self.tmp, "state.json")
        for name, data in (("卷一.pdf", b"%PDF-1.4 vol1\n"), ("流水.pdf", b"%PDF-1.4 vol2\n")):
            with open(os.path.join(self.root_dir, name), "wb") as handle:
                handle.write(data)
        self.parse_fn = fake_parser({"卷一": DOC_A, "流水": DOC_B})
        self._wins = []
        self._compares = []

    def tearDown(self):
        try:
            self._clip_patch.stop()
        except Exception:
            pass
        for cw in self._compares:
            try:
                cw._handle_close()
                cw.close()
            except Exception:
                pass
        for w in self._wins:
            try:
                w._allow_close = True
                w.close()
            except Exception:
                pass
        activity_log.ENABLED = self._old_oplog_enabled
        if self._old_home is None:
            os.environ.pop("MINERU_HOME", None)
        else:
            os.environ["MINERU_HOME"] = self._old_home
        shutil.rmtree(self.tmp, ignore_errors=True)
        cleanup_new_widgets(self._qt_snapshot)

    def make_window(self, **kw):
        from ui_qt.quickfind import QuickFindWindow
        kw.setdefault("state_path", self.state_path)
        kw.setdefault("parse_fn", self.parse_fn)
        win = QuickFindWindow(**kw)
        self._wins.append(win)
        return win

    def boot(self):
        win = self.make_window(root_dir=self.root_dir)
        win.wait_jobs()
        self.assertEqual(len(win.docs), 2, "两份合成 PDF 应已入库")
        return win

    def open_compare(self, win):
        from ui_qt.quickfind import CompareWindow
        with mock.patch.object(CompareWindow, "show"):
            cw = win.open_compare()
        self._compares.append(cw)
        return cw

    @staticmethod
    def _select_chars(edit: QtWidgets.QTextEdit, start: int, end: int) -> str:
        cursor = edit.textCursor()
        cursor.setPosition(start)
        cursor.setPosition(end, QtGui.QTextCursor.KeepAnchor)
        edit.setTextCursor(cursor)
        return cursor.selectedText()

    @staticmethod
    def _key_event(key, modifiers=QtCore.Qt.NoModifier):
        return QtGui.QKeyEvent(QtCore.QEvent.KeyPress, key, modifiers)


class UiFlowTests(QtQuickFindBase):
    def test_empty_state_then_open_ingest_search(self):
        win = self.make_window()
        self.assertIsNone(win.lib)
        self.assertIs(win.stack.currentWidget(), win.empty_frame)
        self.assertEqual(win.lib_label.text(), "未打开卷宗")
        self.assertEqual(win.run_search("茶楼"), [])

        self.assertTrue(win.open_library(self.root_dir, scan=True))
        self.assertEqual(len(win.jobs), 2)
        win.wait_jobs()
        self.assertEqual([j["state"] for j in win.jobs], ["完成", "完成"])
        self.assertEqual(len(win.docs), 2)
        self.assertIn("2 卷", win.lib_label.text())
        self.assertFalse(win._jobs_visible, "全部成功后进度卡应收起")
        self.assertIs(win.stack.currentWidget(), win.main_frame)
        self.assertTrue(os.path.isfile(os.path.join(self.root_dir, "速查", "索引.sqlite")))

        hits = win.run_search("三楼包厢")
        self.assertEqual(len(hits), 2)
        self.assertEqual(win.current_index, 0)
        self.assertIn("《卷一》 · 第 1 页", win.where_label.text())
        self.assertEqual(win.source_chip.text(), "基于现场 OCR")
        body = win.reading.toPlainText()
        self.assertIn("命中块 · 问答 · 第 1 页", body)
        self.assertIn("三楼包厢", body)
        self.assertIn("三楼包厢", win.reading_matches, "查询词应有高亮")
        self.assertTrue(win.reading.isReadOnly())
        self.assertEqual(win.page_title.text(), "原页 · 第 1 页")
        self.assertEqual(win.page_pos.text(), "第 1 / 3 页")
        self.assertIn("命中 2 条", win.meta_label.text())
        self.assertIn("全部词", win.meta_label.text())
        # 假 PDF 渲染不了 → caption 如实说明，不崩
        self.assertTrue(win.page_caption.text())

    def test_filters_sort_and_empty_result(self):
        win = self.boot()
        self.assertGreaterEqual(len(win.run_search("茶楼")), 2)
        self.assertEqual([win.doc_combo.itemText(i) for i in range(win.doc_combo.count())],
                         ["全部卷", "卷一", "流水"])
        # 卷过滤
        win.doc_combo.setCurrentText("流水")
        win._on_filter_change()
        doc_b_id = next(d["doc_id"] for d in win.docs if d["title"] == "流水")
        self.assertTrue(win.hits)
        self.assertTrue(all(h.doc_id == doc_b_id for h in win.hits))
        # 类型过滤（表格行）
        win.doc_combo.setCurrentText("全部卷")
        win.kind_combo.setCurrentText("表格行")
        win.run_search("包厢")
        self.assertEqual([h.kind for h in win.hits], ["table_row"])
        self.assertEqual(win._result_widgets[0]["page_label"].text(), "P3")
        # 排序：按页码
        win.kind_combo.setCurrentText("全部类型")
        win.sort_combo.setCurrentText("按页码")
        win.run_search("茶楼")
        keys = [(h.rel_path, h.page, h.seq) for h in win.hits]
        self.assertEqual(keys, sorted(keys))
        # 未命中
        win.sort_combo.setCurrentText("按相关")
        self.assertEqual(win.run_search("龘靐齉爩"), [])
        self.assertIn("未命中", win.meta_label.text())
        self.assertIn("未找到", win.status_label.text())
        self.assertIn("没有找到", win.results_empty_label.text())
        self.assertEqual(win._result_widgets, [])
        self.assertIsNone(win.current_hit)
        # 空查询：清空结果
        win.query_input.setText("   ")
        self.assertEqual(win.run_search(), [])
        self.assertEqual(win._result_widgets, [])

    def test_keyboard_selection_and_copy(self):
        win = self.boot()
        win.run_search("茶楼")
        self.assertGreaterEqual(len(win.hits), 2)
        self.assertEqual(win.current_index, 0)
        win._move_selection(1)
        self.assertEqual(win.current_index, 1)
        self.assertIn("第 2/%d 条" % len(win.hits), win.status_label.text())
        for _ in range(len(win.hits) + 1):  # 到底不再越界
            win._move_selection(1)
        self.assertEqual(win.current_index, len(win.hits) - 1)
        win._on_result_click(0)
        self.assertEqual(win.current_index, 0)
        hit = win.current_hit

        # 选中任意文字 → 复制选区（Ctrl+C / 右键菜单走同一入口）
        selected = self._select_chars(win.reading, 0, 5)
        self.assertTrue(selected)
        win.copy_selection()
        self.assertEqual(self._fake_clip.text_value, selected)
        self.assertIn("已复制选中", win.status_label.text())

        # 复制这句话 / 复制引用
        win.copy_this_sentence()
        self.assertEqual(self._fake_clip.text_value, hit.text)
        self.assertIn("已复制这句话", win.status_label.text())
        win.copy_citation()
        self.assertEqual(self._fake_clip.text_value, "《%s》第 %d 页" % (hit.doc_name, hit.page))
        self.assertIn("已复制引用", win.status_label.text())

    def test_compare_window_follow_pin_and_topmost(self):
        win = self.boot()
        win.run_search("茶楼")
        self.assertGreaterEqual(len(win.hits), 2)
        cw = self.open_compare(win)
        self.assertIsNotNone(cw)
        self.assertTrue(win.compare_alive())
        self.assertEqual(cw.hit.chunk_id, win.hits[0].chunk_id)
        self.assertIn("《卷一》", cw.title_label.text())
        self.assertIn("第 1 页", cw.title_label.text())
        self.assertIn("茶楼", cw.query_label.text())
        self.assertIn("茶楼", cw.text.toPlainText())
        self.assertTrue(cw.text.isReadOnly())

        # 跟随主窗：主窗换一条 → 对比窗同步
        win.select_hit(1)
        self.assertEqual(cw.hit.chunk_id, win.hits[1].chunk_id)
        # 取消跟随 → 固定
        cw.follow_cb.setChecked(False)
        cw._on_follow_change()
        win.select_hit(0)
        self.assertEqual(cw.hit.chunk_id, win.hits[1].chunk_id)
        pinned = win.hits[1]
        cw.copy_citation()
        self.assertEqual(self._fake_clip.text_value,
                         "《%s》第 %d 页" % (pinned.doc_name, pinned.page))
        cw.copy_this_sentence()
        self.assertEqual(self._fake_clip.text_value, pinned.text)
        # 对比窗左栏选区复制
        cw_sel = self._select_chars(cw.text, 0, 4)
        win.copy_selection(cw.text)
        self.assertEqual(self._fake_clip.text_value, cw_sel)

        # 置顶开关
        cw.topmost_cb.setChecked(False)
        cw.apply_topmost()
        self.assertFalse(win.state["compare_topmost"])

        # 单实例：再按 Ctrl+P 不重开，回到跟随并刷新到当前结果
        cw.follow_cb.setChecked(True)
        cw._on_follow_change()
        again = self.open_compare(win)
        self.assertIs(again, cw)
        self.assertEqual(again.hit.chunk_id, win.hits[0].chunk_id)

        # 关闭对比窗不影响主窗
        cw.close()
        self.assertFalse(win.compare_alive())
        self.assertIsNone(win.compare)
        self.assertIn("《卷一》", win.where_label.text())
        st = secure_store.read_json(self.state_path)
        self.assertEqual(st["recent_roots"][0], os.path.abspath(self.root_dir))
        self.assertEqual(st["compare_follow"], True)

    def test_compare_window_default_right_pdf_larger_and_split_adjustable(self):
        win = self.boot()
        win.run_search("茶楼")
        cw = self.open_compare(win)
        self.assertIsNotNone(cw)
        from ui_qt import quickfind as ui
        # 默认左 45% / 右 55%：右侧原页比左侧文字稍大
        self.assertAlmostEqual(cw._split_ratio, ui.DEFAULT_COMPARE_SPLIT, places=3)
        self.assertLess(cw._split_ratio, 0.5)
        self.assertEqual(cw.splitter.count(), 2)
        # 比例可调、带上下限、并写入状态持久化
        self.assertAlmostEqual(cw.set_split_ratio(0.62), 0.62, places=3)
        self.assertAlmostEqual(win.state["compare_split"], 0.62, places=3)
        self.assertAlmostEqual(cw.set_split_ratio(0.99), ui.MAX_SPLIT_RATIO, places=3)
        self.assertAlmostEqual(cw.set_split_ratio(0.01), ui.MIN_SPLIT_RATIO, places=3)
        cw.set_split_ratio(0.6)
        cw.close()
        cw2 = self.open_compare(win)
        self.assertAlmostEqual(cw2._split_ratio, 0.6, places=3)
        cw2.close()

    def test_select_hit_shows_loading_prompt_before_heavy_page_view(self):
        win = self.boot()
        win.run_search("茶楼")
        original = win.page_view_data
        seen = {}

        def probe(hit, query, page):
            seen["status"] = win.status_label.text()
            seen["mode"] = win.page_view.mode
            seen["label"] = win.page_view._label.text()
            return original(hit, query, page)

        win.page_view_data = probe
        win.select_hit(1)
        self.assertIn("正在载入原页，请稍候", seen.get("status", ""))
        self.assertEqual(seen.get("mode"), "loading")
        self.assertIn("正在载入原页", seen.get("label", ""))
        self.assertNotIn("正在载入原页", win.status_label.text())

    def test_click_any_snippet_text_selects_row_not_only_highlighted_word(self):
        win = self.boot()
        win.run_search("茶楼")
        self.assertGreaterEqual(len(win.hits), 2)
        item = win._result_widgets[0]
        self.assertTrue(item["match_labels"], "一条结果里应有高亮命中词")
        self.assertTrue(item["plain_labels"], "一条结果里应有普通片段标签")
        # 普通片段与高亮词都不吃鼠标事件 → 点整行任意位置都落到 ResultItem 上
        for lb in item["snippet_labels"]:
            self.assertTrue(lb.testAttribute(QtCore.Qt.WA_TransparentForMouseEvents))
        win.select_hit(1)
        self.assertEqual(win.current_index, 1)

        class _Click:
            def button(self):
                return QtCore.Qt.LeftButton

            def accept(self):
                pass

        item["frame"].mousePressEvent(_Click())
        self.assertEqual(win.current_index, 0)
        self.assertIs(item["frame"], win._result_item_for(0)["frame"])
        self.assertIn("第 1/%d 条" % len(win.hits), win.status_label.text())

    def test_ingest_failure_card_and_clear(self):
        win = self.make_window(root_dir=self.root_dir,
                               parse_fn=lambda *a, **k: (False, "引擎启动失败"))
        win.wait_jobs()
        self.assertEqual([j["state"] for j in win.jobs], ["失败", "失败"])
        self.assertTrue(win._jobs_visible)
        self.assertIn("入库结束", win.status_label.text())
        self.assertIn("失败 2 卷", win.status_label.text())
        self.assertEqual(win.docs, [])
        win.clear_failed_jobs()
        self.assertEqual(win.jobs, [])
        self.assertFalse(win._jobs_visible)

    def test_second_ingest_skips_and_switch_library_for_other_dir(self):
        win = self.boot()
        called = []

        def boom(*a, **k):
            called.append(a)
            return False, "不应再调解析"

        win.parse_fn = boom
        win.enqueue_ingest([os.path.join(self.root_dir, "卷一.pdf")])
        win.wait_jobs()
        self.assertEqual(called, [])
        self.assertEqual(win.jobs[-1]["state"], "完成")
        self.assertIn("已入库", win.jobs[-1]["text"])

        # 别的文件夹里的 PDF → 切到它的文件夹另开库
        other = os.path.join(self.tmp, "第二案卷")
        os.makedirs(other)
        pdf2 = os.path.join(other, "补充.pdf")
        with open(pdf2, "wb") as handle:
            handle.write(b"%PDF-1.4 other\n")
        win.parse_fn = fake_parser({"补充": DOC_C})
        win._open_pdfs([pdf2], ask=False)
        self.assertEqual(win.lib["root"], os.path.abspath(other))
        win.wait_jobs()
        self.assertEqual(len(win.docs), 1)
        self.assertEqual(win.docs[0]["title"], "补充")
        self.assertIn("1 卷", win.lib_label.text())

    def test_drop_callback_only_queues(self):
        win = self.make_window()
        win._on_drop_files([os.path.join(self.root_dir, "卷一.pdf")])
        self.assertIsNone(win.lib, "拖放回调里不能直接开库")
        self.assertEqual(win.jobs, [])
        win._drain_queue()  # 主线程处理队列
        self.assertIsNotNone(win.lib)
        self.assertEqual(win.lib["root"], os.path.abspath(self.root_dir))
        win.wait_jobs()
        self.assertEqual(len(win.docs), 1)
        # 已有库时再拖入同目录第二份
        win._on_drop_files([os.path.join(self.root_dir, "流水.pdf")])
        win._drain_queue()
        win.wait_jobs()
        self.assertEqual(len(win.docs), 2)

    def test_open_pdf_reader_startfile_and_fallback(self):
        win = self.boot()
        win.run_search("三楼包厢")
        hit = win.current_hit
        with mock.patch("ui_qt.quickfind.os.startfile") as sf:
            win.open_pdf_reader(hit, 1)
        self.assertEqual(len(sf.call_args_list), 1)
        self.assertTrue(sf.call_args.args[0].endswith("卷一.pdf#page=1"))
        self.assertIn("已在系统 PDF 阅读器打开", win.status_label.text())

        calls = []

        def fake_start(path):
            calls.append(path)
            if "#page=" in path:
                raise OSError("该阅读器不支持 #page")

        with mock.patch("ui_qt.quickfind.os.startfile", side_effect=fake_start):
            win.open_pdf_reader(hit, 2)
        self.assertEqual(len(calls), 2)
        self.assertFalse("#page=" in calls[1])
        self.assertTrue(calls[1].endswith("卷一.pdf"))

    def test_state_persist_recent_roots_and_restore(self):
        win = self.boot()
        win.close()
        self.assertTrue(win._destroyed)
        st = secure_store.read_json(self.state_path)
        self.assertEqual(st["recent_roots"][0], os.path.abspath(self.root_dir))
        self.assertTrue(st["geometry"].startswith("1360x860"))  # 隐藏窗口仍保留默认尺寸

        # 新窗口：最近库回填 + 点最近库直接秒开（不解析，走已有索引）
        win2 = self.make_window(
            parse_fn=lambda *a, **k: (_ for _ in ()).throw(AssertionError("不应解析")))
        self.assertEqual(win2.root_combo.currentText(), "案卷")
        self.assertEqual([win2.root_combo.itemText(i) for i in range(win2.root_combo.count())],
                         ["案卷"])
        win2._on_pick_recent()
        self.assertEqual(win2.lib["root"], os.path.abspath(self.root_dir))
        self.assertEqual(len(win2.docs), 2)
        self.assertEqual([win2.doc_combo.itemText(i) for i in range(win2.doc_combo.count())],
                         ["全部卷", "卷一", "流水"])

    def test_results_paginate_and_keep_selection_context(self):
        win = self.boot()
        hits = [SimpleNamespace(chunk_id="c%02d" % i, doc_id="d", seq=i, kind="para",
                                page=i + 1, page_end=i + 1, section="", text="茶楼 第%d条 茶楼" % i,
                                doc_title="卷一", rel_path="卷一.pdf", doc_name="卷一")
                for i in range(45)]
        res = SimpleNamespace(hits=hits, total=45, mode="and", elapsed_ms=1.2)
        win.current_query = "茶楼"
        win.hits = hits
        win._render_results(res)
        self.assertEqual(len(win._result_widgets), 20)
        self.assertEqual(win._result_page_start, 0)
        self.assertTrue(win._pager_visible)
        self.assertIn("第 1/3 页", win.pager_label.text())
        self.assertIn("1–20", win.pager_label.text())
        self.assertIs(win._result_item_for(0), win._result_widgets[0])
        self.assertIsNone(win._result_item_for(20))
        # 翻页：只重建 20 条 → 第 2 页覆盖第 20-39 条
        picked = []
        win.select_hit = lambda idx, **kw: picked.append(idx)
        win._turn_page(1)
        self.assertEqual(win._result_page, 1)
        self.assertEqual(win._result_page_start, 20)
        self.assertEqual(len(win._result_widgets), 20)
        self.assertEqual(picked, [20])
        self.assertIn("第 2/3 页", win.pager_label.text())
        win._turn_page(1)
        self.assertEqual(win._result_page, 2)
        self.assertEqual(len(win._result_widgets), 5)
        self.assertIn("第 3/3 页", win.pager_label.text())
        self.assertEqual(picked[-1], 40)
        # 40 条以后越界不再翻页
        win._turn_page(1)
        self.assertEqual(win._result_page, 2)

    def test_hotkeys_registered(self):
        win = self.make_window()
        for key in ("Ctrl+P", "Ctrl+O", "Ctrl+Shift+C", "F5", "F3", "Shift+F3", "Ctrl+S", "Esc"):
            self.assertIn(key, win._shortcuts)

    def test_build_parser_defaults_and_entry_script(self):
        from ui_qt import quickfind as ui
        args = ui.build_parser().parse_args(
            ["--dir", "D:/案卷", "--pdf", "a.pdf", "--pdf", "b.pdf", "--state", "s.json"])
        self.assertEqual(args.dir, "D:/案卷")
        self.assertEqual(args.pdf, ["a.pdf", "b.pdf"])
        self.assertEqual(args.state, "s.json")
        args0 = ui.build_parser().parse_args([])
        self.assertEqual((args0.dir, args0.pdf, args0.state), ("", [], ""))
        self.assertEqual(ui._default_state_path(),
                         os.path.join(os.environ["MINERU_HOME"], "quickfind_state.json"))
        self.assertAlmostEqual(ui.DEFAULT_COMPARE_SPLIT, 0.45)
        self.assertEqual((ui.MIN_SPLIT_RATIO, ui.MAX_SPLIT_RATIO), (0.28, 0.72))
        self.assertEqual(ui.ZOOM_BUCKETS, (0.75, 1.0, 1.25, 1.5, 1.75, 2.0, 2.5, 3.0))
        self.assertEqual((ui.MIN_ZOOM, ui.MAX_ZOOM), (0.75, 3.0))
        script = os.path.join(ROOT, "quickfind_qt.py")
        self.assertTrue(os.path.isfile(script))
        with open(script, encoding="utf-8") as fh:
            src = fh.read()
        self.assertIn("ui_qt.quickfind", src)

    def test_constructor_root_dir_opens_and_ingests(self):
        win = self.make_window(root_dir=self.root_dir)
        win.wait_jobs()
        self.assertEqual(len(win.docs), 2)
        self.assertIs(win.stack.currentWidget(), win.main_frame)


class UiLayoutTests(QtQuickFindBase):
    """带合成坐标层 + 3 页合成 PDF：框选 / 翻页 / 缩放 / 对比窗原页 / 校正稿 / 截图。"""

    def setUp(self):
        super().setUp()
        try:
            import pypdfium2  # noqa: F401
        except Exception:
            self.skipTest("缺 pypdfium2，跳过原页与框选测试")

    def _boot_with_layout(self):
        pdf = os.path.join(self.root_dir, "卷一.pdf")
        img = Image.new("RGB", (600, 800), "white")
        img.save(pdf, "PDF", save_all=True, append_images=[img, img])  # 3 页
        os.remove(os.path.join(self.root_dir, "流水.pdf"))
        win = self.make_window(root_dir=self.root_dir)
        win.wait_jobs()
        self.assertEqual(len(win.docs), 1)
        win._layouts[win.docs[0]["doc_id"]] = layout_a()
        win.page_view.set_forced_size(300, 400)
        return win

    def test_boxes_flip_zoom_and_table(self):
        win = self._boot_with_layout()
        win.run_search("三楼包厢")
        hit = win.current_hit
        self.assertEqual((hit.kind, hit.page), ("qa", 1))
        self.assertEqual(len(win.boxes), 1)
        self.assertEqual(win.boxes[0]["bbox"], [0.10, 0.20, 0.90, 0.34])
        self.assertIsNotNone(win.page_view._photo)
        self.assertEqual(win.page_view.mode, "image")
        self.assertIn("琥珀框", win.page_caption.text())
        self.assertIn("命中词所在块", win.page_caption.text())

        # 翻到第 2 页：不在命中块范围 → 不画框；但有页图
        win.flip_page(1)
        self.assertEqual(win.current_page, 2)
        self.assertEqual(win.boxes, [])
        self.assertIsNotNone(win.page_view._photo)
        self.assertIn("不是这条命中的位置", win.page_caption.text())
        # 翻回第 1 页：框回来
        win.flip_page(-1)
        self.assertEqual(win.current_page, 1)
        self.assertEqual(len(win.boxes), 1)

        # 清晰度档位（1.4 / 2.0 / 2.8）
        win.zoom_in()
        self.assertEqual(win.render_scale, 2.8)
        win.zoom_in()
        self.assertEqual(win.render_scale, 2.8)
        win.zoom_out()
        win.zoom_out()
        self.assertEqual(win.render_scale, 1.4)
        win.zoom_fit()
        self.assertEqual(win.render_scale, 2.0)

        # 表格行 → 框整表（第 3 页）
        win.run_search("茶叶一盒")
        hit = win.current_hit
        self.assertEqual((hit.kind, hit.page), ("table_row", 3))
        self.assertEqual(len(win.boxes), 1)
        self.assertEqual(win.boxes[0]["bbox"], [0.08, 0.15, 0.92, 0.45])
        self.assertEqual(win.boxes[0]["why"], "table")
        self.assertIn("整表", win.page_caption.text())
        self.assertIn("第 3 / 3 页", win.page_pos.text())
        self.assertIsNotNone(win.page_view._photo)

    def test_mapped_select_hit_does_not_loop_page_reloads(self):
        """窗口映射后选中结果只应载入一次，不能被尺寸/布局变化触发重绘循环。"""
        win = self._boot_with_layout()
        win.page_view.clear_forced_size()
        win.setAttribute(QtCore.Qt.WA_DontShowOnScreen, True)
        win.show()
        win.run_search("三楼包厢")
        end = time.time() + 0.3
        while time.time() < end:
            QtWidgets.QApplication.processEvents()
            time.sleep(0.02)
        calls = {"n": 0}
        orig = win._show_page

        def counted(page):
            calls["n"] += 1
            return orig(page)

        win._show_page = counted
        win.select_hit(1)
        end = time.time() + 0.6
        while time.time() < end:
            QtWidgets.QApplication.processEvents()
            time.sleep(0.02)
        self.assertLessEqual(calls["n"], 2, "选中结果后原页反复重绘：%d 次" % calls["n"])
        self.assertEqual(win.current_page, win.hits[1].page)

    def test_compare_window_page_and_follow_sync(self):
        win = self._boot_with_layout()
        win.run_search("三楼包厢")
        cw = self.open_compare(win)
        cw.page_view.set_forced_size(300, 400)
        cw.show_hit(win.current_hit, win.current_query, win.current_blocks)
        self.assertIsNotNone(cw._photo)
        self.assertIn("第 1 页", cw.page_title_label.text())
        self.assertIn("琥珀框", cw.caption_label.text())
        # 对比窗自己翻页
        cw.flip_page(1)
        self.assertEqual(cw.page, 2)
        self.assertIsNotNone(cw._photo)
        self.assertIn("不是这条命中的位置", cw.caption_label.text())
        for _ in range(5):
            cw.flip_page(1)
        self.assertEqual(cw.page, 3)  # 不越界
        # 主窗换结果 → 对比窗（跟随）回到新命中的页
        win.run_search("茶叶一盒")
        self.assertEqual(cw.hit.kind, "table_row")
        self.assertEqual(cw.page, 3)
        self.assertIn("第 3 页", cw.page_title_label.text())

    def test_compare_window_zoom_scales_text_and_page_and_persists(self):
        win = self._boot_with_layout()
        win.run_search("三楼包厢")
        cw = self.open_compare(win)
        cw.page_view.set_forced_size(300, 400)
        cw.show_hit(win.current_hit, win.current_query, win.current_blocks)
        # 离屏映射，让分栏/原页视口尺寸与滚动条范围真实生效
        cw.setAttribute(QtCore.Qt.WA_DontShowOnScreen, True)
        cw.show()
        QtWidgets.QApplication.processEvents()
        self.assertAlmostEqual(cw._zoom, 1.0, places=3)
        self.assertEqual(cw.zoom_label.text(), "100%")
        base_px = cw._text_zoom_px
        self.assertEqual(cw.page_view.image_size, (300, 400))

        # 放大：左侧文字字号同步变大，右侧原页超出适应尺寸（出现滚动区域）
        self.assertAlmostEqual(cw.zoom_in(), 1.25, places=3)
        self.assertEqual(cw.zoom_label.text(), "125%")
        self.assertEqual(win.state["compare_zoom"], 1.25)
        self.assertNotEqual(cw._text_zoom_px, base_px)
        self.assertGreater(cw.page_view.image_size[0], 300)
        self.assertGreater(cw.page_view.image_size[1], 400)
        self.assertGreater(cw.page_view.verticalScrollBar().maximum(), 0)

        # Ctrl+滚轮也能缩放（对比窗内任意位置：左文字区 / 原页区）
        ev = QtGui.QWheelEvent(QtCore.QPointF(10, 10), QtCore.QPointF(10, 10),
                               QtCore.QPoint(0, 0), QtCore.QPoint(0, 120),
                               QtCore.Qt.NoButton, QtCore.Qt.ControlModifier,
                               QtCore.Qt.NoScrollPhase, False)
        QtWidgets.QApplication.sendEvent(cw.text.viewport(), ev)
        self.assertAlmostEqual(cw._zoom, 1.5, places=3)
        self.assertEqual(cw.zoom_label.text(), "150%")
        ev2 = QtGui.QWheelEvent(QtCore.QPointF(10, 10), QtCore.QPointF(10, 10),
                                QtCore.QPoint(0, 0), QtCore.QPoint(0, 120),
                                QtCore.Qt.NoButton, QtCore.Qt.ControlModifier,
                                QtCore.Qt.NoScrollPhase, False)
        QtWidgets.QApplication.sendEvent(cw.page_view.viewport(), ev2)
        self.assertAlmostEqual(cw._zoom, 1.75, places=3)

        # 普通滚轮在原页上：滚动画布而不是丢失
        bar = cw.page_view.verticalScrollBar()
        bar.setValue(0)
        self.assertGreater(bar.maximum(), 0)
        plain = QtGui.QWheelEvent(QtCore.QPointF(10, 10), QtCore.QPointF(10, 10),
                                  QtCore.QPoint(0, 0), QtCore.QPoint(0, -120),
                                  QtCore.Qt.NoButton, QtCore.Qt.NoModifier,
                                  QtCore.Qt.NoScrollPhase, False)
        QtWidgets.QApplication.sendEvent(cw.page_view.viewport(), plain)
        self.assertGreater(bar.value(), 0)

        # 上下限、适应还原、持久化后重开恢复
        self.assertAlmostEqual(cw.set_zoom(99), 3.0, places=3)
        self.assertAlmostEqual(cw.set_zoom(0.1), 0.75, places=3)
        self.assertAlmostEqual(cw.zoom_fit(), 1.0, places=3)
        self.assertEqual(cw.zoom_label.text(), "100%")
        self.assertEqual(cw.page_view.image_size, (300, 400))
        cw.set_zoom(1.75)
        cw.close()
        cw2 = self.open_compare(win)
        self.assertAlmostEqual(cw2._zoom, 1.75, places=3)
        self.assertEqual(cw2.zoom_label.text(), "175%")
        cw2.close()
        self.assertFalse(win.compare_alive())

    def test_edit_reading_saves_correction_and_reindexes(self):
        win = self._boot_with_layout()
        win.run_search("三楼包厢")
        self.assertIsNotNone(win.current_hit)
        doc0 = win.docs[0]
        src_md = doc0["md_path"]
        self.assertTrue(os.path.isfile(src_md))
        with open(src_md, encoding="utf-8") as handle:
            original_md = handle.read()
        self.assertIn("下午两点左右", original_md)

        win.begin_edit_reading()
        self.assertTrue(win._edit_mode)
        self.assertEqual(win.edit_btn.text(), "保存到校正稿")
        self.assertFalse(win.reading.isReadOnly())
        self.assertFalse(win.cancel_edit_btn.isHidden())
        # 在预览里删掉一行错误内容
        text = win.reading.toPlainText()
        self.assertIn("答：下午两点左右", text)
        win.reading.setPlainText(text.replace("答：下午两点左右，张某某在三楼包厢里等我。", ""))
        win.save_reading_edits()

        self.assertFalse(win._edit_mode)
        self.assertEqual(win.edit_btn.text(), "编辑校正稿")
        self.assertTrue(win.reading.isReadOnly())
        # 原稿不被改，改动写到 校阅/<名>/导出/OCR校正稿.md
        with open(src_md, encoding="utf-8") as handle:
            self.assertIn("下午两点左右", handle.read())
        doc = win.docs[0]
        self.assertEqual(doc["md_source"], "corrected")
        self.assertEqual(
            doc["md_path"],
            os.path.join(self.root_dir, "校阅", "卷一", "导出", "OCR校正稿.md"))
        with open(doc["md_path"], encoding="utf-8") as handle:
            fixed = handle.read()
        self.assertNotIn("下午两点左右", fixed)
        self.assertIn("你那天几点到的茶楼", fixed)
        self.assertIn("茶楼位于街口", fixed)
        # 本卷索引已重建：被删掉的错误行不再出现在任何检索块里
        rows = win.con.execute("SELECT text FROM chunks WHERE doc_id = ?",
                               (doc["doc_id"],)).fetchall()
        self.assertFalse(any("下午两点左右" in (r["text"] or "") for r in rows))
        self.assertTrue(any("茶楼位于街口" in (r["text"] or "") for r in rows))
        self.assertIn("已保存到校正稿并重建索引", win.status_label.text())

    def test_edit_reading_cancel_restores_preview_without_writing(self):
        win = self._boot_with_layout()
        win.run_search("三楼包厢")
        doc0 = win.docs[0]
        src_md = doc0["md_path"]
        with open(src_md, encoding="utf-8") as handle:
            before = handle.read()
        win.begin_edit_reading()
        self.assertTrue(win._edit_mode)
        win.reading.setPlainText("")
        win.cancel_edit_reading()
        self.assertFalse(win._edit_mode)
        self.assertIn("茶楼", win.reading.toPlainText())
        self.assertFalse(os.path.exists(os.path.join(
            self.root_dir, "校阅", "卷一", "导出", "OCR校正稿.md")))
        with open(src_md, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), before)

    def test_edit_mode_guards_leave_and_close(self):
        win = self._boot_with_layout()
        win.run_search("三楼包厢")
        self.assertGreaterEqual(len(win.hits), 1)
        win.begin_edit_reading()
        # 切换命中 / 重新搜索 / 关窗都要先确认；选「继续编辑」则不离开
        with mock.patch("ui_qt.widgets.ModalDialog.confirm", return_value=False) as cf:
            win.run_search("茶叶一盒")
            self.assertTrue(cf.called)
            self.assertTrue(win._edit_mode)
            self.assertEqual(win.current_query, "三楼包厢")
            win.close()
            self.assertFalse(win._destroyed)
        with mock.patch("ui_qt.widgets.ModalDialog.confirm", return_value=True):
            win.close()
        self.assertTrue(win._destroyed)

    def test_copy_hit_image_success_and_failure_status(self):
        win = self._boot_with_layout()
        win.run_search("三楼包厢")
        with mock.patch.object(win, "page_image") as pi, \
                mock.patch("ui_qt.quickfind_window_reading.copy_image_to_clipboard",
                           return_value=(True, "")) as clip:
            pi.return_value = Image.new("RGB", (200, 100), (255, 255, 255))
            win.boxes = [{"bbox": [0.2, 0.2, 0.6, 0.6]}]
            win.copy_hit_image()
            self.assertTrue(clip.called)
            img = clip.call_args[0][0]
            self.assertEqual(img.size, (80 + 36, 40 + 36))
            self.assertIn("已复制带框截图", win.status_label.text())
        with mock.patch.object(win, "page_image") as pi, \
                mock.patch("ui_qt.quickfind_window_reading.copy_image_to_clipboard",
                           return_value=(False, "OpenClipboard 失败")):
            pi.return_value = Image.new("RGB", (100, 80), (255, 255, 255))
            win.copy_hit_image()
            self.assertIn("复制图片失败", win.status_label.text())


class QuickFindV12UiTests(QtQuickFindBase):
    def test_page_range_syntax_filters_ui_results(self):
        win = self.boot()
        hits = win.run_search("茶楼 p:2")
        self.assertTrue(hits)
        self.assertTrue(all(h.page == 2 for h in hits))
        self.assertIn("p:2", win.meta_label.text())
        self.assertEqual(win.current_query, "茶楼")
        # 页码不对 → 0 命中；只有范围没关键词 → 提示
        self.assertEqual(win.run_search("茶楼 p:3"), [])
        self.assertEqual(win.run_search("p:2"), [])
        self.assertIn("页码范围要配合关键词", win.status_label.text())

    def test_near_hit_suggestion_and_adopt(self):
        win = self.boot()
        # 末字认错："下午两点左石" 会走部分匹配（mode=or），同时给出近似写法「下午两点左」
        win.run_search("下午两点左石")
        self.assertIsNotNone(win.near_suggest)
        probe, nhits = win.near_suggest
        self.assertEqual(probe, "下午两点左")
        self.assertTrue(nhits)
        self.assertIn("近似「下午两点左」", win.meta_label.text())
        self.assertIsNotNone(win._near_banner_label)
        self.assertIn("稿里可能是「下午两点左」", win._near_banner_label.text())
        win._adopt_near(probe)
        self.assertEqual(win.query_input.text(), probe)
        self.assertTrue(win.hits)
        self.assertTrue(any("下午两点左右" in h.text for h in win.hits))

    def test_f3_find_next_cycles(self):
        win = self.boot()
        hits = win.run_search("张某某")
        self.assertGreaterEqual(len(hits), 2)
        self.assertEqual(win.current_index, 0)
        win.find_next(1)
        self.assertEqual(win.current_index, 1)
        win.find_next(1)
        self.assertEqual(win.current_index, 0)   # 循环
        win.find_next(-1)
        self.assertEqual(win.current_index, len(hits) - 1)

    def test_helper_pure_functions_and_crop(self):
        from ui_qt import quickfind as ui
        segs = ui.snippet_segments("问：你那天几点到的茶楼？答：下午两点左右，张某某在三楼包厢里等我。", "三楼包厢")
        joined = "".join(s for s, _ in segs)
        self.assertIn("三楼包厢", joined)
        self.assertIn("…", joined)  # 超长片段截断
        self.assertTrue(any(s == "三楼包厢" and m for s, m in segs))
        segs2 = ui.snippet_segments("张三当日消费 680 元，没有其他记录。" * 3, "不存在的词")
        self.assertTrue(segs2 and not any(m for _, m in segs2))
        self.assertTrue(segs2[0][0].endswith("…"))
        # 进度文案
        self.assertIn("37/218", ui.fmt_progress({"phase": "版面分析", "done": 37, "total": 218, "elapsed": 26}))
        self.assertIn("文字识别 12/40", ui.fmt_progress(
            {"phase": "文字识别", "sub_done": 12, "sub_total": 40, "elapsed": 5, "total": 10, "done": 3}))
        self.assertEqual(ui.fmt_progress(None), "解析中…")
        self.assertIn("读取缓存稿", ui.fmt_progress({"phase": "读取缓存稿"}))
        self.assertIn("建立索引", ui.fmt_progress({"phase": "建立索引"}))
        # 引用
        hit = qf.Hit(chunk_id="c1", doc_id="d1", seq=1, kind="qa", page=12, page_end=12,
                     section="", doc_title="讯问笔录（卷一）", text="x", context="",
                     char_start=0, char_end=1)
        self.assertEqual(ui.citation_text(hit), "《讯问笔录（卷一）》第 12 页")
        self.assertEqual(ui.citation_text(hit, {"title": "校正卷名"}), "《校正卷名》第 12 页")
        # 带框截图：尺寸 / 框线颜色 / 无框整页 / 超大图缩到 max_side 内
        img = Image.new("RGB", (200, 100), (255, 255, 255))
        boxes = [{"bbox": [0.2, 0.2, 0.6, 0.6]}]
        crop = ui.make_hit_crop(img, boxes, pad=10, width=3)
        self.assertEqual(crop.size, (80 + 20, 40 + 20))
        self.assertEqual(crop.getpixel((10, 10)), (245, 158, 11))
        self.assertEqual(ui.make_hit_crop(img, []).size, (200, 100))
        big = Image.new("RGB", (400, 200), (255, 255, 255))
        self.assertLessEqual(max(ui.make_hit_crop(big, [], max_side=100).size), 100)


class SwitchLibraryTests(QtQuickFindBase):
    def setUp(self):
        super().setUp()
        self.root_a = os.path.join(self.tmp, "卷A")
        self.root_b = os.path.join(self.tmp, "卷B")
        os.makedirs(self.root_a)
        os.makedirs(self.root_b)
        with open(os.path.join(self.root_a, "a.pdf"), "wb") as handle:
            handle.write(b"%PDF-1.4 a\n")
        with open(os.path.join(self.root_b, "b.pdf"), "wb") as handle:
            handle.write(b"%PDF-1.4 b\n")

    def test_switch_library_cancels_old_worker_and_binds_library_snapshot(self):
        import threading
        calls = []

        def blocking_ingest(pdf_path, root_dir=None, **kw):
            calls.append({"pdf": pdf_path, "root": root_dir,
                          "db": kw.get("db_path"), "cancel": kw.get("cancel")})
            ev = kw.get("cancel")
            if ev is not None:
                ev.wait(2.0)
            time.sleep(0.05)
            return {"status": "failed", "error": "已取消"}

        win = self.make_window(parse_fn=lambda *a, **k: (False, "stub"))
        with mock.patch.object(qf, "ingest_pdf", side_effect=blocking_ingest):
            self.assertTrue(win.open_library(self.root_a, scan=True))
            deadline = time.time() + 3
            while time.time() < deadline and not calls:
                time.sleep(0.02)
            self.assertTrue(calls, "旧库入库任务应已启动")
            old_job = win.jobs[0]
            self.assertEqual(old_job["lib"]["root"], os.path.abspath(self.root_a))
            self.assertTrue(str(old_job["lib"]["index_path"]).startswith(
                os.path.abspath(self.root_a)))
            # 切库：取消旧任务 + 限时等待 worker + 清空任务列表
            self.assertTrue(win.open_library(self.root_b, scan=False, auto_enqueue=False))
            self.assertEqual(win.lib["root"], os.path.abspath(self.root_b))
            self.assertEqual(win.jobs, [])
            self.assertEqual(calls[0]["root"], os.path.abspath(self.root_a))
            self.assertTrue(str(calls[0]["db"]).startswith(os.path.abspath(self.root_a)))
            self.assertIsInstance(calls[0]["cancel"], threading.Event)
            self.assertTrue(calls[0]["cancel"].is_set())
            self.assertFalse(any(os.path.normcase(c["root"]) ==
                                 os.path.normcase(os.path.abspath(self.root_b))
                                 for c in calls), "旧库任务不得写进新库")
            self.assertFalse(os.path.exists(
                os.path.join(self.root_b, "速查", "索引.sqlite")),
                "旧库任务不得在新库目录建索引")
            self.assertFalse(os.path.exists(
                os.path.join(self.root_b, "速查", "文本")),
                "旧库任务不得在新库目录写文本稿")


class Review2QuickFindTests(QtQuickFindBase):
    """第二轮审查 P1-8：编辑中切库丢稿；同名卷串卷。"""

    def test_switch_library_while_editing_asks_before_discard(self):
        root_a = os.path.join(self.tmp, "卷A")
        root_b = os.path.join(self.tmp, "卷B")
        os.makedirs(root_a)
        os.makedirs(root_b)
        with open(os.path.join(root_a, "a.pdf"), "wb") as handle:
            handle.write(b"%PDF-1.4 a\n")
        with open(os.path.join(root_b, "b.pdf"), "wb") as handle:
            handle.write(b"%PDF-1.4 b\n")
        win = self.make_window(parse_fn=fake_parser({"a": DOC_B, "b": DOC_B}))
        self.assertTrue(win.open_library(root_a, scan=True))
        win.wait_jobs()
        self.assertTrue(win.run_search("张三"))
        win.begin_edit_reading()
        self.assertTrue(win._edit_mode)
        with mock.patch("ui_qt.widgets.ModalDialog.confirm", return_value=False) as cf:
            self.assertFalse(win.open_library(root_b, scan=False, auto_enqueue=False))
            self.assertTrue(cf.called)
            self.assertTrue(win._edit_mode)
            self.assertEqual(win.lib["root"], os.path.abspath(root_a))
        with mock.patch("ui_qt.widgets.ModalDialog.confirm", return_value=True) as cf2:
            self.assertTrue(win.open_library(root_b, scan=False, auto_enqueue=False))
            self.assertTrue(cf2.called)
        self.assertFalse(win._edit_mode)
        self.assertEqual(win.lib["root"], os.path.abspath(root_b))

    def test_duplicate_doc_names_are_tracked_by_doc_id(self):
        root = os.path.join(self.tmp, "重名卷")
        for sub, marker in (("卷一", b"%PDF-1.4 one\n"), ("卷二", b"%PDF-1.4 two\n")):
            folder = os.path.join(root, sub)
            os.makedirs(folder)
            with open(os.path.join(folder, "讯问笔录.pdf"), "wb") as handle:
                handle.write(marker)
        win = self.make_window(parse_fn=fake_parser({"讯问笔录": DOC_B}))
        self.assertTrue(win.open_library(root, scan=True))
        win.wait_jobs()
        self.assertEqual(len(win.docs), 2)
        names = [win.doc_combo.itemText(i) for i in range(win.doc_combo.count())]
        self.assertEqual(names[0], "全部卷")
        # 同名卷显示相对路径区分，且各自绑定 doc_id
        self.assertEqual(len(set(names[1:])), 2)
        ids = [win.doc_combo.itemData(i) for i in range(1, 3)]
        self.assertEqual(len(set(ids)), 2)
        win.doc_combo.setCurrentIndex(2)
        hits = win.run_search("张三")
        self.assertTrue(hits)
        self.assertTrue(all(h.doc_id == ids[1] for h in hits))
        self.assertIn("卷二", names[2])


    def test_refresh_rebuilds_index_and_unblocks_save_after_corrected_export(self):
        """维护者反馈：编辑校正稿保存被拦→叫刷新→刷新又×（且不重建）→死循环。

        刷新现在按磁盘现状重建索引（含改用校阅台导出的校正稿）；重建后重新
        进入编辑即可正常保存。
        """
        root = os.path.join(self.tmp, "卷宗R")
        os.makedirs(root)
        with open(os.path.join(root, "卷一.pdf"), "wb") as handle:
            handle.write(b"%PDF-1.4 r1\n")
        win = self.make_window(parse_fn=fake_parser({"卷一": DOC_B}))
        self.assertTrue(win.open_library(root, scan=True))
        win.wait_jobs()
        self.assertEqual(win.docs[0]["md_source"], "ocr")
        self.assertTrue(win.run_search("张三"))
        win.begin_edit_reading()
        self.assertTrue(win._edit_mode)
        # 校阅台在速查入库之后导出了校正稿：索引仍是旧稿
        cpath = os.path.join(root, "校阅", "卷一", "导出", "OCR校正稿.md")
        os.makedirs(os.path.dirname(cpath), exist_ok=True)
        with open(cpath, "w", encoding="utf-8") as handle:
            handle.write(DOC_B.replace("张三", "李四"))
        win.reading.setPlainText(win.reading.toPlainText().replace("张三", "张叁"))
        with mock.patch.object(win, "_warn") as warn:
            win.save_reading_edits()
        self.assertTrue(warn.called)
        self.assertIn("已有校正稿", warn.call_args[0][1])
        # 刷新时正在编辑：先确认（取消则保持编辑、什么都不动）
        with mock.patch("ui_qt.widgets.ModalDialog.confirm", return_value=False) as cf:
            win.on_refresh()
        self.assertTrue(cf.called)
        self.assertTrue(win._edit_mode)
        self.assertEqual(win.docs[0]["md_source"], "ocr")
        # 确认放弃 → 刷新按磁盘现状重建索引：切到校正稿
        with mock.patch("ui_qt.widgets.ModalDialog.confirm", return_value=True):
            win.on_refresh()
        self.assertFalse(win._edit_mode)
        doc = win._doc_by_id(win.docs[0]["doc_id"])
        self.assertEqual(doc["md_source"], "corrected")
        self.assertIn("OCR校正稿", doc.get("md_path") or "")
        self.assertIn("已按磁盘现状重建", win.status_label.text())
        # 重建后可搜到校正稿里的「李四」，再编辑保存成功
        self.assertTrue(win.run_search("李四"))
        win.begin_edit_reading()
        self.assertTrue(win._edit_mode)
        text = win.reading.toPlainText()
        self.assertIn("李四", text)
        win.reading.setPlainText(text.replace("李四", "王五"))
        with mock.patch.object(win, "_warn") as warn2, mock.patch.object(win, "_error") as err2:
            win.save_reading_edits()
        self.assertFalse(warn2.called, warn2.call_args)
        self.assertFalse(err2.called, err2.call_args)
        self.assertFalse(win._edit_mode)
        self.assertIn("已保存到校正稿并重建索引", win.status_label.text())
        with open(cpath, encoding="utf-8") as handle:
            self.assertIn("王五", handle.read())

    def test_main_columns_default_half_half_and_draggable(self):
        """维护者 2026-12-30：摘录（纯文字）与原页默认 1:1，三栏之间可拖、比例持久化。"""
        win = self.boot()
        win.resize(1600, 900)
        win.show()
        QtWidgets.QApplication.processEvents()
        win._apply_main_split()
        QtWidgets.QApplication.processEvents()
        sizes = win.main_splitter.sizes()
        self.assertEqual(len(sizes), 3, sizes)
        self.assertTrue(all(s > 150 for s in sizes), sizes)
        self.assertLessEqual(abs(sizes[1] - sizes[2]),
                             max(24, int(win.width() * 0.03)), sizes)
        # 三栏都挂在可拖分栏里（检索栏/摘录/原页），不是写死宽度拼的
        self.assertIsNotNone(win.main_splitter.handle(1))
        self.assertIsNotNone(win.main_splitter.handle(2))
        # 拖动（这里直接 setSizes 后走 splitterMoved 槽）：比例写回状态。
        # 按实际分栏宽度算目标尺寸并尊重三栏最小宽度（CI 的 1024 宽屏幕下
        # 原来写死 0.55/0.25 会把原页压到 280 下限以下，比例被 QSplitter 改动）。
        w = win.main_splitter.width()
        left = max(220, int(w * 0.20))
        mid = max(320, int(w * 0.55))
        right = w - left - mid
        if right < 280:
            right = 280
            mid = max(320, w - left - right)
        win.main_splitter.setSizes([left, mid, right])
        win._on_main_splitter_moved()
        actual = win.main_splitter.sizes()
        ms = win.state.get("main_split") or []
        self.assertEqual(len(ms), 3)
        self.assertAlmostEqual(sum(ms), 1.0, delta=0.03)
        for i in range(3):
            self.assertAlmostEqual(ms[i], actual[i] / float(w), delta=0.03)
        # 新窗口用同一状态文件 → 恢复自定义比例（要打开卷宗露出主框架才排宽度）
        saved = list(win.state["main_split"])
        win._allow_close = True
        win.close()
        win2 = self.boot()
        win2.resize(1600, 900)
        win2.show()
        QtWidgets.QApplication.processEvents()
        win2._apply_main_split()
        QtWidgets.QApplication.processEvents()
        self.assertEqual(win2.state.get("main_split"), saved)
        sizes2 = win2.main_splitter.sizes()
        self.assertAlmostEqual(sizes2[1] / float(sum(sizes2)), saved[1], delta=0.03)
        # 极端比例会被夹回下限（不会把某栏拖没）
        clamped = win2.set_main_split([0.02, 0.96, 0.02], save=False)
        self.assertGreaterEqual(clamped[0], 0.119)
        self.assertGreaterEqual(clamped[2], 0.219)

    def test_refresh_without_stale_docs_does_not_rewrite_index(self):
        win = self.boot()
        with mock.patch.object(qf, "index_document") as idx:
            win.on_refresh()
        self.assertFalse(idx.called, "无需重建时刷新不应重写索引")
        self.assertIn("刷新完成", win.status_label.text())


class PolishUiTests(QtQuickFindBase):
    """第二轮审查 P2 补丁：进度卡泄漏 / 放大拖拽平移 / 分页文案 / 代际 / 锁 / 缓存 / 查询范围。"""

    def test_page_view_drag_pan_works_via_viewport(self):
        from ui_qt.quickfind import PageView
        view = PageView()
        view.setAttribute(QtCore.Qt.WA_DontShowOnScreen, True)
        view.set_forced_size(160, 120)
        view.resize(200, 160)
        view.show()
        QtWidgets.QApplication.processEvents()
        view.show_image(Image.new("RGB", (400, 300), (255, 255, 255)), [], zoom=2.0)
        QtWidgets.QApplication.processEvents()
        # label 透明不吃鼠标事件 → 过滤器必须装在 viewport 上
        self.assertTrue(view._label.testAttribute(QtCore.Qt.WA_TransparentForMouseEvents))
        hbar, vbar = view.horizontalScrollBar(), view.verticalScrollBar()
        self.assertGreater(hbar.maximum() + vbar.maximum(), 0)
        hbar.setValue(max(hbar.minimum(), hbar.maximum() // 2))
        vbar.setValue(max(vbar.minimum(), vbar.maximum() // 2))
        start_h, start_v = hbar.value(), vbar.value()
        vp = view.viewport()

        def send(kind, x, y, button, buttons):
            ev = QtGui.QMouseEvent(kind, QtCore.QPointF(x, y), QtCore.QPointF(x, y),
                                   button, buttons, QtCore.Qt.NoModifier)
            QtWidgets.QApplication.sendEvent(vp, ev)

        send(QtCore.QEvent.MouseButtonPress, 100, 70, QtCore.Qt.LeftButton, QtCore.Qt.LeftButton)
        self.assertTrue(view._panning, "按下应进入拖拽平移")
        send(QtCore.QEvent.MouseMove, 80, 55, QtCore.Qt.NoButton, QtCore.Qt.LeftButton)
        self.assertNotEqual((hbar.value(), vbar.value()), (start_h, start_v),
                            "拖拽应滚动原页")
        send(QtCore.QEvent.MouseButtonRelease, 80, 55, QtCore.Qt.LeftButton, QtCore.Qt.NoButton)
        self.assertFalse(view._panning)
        # 适应窗口（zoom=1）不进入拖拽
        view.set_zoom(1.0)
        QtWidgets.QApplication.processEvents()
        send(QtCore.QEvent.MouseButtonPress, 50, 40, QtCore.Qt.LeftButton, QtCore.Qt.LeftButton)
        self.assertFalse(view._panning)
        view.close()

    def test_progress_card_rebuild_does_not_leak_widgets(self):
        import threading
        win = self.boot()
        win.jobs = [{"id": 99, "path": "x.pdf", "name": "测试.pdf", "state": "解析中",
                     "text": "解析中 · 30%", "pct": 30.0, "result": None,
                     "lib": {"root": win.lib["root"], "index_path": win.lib["index_path"]},
                     "cancel": threading.Event()}]
        win._refresh_jobs_ui()
        QtWidgets.QApplication.processEvents()
        base_widgets = len(win.job_card.findChildren(QtWidgets.QWidget))
        base_buttons = len(win.job_card.findChildren(QtWidgets.QPushButton))
        self.assertEqual(base_buttons, 1)
        for _ in range(3):
            win._refresh_jobs_ui()
            QtWidgets.QApplication.processEvents()
        self.assertEqual(len(win.job_card.findChildren(QtWidgets.QWidget)), base_widgets,
                         "重复刷新进度卡不应叠加控件")
        self.assertEqual(len(win.job_card.findChildren(QtWidgets.QPushButton)), 1,
                         "「取消当前解析」按钮只能有一个")

    def test_pager_and_meta_report_truncated_total(self):
        win = self.boot()
        hits = [SimpleNamespace(chunk_id="c%02d" % i, doc_id="d", seq=i, kind="para",
                                page=i + 1, page_end=i + 1, section="", text="茶楼 第%d条" % i,
                                doc_title="卷一", rel_path="卷一.pdf", doc_name="卷一",
                                context="", score=1.0, meta={}, matched="fts")
                for i in range(50)]
        res = SimpleNamespace(hits=hits, total=63, mode="and", elapsed_ms=1.2)
        win.current_query = "茶楼"
        win.hits = hits
        win._render_results(res)
        self.assertIn("显示前 50 / 共 63 条", win.pager_label.text())
        self.assertIn("第 1/3 页", win.pager_label.text())
        with mock.patch.object(qf, "search", return_value=res):
            win.run_search("茶楼", auto_select=False)
        self.assertIn("命中 63 条", win.meta_label.text())
        self.assertIn("仅显示前 50 条", win.meta_label.text())

    def test_stale_worker_events_are_dropped_by_lib_gen(self):
        import threading
        win = self.boot()
        win._lib_gen += 5
        old_gen = win._lib_gen - 1
        win.jobs = [{"id": 7, "path": "x.pdf", "name": "x.pdf", "state": "解析中",
                     "text": "", "pct": 0.0, "result": None, "lib": {},
                     "cancel": threading.Event()}]
        with mock.patch.object(win, "_reload_docs") as reload:
            win._ui_q.put(("job", 7, "解析中", old_gen))
            win._ui_q.put(("progress", 7, {"percent": 80}, old_gen))
            win._ui_q.put(("job_done", 7, {"status": "failed", "error": "旧库"}, old_gen))
            win._ui_q.put(("worker_done", {"ok": 0, "failed": 1}, old_gen))
            win._drain_queue()
            self.assertFalse(reload.called, "旧库 worker 事件不得影响当前库")
            self.assertEqual(win.jobs[0]["state"], "解析中")
            # 当前代际的事件照常处理
            win._ui_q.put(("job_done", 7, {"status": "failed", "error": "当前库"}, win._lib_gen))
            win._drain_queue()
            self.assertTrue(reload.called)
            self.assertEqual(win.jobs[0]["state"], "失败")
        win.jobs = []

    def test_switch_library_does_not_block_ui_thread(self):
        root_a = os.path.join(self.tmp, "卷A")
        root_b = os.path.join(self.tmp, "卷B")
        os.makedirs(root_a)
        os.makedirs(root_b)
        with open(os.path.join(root_a, "a.pdf"), "wb") as handle:
            handle.write(b"%PDF-1.4 slow\n")
        started = []

        def slow_ingest(pdf_path, root_dir=None, **kw):
            started.append(pdf_path)
            time.sleep(0.5)          # 模拟正在跑 OCR（不理会 cancel）
            return {"status": "failed", "error": "已取消"}

        win = self.make_window(parse_fn=lambda *a, **k: (False, "stub"))
        with mock.patch.object(qf, "ingest_pdf", side_effect=slow_ingest):
            self.assertTrue(win.open_library(root_a, scan=True))
            deadline = time.time() + 3
            while time.time() < deadline and not started:
                time.sleep(0.02)
            self.assertTrue(started)
            t0 = time.time()
            self.assertTrue(win.open_library(root_b, scan=False, auto_enqueue=False))
            elapsed = time.time() - t0
            self.assertLess(elapsed, 0.3, "切库不应在界面线程等 worker 退出（实测 %.2fs）" % elapsed)
            self.assertEqual(win.jobs, [])
            # 旧 worker 结束后仍不得在新库落索引/文本稿
            deadline = time.time() + 3
            while time.time() < deadline and any(w.is_alive() for w in win._retired_workers):
                time.sleep(0.02)
            self.assertFalse(os.path.exists(
                os.path.join(root_b, "速查", "索引.sqlite")))
            self.assertFalse(os.path.exists(os.path.join(root_b, "速查", "文本")))

    def test_layout_lookup_does_not_cache_missing(self):
        win = self.boot()
        win._layouts.clear()
        with mock.patch.object(LayoutDocument, "load_for_pdf",
                               side_effect=[None, None, "LAY"]) as load, \
                mock.patch.object(win, "_pdf_path", return_value="x.pdf"):
            self.assertIsNone(win._layout_for("d1"))
            self.assertIsNone(win._layout_for("d1"))
            self.assertEqual(load.call_count, 2)
            self.assertEqual(win._layout_for("d1"), "LAY")
            self.assertEqual(win._layout_for("d1"), "LAY")
            self.assertEqual(load.call_count, 3)

    def test_save_reading_keeps_page_range_query(self):
        win = self.boot()
        hits = win.run_search("茶楼 p:1-1")
        self.assertTrue(hits)
        self.assertTrue(all(h.page == 1 for h in hits))
        win.begin_edit_reading()
        self.assertTrue(win._edit_mode)
        text = win.reading.toPlainText()
        self.assertIn("下午两点左右", text)
        win.reading.setPlainText(text.replace("下午两点左右", "下午三点左右"))
        win.save_reading_edits()
        self.assertFalse(win._edit_mode)
        self.assertIn("p:1-1", win.query_input.text(), "保存后重搜应保留页码范围")
        self.assertTrue(win.hits)
        self.assertTrue(all(h.page == 1 for h in win.hits))


class IngestUiStormTests(QtQuickFindBase):
    """添加文件夹入库时进度卡的刷新风暴（2026-12-31 维护者反馈的卡死 + 小窗弹跳）。

    根因：进度卡每次刷新都拆掉旧控件重建；同一轮事件里连刷两次时，旧控件刚
    add 进布局、Qt 还没来得及显示（WA_WState_Hidden 未置位），直接 setParent(None)
    会变成「没被显式隐藏」的顶层窗口 → 一串标题为「卷见」的小窗反复弹跳，
    同时界面线程被大量原生窗口拖死。修法：_clear_layout 先 hide 再摘父 +
    一轮事件只重建一次进度卡。
    """

    @staticmethod
    def _job(jid, state="解析中", text="解析中 · 文字识别 1/4 · 1s", pct=25.0, lib=None):
        import threading
        return {"id": jid, "path": "x%d.pdf" % jid, "name": "测试%02d.pdf" % jid,
                "state": state, "text": text, "pct": pct, "result": None,
                "lib": lib or {}, "cancel": threading.Event()}

    def test_refresh_jobs_ui_twice_in_same_turn_leaves_no_stray_windows(self):
        win = self.boot()
        win.show()
        QtWidgets.QApplication.processEvents()
        win.jobs = [self._job(1, lib={"root": win.lib["root"],
                                      "index_path": win.lib["index_path"]})]
        win._refresh_jobs_ui()
        win._refresh_jobs_ui()          # 同一轮事件里连刷两次：不跑事件循环
        QtWidgets.QApplication.processEvents()
        strays = [w for w in QtWidgets.QApplication.topLevelWidgets()
                  if w is not win and w.isVisible()]
        self.assertEqual(
            strays, [], "进度卡刷新不得留下顶层小窗：%r"
            % ([(type(w).__name__, w.windowTitle()) for w in strays],))

    def test_drain_queue_coalesces_refresh_and_reload_per_turn(self):
        win = self.boot()
        gen = win._lib_gen
        win.jobs = [self._job(5, state="排队", text="排队中", pct=0.0)]
        win._ui_q.put(("job", 5, "解析中", gen))
        for k in range(1, 5):
            win._ui_q.put(("progress", 5, {
                "phase": "文字识别", "done": k, "total": 4, "percent": k * 25,
                "sub_done": k, "sub_total": 4, "elapsed": float(k)}, gen))
        win._ui_q.put(("job_done", 5, {"status": "ready", "chunks": 3, "pages": 1,
                                       "source": "ocr"}, gen))
        win._ui_q.put(("worker_done", {"ok": 1, "failed": 0, "chunks": 3, "pages": 1,
                                       "elapsed": 1.0}, gen))
        with mock.patch.object(win, "_refresh_jobs_ui") as refresh, \
                mock.patch.object(win, "_reload_docs") as reload_docs:
            win._drain_queue()
        self.assertEqual(refresh.call_count, 1, "同一轮事件只重建一次进度卡")
        self.assertEqual(reload_docs.call_count, 1, "同一轮事件只重读一次卷列表")
        self.assertEqual(win.jobs[0]["state"], "完成")
        self.assertIn("3 块", win.jobs[0]["text"])

    def test_unchanged_progress_snapshot_does_not_rebuild_card(self):
        win = self.boot()
        gen = win._lib_gen
        info = {"phase": "文字识别", "done": 0, "total": 0, "percent": 25,
                "sub_done": 1, "sub_total": 4, "elapsed": 1.0}
        win.jobs = [self._job(6, text="解析中 · 文字识别 1/4 · 1s", pct=25.0)]
        win._ui_q.put(("progress", 6, info, gen))
        win._ui_q.put(("progress", 6, dict(info), gen))
        with mock.patch.object(win, "_refresh_jobs_ui") as refresh:
            win._drain_queue()
        self.assertEqual(refresh.call_count, 0, "文案/百分比没变就不该重建进度卡")
        # 百分比真的变了 → 照常刷新
        win._ui_q.put(("progress", 6, dict(info, percent=50, sub_done=2), gen))
        with mock.patch.object(win, "_refresh_jobs_ui") as refresh:
            win._drain_queue()
        self.assertEqual(refresh.call_count, 1)
        self.assertIn("2/4", win.jobs[0]["text"])

    def test_refresh_recent_while_empty_frame_hidden_leaves_no_stray_windows(self):
        win = self.boot()
        win.show()
        QtWidgets.QApplication.processEvents()
        self.assertIs(win.stack.currentWidget(), win.main_frame)
        win.state["recent_roots"] = [self.root_dir]
        win._refresh_recent()           # 空态没在显示：旧「最近打开的卷宗」行不可见
        win._refresh_recent()
        QtWidgets.QApplication.processEvents()
        strays = [w for w in QtWidgets.QApplication.topLevelWidgets()
                  if w is not win and w.isVisible()]
        self.assertEqual(
            strays, [], "最近卷宗行重建不得留下顶层小窗：%r"
            % ([(type(w).__name__, w.windowTitle()) for w in strays],))


class QuickFindCliEntryTests(unittest.TestCase):
    """CLI 入口 run_app / main：参数落到窗口构造参数，exec 返回码原样返回。"""

    def test_run_app_builds_window_and_returns_exec_code(self):
        from ui_qt import quickfind as qfui
        fake_app = mock.MagicMock()
        fake_app.exec.return_value = 3
        with mock.patch.object(qfui, "create_application", return_value=fake_app) as ca, \
                mock.patch.object(qfui, "QuickFindWindow") as win_cls:
            rc = qfui.run_app(["--dir", "/x", "--pdf", "a.pdf", "--pdf", "b.pdf",
                               "--state", "s.json"])
        self.assertEqual(rc, 3)
        self.assertTrue(ca.call_args.kwargs.get("enable_exception_hook"))
        kw = win_cls.call_args.kwargs
        self.assertEqual((kw["root_dir"], kw["pdfs"], kw["state_path"]),
                         ("/x", ["a.pdf", "b.pdf"], "s.json"))
        win_cls.return_value.show.assert_called_once()
        fake_app.exec.assert_called_once()

    def test_main_passes_argv_to_run_app(self):
        from ui_qt import quickfind as qfui
        with mock.patch.object(qfui, "run_app", return_value=0) as ra:
            self.assertEqual(qfui.main(["--state", "s.json"]), 0)
        ra.assert_called_once_with(["--state", "s.json"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
