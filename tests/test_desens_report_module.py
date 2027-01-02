# -*- coding: utf-8 -*-
"""P2 ② 模块拆分：desens_report（输出层）的模块边界与 desensitize_core 重导出契约。

锁两件事：
1. core 仍暴露全部原名字，且与 desens_report 里的是同一对象（既有调用方无感）；
2. desens_report 不反向依赖 desensitize_core（叶子模块，只 import datetime），
   防止以后拆模块时把依赖绕成环。
行为等价由 `tests/test_build_report_characterization.py`（10 场景说明全文快照）与
`tests/test_report_gate.py` 等既有测试看护。
"""
import ast
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import desens_report
import desensitize_core as core

_FACADE_NAMES = (
    "OPEN", "CLOSE", "_KIND_CN_ROW", "_BLOCKER_LABELS", "_code_table",
    "scope_gaps", "scope_text", "report_blockers", "has_report_blockers",
    "blocker_text", "build_report", "build_map", "_ReportBuilder",
)


class DesensReportModuleTests(unittest.TestCase):
    def test_core_reexports_report_layer_objects(self):
        for name in _FACADE_NAMES:
            self.assertTrue(hasattr(desens_report, name), name)
            self.assertIs(getattr(core, name), getattr(desens_report, name), name)

    def test_report_module_imports_only_stdlib_datetime(self):
        path = os.path.join(ROOT, "desens_report.py")
        with open(path, encoding="utf-8") as fh:
            tree = ast.parse(fh.read(), filename=path)
        mods = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                mods.extend(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                mods.append(node.module)
        self.assertEqual(mods, ["datetime"])

    def test_scope_text_joins_gaps(self):
        from types import SimpleNamespace
        self.assertEqual(desens_report.scope_text(SimpleNamespace(mode="redact", level="soft")), "")
        self.assertIn("仅标注", desens_report.scope_text(SimpleNamespace(mode="mark")))

    def test_build_map_lists_entities(self):
        from types import SimpleNamespace
        ent = SimpleNamespace(alias="甲", raw="张三", kind="person", page=2)
        res = SimpleNamespace(source="案/卷.md", entities=[ent])
        md = desens_report.build_map(res)
        self.assertIn("甲", md)
        self.assertIn("张三", md)
        self.assertIn("| 2 |", md)


if __name__ == "__main__":
    unittest.main(verbosity=2)
