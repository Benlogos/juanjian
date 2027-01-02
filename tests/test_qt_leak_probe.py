# -*- coding: utf-8 -*-
"""tools/qt_leak_probe.py + tests/qt_cleanup.py 的回归（widget 泄漏探针与清理 helper）。"""
from __future__ import annotations

import contextlib
import io
import os
import subprocess
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from tools import qt_leak_probe  # noqa: E402

try:
    from PySide6 import QtWidgets
    HAS_QT = True
except Exception:
    HAS_QT = False


class QtLeakProbeTests(unittest.TestCase):
    def test_discover_modules_lists_flat_test_files(self):
        mods = qt_leak_probe.discover_modules()
        self.assertIn("tests.test_paths", mods)
        self.assertIn("tests.test_qt_leak_probe", mods)
        self.assertEqual(mods, sorted(mods))

    def test_module_run_returns_zero(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = qt_leak_probe.main(["--module", "tests.test_paths", "--jobs", "1"])
        self.assertEqual(rc, 0)
        self.assertIn("tests.test_paths", buf.getvalue())

    def test_threshold_gate_fails_when_module_over_limit(self):
        fake = {"module": "tests.test_a", "tests": 1, "failed": 0, "sec": 0.1,
                "widgets": 500, "top_level": 3}
        with mock.patch.object(qt_leak_probe, "probe_one", return_value=fake):
            with contextlib.redirect_stdout(io.StringIO()):
                rc = qt_leak_probe.main(["--module", "tests.test_a", "--jobs", "1",
                                          "--threshold", "200"])
        self.assertEqual(rc, 1)

    def test_threshold_gate_passes_under_limit(self):
        fake = {"module": "tests.test_a", "tests": 1, "failed": 0, "sec": 0.1,
                "widgets": 10, "top_level": 1}
        with mock.patch.object(qt_leak_probe, "probe_one", return_value=fake):
            with contextlib.redirect_stdout(io.StringIO()):
                rc = qt_leak_probe.main(["--module", "tests.test_a", "--jobs", "1",
                                          "--threshold", "200"])
        self.assertEqual(rc, 0)

    def test_inner_propagates_failure_exit_code(self):
        # --inner 供 test_runner 并行模式复用：失败必须返回非零（不能像老探针那样恒 0）
        proc = subprocess.run(
            [sys.executable, os.path.join(ROOT, "tools", "qt_leak_probe.py"),
             "--inner", "tests.test_does_not_exist_xyz"],
            capture_output=True, cwd=ROOT, timeout=120)
        self.assertEqual(proc.returncode, 1)
        out = proc.stdout.decode("utf-8", "replace")
        self.assertIn("PROBE_JSON:", out)
        self.assertIn('"failed": 1', out)

    def test_cp1252_stdout_does_not_break_chinese_output(self):
        # CI 的 Windows runner 是 cp1252 stdout：main() 必须先 reconfigure 到 utf-8 再打印中文
        env = dict(os.environ)
        env["PYTHONIOENCODING"] = "cp1252"
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        proc = subprocess.run(
            [sys.executable, os.path.join(ROOT, "tools", "qt_leak_probe.py"),
             "--module", "tests.test_paths", "--jobs", "1"],
            capture_output=True, env=env, cwd=ROOT, timeout=120)
        self.assertEqual(proc.returncode, 0, proc.stderr[-500:])
        self.assertIn("tests.test_paths", proc.stdout.decode("utf-8", "replace"))


@unittest.skipUnless(HAS_QT, "未安装 PySide6")
class QtCleanupTests(unittest.TestCase):
    def test_snapshot_and_cleanup_removes_new_top_level_widgets(self):
        from tests.qt_cleanup import snapshot_widgets, cleanup_new_widgets
        app = QtWidgets.QApplication.instance()
        if app is None:
            app = QtWidgets.QApplication(sys.argv[:1])
        before = snapshot_widgets()
        win = QtWidgets.QWidget()
        QtWidgets.QLabel("x", win)
        self.assertGreater(len(snapshot_widgets()) - len(before), 0)
        removed = cleanup_new_widgets(before)
        self.assertGreaterEqual(removed, 1)
        self.assertEqual(len(snapshot_widgets()) - len(before), 0)


if __name__ == "__main__":
    unittest.main()
