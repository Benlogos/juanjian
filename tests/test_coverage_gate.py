# -*- coding: utf-8 -*-
"""覆盖率棘轮门禁 tools/coverage_gate.py：阈值读取 / 评估 / 棘轮只升不降 / CI 接线。"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from tools import coverage_gate as gate


def _payload(overall, files):
    return {"totals": {"percent_covered": overall},
            "files": {k: {"summary": {"percent_covered": v}} for k, v in files.items()}}


class CoverageGateTests(unittest.TestCase):
    def test_thresholds_file_has_expected_shape(self):
        overall, modules = gate.load_thresholds()
        self.assertGreater(overall, 70)
        self.assertLessEqual(overall, 100)
        for name in ("secure_store.py", "review_export.py", "entity_resolution.py", "quickfind.py"):
            self.assertIn(name, modules)
            self.assertGreater(modules[name], 80)
            self.assertLessEqual(modules[name], 100)

    def test_evaluate_pass_and_fail(self):
        payload = _payload(80.0, {"secure_store.py": 90.5, "review_export.py": 88.0})
        rows = gate.evaluate(payload, 79, {"secure_store.py": 90, "review_export.py": 88})
        self.assertTrue(all(r[4] for r in rows))
        self.assertEqual(rows[0][:2], ("overall", "TOTAL"))
        # 整体跌破
        rows = gate.evaluate(_payload(78.9, {"secure_store.py": 90.5}), 79, {"secure_store.py": 90})
        self.assertFalse(rows[0][4])
        # 模块跌破
        rows = gate.evaluate(_payload(80.0, {"secure_store.py": 89.9}), 79, {"secure_store.py": 90})
        self.assertFalse(rows[1][4])
        # 模块在报告里缺失 → 失败（actual=None）
        rows = gate.evaluate(_payload(80.0, {}), 79, {"secure_store.py": 90})
        self.assertFalse(rows[1][4])
        self.assertIsNone(rows[1][2])
        # 反斜杠路径也认
        rows = gate.evaluate(_payload(80.0, {"ui_qt\\quickfind.py": 84.0}), 79,
                             {"ui_qt/quickfind.py": 80})
        self.assertTrue(rows[1][4])

    def test_tighten_only_raises_with_floor(self):
        payload = _payload(79.65, {"secure_store.py": 90.45, "review_export.py": 88.55})
        overall, modules, changed = gate.tighten(
            payload, 79, {"secure_store.py": 89, "review_export.py": 88})
        self.assertEqual(overall, 79)                       # floor(79.65)=79，不比旧 79 大 → 不动
        self.assertEqual(modules["secure_store.py"], 90)    # 89 → 90（floor(90.45)）
        self.assertEqual(modules["review_export.py"], 88)   # floor(88.55)=88 == 旧值
        self.assertEqual({c[0] for c in changed}, {"secure_store.py"})
        # 实际变低时绝不降阈
        overall2, modules2, changed2 = gate.tighten(
            _payload(70.0, {"secure_store.py": 80.0}), 79, {"secure_store.py": 90})
        self.assertEqual(overall2, 79)
        self.assertEqual(modules2["secure_store.py"], 90)
        self.assertEqual(changed2, [])

    def test_save_roundtrip_keeps_note(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "thr.json")
            with open(path, "w", encoding="utf-8") as fh:
                json.dump({"schema": 1, "note": "keep me", "overall_min": 50,
                           "modules": {"a.py": 60}}, fh)
            gate.save_thresholds(55, {"a.py": 65, "b.py": 70}, path)
            with open(path, encoding="utf-8") as fh:
                data = json.load(fh)
            self.assertEqual(data["note"], "keep me")
            self.assertEqual(data["schema"], 1)
            self.assertEqual(data["overall_min"], 55)
            self.assertEqual(data["modules"], {"a.py": 65, "b.py": 70})

    def test_ci_runs_coverage_gate(self):
        with open(os.path.join(ROOT, ".github", "workflows", "ci.yml"), encoding="utf-8") as fh:
            ci = fh.read()
        self.assertIn("tools/coverage_gate.py", ci)

    def test_ci_workflow_is_valid_yaml_with_coverage_gate_step(self):
        """CI 配置必须能被 YAML 解析（step 的 name 里带「: 」曾把 workflow 弄成 0s 失败）。"""
        import yaml
        with open(os.path.join(ROOT, ".github", "workflows", "ci.yml"), encoding="utf-8") as fh:
            data = yaml.safe_load(fh)
        self.assertIn("jobs", data)
        steps = data["jobs"]["test"]["steps"]
        runs = [str(s.get("run") or "") for s in steps]
        self.assertTrue(any("coverage_gate.py" in r for r in runs), runs)
        self.assertTrue(any("test_runner.py --coverage" in r for r in runs), runs)


if __name__ == "__main__":
    unittest.main()
