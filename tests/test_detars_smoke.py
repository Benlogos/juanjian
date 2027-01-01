# -*- coding: utf-8 -*-
"""B3-5 DeTars 冒烟工具：静态兼容与 GPU/CPU 对比逻辑。"""
from __future__ import annotations

import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from tools import detars_smoke as S


class DetarsSmokeTests(unittest.TestCase):
    def test_compare_runs(self):
        a = {"auto": [{"text": "林某甲", "kind": "person"}], "review": []}
        b = {"auto": [{"kind": "person", "text": "林某甲"}], "review": []}   # 键序不同不算差异
        gpu = {"ok": True, "cand": a, "elapsed_s": 3.2}
        cpu = {"ok": True, "cand": b, "elapsed_s": 5.0}
        self.assertEqual(S.compare_runs(gpu, cpu), [])
        b2 = {"auto": [{"text": "周某甲", "kind": "person"}], "review": []}
        diffs = S.compare_runs(gpu, {"ok": True, "cand": b2})
        self.assertTrue(any("auto 候选不一致" in d for d in diffs))
        self.assertTrue(any("GPU 运行失败" in d for d in S.compare_runs({"ok": False, "error": "x"}, cpu)))
        self.assertTrue(any("CPU 运行失败" in d for d in S.compare_runs(gpu, {"ok": False, "error": "y"})))

    def test_find_py_and_dml_detection(self):
        with tempfile.TemporaryDirectory() as td:
            # venv 布局
            p1 = os.path.join(td, "env", "Scripts", "python.exe")
            os.makedirs(os.path.dirname(p1))
            open(p1, "wb").close()
            self.assertEqual(S.find_py(td, "env"), p1)
            self.assertFalse(S.main_env_has_dml(p1))
            capi = os.path.join(td, "env", "Lib", "site-packages", "onnxruntime", "capi")
            os.makedirs(capi, exist_ok=True)
            open(os.path.join(capi, "DirectML.dll"), "wb").close()
            self.assertTrue(S.main_env_has_dml(p1))
            # 便携布局 env/python.exe
            p2 = os.path.join(td, "pii-env", "python.exe")
            os.makedirs(os.path.dirname(p2), exist_ok=True)
            open(p2, "wb").close()
            self.assertEqual(S.find_py(td, "pii-env"), p2)
            self.assertEqual(S.find_py(td, "nope"), None)

    def test_static_checks_handles_missing_runtimes(self):
        with tempfile.TemporaryDirectory() as td:
            checks, info = S.static_checks(td)
            self.assertFalse(checks[0]["ok"])
            self.assertFalse(checks[1]["ok"])
            self.assertTrue(any(not c["ok"] for c in checks))


if __name__ == "__main__":
    unittest.main()
