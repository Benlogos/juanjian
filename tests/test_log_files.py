# -*- coding: utf-8 -*-
"""log_files 统一日志工具（P3-4）：路径登记 / 追加+时间戳 / 大小轮转 / 工具日志保留。"""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import log_files


class LogFilesTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        p = mock.patch.object(log_files.paths, "log_dir", return_value=self.tmp.name)
        p.start()
        self.addCleanup(p.stop)

    def test_log_path_names_and_registry(self):
        self.assertEqual(log_files.log_path("gui"), os.path.join(self.tmp.name, "gui_errors.log"))
        self.assertEqual(log_files.log_path("shutdown"), os.path.join(self.tmp.name, "shutdown.log"))
        self.assertEqual(log_files.log_path("custom.log"), os.path.join(self.tmp.name, "custom.log"))

    def test_append_log_creates_dir_and_stamps(self):
        nested = os.path.join(self.tmp.name, "sub")
        with mock.patch.object(log_files.paths, "log_dir", return_value=nested):
            self.assertTrue(log_files.append_log("gui", "第一行"))
            self.assertTrue(log_files.append_log("gui", "x\ny", stamp=True))
        with open(os.path.join(nested, "gui_errors.log"), encoding="utf-8") as fh:
            text = fh.read()
        self.assertIn("第一行", text)
        self.assertRegex(text, r"\[\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\] x")

    def test_rotate_keeps_backups(self):
        path = os.path.join(self.tmp.name, "big.log")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("x" * 200)
        self.assertTrue(log_files.rotate(path, max_bytes=100, backups=2))
        self.assertTrue(os.path.isfile(path + ".1"))
        # 再轮一次：.1 → .2
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("y" * 200)
        self.assertTrue(log_files.rotate(path, max_bytes=100, backups=2))
        self.assertTrue(os.path.isfile(path + ".2"))
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("ok")
        self.assertFalse(log_files.rotate(path, max_bytes=100, backups=2))
        self.assertFalse(log_files.rotate(os.path.join(self.tmp.name, "missing.log")))
        self.assertFalse(log_files.rotate(path, max_bytes=0))

    def test_append_rotates_over_limit(self):
        p = log_files.log_path("oplog")
        with open(p, "w", encoding="utf-8") as fh:
            fh.write("a" * 100)
        self.assertTrue(log_files.append_log("oplog", "b" * 30, max_bytes=50))
        self.assertTrue(os.path.isfile(p + ".1"))
        with open(p, encoding="utf-8") as fh:
            self.assertEqual(fh.read().strip(), "b" * 30)

    def test_append_failure_swallowed(self):
        with mock.patch("builtins.open", side_effect=OSError("ro")):
            self.assertFalse(log_files.append_log("gui", "x"))
        with mock.patch.object(log_files.os, "makedirs", side_effect=OSError("ro")):
            self.assertFalse(log_files.append_log("gui", "x"))

    def test_tools_log_dir_and_prune(self):
        d = log_files.tools_log_dir()
        self.assertEqual(d, os.path.join(self.tmp.name, "tools"))
        os.makedirs(d, exist_ok=True)
        for i in range(5):
            p = os.path.join(d, "t%d.log" % i)
            with open(p, "w", encoding="utf-8") as fh:
                fh.write("x")
            os.utime(p, (1000 + i, 1000 + i))
        removed = log_files.prune_old_logs(d, keep=2)
        self.assertEqual(removed, 3)
        self.assertEqual(sorted(os.listdir(d)), ["t3.log", "t4.log"])
        self.assertEqual(log_files.prune_old_logs(d, keep=10), 0)   # 不足 keep → 不删
        self.assertEqual(log_files.prune_old_logs(d, keep=0), 0)
        self.assertEqual(log_files.prune_old_logs(os.path.join(self.tmp.name, "nope")), 0)


    def test_prune_old_logs_errors_swallowed(self):
        d = log_files.tools_log_dir()
        os.makedirs(d, exist_ok=True)
        for i in range(3):
            p = os.path.join(d, "x%d.log" % i)
            with open(p, "w", encoding="utf-8") as fh:
                fh.write("x")
            os.utime(p, (1000 + i, 1000 + i))
        with mock.patch.object(log_files.os, "remove", side_effect=OSError("ro")):
            self.assertEqual(log_files.prune_old_logs(d, keep=1), 0)
        with mock.patch.object(log_files.os, "listdir", side_effect=OSError("ro")):
            self.assertEqual(log_files.prune_old_logs(d, keep=1), 0)

    def test_rotate_errors_swallowed(self):
        path = os.path.join(self.tmp.name, "big2.log")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("x" * 50)
        with mock.patch.object(log_files.os, "replace", side_effect=OSError("ro")):
            self.assertFalse(log_files.rotate(path, max_bytes=10, backups=1))


if __name__ == "__main__":
    unittest.main()
