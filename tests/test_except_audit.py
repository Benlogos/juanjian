# -*- coding: utf-8 -*-
"""tools/except_audit.py（P3 except Exception 审计与棘轮）的回归。"""
from __future__ import annotations

import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from tools import except_audit  # noqa: E402


class ExceptAuditTests(unittest.TestCase):
    def test_scan_and_summary_shape(self):
        items = except_audit.scan()
        summary = except_audit.summarize(items)
        self.assertGreater(summary["total"], 0)
        self.assertEqual(summary["bare"], 0)
        for it in items:
            self.assertIn(it["category"], {
                "annotated_log", "annotated_comment", "unannotated_pass",
                "unannotated_exit", "unannotated_other"})

    def test_current_tree_passes_baseline(self):
        summary = except_audit.summarize(except_audit.scan())
        self.assertEqual(except_audit.check(summary, except_audit.load_baseline()), [])

    def test_check_flags_regression(self):
        base = {"total": 1, "unannotated": 0, "unannotated_by_file": {}}
        summary = {"total": 2, "unannotated": 1, "unannotated_by_file": {"x.py": 1}}
        problems = except_audit.check(summary, base)
        self.assertTrue(any("总数" in p for p in problems))
        self.assertTrue(any("未注记" in p for p in problems))
        self.assertTrue(any("x.py" in p for p in problems))

    def test_scan_classifies_silent_and_annotated(self):
        src = (
            "def silent():\n"
            "    try:\n"
            "        1 / 0\n"
            "    except Exception:\n"
            "        pass\n"
            "\n"
            "def with_comment():\n"
            "    try:\n"
            "        1 / 0\n"
            "    except Exception:  # 兜底：注释\n"
            "        pass\n"
            "\n"
            "def with_log(log):\n"
            "    try:\n"
            "        1 / 0\n"
            "    except Exception:\n"
            "        log('ignored')\n"
        )
        with tempfile.TemporaryDirectory() as td:
            with open(os.path.join(td, "sample_mod.py"), "w", encoding="utf-8") as fh:
                fh.write(src)
            items = except_audit.scan(td)
        cats = sorted(it["category"] for it in items)
        self.assertEqual(cats, ["annotated_comment", "annotated_log", "unannotated_pass"])
        summary = except_audit.summarize(items)
        self.assertEqual((summary["total"], summary["unannotated"]), (3, 1))

    def test_note_error_and_append_log_count_as_log(self):
        """P3-5 日志口也算法定的「有日志」：activity_log.note_error / log_files.append_log。"""
        src = (
            "def f(oplog):\n"
            "    try:\n"
            "        1 / 0\n"
            "    except Exception as exc:\n"
            "        oplog.note_error('x: %r' % (exc,))\n"
            "\n"
            "def g(log_files):\n"
            "    try:\n"
            "        1 / 0\n"
            "    except Exception:\n"
            "        log_files.append_log('gui', 'y')\n"
        )
        with tempfile.TemporaryDirectory() as td:
            with open(os.path.join(td, "m.py"), "w", encoding="utf-8") as fh:
                fh.write(src)
            items = except_audit.scan(td)
        self.assertEqual([it["category"] for it in items],
                         ["annotated_log", "annotated_log"])


if __name__ == "__main__":
    unittest.main()
