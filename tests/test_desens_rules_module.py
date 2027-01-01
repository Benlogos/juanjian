# -*- coding: utf-8 -*-
"""P2 ② 模块拆分第二刀：desens_rules（规则层）的模块边界、重导出契约与冒烟。

锁三件事：
1. core 仍暴露全部 28 个原名字，且与 desens_rules 里的是同一对象（既有调用方无感）；
2. desens_rules 不反向依赖 desensitize_core（只有 stdlib import），依赖方向单向；
3. 规则表顺序、档位标记、表格列扫描等关键行为不变（完整行为由全量测试 +
   `tests/test_desens_orchestration_characterization.py` 的快照看护）。
"""
import ast
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import desens_rules
import desensitize_core as core

_NAMES = (
    "CN_NUM", "LEVELS", "MODES", "RULES", "ROLE_WORDS", "SURNAMES",
    "_ADDR_COL", "_ANCHOR_RE", "_KIND_CN", "_NAME_COL", "_NAME_TAG",
    "_RE_MDROW", "_RE_TABLE", "_RE_TAG", "_RE_TD", "_RE_TR", "_ROLE_TAIL",
    "_TABLE_HEAD", "_TABLE_NAME_RE", "_cell_text", "_check_id15", "_norm_phone",
    "_valid_date", "check_idcard", "check_uscc", "output_tag",
    "scan_md_tables", "scan_table_cols",
)


class DesensRulesModuleTests(unittest.TestCase):
    def test_core_reexports_rules_layer_objects(self):
        for name in _NAMES:
            self.assertTrue(hasattr(desens_rules, name), name)
            self.assertIs(getattr(core, name), getattr(desens_rules, name), name)

    def test_rules_module_imports_only_stdlib(self):
        path = os.path.join(ROOT, "desens_rules.py")
        with open(path, encoding="utf-8") as fh:
            tree = ast.parse(fh.read(), filename=path)
        mods = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                mods.extend(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                mods.append(node.module)
        self.assertEqual(mods, ["datetime", "re"])

    def test_rules_table_and_helpers_smoke(self):
        self.assertEqual(
            [r["id"] for r in core.RULES],
            ["idcard", "idcard15", "uscc", "bankcard", "phone", "tel", "telnodash",
             "email", "caseno", "bizno", "license", "wmlicense", "longnum", "plate",
             "postcode"])
        self.assertEqual(core.output_tag({"mode": "mark"}), "标注")
        self.assertEqual(core.output_tag({"mode": "entity"}), "仅主体")
        self.assertEqual(core.output_tag({"level": "hard"}), "轻度")
        self.assertEqual(core.output_tag({}), "标准")
        self.assertFalse(core.check_idcard("110101199001011234"))
        md = "| 序号 | 客户名称 | 金额 |\n| --- | --- | --- |\n| 1 | 钱某某 | 100 |\n"
        self.assertEqual([(k, v) for k, v, _pos in core.scan_md_tables(md)],
                         [("name", "钱某某")])


if __name__ == "__main__":
    unittest.main(verbosity=2)
