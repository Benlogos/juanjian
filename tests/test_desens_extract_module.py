# -*- coding: utf-8 -*-
"""P2 ② 模块拆分第五刀：desens_extract（抽取层）的模块边界、重导出契约与冒烟。

锁三件事：
1. core 仍暴露 desens_extract 的全部顶层名字（103 个），且为同一对象（既有调用方无感）；
2. desens_extract 不反向依赖 desensitize_core（只 import stdlib + desens_rules /
   desens_vocab / desens_verify），依赖方向单向；
3. 抽取层关键入口冒烟（完整行为由全量测试 +
   `tests/test_desens_orchestration_characterization.py` / `test_extract_entities_characterization.py` 看护）。
"""
import ast
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import desens_extract
import desensitize_core as core


class DesensExtractModuleTests(unittest.TestCase):
    def test_core_reexports_extract_layer_objects(self):
        path = os.path.join(ROOT, "desens_extract.py")
        with open(path, encoding="utf-8") as fh:
            tree = ast.parse(fh.read(), filename=path)
        own = []
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
                own.append(node.name)
            elif isinstance(node, ast.Assign):
                own.extend(t.id for t in node.targets if isinstance(t, ast.Name))
        self.assertGreaterEqual(len(own), 100)
        for name in own:
            self.assertTrue(hasattr(core, name), name)
            self.assertIs(getattr(core, name), getattr(desens_extract, name), name)

    def test_extract_module_imports_only_allowed(self):
        path = os.path.join(ROOT, "desens_extract.py")
        with open(path, encoding="utf-8") as fh:
            tree = ast.parse(fh.read(), filename=path)
        mods = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                mods.extend(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                mods.append(node.module)
        self.assertEqual(mods, ["bisect", "re", "desens_rules", "desens_vocab",
                                "desens_verify"])

    def test_extract_layer_helpers_smoke(self):
        ents = core.extract_entities("原告：张三，男，汉族。被告：李四，男。")
        self.assertEqual([(e.raw, e.kind) for e in ents],
                         [("张三", "person"), ("李四", "person")])
        self.assertTrue(hasattr(core, "Entity"))
        self.assertIsInstance(core.Entity, type)


if __name__ == "__main__":
    unittest.main(verbosity=2)
