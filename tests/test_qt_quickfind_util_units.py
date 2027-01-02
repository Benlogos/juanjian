# -*- coding: utf-8 -*-
"""ui_qt/quickfind_util.py 覆盖率尾数（Batch 28）：make_hit_crop 边界 / 剪贴板封装 / _record_oplog。"""
from __future__ import annotations

import os
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

try:
    import PySide6  # noqa: F401
    HAS_QT = True
except Exception:  # pragma: no cover
    HAS_QT = False


@unittest.skipUnless(HAS_QT, "未安装 PySide6")
class QuickFindUtilEdgeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from ui_qt import app as qt_app
        cls.app = qt_app.create_application([sys.argv[0]], enable_exception_hook=False)

    def setUp(self):
        from tests.qt_cleanup import snapshot_widgets
        self._qt_snapshot = snapshot_widgets()

    def tearDown(self):
        from tests.qt_cleanup import cleanup_new_widgets
        cleanup_new_widgets(self._qt_snapshot)

    def test_make_hit_crop_skips_invalid_boxes_and_degenerate_rect(self):
        from PIL import Image
        from ui_qt import quickfind_util as U
        img = Image.new("RGB", (20, 20), "white")
        # 非法 bbox 全被跳过（len!=4 / 非数字 / 反向 / dict 无 bbox / 空）→ 无 rects → 整页
        out = U.make_hit_crop(img, [{"bbox": [0.1, 0.2, 0.3]}, [0.1, "x", 0.5, 0.5],
                                     [0.6, 0.1, 0.4, 0.5], None, []], pad=2)
        self.assertEqual(out.size, (20, 20))
        # 10x10 图上 0.9→0.95 int 后同点 → rx1<=rx0 / ry1<=ry0 兜底 + 最小宽高
        out2 = U.make_hit_crop(Image.new("RGB", (10, 10), "white"),
                               [(0.9, 0.9, 0.95, 0.95)], pad=0)
        self.assertIsNotNone(out2)

    def test_clipboard_and_copy_image(self):
        from PIL import Image
        from ui_qt import quickfind_util as U
        with mock.patch.object(U, "get_clipboard", return_value=None) as gc:
            self.assertIsNone(U._clipboard())
        self.assertTrue(gc.called)
        with mock.patch.object(U, "_clipboard", return_value=None):
            ok, err = U.copy_image_to_clipboard(Image.new("RGB", (4, 4)))
        self.assertFalse(ok)
        self.assertIn("剪贴板", err)
        fake = mock.MagicMock()
        with mock.patch.object(U, "_clipboard", return_value=fake), \
                mock.patch.object(U, "_pil_to_qimage", return_value="IMG"):
            self.assertEqual(U.copy_image_to_clipboard(Image.new("RGB", (4, 4))), (True, ""))
        fake.setImage.assert_called_once_with("IMG")
        with mock.patch.object(U, "_clipboard", side_effect=RuntimeError("bang")):
            ok2, err2 = U.copy_image_to_clipboard(Image.new("RGB", (4, 4)))
        self.assertFalse(ok2)
        self.assertIn("bang", err2)

    def test_record_oplog_enabled_record_and_error(self):
        from ui_qt import quickfind_util as U
        with mock.patch.object(U.oplog, "ENABLED", False):
            U._record_oplog("k", "t", "s")
        with mock.patch.object(U.oplog, "ENABLED", True), \
                mock.patch.object(U.oplog, "record") as rec:
            U._record_oplog("k", "t", "s", {"a": 1})
        rec.assert_called_once_with("k", "t", "s", {"a": 1})
        with mock.patch.object(U.oplog, "ENABLED", True), \
                mock.patch.object(U.oplog, "record", side_effect=RuntimeError("x")):
            U._record_oplog("k", "t", "s")      # 抛错被吞


if __name__ == "__main__":
    unittest.main()
