# -*- coding: utf-8 -*-
"""工程债仪表（tools/debt_report.py）：只读统计口径回归。"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from tools import debt_report


class DebtReportTests(unittest.TestCase):
    def test_collect_real_repo_has_expected_shape_and_positive_numbers(self):
        d = debt_report.collect(ROOT, top=5, func_threshold=100)
        self.assertEqual(set(d["groups"]),
                         {"core_root", "ui_qt", "juanjian_app", "tools", "tests"})
        self.assertGreater(d["groups"]["core_root"]["files"], 10)
        self.assertGreater(d["groups"]["tests"]["loc"], 1000)
        self.assertGreater(d["test_functions"], 300)
        self.assertEqual(d["bare_except_total"], 0)
        self.assertGreater(d["except_exception_total"], 100)
        self.assertTrue(d["largest_files"])
        self.assertLessEqual(len(d["largest_files"]), 5)
        self.assertIn("paths.py", d["mypy_files"])
        self.assertIn("juanjian_app/lifecycle.py", d["mypy_files"])

    def test_collect_synthetic_tree(self):
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, "big.py"), "w", encoding="utf-8") as fh:
                fh.write("# TODO: x\ndef f():\n    try:\n        pass\n"
                         "    except Exception:\n        pass\n")
            os.makedirs(os.path.join(tmp, "tests"))
            with open(os.path.join(tmp, "tests", "test_x.py"), "w", encoding="utf-8") as fh:
                fh.write("def test_a():\n    pass\n")
            os.makedirs(os.path.join(tmp, "ui_qt"))
            with open(os.path.join(tmp, "ui_qt", "v.py"), "w", encoding="utf-8") as fh:
                fh.write("def g():\n    return 1\n")
            d = debt_report.collect(tmp, top=5, func_threshold=1)
            self.assertEqual(d["groups"]["ui_qt"]["files"], 1)
            self.assertEqual(d["except_exception_total"], 1)
            self.assertEqual(d["marks"]["todo"], 1)
            self.assertEqual(d["test_functions"], 1)
            self.assertEqual(d["large_functions_200"], 0)

    def test_cli_json_and_text(self):
        script = os.path.join(ROOT, "tools", "debt_report.py")
        r = subprocess.run([sys.executable, script, "--json", "--top", "3"],
                           cwd=ROOT, capture_output=True, text=True,
                           encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        data = json.loads(r.stdout)
        self.assertIn("groups", data)
        self.assertEqual(len(data["largest_files"]), 3)
        r2 = subprocess.run([sys.executable, script, "--top", "3"],
                            cwd=ROOT, capture_output=True, text=True,
                            encoding="utf-8", timeout=60)
        self.assertEqual(r2.returncode, 0, r2.stderr)
        self.assertIn("工程债仪表", r2.stdout)
        # 英文 locale / CI（cp1252 stdout）不能 UnicodeEncodeError
        env = dict(os.environ)
        env["PYTHONIOENCODING"] = "cp1252"
        r3 = subprocess.run([sys.executable, script, "--top", "3"], cwd=ROOT, env=env,
                            capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(r3.returncode, 0, r3.stderr)
        self.assertIn("工程债仪表", r3.stdout)


if __name__ == "__main__":
    unittest.main()
