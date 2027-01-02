# -*- coding: utf-8 -*-
"""P3-5 关键路径失败可见（无头部分）：操作记录旁路失败上报与读取失败留痕。"""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import activity_log
import paths


class P3VisibilityUnitTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self._old_err = activity_log.LAST_ERROR
        activity_log.LAST_ERROR = ""
        p = mock.patch.object(paths, "home_dir", return_value=self.tmp.name)
        p.start()
        self.addCleanup(p.stop)

    def tearDown(self):
        activity_log.LAST_ERROR = self._old_err

    def test_note_error_updates_last_error_and_logs(self):
        activity_log.note_error("操作记录写入失败（测试）：boom")
        self.assertIn("boom", activity_log.last_error())
        logp = os.path.join(self.tmp.name, "logs", "oplog_errors.log")
        with open(logp, encoding="utf-8") as fh:
            text = fh.read()
        self.assertIn("操作记录写入失败（测试）：boom", text)

    def test_read_failure_is_noted_and_returns_empty(self):
        logp = os.path.join(self.tmp.name, "操作记录.jsonl")
        with open(logp, "w", encoding="utf-8") as fh:
            fh.write("{}")
        with mock.patch.object(activity_log.secure_store, "read_text",
                               side_effect=OSError("磁盘坏了")):
            self.assertEqual(activity_log.load_records(limit=0), [])
        err = activity_log.last_error()
        self.assertIn("读取操作记录失败", err)
        self.assertIn("磁盘坏了", err)
        with open(os.path.join(self.tmp.name, "logs", "oplog_errors.log"),
                  encoding="utf-8") as fh:
            self.assertIn("读取操作记录失败", fh.read())


if __name__ == "__main__":
    unittest.main()
