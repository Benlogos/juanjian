# -*- coding: utf-8 -*-
"""卷宗速查 · 阅读混入（quickfind_window_reading.py）分支单测（覆盖率提升）。

不打开卷宗、不弹真窗；在真实构建的 QuickFindWindow 上直接调用方法，覆盖守卫/降级/出错分支。
缺 PySide6 时整文件跳过。
"""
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
    from PySide6 import QtCore
    HAS_QT = True
except Exception:
    HAS_QT = False


@unittest.skipUnless(HAS_QT, "未安装 PySide6（CI 静态任务不跑 Qt 测试）")
class QuickFindReadingEdgeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from ui_qt import app as qt_app
        cls.app = qt_app.create_application([sys.argv[0]], enable_exception_hook=False)

    def setUp(self):
        import activity_log
        from ui_qt.quickfind import QuickFindWindow
        self._old_home = os.environ.get("MINERU_HOME")
        self.tmp = tempfile.mkdtemp(prefix="qf_reading_")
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
                    kind="text", section="一、事实", doc_name="", doc_title="")
        base.update(kw)
        return SimpleNamespace(**base)

    def test_menu_and_edit_shortcuts(self):
        win = self.win
        menu = win.build_reading_menu()
        self.assertEqual(len(menu.actions()), 3)
        win._edit_mode = True
        menu2 = win.build_reading_menu()
        self.assertEqual(len(menu2.actions()), 2)
        win._edit_mode = False
        win._on_edit_save_key()
        win._on_edit_escape_key()
        with patch.object(win, "save_reading_edits") as save, \
                patch.object(win, "cancel_edit_reading") as cancel:
            win._edit_mode = True
            win._on_edit_save_key()
            win._on_edit_escape_key()
            win._edit_mode = False
        self.assertEqual(save.call_count, 1)
        self.assertEqual(cancel.call_count, 1)
        # 右键菜单（不阻塞 exec）
        with patch.object(win, "build_reading_menu") as bm:
            fake_menu = MagicMock()
            bm.return_value = fake_menu
            win._show_reading_menu(QtCore.QPoint(1, 1))
        self.assertTrue(fake_menu.exec.called)
        self.assertTrue(fake_menu.deleteLater.called)

    def test_confirm_leave_edit(self):
        win = self.win
        self.assertTrue(win._confirm_leave_edit())     # 非编辑态直接 True
        win._edit_mode = True
        import ui_qt.quickfind_window_reading as rmod
        with patch.object(rmod.ModalDialog, "confirm", return_value=False) as cf:
            self.assertFalse(win._confirm_leave_edit("测试原因"))
        self.assertIn("测试原因", cf.call_args[0][2])
        with patch.object(rmod.ModalDialog, "confirm", return_value=True):
            self.assertTrue(win._confirm_leave_edit())
        win._edit_mode = False

    def test_begin_edit_and_toggle_guards(self):
        win = self.win
        win.current_hit = None
        win.toggle_edit_reading()             # 非编辑 → begin → 无命中
        self.assertIn("先在左侧选一条结果", win.status_label.text())
        win._edit_mode = True
        win.begin_edit_reading()              # 已在编辑 → 直接返回
        with patch.object(win, "save_reading_edits") as save:
            win.toggle_edit_reading()         # 编辑态 → 保存
        self.assertTrue(save.called)
        win._edit_mode = False
        # 有命中但没 blocks
        win.current_hit = self._hit()
        win.current_blocks = None
        win.begin_edit_reading()
        self.assertIn("先在左侧选一条结果", win.status_label.text())
        # 有 blocks 但 doc 找不到 → 无可编辑文字稿
        win.current_blocks = [{"text": "正文"}]
        win.docs = []
        win.begin_edit_reading()
        self.assertIn("这卷没有可编辑的文字稿文件", win.status_label.text())
        # doc 有但 md_path 不存在
        win.docs = [{"doc_id": "d1", "md_path": os.path.join(self.tmp, "缺失.md")}]
        win.begin_edit_reading()
        self.assertIn("这卷没有可编辑的文字稿文件", win.status_label.text())
        # md 文件存在但无索引
        md = os.path.join(self.tmp, "稿.md")
        with open(md, "w", encoding="utf-8") as fh:
            fh.write("# 正文\n")
        win.docs = [{"doc_id": "d1", "md_path": md}]
        win.con = None
        win.begin_edit_reading()
        self.assertIn("索引未建立", win.status_label.text())
        # 完整进入编辑态 → cancel 退出
        win.con = object()
        win.begin_edit_reading()
        self.assertTrue(win._edit_mode)
        self.assertEqual(win.reading.toPlainText(), "正文")
        self.assertFalse(win.reading.isReadOnly())
        import ui_qt.quickfind_window_reading as rmod
        with patch.object(rmod, "render_reading", return_value=[]):
            win.cancel_edit_reading()
        self.assertFalse(win._edit_mode)
        self.assertTrue(win.reading.isReadOnly())

    def test_select_hit_branches(self):
        win = self.win
        import ui_qt.quickfind_window_reading as rmod
        n = int(rmod.RESULT_PAGE_SIZE) + 1
        win.hits = [self._hit(chunk_id="c%d" % i, page=1, page_end=1) for i in range(n)]
        win.docs = [{"doc_id": "d1", "title": "示例卷", "md_source": "ocr", "pages": 3}]
        # 编辑态：同索引直接返回
        win._edit_mode = True
        win.current_index = 0
        win.select_hit(0)
        self.assertTrue(win._edit_mode)
        # 编辑态：确认放弃 → 离开编辑态后越界返回
        with patch.object(win, "_confirm_leave_edit", return_value=False):
            win.select_hit(1)
        self.assertTrue(win._edit_mode)
        with patch.object(win, "_confirm_leave_edit", return_value=True):
            win.select_hit(99)
        self.assertFalse(win._edit_mode)
        # 越界 / 负索引
        win.select_hit(-1)
        win.select_hit(999)
        # 正常选第 2 条（跨页 → 重渲染分页 + 上下文扩展抛错走兜底）
        with patch.object(win, "_render_result_page") as rr, \
                patch.object(win, "_paint_result_item"), \
                patch.object(win, "_show_page") as show_page:
            with patch.object(rmod.qf, "expand_context", side_effect=RuntimeError("db gone")), \
                    patch.object(rmod, "render_reading", return_value=["命中"]):
                win.select_hit(n - 1)
        self.assertEqual(win.current_index, n - 1)
        self.assertEqual(win.current_hit.chunk_id, "c%d" % (n - 1))
        self.assertTrue(rr.called)
        self.assertTrue(show_page.called)
        self.assertIn("扩展 1 块", win.reading_note.text())
        self.assertIn("基于", win.source_chip.text())
        self.assertTrue(win.source_chip.isHidden() is False)

    def test_show_page_and_page_data(self):
        win = self.win
        win.current_hit = None
        win._show_page(1)          # 无命中直接返回
        win.current_hit = self._hit(doc_id="d1", page=2, page_end=2)
        win.docs = [{"doc_id": "d1", "pages": 3}]
        win.current_query = "关键词"
        with patch.object(win, "page_view_data",
                          return_value=(None, [], "none", "无图")):
            win._show_page(0)      # 越界夹到 1
        self.assertEqual(win.current_page, 1)
        self.assertIn("第 1 页", win.page_title.text())
        self.assertIn("无图", win.page_caption.text())
        # page_view_data：PDF 缺失
        win.docs = [{"doc_id": "d1", "rel_path": "卷.pdf"}]
        with patch.object(win, "_pdf_path", return_value=None):
            img, boxes, why, note = win.page_view_data(win.current_hit, "q", 2)
        self.assertIsNone(img)
        self.assertIn("无法显示原页", note)
        # 有 PDF：页内命中 → boxes_for；无图 → 提示
        with patch.object(win, "_pdf_path", return_value="x.pdf"), \
                patch.object(win, "boxes_for", return_value=([{"bbox": [0, 0, 1, 1]}], "text", "")), \
                patch.object(win, "page_image", return_value=None):
            img, boxes, why, note = win.page_view_data(win.current_hit, "q", 2)
        self.assertIsNone(img)
        self.assertIn("原页渲染失败", note)
        # 非命中页
        with patch.object(win, "_pdf_path", return_value="x.pdf"), \
                patch.object(win, "page_image", return_value=object()):
            _img, _boxes, _why, note = win.page_view_data(win.current_hit, "q", 3)
        self.assertIn("本页不是这条命中的位置", note)
        # flip_page：无命中 / 有命中
        win.current_hit = None
        win.flip_page(1)
        win.current_hit = self._hit(doc_id="d1", page=2, page_end=2)
        with patch.object(win, "_show_page") as sp:
            win.flip_page(-1)
        self.assertEqual(sp.call_args[0][0], 1)

    def test_caption_box_and_layout_cache(self):
        win = self.win
        self.assertEqual(win.page_caption_text(None, [], "", "先看说明"), "先看说明")
        self.assertIn("琥珀框", win.page_caption_text(None, [{"bbox": [0, 0, 1, 1]}], "text", ""))
        self.assertEqual(win.page_caption_text(None, [], "", ""), "")
        # boxes_for：无坐标 / 未定位 / 有框
        win.current_hit = self._hit(doc_id="d1")
        with patch.object(win, "_layout_for", return_value=None):
            boxes, why, note = win.boxes_for(win.current_hit, "q", 2)
        self.assertEqual(boxes, [])
        self.assertIn("未找到解析坐标", note)
        with patch.object(win, "_layout_for", return_value=object()):
            import ui_qt.quickfind_window_reading as rmod
            with patch.object(rmod.qf, "locate_hit", return_value={"matched_by": "none"}):
                boxes, why, note = win.boxes_for(win.current_hit, "q", 2)
            self.assertIn("没定位到命中块", note)
            with patch.object(rmod.qf, "locate_hit",
                              return_value={"matched_by": "text", "boxes": [{"bbox": [0, 0, 1, 1]}]}):
                boxes, why, note = win.boxes_for(win.current_hit, "q", 2)
        self.assertEqual(why, "text")
        self.assertEqual(note, "")
        # _layout_for：缓存命中 / 无 PDF / 加载抛错 / 成功缓存
        win._layouts = {"d1": "LAYOUT"}
        self.assertEqual(win._layout_for("d1"), "LAYOUT")
        win._layouts = {}
        with patch.object(win, "_pdf_path", return_value=None):
            self.assertIsNone(win._layout_for("d1"))
        import ui_qt.quickfind_window_reading as rmod
        with patch.object(win, "_pdf_path", return_value="x.pdf"), \
                patch.object(rmod.LayoutDocument, "load_for_pdf", side_effect=OSError("bad")):
            self.assertIsNone(win._layout_for("d1"))
        sentinel = object()
        with patch.object(win, "_pdf_path", return_value="x.pdf"), \
                patch.object(rmod.LayoutDocument, "load_for_pdf", return_value=sentinel):
            self.assertIs(win._layout_for("d1"), sentinel)
        self.assertIs(win._layouts["d1"], sentinel)

    def test_page_image_branches(self):
        from PIL import Image
        win = self.win
        with patch.object(win, "_pdf_path", return_value=None):
            self.assertIsNone(win.page_image("d1", 1))
        win.page_cache = None
        with patch.object(win, "_pdf_path", return_value="x.pdf"):
            self.assertIsNone(win.page_image("d1", 1))
        png = os.path.join(self.tmp, "p.png")
        Image.new("RGB", (10, 8), (1, 2, 3)).save(png)
        win.page_cache = SimpleNamespace(render=lambda *a, **k: png)
        with patch.object(win, "_pdf_path", return_value="x.pdf"):
            im = win.page_image("d1", 1)
        self.assertEqual(list(im.size), [10, 8])
        win.page_cache = SimpleNamespace(render=MagicMock(side_effect=RuntimeError("no")))
        with patch.object(win, "_pdf_path", return_value="x.pdf"):
            self.assertIsNone(win.page_image("d1", 1))

    def test_copy_and_open_branches(self):
        win = self.win
        win.current_hit = None
        win.current_blocks = None
        win.copy_this_sentence()
        self.assertIn("先选一条结果", win.status_label.text())
        win.copy_citation()
        self.assertIn("先选一条结果", win.status_label.text())
        win.copy_hit_image()
        self.assertIn("先选一条结果", win.status_label.text())
        win.on_open_pdf_reader()
        self.assertIn("先选一条结果", win.status_label.text())
        # copy_selection：控件选区异常 → 返回空串
        class _BadEdit:
            def textCursor(self):
                raise RuntimeError("no cursor")

        self.assertEqual(win.copy_selection(_BadEdit()), "")
        # reading 无选区 → 落到 copy_this_sentence
        win.reading.clear()
        win.copy_selection()
        self.assertIn("先选一条结果", win.status_label.text())
        # 有选区 → 写剪贴板
        win.reading.setPlainText("选中的文字")
        win.reading.selectAll()
        with patch.object(win, "_set_clipboard") as sc:
            text = win.copy_selection()
        self.assertIn("选中的文字", text)
        self.assertTrue(sc.called)
        # 有命中时的复制
        hit = self._hit()
        win.current_hit = hit
        win.docs = [{"doc_id": "d1", "title": "示例卷"}]
        with patch.object(win, "_set_clipboard") as sc:
            win.copy_this_sentence()
            win.copy_citation()
        self.assertEqual(sc.call_count, 2)
        # copy_hit_image：无 PDF
        with patch.object(win, "_pdf_path", return_value=None):
            win.copy_hit_image()
        self.assertIn("原 PDF 不在，无法截图", win.status_label.text())
        # 渲染失败
        with patch.object(win, "_pdf_path", return_value="x.pdf"), \
                patch.object(win, "page_image", return_value=None):
            win.copy_hit_image()
        self.assertIn("原页渲染失败", win.status_label.text())
        # boxes 为空 → 走 boxes_for；裁剪/写剪贴板
        import ui_qt.quickfind_window_reading as rmod
        img = object()
        win.boxes = None
        with patch.object(win, "_pdf_path", return_value="x.pdf"), \
                patch.object(win, "page_image", return_value=img), \
                patch.object(win, "boxes_for", return_value=([], "none", "")):
            with patch.object(rmod, "make_hit_crop", side_effect=RuntimeError("bad img")):
                win.copy_hit_image()
            self.assertIn("截图失败", win.status_label.text())
            crop = SimpleNamespace(size=(10, 10))
            with patch.object(rmod, "make_hit_crop", return_value=crop), \
                    patch.object(rmod, "copy_image_to_clipboard", return_value=(False, "denied")):
                win.copy_hit_image()
            self.assertIn("复制图片失败", win.status_label.text())
            with patch.object(rmod, "make_hit_crop", return_value=crop), \
                    patch.object(rmod, "copy_image_to_clipboard", return_value=(True, "")):
                win.copy_hit_image()
            self.assertIn("已复制带框截图", win.status_label.text())
        # open_pdf_reader / on_open_pdf_reader
        with patch.object(win, "_pdf_path", return_value=None):
            win.open_pdf_reader(hit, 2)
        self.assertIn("原 PDF 不在，打不开", win.status_label.text())
        with patch.object(win, "_pdf_path", return_value=os.path.join(self.tmp, "卷.pdf")), \
                patch.object(rmod, "_open_pdf_at_page") as op:
            win.open_pdf_reader(hit, 2)
            self.assertTrue(op.called)
            win.current_hit = hit
            win.current_page = 2
            win.on_open_pdf_reader()
        self.assertIn("已在系统 PDF 阅读器打开", win.status_label.text())

    def test_compare_and_theme_hooks(self):
        win = self.win
        self.assertFalse(win.compare_alive())
        # compare 存活：showNormal 抛错被吞，仍聚焦并 show_hit
        fake_c = MagicMock()
        fake_c._closing = False
        fake_c.showNormal.side_effect = RuntimeError("x")
        win.compare = fake_c
        win.current_hit = self._hit()
        self.assertIs(win.open_compare(), fake_c)
        self.assertTrue(fake_c.show_hit.called)
        # 新建对比窗（假类）
        win.compare = None
        import ui_qt.quickfind_window_reading as rmod
        created = MagicMock()
        created._closing = False
        with patch.object(rmod, "CompareWindow", return_value=created):
            self.assertIs(win.open_compare(), created)
        self.assertTrue(created.show.called)
        with patch.object(win, "_refresh_theme") as rt:
            win._on_theme_changed()
        self.assertTrue(rt.called)


if __name__ == "__main__":
    unittest.main(verbosity=2)
