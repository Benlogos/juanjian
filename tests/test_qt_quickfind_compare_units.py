# -*- coding: utf-8 -*-
"""速查对比窗 `ui_qt/quickfind_compare.py` 分支单测（覆盖率提升 / Batch 25）。

用真实（离屏）CompareWindow + 假宿主对象（QWidget 子类，模拟 QuickFindWindow 的
state / 文档查询 / 原页渲染 / 状态栏 / 剪贴板接口），覆盖：
- 比例/缩放参数清洗与边界、分栏拖动、缩放步进与滚轮、置顶/跟随勾选；
- show_hit（单页/跨页）、show_page（渲染异常 / 无图 / 页数回退 / show_image 异常 / 翻页）；
- 无命中守卫（复制/打开 PDF/翻页/缩放走 PageView）、右键菜单构建与弹出、关闭写状态。
"""
from __future__ import annotations

import os
import sys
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
except Exception:  # pragma: no cover - 缺 PySide6 才跳过
    HAS_QT = False


class _FakeHost(QtWidgets.QWidget):
    """模拟 QuickFindWindow 供 CompareWindow 使用的最小接口。"""

    def __init__(self):
        super().__init__()
        from PIL import Image
        self.state = {}
        self.saved = 0
        self.scheduled = 0
        self.statuses = []
        self.clipboard = []
        self.pdf_opened = []
        self.copied_sel = []
        self.compare = None
        self.docs = {"d1": {"title": "示例合同", "pages": 3}}
        self.img = Image.new("RGB", (40, 60), "white")
        self.boxes = []
        self.view_data_error = None

    def _doc_by_id(self, did):
        return self.docs.get(did)

    def _save_state(self):
        self.saved += 1

    def _schedule_save_state(self):
        self.scheduled += 1

    def _set_status(self, text):
        self.statuses.append(text)

    def _set_clipboard(self, text, note=""):
        self.clipboard.append((text, note))

    def _pdf_path(self, did):
        return "示例合同.pdf"

    def page_view_data(self, hit, query, page):
        if self.view_data_error is not None:
            raise self.view_data_error
        return self.img, self.boxes, "render_ok", "注释"

    def page_caption_text(self, pdf, boxes, why, note):
        return "caption:%s|%s|%s" % (pdf, why, note)

    def open_pdf_reader(self, hit, page):
        self.pdf_opened.append((hit, page))

    def copy_selection(self, text):
        self.copied_sel.append(text)


@unittest.skipUnless(HAS_QT, "未安装 PySide6")
class CompareWindowUnitTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from ui_qt import app as qt_app
        cls._app = qt_app.create_application([sys.argv[0]], enable_exception_hook=False)

    def setUp(self):
        self._track = []

    def tearDown(self):
        for host, cw in reversed(self._track):
            try:
                cw._closing = True
                cw.close()
                cw.deleteLater()
                QtCore.QCoreApplication.sendPostedEvents(cw, QtCore.QEvent.DeferredDelete)
            except Exception:
                pass
            try:
                host.deleteLater()
                QtCore.QCoreApplication.sendPostedEvents(host, QtCore.QEvent.DeferredDelete)
            except Exception:
                pass
        self._track = []
        self._app.processEvents()

    def _make(self, state=None):
        from ui_qt.quickfind_compare import CompareWindow
        host = _FakeHost()
        if state:
            host.state.update(state)
        cw = CompareWindow(host)
        cw.setAttribute(QtCore.Qt.WA_DontShowOnScreen, True)
        self._track.append((host, cw))
        return cw, host

    def _hit(self, **over):
        base = dict(doc_id="d1", page=1, page_end=1, text="被告应于判决生效之日起十日内支付货款。")
        base.update(over)
        return SimpleNamespace(**base)

    def _blocks(self):
        return [{"is_hit": True, "kind": "para", "page": 1, "text": "被告支付货款。"}]

    # ------------------------------------------------------------ 构造 / 参数清洗
    def test_clamp_helpers_and_init_with_bad_state(self):
        from ui_qt.quickfind_compare import CompareWindow
        from ui_qt.quickfind_util import (
            DEFAULT_COMPARE_SPLIT, MAX_SPLIT_RATIO, MIN_SPLIT_RATIO,
        )
        self.assertEqual(CompareWindow._clamp_split("坏值"), DEFAULT_COMPARE_SPLIT)
        self.assertEqual(CompareWindow._clamp_split(None), DEFAULT_COMPARE_SPLIT)
        self.assertEqual(CompareWindow._clamp_split(9), MAX_SPLIT_RATIO)
        self.assertEqual(CompareWindow._clamp_split(-1), MIN_SPLIT_RATIO)
        self.assertEqual(CompareWindow._clamp_split("0.5"), 0.5)
        self.assertEqual(CompareWindow._clamp_zoom("坏值"), 1.0)
        self.assertEqual(CompareWindow._clamp_zoom(None), 1.0)
        self.assertEqual(CompareWindow._clamp_zoom(99), 3.0)
        self.assertEqual(CompareWindow._clamp_zoom(0.1), 0.75)
        self.assertEqual(CompareWindow._clamp_zoom("1.5"), 1.5)

        cw, host = self._make({
            "compare_split": "坏值", "compare_zoom": "也坏", "compare_geometry": "bad",
            "compare_follow": False, "compare_topmost": True,
        })
        self.assertEqual(cw._split_ratio, DEFAULT_COMPARE_SPLIT)
        self.assertEqual(cw._zoom, 1.0)
        self.assertFalse(cw.follow_cb.isChecked())
        self.assertTrue(cw.topmost_cb.isChecked())
        self.assertEqual(cw.title_label.text(), "（还没有选中的命中）")

    # ------------------------------------------------------------ 分栏比例
    def test_split_ratio_apply_and_splitter_moved(self):
        cw, host = self._make()
        # 宽度过小：直接返回
        with mock.patch.object(cw.splitter, "width", return_value=100):
            cw._apply_split_ratio()
        self.assertFalse(cw._sash_adjusting)
        # 取宽度抛错：吞掉并复位标志
        with mock.patch.object(cw.splitter, "width", side_effect=RuntimeError("boom")):
            cw._apply_split_ratio()
        self.assertFalse(cw._sash_adjusting)

        # set_split_ratio：清洗 + 写回状态
        self.assertEqual(cw.set_split_ratio(0.6), 0.6)
        self.assertEqual(host.state["compare_split"], 0.6)
        saved = host.saved
        self.assertGreaterEqual(saved, 1)
        # 越界清洗、save=False 不写状态
        self.assertEqual(cw.set_split_ratio(0.99, save=False), 0.72)
        self.assertEqual(host.saved, saved)

        # 拖动：调整中/关闭中 直接忽略
        cw._sash_adjusting = True
        cw._on_splitter_moved()
        cw._sash_adjusting = False
        cw._closing = True
        cw._on_splitter_moved()
        cw._closing = False
        # 宽度过小 / 只有一栏：忽略
        with mock.patch.object(cw.splitter, "width", return_value=100):
            cw._on_splitter_moved()
        with mock.patch.object(cw.splitter, "width", return_value=800), \
                mock.patch.object(cw.splitter, "sizes", return_value=[800]):
            cw._on_splitter_moved()
        # 正常拖动：变化超过阈值 → 记比例 + 写状态 + 计划保存
        cw.set_split_ratio(0.45, save=False)
        host.scheduled = 0
        with mock.patch.object(cw.splitter, "width", return_value=800), \
                mock.patch.object(cw.splitter, "sizes", return_value=[400, 400]):
            cw._on_splitter_moved()
        self.assertEqual(cw._split_ratio, 0.5)
        self.assertEqual(host.state["compare_split"], 0.5)
        self.assertEqual(host.scheduled, 1)
        # 变化不足阈值：不重复写
        with mock.patch.object(cw.splitter, "width", return_value=800), \
                mock.patch.object(cw.splitter, "sizes", return_value=[400, 400]):
            cw._on_splitter_moved()
        self.assertEqual(host.scheduled, 1)
        # sizes 抛错：吞掉
        with mock.patch.object(cw.splitter, "width", return_value=800), \
                mock.patch.object(cw.splitter, "sizes", side_effect=RuntimeError("sizes")):
            cw._on_splitter_moved()

    # ------------------------------------------------------------ 缩放
    def test_zoom_steps_wheel_and_font_failure(self):
        cw, host = self._make()
        self.assertEqual(cw.zoom_label.text(), "100%")
        # 同值：只刷标签，不写状态
        saved = host.saved
        self.assertEqual(cw.set_zoom(1.0), 1.0)
        self.assertEqual(host.saved, saved)
        # 无命中：直接走 PageView 缩放
        self.assertEqual(cw.set_zoom(1.5), 1.5)
        self.assertEqual(cw.page_view.zoom, 1.5)
        self.assertEqual(host.state["compare_zoom"], 1.5)
        self.assertEqual(cw.zoom_label.text(), "150%")
        self.assertEqual(cw._text_zoom_px, 20)
        # 字体设置失败被吞（_text_zoom_px 已更新）
        with mock.patch.object(cw.text, "setFont", side_effect=RuntimeError("font")):
            cw._apply_text_zoom()
        self.assertEqual(cw._text_zoom_px, 20)
        # 桶边界：到顶再加、到底再减都不变
        cw.set_zoom(3.0, save=False)
        self.assertEqual(cw.zoom_in(), 3.0)
        cw.set_zoom(0.75, save=False)
        self.assertEqual(cw.zoom_out(), 0.75)
        self.assertEqual(cw.zoom_in(), 1.0)
        # 滚轮方向
        cw._on_wheel_zoom(1)
        self.assertEqual(cw._zoom, 1.25)
        cw._on_wheel_zoom(-1)
        self.assertEqual(cw._zoom, 1.0)
        cw._on_wheel_zoom(0)
        self.assertEqual(cw._zoom, 1.0)
        self.assertEqual(cw.zoom_fit(), 1.0)

    # ------------------------------------------------------------ 显示
    def test_show_hit_single_and_multi_page(self):
        cw, host = self._make()
        blocks = self._blocks()
        cw.show_hit(self._hit(), "货款", blocks)
        self.assertEqual(cw.title_label.text(), "《示例合同》 第 1 页")
        self.assertEqual(cw.query_label.text(), "“货款”")
        self.assertFalse(cw.query_label.isHidden())
        self.assertEqual(cw.page, 1)
        self.assertEqual(cw.page_title_label.text(), "原页 · 第 1 页")
        self.assertEqual(cw.page_pos_label.text(), "第 1 / 3 页")
        self.assertIsNotNone(cw._photo)
        self.assertEqual(cw.caption_label.text(), "caption:示例合同.pdf|render_ok|注释")
        # 跨页命中：标题显示页码范围；空查询隐藏查询标签；文档缺失时退回命中自带名
        multi = self._hit(doc_id="missing", page=4, page_end=6, doc_name="某某卷宗")
        cw.show_hit(multi, "", None)
        self.assertEqual(cw.title_label.text(), "《某某卷宗》 第 4-6 页")
        self.assertEqual(cw.query_label.text(), "")
        self.assertTrue(cw.query_label.isHidden())
        # 跨页且文档有页数：按文档页数夹取并保留页码范围标题
        multi2 = self._hit(page=2, page_end=3)
        cw.show_hit(multi2, "货款", blocks)
        self.assertEqual(cw.title_label.text(), "《示例合同》 第 2-3 页")
        self.assertEqual(cw.page, 2)

    def test_show_page_errors_fallbacks_and_flip(self):
        cw, host = self._make()
        hit = self._hit()
        cw.show_hit(hit, "货款", self._blocks())
        # page_view_data 抛错 → why=none / note=原页渲染失败 → 无原页图
        host.view_data_error = RuntimeError("渲染器崩了")
        cw.show_page(2)
        self.assertIsNone(cw._photo)
        self.assertEqual(cw.page_view.mode, "empty")
        self.assertEqual(cw.caption_label.text(), "caption:None|none|原页渲染失败")
        host.view_data_error = None
        # 正常渲染并夹取越界页码
        cw.show_page(99)
        self.assertEqual(cw.page, 3)
        self.assertEqual(cw.page_pos_label.text(), "第 3 / 3 页")
        cw.show_page(-5)
        self.assertEqual(cw.page, 1)
        self.assertIsNotNone(cw._photo)
        # 文档没给页数：回退用命中页码夹取
        host.docs["d1"] = {"title": "示例合同", "pages": 0}
        cw.show_page(9)
        self.assertEqual(cw.page, 1)
        hit.page_end = 2
        cw.show_page(9)
        self.assertEqual(cw.page, 2)
        host.docs["d1"] = {"title": "示例合同", "pages": 3}
        # show_image 失败 → 清空 _photo 并显示失败占位
        with mock.patch.object(cw.page_view, "show_image", side_effect=RuntimeError("pixmap 坏了")):
            cw.show_page(2)
        self.assertIsNone(cw._photo)
        self.assertEqual(cw.page_view._label_text, "（原页图显示失败）")
        # 恢复正常 + keep_view 路径（由 set_zoom 在命中存在时触发）
        cw.show_page(2)
        self.assertIsNotNone(cw._photo)
        self.assertEqual(cw.set_zoom(1.5), 1.5)
        self.assertEqual(cw.page, 2)
        self.assertIsNotNone(cw._photo)
        # 翻页（夹取在 1..3）
        cw.flip_page(1)
        self.assertEqual(cw.page, 3)
        cw.flip_page(1)
        self.assertEqual(cw.page, 3)
        cw.flip_page(-2)
        self.assertEqual(cw.page, 1)

    # ------------------------------------------------------------ 无命中守卫 / 操作
    def test_no_hit_guards(self):
        cw, host = self._make()
        self.assertIsNone(cw.hit)
        cw.show_page(2)
        cw.flip_page(1)
        cw.copy_this_sentence()
        cw.copy_citation()
        cw.open_pdf()
        self.assertEqual(host.statuses, [
            "对比窗还没有内容：先在主窗选一条结果",
            "对比窗还没有内容：先在主窗选一条结果",
        ])
        self.assertEqual(host.clipboard, [])
        self.assertEqual(host.pdf_opened, [])
        # 无命中时缩放走 PageView.set_zoom
        self.assertEqual(cw.set_zoom(1.25, save=False), 1.25)
        self.assertEqual(cw.page_view.zoom, 1.25)

    def test_copy_open_pdf_and_text_menu(self):
        cw, host = self._make()
        hit = self._hit()
        cw.show_hit(hit, "货款", self._blocks())
        cw.page = 2
        cw.open_pdf()
        self.assertEqual(host.pdf_opened, [(hit, 2)])
        cw.copy_this_sentence()
        text, note = host.clipboard[-1]
        self.assertEqual(text, hit.text)
        self.assertIn("已复制这句话（%d 字）· 对比窗" % len(hit.text), note)
        cw.copy_citation()
        text, note = host.clipboard[-1]
        # 引用按命中所在页（hit.page=1），不按翻到的页
        self.assertEqual(text, "《示例合同》第 1 页")
        self.assertTrue(note.startswith("已复制引用：《示例合同》第 1 页"))
        # 右键菜单：动作与回调
        menu = cw.build_text_menu()
        self.assertEqual([a.text() for a in menu.actions()], ["复制选中", "复制这句话", "复制引用"])
        menu.actions()[0].trigger()
        self.assertEqual(len(host.copied_sel), 1)
        menu.deleteLater()
        # 弹出菜单：异常也能删掉菜单
        fake_menu = mock.Mock()
        with mock.patch.object(cw, "build_text_menu", return_value=fake_menu):
            cw._show_text_menu(QtCore.QPoint(3, 4))
        fake_menu.exec.assert_called_once()
        fake_menu.deleteLater.assert_called_once()
        # 弹出时 exec 抛错：仍然 deleteLater
        fake_menu2 = mock.Mock()
        fake_menu2.exec.side_effect = RuntimeError("menu failed")
        with mock.patch.object(cw, "build_text_menu", return_value=fake_menu2):
            with self.assertRaises(RuntimeError):
                cw._show_text_menu(QtCore.QPoint(0, 0))
        fake_menu2.deleteLater.assert_called_once()

    # ------------------------------------------------------------ 勾选 / 置顶 / 关闭
    def test_follow_topmost_and_close(self):
        cw, host = self._make()
        # 置顶：写状态
        cw.apply_topmost()
        self.assertTrue(host.state["compare_topmost"])
        saved = host.saved
        # 可见时切换：重新 show 使窗口标志生效
        cw.show()
        self._app.processEvents()
        cw.topmost_cb.setChecked(False)
        self._app.processEvents()
        self.assertFalse(host.state["compare_topmost"])
        self.assertGreater(host.saved, saved)
        # setWindowFlag 抛错被吞
        with mock.patch.object(cw, "setWindowFlag", side_effect=RuntimeError("flag")):
            cw.apply_topmost(save=False)
        # 跟随勾选：写状态
        cw.follow_cb.setChecked(False)
        self.assertFalse(host.state["compare_follow"])
        cw.follow_cb.setChecked(True)
        self.assertTrue(host.state["compare_follow"])

        # 关闭：记几何、清 app.compare、存状态；重复关闭直接返回
        host.compare = cw
        cw.close()
        self.assertTrue(cw._closing)
        self.assertIsNone(host.compare)
        self.assertIn("compare_geometry", host.state)
        saved = host.saved
        cw._handle_close()
        self.assertEqual(host.saved, saved)

    def test_close_swallows_save_state_error(self):
        cw, host = self._make()
        host._save_state = mock.Mock(side_effect=RuntimeError("磁盘满"))
        cw.close()
        self.assertTrue(cw._closing)
        host._save_state.assert_called_once()


if __name__ == "__main__":
    unittest.main()
