# -*- coding: utf-8 -*-
"""P2 ② 模块拆分第六刀：desens_replace（替换层）的模块边界、重导出契约与冒烟。

锁三件事：
1. core 仍暴露 14 个原名字，且与 desens_replace 里的是同一对象（既有调用方无感）；
2. desens_replace 不反向依赖 desensitize_core（只 import stdlib + 其它 desens_* 模块），依赖方向单向；
3. 替换层入口冒烟（完整行为由全量测试 +
   `tests/test_desens_orchestration_characterization.py` 的快照看护）。
"""
import ast
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import desens_replace
import desensitize_core as core

_NAMES = (
    "MARK_HEADER", "Result", "_Desensitizer", "_PRIO", "_collect_spans",
    "_is_stretched", "_number_spans", "_push_entity_spans", "_push_rule_spans",
    "_resolve_spans", "_rule_prio", "collect_mark_spans", "desensitize",
    "render_marks",
)


class DesensReplaceModuleTests(unittest.TestCase):
    def test_core_reexports_replace_layer_objects(self):
        for name in _NAMES:
            self.assertTrue(hasattr(desens_replace, name), name)
            self.assertIs(getattr(core, name), getattr(desens_replace, name), name)

    def test_replace_module_imports_only_allowed(self):
        path = os.path.join(ROOT, "desens_replace.py")
        with open(path, encoding="utf-8") as fh:
            tree = ast.parse(fh.read(), filename=path)
        mods = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                mods.extend(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                mods.append(node.module)
        self.assertEqual(mods, ["bisect", "re", "desens_rules", "desens_report",
                                "desens_verify", "desens_extract"])

    def test_replace_layer_smoke(self):
        res = core.desensitize("原告：张三，男。被告：李四，男。", {})
        self.assertNotIn("张三", res.text)
        self.assertNotIn("李四", res.text)
        self.assertTrue(res.checked)
        spans = core.collect_mark_spans("原告：张三，男。", [], {})
        self.assertIsInstance(spans, list)


if __name__ == "__main__":
    unittest.main(verbosity=2)
