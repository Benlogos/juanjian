# -*- coding: utf-8 -*-
"""CI 单测入口 tools/test_runner.py：命令组装 / --coverage 参数 / CI 接线回归。"""
from __future__ import annotations

import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from tools import test_runner


class TestRunnerCmdTests(unittest.TestCase):
    def test_build_cmd_default_discovers_tests(self):
        cmd = test_runner.build_cmd([])
        self.assertEqual(cmd[:4], [sys.executable, "-m", "unittest", "discover"])
        self.assertEqual(cmd[4:6], ["-s", "tests"])
        self.assertEqual(len(cmd), 6)

    def test_build_cmd_passthrough_targets(self):
        cmd = test_runner.build_cmd(["tests.test_paths"])
        self.assertEqual(cmd, [sys.executable, "-m", "unittest", "tests.test_paths"])
        self.assertNotIn("coverage", " ".join(cmd))

    def test_coverage_flag_wraps_unittest(self):
        extra, use_cov = test_runner.parse_args(["--coverage", "--", "tests.test_paths"])
        self.assertTrue(use_cov)
        self.assertEqual(extra, ["tests.test_paths"])
        cmd = test_runner.build_cmd(extra, coverage=True)
        self.assertEqual(cmd[:6], [sys.executable, "-m", "coverage", "run", "--source=.", "-m"])
        self.assertEqual(cmd[6:], ["unittest", "tests.test_paths"])
        cmd_all = test_runner.build_cmd([], coverage=True)
        self.assertEqual(cmd_all[-3:], ["discover", "-s", "tests"])

    def test_parse_args_without_coverage(self):
        extra, use_cov = test_runner.parse_args(["tests.test_paths"])
        self.assertFalse(use_cov)
        self.assertEqual(extra, ["tests.test_paths"])

    def test_ci_test_job_runs_coverage_and_reports(self):
        with open(os.path.join(ROOT, ".github", "workflows", "ci.yml"), encoding="utf-8") as fh:
            ci = fh.read()
        self.assertIn("tools/test_runner.py --coverage", ci)
        self.assertIn("python -m coverage report", ci)
        self.assertIn("python -m pip install -r requirements-dev.txt", ci)


if __name__ == "__main__":
    unittest.main()
