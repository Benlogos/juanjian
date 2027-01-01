# -*- coding: utf-8 -*-
"""P2 ② 模块拆分第七刀：desens_output（输出层）的模块边界、重导出契约与冒烟。

锁四件事：
1. core 仍暴露 3 个原名字，且与 desens_output 里的是同一对象（既有调用方无感）；
2. desens_output 不反向依赖 desensitize_core（只 import stdlib + fsutil + 其它 desens_* 模块）；
3. desensitize_core 成为纯兼容门面（无顶层 def / class，只剩重导出 + __main__ 自测）；
4. `run_file` 冒烟：读入 md → 脱敏稿 + 说明落盘、原文姓名不落盘。
"""
import ast
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import desens_output
import desensitize_core as core

_NAMES = ("_same_text_file", "_write_group_atomic", "run_file")


class DesensOutputModuleTests(unittest.TestCase):
    def test_core_reexports_output_layer_objects(self):
        for name in _NAMES:
            self.assertTrue(hasattr(desens_output, name), name)
            self.assertIs(getattr(core, name), getattr(desens_output, name), name)

    def test_output_module_imports_only_allowed(self):
        path = os.path.join(ROOT, "desens_output.py")
        with open(path, encoding="utf-8") as fh:
            tree = ast.parse(fh.read(), filename=path)
        mods = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                mods.extend(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                mods.append(node.module)
        self.assertEqual(mods, ["os", "fsutil", "desens_rules", "desens_report",
                                "desens_replace"])

    def test_core_is_facade_only(self):
        path = os.path.join(ROOT, "desensitize_core.py")
        with open(path, encoding="utf-8") as fh:
            tree = ast.parse(fh.read(), filename=path)
        defs = [n.name for n in tree.body if isinstance(n, (ast.FunctionDef, ast.ClassDef))]
        self.assertEqual(defs, [])

    def test_run_file_smoke(self):
        with tempfile.TemporaryDirectory() as td:
            src = os.path.join(td, "示例卷.md")
            with open(src, "w", encoding="utf-8") as fh:
                fh.write("原告：张三，男。被告：李四，男。")
            out = core.run_file(src, {"safe_name": False})
            self.assertTrue(os.path.isfile(out["main"]))
            self.assertTrue(os.path.isfile(out["note"]))
            with open(out["main"], encoding="utf-8") as fh:
                text = fh.read()
            self.assertNotIn("张三", text)
            self.assertNotIn("李四", text)


if __name__ == "__main__":
    unittest.main(verbosity=2)
