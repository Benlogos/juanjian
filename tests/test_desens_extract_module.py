# -*- coding: utf-8 -*-
"""P2 ② 模块拆分第五刀 + 第十一刀（Batch 21）：desens_extract（抽取编排层）的模块边界、重导出契约与冒烟。

锁四件事：
1. 抽取编排层自有 18 个顶层名字（Batch 21 二次拆出 `desens_scan` 后），core 仍暴露
   全部 103 个原名字（18 编排 + 85 扫描 / 清洗），且均为同一对象（既有调用方无感）；
2. desens_extract 只 import stdlib（`re`）+ desens_rules / desens_vocab / desens_verify /
   desens_scan，不反向依赖 desensitize_core（单向依赖）；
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

_OWN = (
    "_ADDR_STOP", "_COORD_MIN", "_DEF_ALIAS", "_EntityBag", "_RE_COORD",
    "_add_partner_tail_aliases", "_coord_names", "_cut_addr", "_entities_from_manual",
    "_extract_addr_channels", "_extract_anchor_channels", "_extract_dict_channels",
    "_extract_org_channels", "_page_at", "assign_codes", "collect_def_aliases",
    "extract_entities", "page_index",
)


def _own_names(path):
    with open(path, encoding="utf-8") as fh:
        tree = ast.parse(fh.read(), filename=path)
    out = []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
            out.append(node.name)
        elif isinstance(node, ast.Assign):
            out.extend(t.id for t in node.targets if isinstance(t, ast.Name))
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            out.append(node.target.id)
    return sorted(set(out))


class DesensExtractModuleTests(unittest.TestCase):
    def test_core_reexports_extract_layer_objects(self):
        own = _own_names(os.path.join(ROOT, "desens_extract.py"))
        self.assertEqual(own, sorted(_OWN))
        self.assertEqual(len(own), 18)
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
        self.assertEqual(mods, ["re", "desens_rules", "desens_vocab",
                                "desens_verify", "desens_scan"])

    def test_extract_layer_helpers_smoke(self):
        ents = core.extract_entities("原告：张三，男，汉族。被告：李四，男。")
        self.assertEqual([(e.raw, e.kind) for e in ents],
                         [("张三", "person"), ("李四", "person")])
        self.assertTrue(hasattr(core, "Entity"))
        self.assertIsInstance(core.Entity, type)


if __name__ == "__main__":
    unittest.main(verbosity=2)
