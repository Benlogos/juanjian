# -*- coding: utf-8 -*-
"""主窗工具/引擎混入（ui_qt/main_window_tools.py）分支单测（覆盖率提升）。

在真实（离屏）`MainWindow` 上直接调混入方法：对话框/子进程/引擎/线程全部打桩，覆盖守卫、
降级、出错与关闭托盘路径。缺 PySide6 时整文件跳过。
"""
from __future__ import annotations

import os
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
    from PySide6 import QtCore, QtGui, QtWidgets
    HAS_QT = True
except Exception:
    HAS_QT = False


class _SyncThread:
    """同步版 Thread：start() 立即在当前线程跑 target。"""

    def __init__(self, target=None, args=(), kwargs=None, **kw):
        self._target = target
        self._args = args
        self._kwargs = kwargs or {}
        self._alive = False
        _SyncThread.last = self

    def start(self):
        self._alive = True
        try:
            if self._target:
                self._target(*self._args, **self._kwargs)
        finally:
            self._alive = False

    def is_alive(self):
        return self._alive

    def join(self, timeout=None):
        return None


@unittest.skipUnless(HAS_QT, "未安装 PySide6")
class MainWindowToolsEdgeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from ui_qt import app as qt_app
        cls.app = qt_app.create_application([sys.argv[0]], enable_exception_hook=False)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        self._old_env_home = os.environ.get("MINERU_HOME")
        os.environ["MINERU_HOME"] = os.path.join(self.root, "home")
        self._state_patch = mock.patch.object(
            __import__("mineru_core"), "state",
            return_value={"running": False, "gpu_ready": None, "gpu_name": "", "mem_mb": 0})
        self._state_patch.start()
        self._windows = []

    def tearDown(self):
        for w in self._windows:
            try:
                w.shutdown_now()
                w.deleteLater()
                QtCore.QCoreApplication.sendPostedEvents(w, QtCore.QEvent.DeferredDelete)
            except Exception:
                pass
        self._windows.clear()
        self.app.processEvents()
        self._state_patch.stop()
        if self._old_env_home is None:
            os.environ.pop("MINERU_HOME", None)
        else:
            os.environ["MINERU_HOME"] = self._old_env_home
        self.tmp.cleanup()

    def _make_window(self, **kw):
        from ui_qt.main_window import MainWindow
        kw.setdefault("manual_rules_path", os.path.join(self.root, "user_keep.txt"))
        win = MainWindow(auto_engine_probe=False, **kw)
        self._windows.append(win)
        return win

    def _file(self, name, content="x"):
        p = os.path.join(self.root, name)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        if isinstance(content, bytes):
            with open(p, "wb") as fh:
                fh.write(content)
        else:
            with open(p, "w", encoding="utf-8") as fh:
                fh.write(content)
        return p

    # ---- 工具窗启动 -------------------------------------------------------
    def test_launch_tool_success_log_dir_failure_and_popen_error(self):
        import ui_qt.main_window_tools as T
        win = self._make_window()
        with mock.patch.object(T.subprocess, "Popen",
                               return_value=SimpleNamespace(pid=99)) as popen, \
                mock.patch.object(T.paths, "log_dir", return_value=self.root):
            proc = win._launch_tool("quickfind_qt.py", ["--x"], "卷宗速查")
        self.assertIsNotNone(proc)
        self.assertEqual(win._review_procs[-1]["label"], "卷宗速查")
        self.assertTrue(win._review_procs[-1].get("log_path"))
        self.assertIn("已打开卷宗速查", win.status.left.text())
        self.assertTrue(popen.called)
        # 日志目录不可写 → 退回 DEVNULL 照常启动
        with mock.patch.object(T.subprocess, "Popen",
                               return_value=SimpleNamespace(pid=100)) as popen2, \
                mock.patch.object(T.paths, "log_dir", side_effect=OSError("ro")):
            proc2 = win._launch_tool("quickfind_qt.py", [], "卷宗速查")
        self.assertIsNotNone(proc2)
        self.assertIs(popen2.call_args.kwargs["stderr"], T.subprocess.DEVNULL)
        # Popen 抛错 → 返回 None + 日志
        with mock.patch.object(T.subprocess, "Popen", side_effect=OSError("no exe")), \
                mock.patch.object(T.paths, "log_dir", return_value=self.root):
            self.assertIsNone(win._launch_tool("quickfind_qt.py", [], "卷宗速查"))
        win._flush_log()
        self.assertIn("启动卷宗速查失败", win.log_panel.toPlainText())
        self.assertIsInstance(win.active_review_windows(), list)
        # finally 里 handle.close() 抛 OSError 也被吞
        class _BadFile:
            def close(self):
                raise OSError("busy")

        with mock.patch.object(T.subprocess, "Popen",
                               return_value=SimpleNamespace(pid=101)) as popen3, \
                mock.patch.object(T.paths, "log_dir", return_value=self.root), \
                mock.patch("builtins.open", return_value=_BadFile()):
            proc3 = win._launch_tool("quickfind_qt.py", [], "卷宗速查")
        self.assertIsNotNone(proc3)
        self.assertTrue(popen3.called)

    def test_review_initial_dir_and_source_pdf_for_md(self):
        win = self._make_window()
        win._review_initial_dir()
        d = os.path.join(self.root, "卷目录")
        os.makedirs(d)
        win.d_files = [{"path": os.path.join(d, "a.md")}]
        self.assertEqual(win._review_initial_dir(), d)
        win.d_files = []
        win.files = [{"path": os.path.join(d, "x.pdf")}]
        self.assertEqual(win._review_initial_dir(), d)
        # _source_pdf_for_md：out 命中但源不在 → 猜同名 .pdf
        md = self._file("a/稿.md")
        win.files = [{"path": os.path.join(self.root, "缺失.pdf"), "out": md}]
        self.assertEqual(win._source_pdf_for_md(md), "")
        pdf = os.path.join(self.root, "a", "稿.pdf")
        self._file("a/稿.pdf", b"%PDF-1.4")
        self.assertEqual(win._source_pdf_for_md(md), os.path.abspath(pdf))
        # out 命中且源存在
        win.files = [{"path": os.path.abspath(pdf), "out": md}]
        self.assertEqual(win._source_pdf_for_md(md), os.path.abspath(pdf))
        # 列表为空 → 退回 core.OUTPUT_DIR；isdir 抛错 → 兜底 ""
        import ui_qt.main_window_tools as T
        win.d_files = []
        win.files = []
        with mock.patch.object(T.core, "OUTPUT_DIR", d):
            self.assertEqual(win._review_initial_dir(), d)
        with mock.patch.object(T.core, "OUTPUT_DIR", d), \
                mock.patch.object(T.os.path, "isdir", side_effect=RuntimeError("x")):
            self.assertEqual(win._review_initial_dir(), "")

    def test_check_pdf_openable(self):
        win = self._make_window()
        bad = self._file("bad.pdf", b"not a pdf")
        self.assertTrue(win._check_pdf_openable(bad))
        good = os.path.join(self.root, "ok.pdf")
        from PIL import Image
        Image.new("RGB", (10, 10), "white").save(good, "PDF")
        self.assertEqual(win._check_pdf_openable(good), "")
        with mock.patch.dict(sys.modules, {"pypdfium2": None}):
            self.assertEqual(win._check_pdf_openable(good), "")

        # 0 页 → "PDF 里没有页面"；doc.close() 抛错被吞
        class _EmptyDoc:
            def __len__(self):
                return 0

            def close(self):
                raise RuntimeError("busy")

        with mock.patch.dict(sys.modules,
                             {"pypdfium2": SimpleNamespace(PdfDocument=lambda p: _EmptyDoc())}):
            self.assertEqual(win._check_pdf_openable(good), "PDF 里没有页面")

    def test_open_pdf_redact_scan_module_import_failure(self):
        win = self._make_window()
        win._redact_module = None
        win._redact_scan_module = None
        with mock.patch.dict(sys.modules, {"redact_scan": None}):
            win._open_pdf_redact(os.path.join(self.root, "没有的.pdf"))
        win._flush_log()
        self.assertIn("找不到 PDF", win.log_panel.toPlainText())

    def test_start_ocr_review_paths(self):
        import ui_qt.main_window_tools as T
        win = self._make_window()
        md = self._file("稿.md", "# 正文")
        pdf = self._file("稿.pdf", b"%PDF-1.4 x")
        with mock.patch.object(T.QtWidgets.QFileDialog, "getOpenFileName",
                               return_value=("", "")):
            win._start_ocr_review()
        self.assertIn("已取消打开 OCR 校阅台", win.status.left.text())
        with mock.patch.object(T.QtWidgets.QFileDialog, "getOpenFileName",
                               return_value=(os.path.join(self.root, "没.md"), "")):
            win._start_ocr_review()
        self.assertIn("找不到所选 Markdown", win.status.left.text())
        with mock.patch.object(T.QtWidgets.QFileDialog, "getOpenFileName",
                               side_effect=[(md, ""), ("", "")]):
            win._start_ocr_review()
        self.assertIn("已取消打开 OCR 校阅台", win.status.left.text())
        with mock.patch.object(T.QtWidgets.QFileDialog, "getOpenFileName",
                               side_effect=[(md, ""), (pdf, "")]), \
                mock.patch.object(win, "_check_pdf_openable", return_value="坏文件"):
            with mock.patch.object(T.QtWidgets.QMessageBox, "warning") as warn:
                win._start_ocr_review()
        self.assertTrue(warn.called)
        self.assertIn("原 PDF 打不开", win.status.left.text())
        with mock.patch.object(T.QtWidgets.QFileDialog, "getOpenFileName",
                               side_effect=[(md, ""), (pdf, "")]), \
                mock.patch.object(win, "_check_pdf_openable", return_value=""), \
                mock.patch.object(win, "_launch_ocr_review") as launch:
            win._start_ocr_review()
        self.assertTrue(launch.called)
        # _launch_ocr_review → _launch_tool
        with mock.patch.object(win, "_launch_tool") as lt:
            win._launch_ocr_review(md, pdf)
        args = lt.call_args[0]
        self.assertEqual(args[0], "ocr_review_qt.py")
        self.assertIn("--md", args[1])
        self.assertEqual(args[2], "OCR 校阅台")

    def test_start_entity_review_and_launch(self):
        import ui_qt.main_window_tools as T
        win = self._make_window()
        md = self._file("案/卷.md", "# x")
        txt = self._file("案/说明.txt", "x")
        with mock.patch.object(T.QtWidgets.QFileDialog, "getOpenFileNames",
                               return_value=([], "")):
            win._start_entity_review()
        self.assertIn("已取消打开主体复核台", win.status.left.text())
        with mock.patch.object(T.QtWidgets.QFileDialog, "getOpenFileNames",
                               return_value=([txt], "")):
            win._start_entity_review()
        self.assertIn("主体复核台需要 Markdown 稿", win.status.left.text())
        with mock.patch.object(T.QtWidgets.QFileDialog, "getOpenFileNames",
                               return_value=([md, md, txt], "")), \
                mock.patch.object(win, "_launch_entity_review") as ler:
            win._start_entity_review()
        self.assertEqual(ler.call_args[0][0], [os.path.abspath(md)])
        # 空列表直接返回
        with mock.patch.object(win, "_launch_tool") as lt:
            win._launch_entity_review([])
        self.assertFalse(lt.called)
        # 旧版映射表优先
        self._file("案/案件级实体映射.json", "{}")
        with mock.patch.object(win, "_launch_tool") as lt:
            win._launch_entity_review([md])
        self.assertIn(os.path.join(os.path.dirname(md), "案件级实体映射.json"),
                      lt.call_args[0][1])
        # 新目录已有映射则用新目录
        outdir = os.path.join(os.path.dirname(md), "复核")
        os.makedirs(outdir, exist_ok=True)
        self._file("案/复核/案件级实体映射.json", "{}")
        with mock.patch.object(win, "_launch_tool") as lt2:
            win._launch_entity_review([md])
        self.assertIn(os.path.join(outdir, "案件级实体映射.json"), lt2.call_args[0][1])
        # quickfind 入口
        with mock.patch.object(win, "_launch_tool") as lt3:
            win._launch_quickfind()
        self.assertEqual(lt3.call_args[0][0], "quickfind_qt.py")

    def test_on_desens_entity_review_paths(self):
        win = self._make_window()
        # 无 d_files
        with mock.patch.object(win, "_selected_desens_row", return_value=-1):
            win._on_desens_entity_review()
        self.assertIn("还没有待脱敏的 md", win.status.left.text())
        md = self._file("案/卷.md", "# x")
        win.d_files = [{"path": md}]
        with mock.patch.object(win, "_selected_desens_row", return_value=-1), \
                mock.patch.object(win, "_launch_entity_review") as ler:
            win._on_desens_entity_review()      # 只有一项 → 自动选它
        self.assertTrue(ler.called)
        # 有选中行但文件不在了
        win.d_files = [{"path": md}, {"path": os.path.join(self.root, "没.md")}]
        with mock.patch.object(win, "_selected_desens_row", return_value=1), \
                mock.patch.object(win, "_launch_entity_review") as ler2:
            win._on_desens_entity_review()
        self.assertFalse(ler2.called)
        self.assertIn("所选文件不是可用的 Markdown", win.status.left.text())
        # 多项且未选中 → 提示先选中
        with mock.patch.object(win, "_selected_desens_row", return_value=-1):
            win._on_desens_entity_review()
        self.assertIn("先在列表里选中要复核的 md", win.status.left.text())

    # ---- PDF 打码入口 -----------------------------------------------------
    def test_open_pdf_redact_paths(self):
        import ui_qt.main_window_tools as T
        win = self._make_window()
        # 导入 redact_pdf 失败
        with mock.patch.dict(sys.modules, {"redact_pdf": None}), \
                mock.patch.object(T.QtWidgets.QMessageBox, "warning") as warn:
            win._open_pdf_redact("x.pdf")
        self.assertTrue(warn.called)
        # 未选文件
        win._redact_module = object()
        win._redact_scan_module = None
        with mock.patch.object(T.QtWidgets.QFileDialog, "getOpenFileName",
                               return_value=("", "")):
            win._open_pdf_redact()
        self.assertIn("已取消 PDF 打码", win.status.left.text())
        # 文件不存在
        win._open_pdf_redact(os.path.join(self.root, "无.pdf"))
        self.assertIn("找不到要打码的 PDF", win.status.left.text())
        # 扫描件需要先解析：needs_parse_guide 抛错 → 当作不需要
        pdf = self._file("scan.pdf", b"%PDF-1.4")
        bad_scan = SimpleNamespace(needs_parse_guide=lambda p: (_ for _ in ()).throw(RuntimeError("x")))
        win._redact_scan_module = bad_scan
        with mock.patch.object(T, "PdfRedactDialog") as dlg_cls:
            win._open_pdf_redact(pdf)
        self.assertTrue(dlg_cls.called)
        # needs_parse_guide True → 确认加入解析
        scan = SimpleNamespace(needs_parse_guide=lambda p: True)
        win._redact_scan_module = scan
        with mock.patch.object(T.ModalDialog, "confirm", return_value=True) as cf, \
                mock.patch.object(win, "add_parse_files") as apf, \
                mock.patch.object(win, "show_view") as sv:
            win._open_pdf_redact(pdf)
        self.assertTrue(cf.called and apf.called and sv.called)
        with mock.patch.object(T.ModalDialog, "confirm", return_value=False):
            win._open_pdf_redact(pdf)
        self.assertIn("已取消：扫描件需先解析再打码", win.status.left.text())

    def test_pdf_edit_rules_and_redacted_callback(self):
        import ui_qt.main_window_tools as T
        win = self._make_window()
        fake_dlg = SimpleNamespace(result_state=None, exec=mock.MagicMock())
        with mock.patch.object(T, "RuleEditorDialog", return_value=fake_dlg):
            win._pdf_edit_rules("a.pdf")
        self.assertTrue(fake_dlg.exec.called)
        fake_dlg.result_state = {"level": "soft", "enable": {}, "judicial": False,
                                 "gov": False, "terms": []}
        with mock.patch.object(T, "RuleEditorDialog", return_value=fake_dlg), \
                mock.patch.object(win, "_apply_rule_state") as app_rs, \
                mock.patch.object(win, "_open_pdf_redact") as opr:
            win._pdf_edit_rules("a.pdf")
        self.assertTrue(app_rs.called and opr.called)
        # _on_pdf_redacted：无 pdf
        win._on_pdf_redacted({"pdf": "", "msg": "boom"})
        self.assertIn("PDF 打码未完成", win.status.left.text())
        # 成功带水印统计
        res = {"pdf": "out.pdf", "note": "n.md", "safe": True, "msg": "",
               "res": SimpleNamespace(spans=[1, 2, 3]),
               "pages": [{"rects": [(0, 0, 1, 1)], "wm": [{"boxes": []}]}],
               "stats": {"wm_erased": 1, "wm_fallback": 2}}
        with mock.patch.object(win, "_refresh_views") as rv:
            win._on_pdf_redacted(res)
        self.assertTrue(rv.called)
        self.assertIn("自检通过", win.status.left.text())
        win._flush_log()
        txt = win.log_panel.toPlainText()
        self.assertIn("水印擦净 1 处", txt)
        self.assertIn("回退黑块 2 处", txt)
        # 未通过 + 无 wm_erased 统计
        res2 = {"pdf": "out.pdf", "note": "", "safe": False, "msg": "仍可提取",
                "res": None, "pages": [{"rects": [], "wm": [{}, {}]}], "stats": {}}
        with mock.patch.object(win, "_refresh_views"):
            win._on_pdf_redacted(res2)
        self.assertIn("自检未通过", win.status.left.text())
        win._flush_log()
        self.assertIn("另擦除斜排水印 2 处", win.log_panel.toPlainText())
        # 无 wm 无 stats
        with mock.patch.object(win, "_refresh_views"):
            win._on_pdf_redacted({"pdf": "o.pdf", "safe": True, "pages": []})
        self.assertIn("自检通过", win.status.left.text())

    # ---- 文件添加 / 拖放 --------------------------------------------------
    def test_add_files_and_drag_drop(self):
        import ui_qt.main_window_tools as T
        win = self._make_window()
        win.parsing = True
        win._on_parse_add()
        win.parsing = False
        pdf = self._file("a.pdf", b"%PDF-1.4")
        img = self._file("b.png", b"x")
        txt = self._file("c.txt", "x")
        with mock.patch.object(T.QtWidgets.QFileDialog, "getOpenFileNames",
                               return_value=([pdf, txt], "")):
            win._on_parse_add()
        self.assertEqual([f["path"] for f in win.files], [os.path.abspath(pdf)])
        # add_parse_files：重复/不存在/不支持类型都被跳过
        self.assertEqual(win.add_parse_files([pdf, img, txt,
                                              os.path.join(self.root, "没.pdf")]), 1)
        self.assertEqual(win.add_parse_files([]), 0)
        win.desensing = True
        win._on_desens_add()
        win.desensing = False
        md = self._file("a.md", "# x")
        with mock.patch.object(T.QtWidgets.QFileDialog, "getOpenFileNames",
                               return_value=([md, txt], "")):
            win._on_desens_add()
        self.assertEqual([f["path"] for f in win.d_files], [os.path.abspath(md)])
        self.assertEqual(win.add_desens_files([md]), 0)
        self.assertEqual(win.add_desens_files([txt, os.path.join(self.root, "x.md")]), 0)
        # 拖放事件
        fake_event = mock.MagicMock()
        fake_event.mimeData.return_value.hasUrls.return_value = True
        win.dragEnterEvent(fake_event)
        self.assertTrue(fake_event.acceptProposedAction.called)
        fake_event2 = mock.MagicMock()
        fake_event2.mimeData.return_value.hasUrls.return_value = False
        win.dragEnterEvent(fake_event2)
        self.assertTrue(fake_event2.ignore.called)

        class _Url:
            def __init__(self, p):
                self._p = p

            def toLocalFile(self):
                return self._p

        def _drop(paths):
            ev = mock.MagicMock()
            ev.mimeData.return_value.urls.return_value = [_Url(p) for p in paths]
            win.dropEvent(ev)
            return ev

        d = os.path.join(self.root, "拖入")
        os.makedirs(d)
        self._file("拖入/1.pdf", b"%PDF-1.4")
        self._file("拖入/2.md", "# x")
        self._file("拖入/3.txt", "x")
        _drop([d, os.path.join(self.root, "none.bin"), ""])
        self.assertIn("已接收拖入", win.status.left.text())
        # 仅 pdf → 切解析页
        pdf2 = self._file("only.pdf", b"%PDF-1.4")
        with mock.patch.object(win, "show_view") as sv:
            _drop([pdf2])
        self.assertEqual(sv.call_args[0][0], "parse")
        # 仅 md → 切脱敏页
        md2 = self._file("only.md", "# x")
        with mock.patch.object(win, "show_view") as sv2:
            _drop([md2])
        self.assertEqual(sv2.call_args[0][0], "desens")
        # 无有效文件 → 状态提示
        _drop([self._file("x.txt", "x")])
        self.assertIn("拖入的文件没有 PDF/图片/Markdown", win.status.left.text())
        # 目录读失败被吞
        d2 = os.path.join(self.root, "locked_dir")
        os.makedirs(d2)
        with mock.patch.object(T.os, "listdir", side_effect=OSError("denied")):
            _drop([d2])
        win._flash_drop_feedback(0, 0)

    # ---- 解析 -------------------------------------------------------------
    def test_on_parse_and_cancel_and_controls(self):
        import ui_qt.main_window_tools as T
        win = self._make_window()
        win.on_parse()                                   # 没有待解析
        self.assertIn("没有待解析的文件", win.status.left.text())
        win.busy = True
        win.on_parse()
        win.busy = False
        pdf = self._file("a.pdf", b"%PDF-1.4")
        win.files = [{"path": pdf, "status": "待解析", "out": ""}]
        ran = []

        def fake_batch(todo, tval, evt, pq, gq, **kw):
            ran.append((todo, tval))

        with mock.patch.object(T.threading, "Thread", _SyncThread), \
                mock.patch.object(T.app_parse, "run_parse_batch", side_effect=fake_batch):
            win.on_parse()
        self.assertTrue(win.parsing)
        self.assertTrue(ran)
        self.assertEqual(ran[0][1], "basic")
        win.on_parse()                                   # 正在解析 → 直接返回
        # 取消：未 set → set + 禁用按钮
        win.on_parse_cancel()
        self.assertTrue(win._parse_cancel.is_set())
        self.assertFalse(win.parse_cancel_btn.isEnabled())
        win.on_parse_cancel()                            # 已 set → 不再重复
        win._set_parse_controls()
        # 无取消事件 / 非解析态 → 直接返回
        win2 = self._make_window()
        win2.on_parse_cancel()
        win2.parsing = True
        win2._parse_cancel = None
        win2.on_parse_cancel()
        # standard 档位
        win2.parsing = False
        win2.files = [{"path": pdf, "status": "待解析", "out": ""}]
        win2.parse_tier.setCurrentIndex(1)
        with mock.patch.object(T.threading, "Thread", _SyncThread), \
                mock.patch.object(T.app_parse, "run_parse_batch", side_effect=fake_batch):
            win2.on_parse()
        self.assertEqual(ran[-1][1], "standard")

    def test_drain_parse_and_progress(self):
        import ui_qt.main_window_tools as T
        win = self._make_window()
        pdf = self._file("a.pdf", b"%PDF-1.4")
        win.files = [{"path": pdf, "status": "待解析", "out": ""}]
        win._reload_history_if_visible = mock.MagicMock()
        # status / out（oplog 抛错被吞）/ done（成功）
        win.parse_q.put(("status", pdf, "解析中"))
        win.parse_q.put(("out", pdf, os.path.join(self.root, "a.md")))
        with mock.patch.object(T.oplog, "record", side_effect=RuntimeError("db")):
            win._drain_parse()
        self.assertEqual(win.files[0]["status"], "解析中")
        self.assertTrue(win.files[0]["out"].endswith("a.md"))
        win.parsing = True
        win.parse_q.put(("done", 1, 1))
        win._drain_parse()
        self.assertFalse(win.parsing)
        win._flush_log()
        self.assertIn("全部完成", win.log_panel.toPlainText())
        # 部分成功
        win.parsing = True
        win.parse_q.put(("done", 0, 2))
        win._drain_parse()
        win._flush_log()
        self.assertIn("解析结束：成功 0 / 共 2", win.log_panel.toPlainText())
        # 取消态
        win.parsing = True
        ev = mock.MagicMock()
        ev.is_set.return_value = True
        win._parse_cancel = ev
        win.parse_q.put(("done", 1, 2))
        win._drain_parse()
        win._flush_log()
        self.assertIn("解析已取消", win.log_panel.toPlainText())
        # _drain_progress: reset / finish / tick / 心跳
        win._prog.reset()
        win.prog_q.put(("reset",))
        win.prog_q.put(("tick", 1, {"percent": 55, "phase": "版面分析",
                                    "done": 3, "total": 9, "elapsed": 2.5}))
        win._drain_progress()
        win._flush_log()
        self.assertIn("进度", win.log_panel.toPlainText())
        win.prog_q.put(("finish",))
        win._drain_progress()
        self.assertFalse(win._prog.active)
        # 心跳（无控制消息且 parsing）
        win._prog.reset()
        win._prog.started = 0.0
        win._prog.heartbeat = 0.0
        win.parsing = True
        win._drain_progress()
        self.assertIsNotNone(win.parse_progress_label.text())
        win.parsing = False

    def test_update_parse_inspector(self):
        win = self._make_window()
        pdf = self._file("a.pdf", b"%PDF-1.4")
        win.files = [{"path": pdf, "status": "完成", "out": "x.md"}]
        win._update_parse_inspector()
        self.assertIn("未选择", win.parse_ins_name.text())
        with mock.patch.object(win.parse_table, "selected_row", return_value=0):
            win._update_parse_inspector()
        self.assertEqual(win.parse_ins_name.text(), "a.pdf")
        self.assertIn("完成", win.parse_ins_status.text())
        self.assertIn("x.md", win.parse_ins_out.text())

    # ---- 引擎 -------------------------------------------------------------
    def test_engine_action_and_drain(self):
        import ui_qt.main_window_tools as T
        win = self._make_window()
        win._set_engine_controls()
        win.busy = True
        win._engine_action("启动", "start")
        self.assertIn("有任务在进行", win.status.left.text())
        win.busy = False
        win._engine_action("启动", "no_such_core_fn")
        win._flush_log()
        self.assertIn("缺少引擎操作", win.log_panel.toPlainText())
        # 成功（同步线程）
        with mock.patch.object(T.threading, "Thread", _SyncThread), \
                mock.patch.object(T.core, "start", return_value=True, create=True):
            win._engine_action("启动", "start")
        self.assertTrue(win.busy)
        with mock.patch.object(win, "_engine_tick") as tick:
            win._drain_engine_action()
        self.assertFalse(win.busy)
        self.assertIn("运行中", win.eng_status.text())
        self.assertTrue(tick.called)
        # 失败 + 工作线程异常
        with mock.patch.object(T.threading, "Thread", _SyncThread), \
                mock.patch.object(T.core, "stop", side_effect=RuntimeError("boom"),
                                  create=True):
            win._engine_action("停止", "stop")
        with mock.patch.object(win, "_engine_tick"):
            win._drain_engine_action()
        win._flush_log()
        self.assertIn("操作异常", win.log_panel.toPlainText())
        self.assertIn("未达成预期", win.log_panel.toPlainText())
        # 成功停止 → 状态归零
        win._engine_q.put(("停止", True, ""))
        with mock.patch.object(win, "_engine_tick"):
            win._drain_engine_action()
        self.assertEqual(win.eng_status.text(), "已停止")
        self.assertIn("加速设备：—", win.eng_detail.text())
        # 空队列 → 直接返回
        with mock.patch.object(win, "_engine_tick"):
            win._drain_engine_action()
        # _engine_tick：closing 跳过 / 正常刷新
        win._closing = True
        win._engine_tick()
        win._closing = False
        with mock.patch.object(win._engine, "refresh") as r:
            win._engine_tick()
        self.assertTrue(r.called)

    def test_drain_engine_states(self):
        win = self._make_window()
        win._drain_engine()                       # 空队列
        for payload, check in [
            (None, None),
            ({"error": True}, lambda: "状态检测失败" in win.eng_status.text()),
            ({"status_key": "running_gpu", "running": True, "gpu_ready": True,
              "mem_mb": 100, "gpu_text": "RTX"}, lambda: win.eng_dot._state == "run"
             and "100 MB" in win.eng_detail.text()),
            ({"status_key": "running_loading", "running": True, "gpu_ready": False,
              "mem_mb": 0}, lambda: win.eng_dot._state == "warn"),
            ({"status_key": "stopped", "running": False}, lambda: win.eng_dot._state == "idle"
             and win.eng_status.text() == "已停止"),
            ({"status_key": "weird", "running": False, "gpu_ready": False},
             lambda: win.eng_status.text() == "已停止"),
        ]:
            win.state_q.put({"k": 1})
            with mock.patch.object(win._engine, "apply_state", return_value=payload):
                win._drain_engine()
            if check is not None:
                self.assertTrue(check(), payload)

    # ---- 日志 / 轮询 / 工具窗关闭 -----------------------------------------
    def test_log_flush_status_poll_and_tool_closed(self):
        import ui_qt.main_window_tools as T
        win = self._make_window()
        win.log_q.put(("带 <b> 的消息", "ok"))
        win.log_q.put(("普通", "未知标签"))
        win._flush_log()
        text = win.log_panel.toPlainText()
        self.assertIn("带 <b> 的消息", text)
        self.assertIn("普通", text)
        win._flush_log()                         # 空队列 + 面板不可见 → 直接返回
        win._write_status("状态甲")
        self.assertEqual(win.status.left.text(), "状态甲")
        # _poll：closing 直接返回
        win._closing = True
        win._poll()
        win._closing = False
        with mock.patch.object(T.app_tools, "poll_windows",
                               side_effect=RuntimeError("boom")) as pw:
            win._poll()
        self.assertTrue(pw.called)
        # _on_tool_closed：非 0 退出码带日志尾巴
        with mock.patch.object(T.app_tools, "log_tail", return_value=" · 尾行"):
            win._on_tool_closed({"code": 3, "label": "速查", "log_path": "x", "script": "q.py"})
        self.assertIn("异常退出", win.status.left.text())
        self.assertEqual(win._last_tool["label"], "速查")
        # 正常关闭 + 保存态失败被吞
        with mock.patch.object(win, "_save_state", side_effect=RuntimeError("ro")):
            win._on_tool_closed({"code": 0, "label": "速查"})
        self.assertIn("已关闭", win.status.left.text())

    # ---- 关闭 / 托盘 ------------------------------------------------------
    def test_tray_and_exit_paths(self):
        import ui_qt.main_window_tools as T
        win = self._make_window()

        class _FakeTray:
            Trigger = 1
            DoubleClick = 2

            @staticmethod
            def isSystemTrayAvailable():
                return True

            def __init__(self, icon, parent):
                self.visible = False
                self.menu = None
                self.tooltip = ""
                self.activated = mock.MagicMock()

            def setToolTip(self, s):
                self.tooltip = s

            def setContextMenu(self, m):
                self.menu = m

            def isVisible(self):
                return self.visible

            def show(self):
                self.visible = True

            def hide(self):
                self.visible = False

        with mock.patch.object(T.QtWidgets.QSystemTrayIcon, "isSystemTrayAvailable",
                               return_value=False):
            self.assertFalse(win._ensure_tray())
        with mock.patch.object(T.QtWidgets, "QSystemTrayIcon", _FakeTray):
            self.assertTrue(win._ensure_tray())
            self.assertTrue(win._tray.visible)
            self.assertIsNotNone(win._tray_menu)
            win._ensure_tray()                    # 已可见 → 不再 show
        # 恢复窗口会藏托盘图标
        win._restore_from_tray()
        self.assertFalse(win._tray.visible)
        # 退出确认：空闲 → True
        self.assertTrue(win._confirm_exit_busy())
        with mock.patch.object(T.app_lifecycle, "request_exit_prompt",
                               return_value=("t", "x")):
            with mock.patch.object(T.QtWidgets.QMessageBox, "question",
                                   return_value=QtWidgets.QMessageBox.Yes):
                self.assertTrue(win._confirm_exit_busy())
            with mock.patch.object(T.QtWidgets.QMessageBox, "question",
                                   return_value=QtWidgets.QMessageBox.No):
                self.assertFalse(win._confirm_exit_busy())
        # 托盘退出：繁忙拒绝 → 恢复窗口；允许 → 后台收尾
        with mock.patch.object(win, "_confirm_exit_busy", return_value=False), \
                mock.patch.object(win, "_restore_from_tray") as restore:
            win._tray_quit()
        self.assertTrue(restore.called)
        with mock.patch.object(win, "_confirm_exit_busy", return_value=True), \
                mock.patch.object(win, "_begin_shutdown") as bs:
            win._tray_quit()
        self.assertTrue(win._force_quit)
        self.assertTrue(bs.called)

    def test_prepare_cleanup_shutdown_paths(self):
        import ui_qt.main_window_tools as T
        win = self._make_window()
        win._tray = mock.MagicMock()
        win._tray_menu = object()
        with mock.patch.object(win, "_save_state") as ss, \
                mock.patch.object(win, "_save_window_size") as sws:
            win._prepare_shutdown()
        self.assertTrue(ss.called and sws.called)
        self.assertIsNone(win._tray)
        win._poll_timer = mock.MagicMock()
        win._poll_timer.stop.side_effect = RuntimeError("x")
        win._prepare_shutdown()      # timer.stop 抛错被吞
        win._tray = mock.MagicMock()
        win._tray.hide.side_effect = RuntimeError("x")
        with mock.patch.object(win, "_save_state", side_effect=RuntimeError("x")), \
                mock.patch.object(win, "_save_window_size"):
            win._prepare_shutdown()
        # _cleanup_blocking：告警写日志 + 解析线程未退 + 停引擎出错
        alive_thread = mock.MagicMock()
        alive_thread.is_alive.return_value = True
        alive_thread.join.side_effect = RuntimeError("join")
        win._parse_thread = alive_thread
        with mock.patch.object(T.app_lifecycle, "cleanup_for_close", return_value=["w1"]), \
                mock.patch.object(T.core, "stop", side_effect=RuntimeError("eng")), \
                mock.patch.object(T.paths, "log_dir", return_value=self.root):
            win._cleanup_blocking(stop_engine=True)
        self.assertTrue(win._shutdown_done)
        self.assertTrue(win._shutdown_warnings)
        with open(os.path.join(self.root, "shutdown.log"), encoding="utf-8") as fh:
            self.assertIn("w1", fh.read())
        # cleanup_for_close 抛错 + 写日志失败也吞掉
        win2 = self._make_window()
        with mock.patch.object(T.app_lifecycle, "cleanup_for_close",
                               side_effect=RuntimeError("x")), \
                mock.patch.object(T.paths, "log_dir", return_value=self.root), \
                mock.patch("builtins.open", side_effect=OSError("ro")):
            win2._cleanup_blocking(stop_engine=False)
        self.assertTrue(win2._shutdown_warnings)
        win2._shutdown_done = False     # 让 tearDown 的 shutdown_now 停掉定时器

    def test_sync_and_async_shutdown(self):
        import ui_qt.main_window_tools as T
        win = self._make_window()
        with mock.patch.object(win, "_prepare_shutdown") as prep, \
                mock.patch.object(win, "_cleanup_blocking"), \
                mock.patch.object(T.threading, "Thread", _SyncThread):
            win._begin_shutdown(stop_engine=False)
        self.app.setQuitOnLastWindowClosed(True)
        self.assertTrue(win._shutdown_started)
        self.assertTrue(prep.called)
        # 再次调用直接返回
        with mock.patch.object(win, "_prepare_shutdown") as prep2:
            win._begin_shutdown()
        self.assertFalse(prep2.called)
        win._shutdown_timer.stop()
        # setQuitOnLastWindowClosed 抛错被吞（继续注册线程/timer）
        win5 = self._make_window()
        with mock.patch.object(win5, "_prepare_shutdown"), \
                mock.patch.object(win5, "_cleanup_blocking"), \
                mock.patch.object(T.threading, "Thread", _SyncThread), \
                mock.patch.object(self.app, "setQuitOnLastWindowClosed",
                                  side_effect=RuntimeError("x")):
            win5._begin_shutdown(stop_engine=False)
        self.assertTrue(win5._shutdown_started)
        win5._shutdown_timer.stop()
        # _check_shutdown_done：未完成直接返回；完成后停表并 quit
        win._shutdown_finished = mock.MagicMock()
        win._shutdown_finished.is_set.return_value = False
        win._check_shutdown_done()
        win._shutdown_finished.is_set.return_value = True
        win._shutdown_timer = mock.MagicMock()
        with mock.patch.object(win, "_finish_quit") as fq:
            win._check_shutdown_done()
        self.assertTrue(fq.called)
        self.assertTrue(win._shutdown_timer.stop.called)
        # timer.stop 抛错被吞，仍继续 _finish_quit
        bad_timer = mock.MagicMock()
        bad_timer.stop.side_effect = RuntimeError("x")
        win._shutdown_timer = bad_timer
        win._shutdown_finished.is_set.return_value = True
        with mock.patch.object(win, "_finish_quit") as fq3:
            win._check_shutdown_done()
        self.assertTrue(fq3.called)
        # finished 为 None 时直接收尾
        win._shutdown_finished = None
        with mock.patch.object(win, "_finish_quit") as fq2:
            win._check_shutdown_done()
        self.assertTrue(fq2.called)
        # _run_shutdown_thread 设置 finished
        win3 = self._make_window()
        win3._shutdown_finished = mock.MagicMock()
        with mock.patch.object(win3, "_cleanup_blocking"):
            win3._run_shutdown_thread(stop_engine=True)
        self.assertTrue(win3._shutdown_finished.set.called)
        # _finish_quit：有 app → quit
        fake_app = mock.MagicMock()
        with mock.patch.object(T.QtWidgets, "QApplication",
                               SimpleNamespace(instance=lambda: fake_app)):
            win3._finish_quit()
        self.assertTrue(fake_app.quit.called)
        # _shutdown：已完成 → 直接返回；否则走 prepare + cleanup
        win4 = self._make_window()
        with mock.patch.object(win4, "_prepare_shutdown") as prep4, \
                mock.patch.object(win4, "_cleanup_blocking") as cb4:
            win4._shutdown(stop_engine=False)
        self.assertTrue(prep4.called and cb4.called)
        win4._shutdown_done = True
        with mock.patch.object(win4, "_prepare_shutdown") as prep5:
            win4._shutdown(stop_engine=False)
        self.assertFalse(prep5.called)
        # 恢复标志：让 tearDown 的 shutdown_now 真正停掉定时器（否则泄漏定时器）
        win4._shutdown_done = False

    def test_close_event_paths(self):
        import ui_qt.main_window_tools as T
        win = self._make_window()

        def _ev():
            return QtGui.QCloseEvent()

        # 强制退出
        win._force_quit = True
        ev = _ev()
        win.closeEvent(ev)
        self.assertTrue(ev.isAccepted())
        win._force_quit = False
        # action=exit：繁忙拒绝 → ignore
        with mock.patch.object(T.app_cfg, "get_close_action", return_value="exit"), \
                mock.patch.object(win, "_confirm_exit_busy", return_value=False):
            ev = _ev()
            win.closeEvent(ev)
        self.assertFalse(ev.isAccepted())
        # action=exit：确认且同步收尾已完成 → accept
        win._shutdown_done = True
        with mock.patch.object(T.app_cfg, "get_close_action", return_value="exit"), \
                mock.patch.object(win, "_confirm_exit_busy", return_value=True):
            ev = _ev()
            win.closeEvent(ev)
        self.assertTrue(ev.isAccepted())
        # action=exit：确认但未收尾 → ignore + begin_shutdown
        win._force_quit = False
        win._shutdown_done = False
        with mock.patch.object(T.app_cfg, "get_close_action", return_value="exit"), \
                mock.patch.object(win, "_confirm_exit_busy", return_value=True), \
                mock.patch.object(win, "_begin_shutdown") as bs:
            ev = _ev()
            win.closeEvent(ev)
        self.assertFalse(ev.isAccepted())
        self.assertTrue(bs.called)
        win._force_quit = False
        # 托盘模式：不可用 → 警告 + ignore
        with mock.patch.object(T.app_cfg, "get_close_action", return_value="tray"), \
                mock.patch.object(win, "_ensure_tray", return_value=False), \
                mock.patch.object(T.QtWidgets.QMessageBox, "warning") as warn:
            ev = _ev()
            win.closeEvent(ev)
        self.assertFalse(ev.isAccepted())
        self.assertTrue(warn.called)
        # 托盘模式：可用 → 隐藏 + ignore
        with mock.patch.object(T.app_cfg, "get_close_action", return_value="tray"), \
                mock.patch.object(win, "_ensure_tray", return_value=True), \
                mock.patch.object(win, "hide") as hide:
            ev = _ev()
            win.closeEvent(ev)
        self.assertFalse(ev.isAccepted())
        self.assertTrue(hide.called)
        # shutdown_now：设置 force_quit 并收尾关窗
        win5 = self._make_window()
        with mock.patch.object(win5, "_shutdown") as sh:
            win5.shutdown_now()
        self.assertTrue(win5._force_quit)
        self.assertTrue(sh.called)
        # 本测试里手动置过 _shutdown_done=True 的窗口：复位，避免 tearDown 提前返回漏停定时器
        win._shutdown_done = False


if __name__ == "__main__":
    unittest.main(verbosity=2)
