# -*- coding: utf-8 -*-
"""ui_qt/pdf_redact_dialog.py 单元覆盖补充（覆盖率尾数：扫描/失败/关闭/结果分支）。"""
from __future__ import annotations

import os
import sys
import tempfile
import time
import types
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
from tests.qt_cleanup import snapshot_widgets, cleanup_new_widgets  # noqa: E402

try:
    import PySide6  # noqa: F401
    from PySide6 import QtWidgets
    HAS_QT = True
except Exception:
    HAS_QT = False


class _NoTextLayer(Exception):
    pass


def _fake_redact(candidates=None, redact_result=None):
    return types.SimpleNamespace(
        NoTextLayer=_NoTextLayer,
        candidates=mock.Mock(return_value=candidates if candidates is not None else []),
        redact_pdf=mock.Mock(return_value=redact_result or {"pdf": "", "note": "",
                                                           "safe": True, "msg": "",
                                                           "pages": [], "res": None}),
    )


def _fake_scan(scan_candidates=None, redact_result=None):
    return types.SimpleNamespace(
        scan_candidates=mock.Mock(return_value=scan_candidates or []),
        redact_scan=mock.Mock(return_value=redact_result or {"pdf": "", "note": "",
                                                            "safe": True, "msg": "",
                                                            "pages": [], "res": None}),
    )


@unittest.skipUnless(HAS_QT, "未安装 PySide6")
class QtPdfRedactDialogUnitsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from ui_qt import app as qt_app
        cls.app = qt_app.create_application([sys.argv[0]], enable_exception_hook=False)

    def setUp(self):
        self._qt_snapshot = snapshot_widgets()
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        self.pdf = os.path.join(self.root, "扫描件.pdf")
        with open(self.pdf, "wb") as fh:
            fh.write(b"%PDF-1.4\n")
        self._dialogs = []

    def tearDown(self):
        for dlg in self._dialogs:
            try:
                dlg._allow_close = True
                dlg.close()
            except Exception:
                pass
        self._dialogs = []
        self.tmp.cleanup()
        cleanup_new_widgets(self._qt_snapshot)

    def _make(self, redact=None, scan=None, **kw):
        from ui_qt.pdf_redact_dialog import PdfRedactDialog
        with mock.patch("ui_qt.pdf_redact_dialog.QtCore.QTimer.singleShot"):
            dlg = PdfRedactDialog(None, self.pdf, redact_module=redact or _fake_redact(),
                                  scan_module=scan, **kw)
        dlg._poll_timer.stop()
        self._dialogs.append(dlg)
        return dlg

    def _drain(self, dlg, pred, timeout=2.0):
        deadline = time.time() + timeout
        while time.time() < deadline:
            dlg._poll()
            if pred():
                return True
            time.sleep(0.01)
        return False

    def test_lazy_import_branch_and_launch_failure(self):
        from ui_qt.pdf_redact_dialog import PdfRedactDialog
        fake_mod = _fake_redact()
        with mock.patch.dict(sys.modules, {"redact_pdf": fake_mod}), \
                mock.patch("ui_qt.pdf_redact_dialog.QtCore.QTimer.singleShot"):
            dlg = PdfRedactDialog(None, self.pdf)
        dlg._poll_timer.stop()
        self._dialogs.append(dlg)
        self.assertIs(dlg._redact, fake_mod)

        def boom():
            raise RuntimeError("launch boom")

        dlg._launch(boom)
        self.assertTrue(self._drain(dlg, lambda: "打码未完成" in dlg.status_label.text()))
        self.assertEqual(dlg.error, "RuntimeError('launch boom')")

    def test_scan_work_failure_branches(self):
        redact = _fake_redact()
        redact.candidates.side_effect = _NoTextLayer("no text")
        scan = _fake_scan()
        scan.scan_candidates.side_effect = RuntimeError("scan boom")
        dlg = self._make(redact=redact, scan=scan)
        dlg._scan_work()
        items = []
        while not dlg.q.empty():
            items.append(dlg.q.get_nowait())
        self.assertEqual(items[-1][0], "fail")
        self.assertEqual(items[-1][2], "scan boom")

        redact2 = _fake_redact()
        redact2.candidates.side_effect = RuntimeError("generic boom")
        dlg2 = self._make(redact=redact2, scan=scan)
        dlg2._scan_work()
        kind2, _gen2, msg2 = dlg2.q.get_nowait()
        self.assertEqual((kind2, msg2), ("fail", "generic boom"))

        # OCR 不可用（scan_module=None）→ 原始异常直接报失败
        redact3 = _fake_redact()
        redact3.candidates.side_effect = _NoTextLayer("no text")
        dlg3 = self._make(redact=redact3, scan=None)
        dlg3._scan_work()
        kind3, _gen3, msg3 = dlg3.q.get_nowait()
        self.assertEqual((kind3, msg3), ("fail", "no text"))

    def test_toggle_keep_and_clear_and_edit_rules(self):
        edited = []
        dlg = self._make(on_edit_rules=edited.append)
        dlg.candidates = [{"raw": "张三", "label": "姓名", "count": 1},
                          {"raw": "", "label": "空", "count": 1}]
        dlg.busy = True
        dlg.toggle_selected_keep()               # 忙碌直接返回
        dlg.busy = False
        dlg.toggle_selected_keep()               # 无选中行返回
        dlg.table.set_rows(dlg._candidate_rows())
        dlg.table.select_row(0)
        dlg.toggle_selected_keep()               # 加入保留
        self.assertEqual(dlg.kept_terms, {"张三"})
        dlg.toggle_selected_keep()               # 再点恢复自动
        self.assertEqual(dlg.kept_terms, set())
        dlg.clear_kept()                         # 空集合早退
        dlg.table.select_row(1)
        dlg.toggle_selected_keep()               # 空 raw 跳过
        self.assertEqual(dlg.kept_terms, set())
        dlg.kept_terms = {"张三"}
        dlg.busy = True
        dlg.clear_kept()                         # 忙碌早退
        dlg.busy = False
        dlg.clear_kept()                         # 清空
        self.assertEqual(dlg.kept_terms, set())
        # 编辑规则：忙碌早退 / 正常回调
        dlg.busy = True
        dlg._edit_rules()
        dlg.busy = False
        dlg._edit_rules()
        self.assertEqual(edited, [dlg.pdf_path])

    def test_start_redact_guards_confirm_cancel_and_worker_failure(self):
        dlg = self._make()
        dlg.busy = True
        dlg.start_redact(confirm=False)          # 忙碌早退
        dlg.busy = False
        dlg.start_redact(confirm=False)          # 无候选早退
        dlg.candidates = [{"raw": "张三", "label": "姓名", "count": 1}]
        with mock.patch("ui_qt.pdf_redact_dialog.ModalDialog.confirm", return_value=False):
            dlg.start_redact()                   # 确认取消
        self.assertFalse(dlg.busy)
        # worker 抛异常 → fail 事件 → 渲染失败状态
        dlg._redact.redact_pdf.side_effect = RuntimeError("render boom")
        dlg.start_redact(confirm=False)
        self.assertTrue(self._drain(dlg, lambda: "打码未完成" in dlg.status_label.text()))
        self.assertIn("render boom", dlg.error)

    def test_poll_old_generation_empty_candidates_and_fail(self):
        dlg = self._make()
        dlg._task_gen = 5
        dlg.q.put(("cands", 4, [{"raw": "旧"}], False))
        dlg.q.put(("cands", 5, [], False))
        dlg._poll()
        self.assertEqual(dlg.candidates, [])
        self.assertIn("没有找到可打码的内容", dlg.status_label.text())
        dlg.q.put(("fail", 5, "poll boom"))
        dlg._poll()
        self.assertIn("打码未完成", dlg.status_label.text())

    def test_render_failed_hidden_on_done_calls_callback_and_closes(self):
        done = []
        dlg = self._make(on_done=done.append)
        dlg._hide_on_done = True
        dlg._rendering = True
        dlg.q.put(("fail", dlg._task_gen, "hidden boom"))
        dlg._poll()
        self.assertEqual(done[-1]["safe"], False)
        self.assertIn("hidden boom", done[-1]["msg"])
        self.assertTrue(dlg._allow_close)

    def test_on_done_callback_failure_is_swallowed(self):
        def broken(_res):
            raise RuntimeError("callback boom")

        dlg = self._make(on_done=broken)
        dlg._hide_on_done = True
        dlg.q.put(("done", dlg._task_gen, {"pdf": "", "note": "", "safe": True,
                                           "msg": "", "pages": [], "res": None}))
        dlg._poll()                              # 完成回调抛异常也不影响收尾
        self.assertTrue(dlg._allow_close)
        dlg2 = self._make(on_done=broken)
        dlg2._hide_on_done = True
        dlg2.q.put(("fail", dlg2._task_gen, "boom"))
        dlg2._poll()                             # 失败回调抛异常同样兜底
        self.assertTrue(dlg2._allow_close)

    def test_show_result_watermark_erased_and_repolish_failure(self):
        dlg = self._make()
        res = {"pdf": os.path.join(self.root, "成品.pdf"), "note": "说明.md", "safe": True,
               "msg": "", "pages": [{"wm": [1, 2], "rects": []}],
               "stats": {"wm_erased": 2, "wm_fallback": 1},
               "res": types.SimpleNamespace(spans=[1, 2, 3])}
        with mock.patch("ui_qt.pdf_redact_dialog.theme.repolish",
                        side_effect=RuntimeError("repolish fail")):
            dlg._show_result(res)
        self.assertIn("斜排水印擦净 2 处", dlg.status_label.text())
        self.assertIn("擦不掉回退黑块 1 处", dlg.status_label.text())
        self.assertIn("自检通过", dlg.result_label.text())

    def test_done_timer_failure_reject_and_close_event_paths(self):
        dlg = self._make()
        with mock.patch.object(dlg._poll_timer, "stop", side_effect=RuntimeError("timer")):
            dlg.done(QtWidgets.QDialog.Accepted)       # stop 异常被吞
        # 渲染中 reject → 转 close（不直接丢弃）
        dlg2 = self._make()
        dlg2._rendering = True
        dlg2._allow_close = False
        with mock.patch.object(dlg2, "close") as close_mock:
            dlg2.reject()
        self.assertTrue(close_mock.called)
        # 非渲染态 reject → 作废在途任务 + 允许关闭
        dlg3 = self._make()
        gen_before = dlg3._task_gen
        dlg3.reject()
        self.assertEqual(dlg3._task_gen, gen_before + 1)
        self.assertTrue(dlg3._allow_close)
        # closeEvent：已允许关闭 → 直接 accept
        dlg4 = self._make()
        dlg4._allow_close = True
        ev = types.SimpleNamespace(accept=mock.Mock(), ignore=mock.Mock())
        dlg4.closeEvent(ev)
        self.assertTrue(ev.accept.called)


if __name__ == "__main__":
    unittest.main()
