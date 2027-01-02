# -*- coding: utf-8 -*-
"""CI 单测入口 tools/test_runner.py：命令组装 / --coverage 参数 / CI 接线回归。"""
from __future__ import annotations

import contextlib
import io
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
        extra, use_cov, jobs, _timeout, leak_thr = test_runner.parse_args(
            ["--coverage", "--", "tests.test_paths"])
        self.assertTrue(use_cov)
        self.assertEqual(jobs, 1)
        self.assertEqual(extra, ["tests.test_paths"])
        self.assertEqual(leak_thr, 0)
        cmd = test_runner.build_cmd(extra, coverage=True)
        self.assertEqual(cmd[:6], [sys.executable, "-m", "coverage", "run", "--source=.", "-m"])
        self.assertEqual(cmd[6:], ["unittest", "tests.test_paths"])
        cmd_all = test_runner.build_cmd([], coverage=True)
        self.assertEqual(cmd_all[-3:], ["discover", "-s", "tests"])

    def test_parse_args_without_coverage(self):
        extra, use_cov, jobs, _timeout, leak_thr = test_runner.parse_args(["tests.test_paths"])
        self.assertFalse(use_cov)
        self.assertEqual(jobs, 1)
        self.assertEqual(extra, ["tests.test_paths"])
        self.assertEqual(leak_thr, 0)

    def test_parse_args_jobs_and_timeout(self):
        extra, use_cov, jobs, timeout, leak_thr = test_runner.parse_args(
            ["--coverage", "--jobs", "4", "--timeout=120"])
        self.assertTrue(use_cov)
        self.assertEqual(jobs, 4)
        self.assertEqual(timeout, 120)
        self.assertEqual(extra, [])
        self.assertEqual(leak_thr, 0)
        # 三种写法都认
        for argv in (["-j", "3"], ["--jobs=3"], ["--jobs", "3"]):
            self.assertEqual(test_runner.parse_args(argv)[2], 3)
        # leak 阈值两种写法
        self.assertEqual(test_runner.parse_args(["--leak-threshold", "200"])[4], 200)
        self.assertEqual(test_runner.parse_args(["--leak-threshold=150"])[4], 150)

    def test_build_module_cmd_parallel_and_coverage(self):
        cmd = test_runner.build_module_cmd("tests.test_paths")
        self.assertEqual(cmd, [sys.executable, "-m", "unittest", "tests.test_paths"])
        cov = test_runner.build_module_cmd("tests.test_paths", coverage=True)
        self.assertEqual(cov[:7], [sys.executable, "-m", "coverage", "run", "--parallel-mode",
                                   "--source=.", "-m"])
        self.assertEqual(cov[7:], ["unittest", "tests.test_paths"])
        verbose = test_runner.build_module_cmd("tests.test_paths", verbose=True)
        self.assertEqual(verbose, [sys.executable, "-m", "unittest", "-v", "tests.test_paths"])
        # probe=True：同一趟跑单测 + 量 widget，CI 不再单独起探针步
        probe = test_runner.build_module_cmd("tests.test_paths", probe=True)
        self.assertEqual(probe[:2], [sys.executable, os.path.join(ROOT, "tools", "qt_leak_probe.py")])
        self.assertEqual(probe[2:], ["--inner", "tests.test_paths"])
        probe_cov = test_runner.build_module_cmd("tests.test_paths", coverage=True, probe=True)
        self.assertEqual(probe_cov[:6], [sys.executable, "-m", "coverage", "run", "--parallel-mode",
                                         "--source=."])
        self.assertEqual(probe_cov[6:], [os.path.join(ROOT, "tools", "qt_leak_probe.py"),
                                         "--inner", "tests.test_paths"])

    def test_parse_leak_extracts_probe_json(self):
        out = "noise\nPROBE_JSON:{\"module\": \"tests.test_a\", \"widgets\": 42, \"top_level\": 3}\n"
        info = test_runner.parse_leak(out)
        self.assertEqual(info["widgets"], 42)
        self.assertIsNone(test_runner.parse_leak("no marker"))
        self.assertIsNone(test_runner.parse_leak("PROBE_JSON:not-json"))

    def test_parallel_runner_leak_threshold_gate(self):
        real = test_runner._run_module
        orig_discover = test_runner.discover_modules
        marker = "PROBE_JSON:" + '{"module": "tests.test_a", "widgets": 250, "top_level": 4}'

        def fake(module, use_cov, timeout, env, root=None):
            return module, 0, "ok\n" + marker, 0.1

        test_runner.discover_modules = lambda root=None: ["tests.test_a"]
        test_runner._run_module = fake
        try:
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                rc_off = test_runner.run_parallel(1, False, 30, {})
                rc_on = test_runner.run_parallel(1, False, 30, {}, leak_threshold=200)
        finally:
            test_runner._run_module = real
            test_runner.discover_modules = orig_discover
        self.assertEqual(rc_off, 0)
        self.assertEqual(rc_on, 1)

    def test_run_capture_keeps_partial_output_on_timeout(self):
        # 超时被 kill 时 PIPE 输出会丢；临时文件方式要能读到已 flush 的内容
        cmd = [sys.executable, "-c",
               "import time; print('partial-line', flush=True); time.sleep(5)"]
        rc, out = test_runner._run_capture(cmd, 0.8, dict(os.environ))
        self.assertEqual(rc, test_runner.TIMEOUT_RC)
        self.assertIn("partial-line", out)

    def test_discover_modules_lists_flat_test_files(self):
        mods = test_runner.discover_modules()
        self.assertIn("tests.test_paths", mods)
        self.assertIn("tests.test_test_runner", mods)
        self.assertTrue(all(m.startswith("tests.test_") for m in mods))
        self.assertEqual(mods, sorted(mods))

    def test_parallel_runner_reports_failures(self):
        # 并行路径：单模块失败要回显完整输出并让整体退出码为 1（不能静默吞掉）。
        calls = []
        real = test_runner._run_module

        def fake(module, use_cov, timeout, env, root=None):
            calls.append(module)
            if module.endswith("test_bad"):
                return module, 1, "Traceback ... boom", 0.1
            return module, 0, "ok", 0.1

        orig_discover = test_runner.discover_modules
        test_runner.discover_modules = lambda root=None: ["tests.test_a", "tests.test_bad"]
        test_runner._run_module = fake
        buf = io.StringIO()
        try:
            with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
                rc = test_runner.run_parallel(2, False, 30, {})
        finally:
            test_runner._run_module = real
            test_runner.discover_modules = orig_discover
        self.assertEqual(rc, 1)
        self.assertEqual(sorted(calls), ["tests.test_a", "tests.test_bad"])
        # 失败模块必须回显完整输出，不能静默吞掉
        self.assertIn("FAILED: tests.test_bad", buf.getvalue())
        self.assertIn("Traceback ... boom", buf.getvalue())

    def test_parallel_runner_flags_resource_warnings(self):
        real = test_runner._run_module
        orig_discover = test_runner.discover_modules

        def fake(module, use_cov, timeout, env, root=None):
            return module, 0, "ResourceWarning: unclosed file", 0.1

        test_runner.discover_modules = lambda root=None: ["tests.test_a"]
        test_runner._run_module = fake
        try:
            # 门禁会打印 "ResourceWarning" 字样；stdout/stderr 都重定向，避免被外层 runner 误计一条
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                rc = test_runner.run_parallel(1, False, 30, {})
        finally:
            test_runner._run_module = real
            test_runner.discover_modules = orig_discover
        self.assertEqual(rc, 1)

    def test_ci_test_job_runs_coverage_and_reports(self):
        with open(os.path.join(ROOT, ".github", "workflows", "ci.yml"), encoding="utf-8") as fh:
            ci = fh.read()
        self.assertIn("tools/test_runner.py --coverage", ci)
        self.assertIn("python -m coverage report", ci)
        self.assertIn("python -m pip install -r requirements-dev.txt", ci)
        # widget 泄漏探针已并入单测同一趟执行，CI 不再单独起探针步
        self.assertIn("--leak-threshold 200", ci)
        self.assertNotIn("tools/qt_leak_probe.py --jobs", ci)


if __name__ == "__main__":
    unittest.main()
