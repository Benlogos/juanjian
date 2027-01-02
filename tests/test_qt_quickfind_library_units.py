# -*- coding: utf-8 -*-
"""卷宗速查 · 库管理/入库混入（quickfind_window_library.py）分支单测（覆盖率提升）。

在真实（离屏）`QuickFindWindow` 上直接调混入方法：索引/入库/文件系统全部打桩或临时目录。
缺 PySide6 时整文件跳过。
"""
from __future__ import annotations

import os
import queue
import shutil
import sys
import tempfile
import threading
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
except Exception:
    HAS_QT = False


@unittest.skipUnless(HAS_QT, "未安装 PySide6")
class QuickFindLibraryEdgeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from ui_qt import app as qt_app
        cls.app = qt_app.create_application([sys.argv[0]], enable_exception_hook=False)

    def setUp(self):
        import activity_log
        from ui_qt.quickfind import QuickFindWindow
        self._old_home = os.environ.get("MINERU_HOME")
        self.tmp = tempfile.mkdtemp(prefix="qf_lib_")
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

    def _file(self, name, content=b"%PDF-1.4 x"):
        p = os.path.join(self.tmp, name)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        if isinstance(content, str):
            with open(p, "w", encoding="utf-8") as fh:
                fh.write(content)
        else:
            with open(p, "wb") as fh:
                fh.write(content)
        return p

    def _fake_lib(self, root):
        return {"root": root, "index_path": os.path.join(self.tmp, "idx.db"),
                "page_cache_dir": os.path.join(self.tmp, "cache"), "fallback": True}

    def test_doc_helpers_and_label(self):
        win = self.win
        self.assertEqual(win._doc_name({"title": "标题"}), "标题")
        self.assertEqual(win._doc_name({"rel_path": "a/b.pdf", "doc_id": "d1"}), "b")
        self.assertEqual(win._doc_name({"doc_id": "d1"}), "d1")
        self.assertIsNone(win._doc_by_id("nope"))
        # _pdf_path
        self.assertIsNone(win._pdf_path("nope"))
        win.lib = None
        win.docs = [{"doc_id": "d1"}]
        self.assertIsNone(win._pdf_path("d1"))
        win.lib = self._fake_lib(self.tmp)
        self.assertIsNone(win._pdf_path("d1"))      # 没有 pdf_sha256
        win.docs = [{"doc_id": "d1", "pdf_sha256": "x", "rel_path": "a.pdf"}]
        self.assertIsNone(win._pdf_path("d1"))      # 文件不存在
        pdf = self._file("a.pdf")
        win.docs = [{"doc_id": "d1", "pdf_sha256": "x", "rel_path": "a.pdf"}]
        self.assertEqual(win._pdf_path("d1"), pdf)
        # _close_con：抛错被吞
        bad = SimpleNamespace(close=mock.MagicMock(side_effect=RuntimeError("x")))
        win.con = bad
        win._close_con()
        self.assertIsNone(win.con)
        win._close_con()
        # _refresh_lib_label
        win.lib = None
        win._refresh_lib_label()
        self.assertEqual(win.lib_label.text(), "未打开卷宗")
        win.lib = self._fake_lib(self.tmp)
        win.con = None
        win._refresh_lib_label()
        self.assertEqual(win.lib_label.text(), "索引：尚未建立")
        win.con = object()
        win.docs = [{"n_chunks": 1200}, {"n_chunks": 34}]
        win._refresh_lib_label()
        self.assertIn("2 卷", win.lib_label.text())
        self.assertIn("1,234", win.lib_label.text())
        self.assertIn("本机缓存", win.lib_label.text())

    def test_open_library_paths(self):
        import ui_qt.quickfind_window_library as L
        win = self.win
        win._set_status("")
        self.assertFalse(win.open_library(os.path.join(self.tmp, "missing")))
        self.assertIn("打不开文件夹", win.status_label.text())
        # 编辑态：拒绝 / 同意
        root = os.path.join(self.tmp, "卷宗")
        os.makedirs(root)
        self._file("卷宗/一份.pdf")
        win._edit_mode = True
        with mock.patch.object(win, "_confirm_leave_edit", return_value=False):
            self.assertFalse(win.open_library(root))
        self.assertIn("已取消切换卷宗", win.status_label.text())
        win._edit_mode = False
        # 正常打开：对比窗 close 抛错、页面缓存 close 抛错、open_index 抛错
        lib = self._fake_lib(root)
        os.makedirs(lib["page_cache_dir"], exist_ok=True)
        bad_cache = SimpleNamespace(close=mock.MagicMock(side_effect=RuntimeError("x")))
        bad_compare = SimpleNamespace(_closing=False, _handle_close=mock.MagicMock(),
                                      close=mock.MagicMock(side_effect=RuntimeError("x")))
        win.page_cache = bad_cache
        win.compare = bad_compare
        win._edit_mode = True
        win._confirm_leave_edit = lambda *a: True
        win._leave_edit_ui = mock.MagicMock()
        # 索引存在但打开失败
        open(lib["index_path"], "wb").close()
        with mock.patch.object(L.qf, "library_paths", return_value=lib), \
                mock.patch.object(L.qf, "open_index", side_effect=RuntimeError("bad db")) as oi, \
                mock.patch.object(L.page_cache, "clean") as clean, \
                mock.patch.object(L.qf, "PageImageCache", return_value=SimpleNamespace()), \
                mock.patch.object(L.qf, "scan_pdfs", return_value=[]), \
                mock.patch.object(win, "enqueue_ingest") as enq:
            ok = win.open_library(root, add_pdfs=["不是pdf.txt", self._file("卷宗/p2.pdf")],
                                  scan=True)
        self.assertTrue(ok)
        self.assertTrue(oi.called)
        self.assertTrue(clean.called)
        self.assertTrue(enq.called)
        self.assertIsNone(win.con)
        self.assertTrue(win._leave_edit_ui.called)
        self.assertEqual(win.compare, None)
        # index 不存在 + scan 扫描出新 PDF + 重复 PDF 去重
        win2 = self._open_fresh(root, lib, scan_pdfs=[os.path.join(root, "扫描.pdf")])
        with mock.patch.object(L.qf, "scan_pdfs",
                               return_value=[os.path.join(root, "扫描.pdf")]), \
                mock.patch.object(win2, "enqueue_ingest") as enq2, \
                mock.patch.object(L.qf, "library_paths", return_value=lib), \
                mock.patch.object(L.qf, "PageImageCache", return_value=SimpleNamespace()), \
                mock.patch.object(L.page_cache, "clean"), \
                mock.patch.object(win2, "_reload_docs"):
            win2.open_library(root, add_pdfs=[os.path.join(root, "扫描.pdf")], scan=True)
        self.assertEqual(len(enq2.call_args[0][0]), 1)
        self.assertIn("正在入库 1 份 PDF", win2.status_label.text())

    def _open_fresh(self, root, lib, scan_pdfs=None):
        from ui_qt.quickfind import QuickFindWindow
        w = QuickFindWindow(state_path=os.path.join(self.tmp, "state2.json"))

        def _cleanup():
            try:
                w._allow_close = True
                w.close()
                w.deleteLater()
            except Exception:
                pass

        self.addCleanup(_cleanup)
        return w

    def test_reload_docs_branches(self):
        import ui_qt.quickfind_window_library as L
        win = self.win
        root = self.tmp
        lib = self._fake_lib(root)
        win.lib = lib
        # con 未开但索引文件存在 + open_index 失败
        open(lib["index_path"], "wb").close()
        with mock.patch.object(L.qf, "open_index", side_effect=RuntimeError("x")):
            win._reload_docs()
        self.assertIsNone(win.con)
        # con 存在：list_docs 抛错 → 空 + con.execute 抛错被吞 + 重名用 rel_path + 恢复 prev_id
        bad_con = mock.MagicMock()
        bad_con.execute.side_effect = RuntimeError("x")
        win.con = bad_con
        win.docs = []
        with mock.patch.object(L.qf, "list_docs", side_effect=RuntimeError("x")), \
                mock.patch.object(L.qf, "doc_status", return_value=[]):
            win._reload_docs()
        self.assertEqual(win.docs, [])
        good_con = mock.MagicMock()
        good_con.execute.side_effect = RuntimeError("x")
        win.con = good_con
        docs = [{"doc_id": "d1", "title": "卷A", "rel_path": "子/卷A.pdf"},
                {"doc_id": "d2", "title": "卷A", "rel_path": "另/卷A.pdf"}]
        win.doc_combo.clear()
        win.doc_combo.addItem("全部卷", None)
        win.doc_combo.addItem("旧选中", "d1")
        win.doc_combo.setCurrentIndex(1)
        with mock.patch.object(L.qf, "list_docs", return_value=docs), \
                mock.patch.object(L.qf, "doc_status", return_value=[]):
            win._reload_docs()
        self.assertEqual(win.doc_combo.count(), 3)
        self.assertEqual(win.doc_combo.currentIndex(), 1)
        self.assertEqual(win.doc_combo.itemData(1), "d1")
        self.assertIn("子/卷A.pdf", win.doc_combo.itemText(1))

    def test_open_folder_and_pdf(self):
        import ui_qt.quickfind_window_library as L
        win = self.win
        pdf = self._file("a.pdf")
        d = os.path.dirname(pdf)
        # _confirm_switch False：不弹框
        win._confirm_switch = False
        win._set_status("")
        win.on_open_folder()
        self.assertEqual(win.status_label.text(), "")
        win.on_open_pdf()
        self.assertEqual(win.status_label.text(), "")
        win._confirm_switch = True
        # on_open_folder：取消 / 打开
        with mock.patch.object(L.QtWidgets.QFileDialog, "getExistingDirectory",
                               return_value=""):
            win.on_open_folder()
        self.assertIn("已取消打开文件夹", win.status_label.text())
        with mock.patch.object(L.QtWidgets.QFileDialog, "getExistingDirectory",
                               return_value=d), \
                mock.patch.object(win, "open_library") as ol:
            win.on_open_folder()
        self.assertTrue(ol.called)
        # on_open_pdf：取消 / 选择
        with mock.patch.object(L.QtWidgets.QFileDialog, "getOpenFileNames",
                               return_value=([], "")):
            win.on_open_pdf()
        self.assertIn("已取消打开 PDF", win.status_label.text())
        with mock.patch.object(L.QtWidgets.QFileDialog, "getOpenFileNames",
                               return_value=([pdf], "")), \
                mock.patch.object(win, "_open_pdfs") as op:
            win.on_open_pdf()
        self.assertTrue(op.called)

    def test_open_pdfs_branches(self):
        import ui_qt.quickfind_window_library as L
        win = self.win
        pdf = self._file("a.pdf")
        d = os.path.dirname(pdf)
        # 无有效 PDF → 直接返回
        with mock.patch.object(win, "open_library") as ol:
            win._open_pdfs([os.path.join(self.tmp, "x.txt")])
        self.assertFalse(ol.called)
        # 未开库 → 以所在目录为根
        win.lib = None
        with mock.patch.object(win, "open_library") as ol2:
            win._open_pdfs([pdf])
        self.assertEqual(ol2.call_args[0][0], d)
        # 已开库但在别的目录：问「切换」→ 是 / 否
        other = os.path.join(self.tmp, "别的")
        os.makedirs(other, exist_ok=True)
        win.lib = self._fake_lib(other)
        with mock.patch.object(L.ModalDialog, "confirm", return_value=True) as cf, \
                mock.patch.object(win, "open_library") as ol3:
            win._open_pdfs([pdf])
        self.assertTrue(cf.called and ol3.called)
        with mock.patch.object(L.ModalDialog, "confirm", return_value=False), \
                mock.patch.object(win, "enqueue_ingest") as enq:
            win._open_pdfs([pdf])
        self.assertTrue(enq.called)
        # ask=False 或 _confirm_switch False → 不问直接入队
        with mock.patch.object(win, "enqueue_ingest") as enq2:
            win._open_pdfs([pdf], ask=False)
        self.assertTrue(enq2.called)
        win._confirm_switch = False
        with mock.patch.object(win, "enqueue_ingest") as enq3:
            win._open_pdfs([pdf])
        self.assertTrue(enq3.called)
        win._confirm_switch = True
        # 同目录 → 直接入队
        win.lib = self._fake_lib(d)
        with mock.patch.object(win, "enqueue_ingest") as enq4:
            win._open_pdfs([pdf])
        self.assertTrue(enq4.called)

    def test_on_refresh_and_message_variants(self):
        win = self.win
        win._edit_mode = True
        with mock.patch.object(win, "_confirm_leave_edit", return_value=False):
            win.on_refresh()
        self.assertIn("已取消刷新", win.status_label.text())
        win._edit_mode = False
        doc = {"doc_id": "d1", "title": "卷A"}
        win.docs = [doc]
        win.con = None
        win.query_input.setText("")

        def run_case(rebuilt, failed, statuses, docs=None, query=""):
            win.query_input.setText(query)
            win.docs = docs if docs is not None else [doc]
            win.status_label.setText("就绪")
            win._set_status("")
            with mock.patch.object(win, "_rebuild_stale_indexes",
                                   return_value=(rebuilt, failed)), \
                    mock.patch.object(win, "_reload_docs"), \
                    mock.patch.object(win, "_refresh_lib_label"), \
                    mock.patch.object(win, "_refresh_recent"):
                win.doc_status = statuses
                win.on_refresh()
            return win.status_label.text()

        self.assertIn("重建失败", run_case([], [(doc, "boom")], []))
        self.assertIn("已按磁盘现状重建", run_case([doc], [], []))
        self.assertIn("有变化", run_case([], [], [{"status": "changed", "reason": "文件变了"}]))
        self.assertIn("刷新完成：1 卷", run_case([], [], [{"status": "ok", "hint": "提示"}],
                                              docs=[doc]))
        self.assertEqual(run_case([], [], [], docs=[]), "")
        # 搜索状态变化拼接到 note 后
        with mock.patch.object(win, "_rebuild_stale_indexes", return_value=([], [])), \
                mock.patch.object(win, "_reload_docs"), \
                mock.patch.object(win, "_refresh_lib_label"), \
                mock.patch.object(win, "_refresh_recent"), \
                mock.patch.object(win, "run_search",
                                  side_effect=lambda *a, **k: win._set_status("搜完了")) as rs:
            win.docs = [doc]
            win.doc_status = []
            win.con = object()
            win.query_input.setText("词")
            win.on_refresh()
        self.assertTrue(rs.called)
        self.assertIn("搜完了", win.status_label.text())

    def test_stale_plan_and_rebuild(self):
        import ui_qt.quickfind_window_library as L
        win = self.win
        self.assertEqual(win._stale_index_plan(), [])      # 无 lib/con
        win.lib = self._fake_lib(self.tmp)
        win.con = object()
        with mock.patch.object(L.qf, "doc_status", side_effect=RuntimeError("x")):
            self.assertEqual(win._stale_index_plan(), [])
        pdf = self._file("案/a.pdf")
        md_old = self._file("案/a.md", "新内容")
        md_new = self._file("案/校正.md", "校正内容")
        win.docs = [
            {"doc_id": "d1", "rel_path": "案/a.pdf", "md_path": md_old,
             "md_source": "ocr", "md_sha256": "旧哈希"},
            {"doc_id": "d2", "rel_path": "案/a.pdf", "md_path": md_new,
             "md_source": "ocr", "md_sha256": L.qf.sha256_text("校正内容")},
        ]
        with mock.patch.object(win, "_pdf_path", side_effect=lambda i: pdf), \
                mock.patch.object(L.qf, "doc_status", return_value=[]), \
                mock.patch.object(L.qf, "resolve_source_md", return_value=None):
            plan = win._stale_index_plan()
        self.assertEqual([p["doc"]["doc_id"] for p in plan], ["d1"])   # 仅哈希不符的进计划
        # resolve_source_md 优先拿校正稿 + 抛错回退；md 打开失败跳过；无 md 跳过
        miss_md = os.path.join(self.tmp, "案", "没有.md")
        win.docs = [
            {"doc_id": "d3", "rel_path": "案/a.pdf", "md_path": md_old,
             "md_source": "ocr", "md_sha256": "old"},
            {"doc_id": "d4", "rel_path": "案/a.pdf", "md_path": self.tmp,
             "md_source": "ocr", "md_sha256": "old"},      # 打开 OSError
            {"doc_id": "d5", "rel_path": "案/a.pdf", "md_path": miss_md,
             "md_source": "ocr", "md_sha256": "old"},
        ]
        with mock.patch.object(win, "_pdf_path", side_effect=lambda i: pdf), \
                mock.patch.object(L.qf, "doc_status", return_value=[]), \
                mock.patch.object(L.qf, "resolve_source_md", return_value=None):
            plan2 = win._stale_index_plan()
        self.assertEqual([p["doc"]["doc_id"] for p in plan2], ["d3"])
        # resolve_source_md 拿到更该用的校正稿 → 计划指向校正稿且判为需重建
        win.docs = [{"doc_id": "d3", "rel_path": "案/a.pdf", "md_path": md_old,
                     "md_source": "ocr", "md_sha256": L.qf.sha256_text("新内容")}]
        with mock.patch.object(win, "_pdf_path", side_effect=lambda i: pdf), \
                mock.patch.object(L.qf, "doc_status", return_value=[]), \
                mock.patch.object(L.qf, "resolve_source_md",
                                  return_value={"md_path": md_new, "source": "corrected"}):
            plan_src = win._stale_index_plan()
        self.assertEqual(plan_src[0]["md_path"], md_new)
        # _rebuild_stale_indexes：lib None / db 空 / 成功 + 失败
        with mock.patch.object(win, "_stale_index_plan", return_value=[{"doc": {}}]):
            win.lib = None
            self.assertEqual(win._rebuild_stale_indexes(), ([], []))
        win.lib = {"index_path": ""}
        with mock.patch.object(win, "_stale_index_plan", return_value=[{"doc": {}}]):
            self.assertEqual(win._rebuild_stale_indexes(), ([], []))
        plan3 = [{"doc": {"doc_id": "d1", "rel_path": "a.pdf", "title": "卷"},
                  "pdf": pdf, "md_path": md_old, "source": "ocr"},
                 {"doc": {"doc_id": "d2"}, "pdf": pdf, "md_path": md_old, "source": "ocr"}]
        win.lib = {"index_path": os.path.join(self.tmp, "i.db")}
        win.con = object()
        calls = {"n": 0}

        def fake_index(*a, **k):
            calls["n"] += 1
            if calls["n"] == 2:
                raise RuntimeError("索引失败")

        with mock.patch.object(win, "_stale_index_plan", return_value=plan3), \
                mock.patch.object(L.qf, "index_document", side_effect=fake_index):
            rebuilt, failed = win._rebuild_stale_indexes()
        self.assertEqual(len(rebuilt), 1)
        self.assertEqual(len(failed), 1)
        self.assertIn("索引失败", failed[0][1])

    def test_drop_jobs_and_ingest_worker(self):
        import ui_qt.quickfind_window_library as L
        win = self.win
        pdf = self._file("a.pdf")
        # _on_drop_files：入队 / 异常被吞
        win._on_drop_files(["a", "b"])
        self.assertEqual(win._ui_q.get_nowait(), ("drop", ["a", "b"]))
        bad_q = mock.MagicMock()
        bad_q.put.side_effect = RuntimeError("x")
        win._ui_q = bad_q
        win._on_drop_files(["a"])
        win._ui_q = queue.Queue()
        # _handle_drop
        d = os.path.dirname(pdf)
        with mock.patch.object(win, "open_library") as ol:
            win._handle_drop([d, pdf])
        self.assertTrue(ol.called)
        with mock.patch.object(win, "_open_pdfs") as op:
            win._handle_drop([pdf])
        self.assertTrue(op.called)
        win._handle_drop([os.path.join(self.tmp, "no.txt")])
        # _job / enqueue_ingest
        win.jobs = [{"id": 1, "path": pdf, "state": "排队", "name": "a.pdf",
                     "text": "排队中", "pct": 0.0}]
        self.assertIs(win._job(1), win.jobs[0])
        self.assertIsNone(win._job(99))
        win.lib = None
        self.assertEqual(win.enqueue_ingest([pdf]), [])
        win.lib = self._fake_lib(d)
        with mock.patch.object(win, "_refresh_jobs_ui"), \
                mock.patch.object(win, "_ensure_worker"):
            added = win.enqueue_ingest([pdf, os.path.join(self.tmp, "no.pdf"),
                                        os.path.join(self.tmp, "x.txt")])
        self.assertEqual(added, [])          # 已在排队 → 跳过
        win.jobs = []
        with mock.patch.object(win, "_refresh_jobs_ui"), \
                mock.patch.object(win, "_ensure_worker"):
            added = win.enqueue_ingest([pdf])
        self.assertEqual(len(added), 1)
        self.assertEqual(added[0]["lib"]["root"], d)
        # _cancel_all_jobs：残留旧 worker 进 retired 列表
        alive = SimpleNamespace(is_alive=lambda: True)
        retired_old = [alive] * 9
        win._retired_workers = retired_old
        win._worker = alive
        win.jobs = [{"id": 1, "path": pdf, "state": "解析中", "name": "a.pdf",
                     "text": "", "pct": 0.0, "cancel": threading.Event()}]
        ev = win.jobs[0]["cancel"]
        win._ui_q.put(("x",))
        with mock.patch.object(win, "_refresh_jobs_ui", side_effect=RuntimeError("x")):
            win._cancel_all_jobs()
        self.assertTrue(ev.is_set())
        self.assertIsNone(win._worker)
        self.assertEqual(len(win._retired_workers), 8)
        self.assertEqual(win.jobs, [])
        # _ensure_worker：已有存活 worker 直接返回；否则建新线程
        win._worker = alive
        win._ensure_worker()
        self.assertIs(win._worker, alive)
        win._worker = None
        started = []

        class _Th:
            def __init__(self, target=None, args=(), daemon=None, **kw):
                self.t = target
                self.a = args
                self._alive = False

            def start(self):
                started.append(self.a)
                self._alive = False

            def is_alive(self):
                return self._alive

        with mock.patch.object(L.threading, "Thread", _Th):
            win._ensure_worker()
        self.assertTrue(started)
        win._worker = None

    def test_ingest_worker_and_event_gen(self):
        import ui_qt.quickfind_window_library as L
        win = self.win
        self.assertIsNone(win._event_gen(("drop", [])))
        self.assertEqual(win._event_gen(("job", 1, "解析中", 5)), 5)
        self.assertIsNone(win._event_gen(("job", 1, "解析中")))
        self.assertIsNone(win._event_gen(("job", 1, "解析中", "x")))
        self.assertEqual(win._event_gen(("worker_done", {}, 7)), 7)
        self.assertIsNone(win._event_gen(("worker_done", {})))
        self.assertIsNone(win._event_gen(()))
        # _ingest_worker：正常两卷（一成一败）+ 进度回调
        win._lib_gen = 3
        win.jobs = [
            {"id": 1, "path": "a.pdf", "name": "a.pdf", "state": "排队",
             "text": "", "pct": 0.0, "cancel": threading.Event(),
             "lib": {"root": self.tmp, "index_path": "i.db"}},
            {"id": 2, "path": "b.pdf", "name": "b.pdf", "state": "排队",
             "text": "", "pct": 0.0, "cancel": threading.Event()},
        ]

        def fake_ingest(path, root, **k):
            cb = k.get("progress")
            if cb:
                cb({"percent": 10})
            if path == "a.pdf":
                return {"status": "ready", "chunks": 4, "pages": 2}
            raise RuntimeError("解析炸了")

        while True:
            try:
                win._ui_q.get_nowait()
            except queue.Empty:
                break
        with mock.patch.object(L.qf, "ingest_pdf", side_effect=fake_ingest):
            win._ingest_worker(gen=3)
        kinds = []
        while True:
            try:
                kinds.append(win._ui_q.get_nowait())
            except queue.Empty:
                break
        self.assertIn("worker_done", [k[0] for k in kinds])
        summary = [k for k in kinds if k[0] == "worker_done"][0]
        self.assertEqual((summary[1]["ok"], summary[1]["failed"]), (1, 1))
        # 代际不匹配 → 立刻退出（不发任务）
        win.jobs = [{"id": 9, "state": "排队", "path": "x.pdf", "name": "x", "text": "",
                     "pct": 0.0, "cancel": threading.Event()}]
        win._ingest_worker(gen=999)
        ev = win._ui_q.get_nowait()
        self.assertEqual(ev[0], "worker_done")
        self.assertEqual(ev[1]["ok"], 0)

    def test_drain_queue_and_job_ui(self):
        import ui_qt.quickfind_window_library as L
        win = self.win
        win._lib_gen = 2
        win.jobs = [
            {"id": 1, "path": "a.pdf", "name": "a.pdf", "state": "排队", "text": "排队中",
             "pct": 0.0, "cancel": threading.Event()},
            {"id": 2, "path": "b.pdf", "name": "b.pdf", "state": "排队", "text": "排队中",
             "pct": 0.0, "cancel": threading.Event()},
            {"id": 3, "path": "c.pdf", "name": "c.pdf", "state": "队列", "text": "",
             "pct": 0.0, "cancel": threading.Event()},
        ]
        # drop 事件 → _handle_drop
        with mock.patch.object(win, "_handle_drop") as hd, \
                mock.patch.object(L, "_record_oplog"), \
                mock.patch.object(win, "_reload_docs") as rd, \
                mock.patch.object(win, "_refresh_lib_label") as rll, \
                mock.patch.object(win, "_refresh_jobs_ui") as rju:
            win._ui_q.put(("drop", ["x"]))
            win._ui_q.put(("job", 1, "解析中", 2))
            # 旧代际忽略
            win._ui_q.put(("job", 1, "解析中", 1))
            # 进度：首次有变化 / 相同不再标脏 / 非解析态忽略
            win._ui_q.put(("progress", 1, {"percent": 10, "phase": "版面"}, 2))
            win._ui_q.put(("progress", 1, {"percent": 10, "phase": "版面"}, 2))
            win._ui_q.put(("progress", 2, {"percent": 5}, 2))
            win._ui_q.put(("progress", 99, {"percent": 5}, 2))
            # job_done：ready skipped / ready 正常 / failed / 无 job
            win._ui_q.put(("job_done", 1, {"status": "ready", "skipped": True, "chunks": 3}, 2))
            win._ui_q.put(("job_done", 2, {"status": "ready", "chunks": 2, "pages": 1,
                                           "source": "ocr"}, 2))
            j3 = {"id": 4, "path": "d.pdf", "name": "d.pdf", "state": "解析中",
                  "text": "", "pct": 0.0, "cancel": threading.Event()}
            win.jobs.append(j3)
            win._ui_q.put(("job_done", 4, {"status": "failed", "error": "炸"}, 2))
            win._ui_q.put(("job_done", 404, {}, 2))
            win._ui_q.put(("progress", 1, "not-dict", 2))
            win._drain_queue()
        self.assertTrue(hd.called and rd.called and rll.called and rju.called)
        self.assertEqual(win.jobs[0]["state"], "完成")
        self.assertIn("已入库", win.jobs[0]["text"])
        self.assertEqual(win.jobs[1]["state"], "完成")
        self.assertEqual(j3["state"], "失败")
        self.assertIn("炸", j3["text"])
        # worker_done：有失败 → 状态；有成功；含 oplog；docs_dirty 时先 reload
        win.jobs = [{"id": 1, "path": "a.pdf", "name": "a.pdf", "state": "完成",
                     "text": "", "pct": 100.0, "cancel": threading.Event()},
                    {"id": 2, "path": "b.pdf", "name": "b.pdf", "state": "失败",
                     "text": "", "pct": 0.0, "cancel": threading.Event()}]
        with mock.patch.object(L, "_record_oplog") as rop2, \
                mock.patch.object(win, "_reload_docs") as rd2, \
                mock.patch.object(win, "_refresh_lib_label") as rll2, \
                mock.patch.object(win, "_refresh_jobs_ui") as rju2:
            win._ui_q.put(("job_done", 1, {"status": "ready", "chunks": 1}, 2))
            win._ui_q.put(("worker_done", {"ok": 1, "failed": 1, "chunks": 2,
                                           "pages": 3, "elapsed": 0.5}, 2))
            win._drain_queue()
        self.assertTrue(rop2.called)
        self.assertIn("入库结束", win.status_label.text())
        self.assertTrue(rd2.called and rll2.called and rju2.called)
        # worker_done：只有成功；无成功失败；旧代际
        win.jobs = [{"id": 1, "path": "a.pdf", "name": "a.pdf", "state": "完成",
                     "text": "", "pct": 100.0, "cancel": threading.Event()}]
        with mock.patch.object(L, "_record_oplog"), \
                mock.patch.object(win, "_reload_docs"), \
                mock.patch.object(win, "_refresh_lib_label"), \
                mock.patch.object(win, "_refresh_jobs_ui"):
            win._ui_q.put(("worker_done", {"ok": 1, "failed": 0, "chunks": 1,
                                           "pages": 1, "elapsed": 0.2}, 2))
            win._drain_queue()
        self.assertIn("入库完成", win.status_label.text())
        with mock.patch.object(L, "_record_oplog") as rop4, \
                mock.patch.object(win, "_reload_docs"), \
                mock.patch.object(win, "_refresh_lib_label"), \
                mock.patch.object(win, "_refresh_jobs_ui"):
            win._ui_q.put(("worker_done", {"ok": 0, "failed": 0}, 2))
            win._drain_queue()
        self.assertFalse(rop4.called)
        with mock.patch.object(win, "_refresh_jobs_ui"):
            win._ui_q.put(("worker_done", {"ok": 1}, "其他代际"))
            win._drain_queue()
        # _refresh_jobs_ui 真实建卡 + _cancel_current + clear_failed_jobs + wait_jobs
        win.jobs = [
            {"id": 1, "path": "a.pdf", "name": "a.pdf", "state": "解析中",
             "text": "50%", "pct": 50.0, "cancel": threading.Event()},
            {"id": 2, "path": "b.pdf", "name": "b.pdf", "state": "失败",
             "text": "失败：x", "pct": 0.0, "cancel": threading.Event()},
        ]
        win._refresh_jobs_ui()
        self.assertTrue(win._jobs_visible)
        self.assertFalse(win.job_card.isHidden())
        win._cancel_current()
        self.assertTrue(win.jobs[0]["cancel"].is_set())
        self.assertIn("已请求取消当前解析", win.status_label.text())
        win.clear_failed_jobs()
        self.assertEqual([j["id"] for j in win.jobs], [1])
        # 失败项清空后仍有活动任务 → 再清空 jobs 隐藏卡片
        win.jobs = [{"id": 3, "path": "c.pdf", "name": "c.pdf", "state": "失败",
                     "text": "失败：y", "pct": 0.0, "cancel": threading.Event()}]
        win._refresh_jobs_ui()
        self.assertIn("有 1 卷入库失败", _collect_labels(win._job_layout))
        # 失败 + 有活跃 → 另一分支
        win.jobs = [{"id": 4, "path": "d.pdf", "name": "d.pdf", "state": "排队",
                     "text": "排队", "pct": 0.0, "cancel": threading.Event()},
                    {"id": 5, "path": "e.pdf", "name": "e.pdf", "state": "失败",
                     "text": "失败：z", "pct": 0.0, "cancel": threading.Event()}]
        win._refresh_jobs_ui()
        self.assertIn("取消当前解析", _collect_labels(win._job_layout))
        win.jobs = []
        win._refresh_jobs_ui()
        self.assertFalse(win._jobs_visible)
        win._refresh_jobs_ui()               # 已隐藏再调 → 直接返回
        # _clear_layout：None / 真实嵌套布局
        win._clear_layout(None)
        box = QtWidgets.QVBoxLayout()
        box.addWidget(QtWidgets.QLabel("a"))
        inner = QtWidgets.QHBoxLayout()
        inner.addWidget(QtWidgets.QLabel("b"))
        box.addLayout(inner)
        win._clear_layout(box)
        self.assertEqual(box.count(), 0)
        # wait_jobs 立即返回
        win.jobs = []
        win._worker = None
        win.wait_jobs(timeout=0.1)

    def test_tail_branches_sync_combo_stale_plan_cancel_and_clear(self):
        import ui_qt.quickfind_window_library as L
        win = self.win
        # _sync_root_combo：roots 全是空名 → addItems 后 currentText 为空 → 选中 0
        win.state["recent_roots"] = ["", ""]
        win._sync_root_combo(None)
        self.assertEqual(win.root_combo.count(), 2)
        # open_library：page_cache.clean 抛错被吞
        with mock.patch.object(L.page_cache, "clean", side_effect=RuntimeError("x")):
            win.open_library(self.tmp)
        # _stale_index_plan：无 pdf 的 doc skip / resolve_source_md 抛错回退 / open 抛 OSError skip
        win.lib = self._fake_lib(self.tmp)
        win.con = object()
        pdf = self._file("案/a.pdf")
        md = self._file("案/a.md", "新内容")
        win.docs = [{"doc_id": "d0"}]
        with mock.patch.object(win, "_pdf_path", return_value=None), \
                mock.patch.object(L.qf, "doc_status", return_value=[]):
            self.assertEqual(win._stale_index_plan(), [])
        win.docs = [{"doc_id": "d1", "rel_path": "案/a.pdf", "md_path": md,
                     "md_source": "ocr", "md_sha256": L.qf.sha256_text("新内容")}]
        with mock.patch.object(win, "_pdf_path", return_value=pdf), \
                mock.patch.object(L.qf, "doc_status", return_value=[]), \
                mock.patch.object(L.qf, "resolve_source_md", side_effect=RuntimeError("x")):
            self.assertEqual(win._stale_index_plan(), [])
        with mock.patch.object(win, "_pdf_path", return_value=pdf), \
                mock.patch.object(L.qf, "doc_status", return_value=[]), \
                mock.patch.object(L.qf, "resolve_source_md", return_value=None), \
                mock.patch("builtins.open", side_effect=OSError("denied")):
            self.assertEqual(win._stale_index_plan(), [])
        # _cancel_all_jobs：_cancel_evt.set / job cancel.set 抛错被吞
        bad1 = mock.MagicMock()
        bad1.set.side_effect = RuntimeError("x")
        bad2 = mock.MagicMock()
        bad2.set.side_effect = RuntimeError("y")
        win._cancel_evt = bad1
        win.jobs = [{"id": 1, "cancel": bad2, "state": "解析中"}]
        win._cancel_all_jobs()
        self.assertEqual(win.jobs, [])
        # _ingest_worker(gen=None)：空 job → 直接出 summary
        win.jobs = []
        win._ingest_worker()

        # _clear_layout：w.hide 抛错 + 子布局 setParent 抛错 被吞
        class _W:
            def hide(self):
                raise RuntimeError("hide")

            def setParent(self, parent):
                pass

            def deleteLater(self):
                pass

        class _L:
            def __init__(self, items):
                self._items = list(items)

            def count(self):
                return len(self._items)

            def takeAt(self, idx):
                return self._items.pop(0)

            def setParent(self, parent):
                raise RuntimeError("setParent")

            def deleteLater(self):
                pass

        class _Item:
            def __init__(self, w=None, lay=None):
                self._w, self._lay = w, lay

            def widget(self):
                return self._w

            def layout(self):
                return self._lay

        win._clear_layout(_L([_Item(w=_W()), _Item(lay=_L([]))]))


def _collect_labels(layout):
    out = []

    def walk(lay):
        for i in range(lay.count()):
            item = lay.itemAt(i)
            w = item.widget()
            if w is not None and hasattr(w, "text"):
                out.append(w.text())
            child = item.layout()
            if child is not None:
                walk(child)

    walk(layout)
    return "\n".join(out)


if __name__ == "__main__":
    unittest.main(verbosity=2)
