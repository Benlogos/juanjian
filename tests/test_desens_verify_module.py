# -*- coding: utf-8 -*-
"""P2 ② 模块拆分第三刀：desens_verify（验证 / 自检层）的模块边界、重导出契约与冒烟。

锁三件事：
1. core 仍暴露全部 9 个原名字，且与 desens_verify 里的是同一对象（既有调用方无感）；
2. desens_verify 不反向依赖 desensitize_core（只 import stdlib + desens_rules），依赖方向单向；
3. 自检 / 手工清单的关键行为不变（完整行为由全量测试 +
   `tests/test_desens_orchestration_characterization.py` 的快照看护）。
"""
import ast
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import desens_verify
import desensitize_core as core

_NAMES = (
    "_HIDE_FILL", "_MANUAL_ACTIONS", "_NUMISH", "_kept_by_user",
    "_manual_keep", "_norm_manual", "_still_present", "_tolerant_re",
    "find_suspects", "verify_residual",
)


class DesensVerifyModuleTests(unittest.TestCase):
    def test_core_reexports_verify_layer_objects(self):
        for name in _NAMES:
            self.assertTrue(hasattr(desens_verify, name), name)
            self.assertIs(getattr(core, name), getattr(desens_verify, name), name)

    def test_verify_module_imports_only_stdlib_and_rules(self):
        path = os.path.join(ROOT, "desens_verify.py")
        with open(path, encoding="utf-8") as fh:
            tree = ast.parse(fh.read(), filename=path)
        mods = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                mods.extend(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                mods.append(node.module)
        self.assertEqual(mods, ["re", "functools", "desens_rules", "desens_vocab"])

    def test_verify_layer_helpers_smoke(self):
        self.assertEqual(core._HIDE_FILL, "██")
        self.assertEqual(core._norm_manual(
            ["示例", {"term": " 例一 ", "action": "hide"}, {"term": "x", "action": "as", "repl": "某"}]),
            [{"term": "示例", "action": "keep", "repl": ""},
             {"term": "例一", "action": "hide", "repl": "██"},
             {"term": "x", "action": "as", "repl": "某"}])
        self.assertEqual(core._manual_keep([{"term": "例一", "action": "keep"}]), ["例一"])
        self.assertTrue(core._kept_by_user("广州例一科技有限公司", ["广州例一科技有限公司"]))
        self.assertFalse(core._kept_by_user("广州某公司", ["深圳"]))
        pat = core._tolerant_re("示例公司")
        self.assertIsNotNone(pat.search("示 例\n公 司"))
        self.assertTrue(core._still_present("见 示\n例公司", "示例公司"))
        self.assertTrue(core._still_present("邮编 621792", "621792"))
        self.assertFalse(core._still_present("账号 6217921005254", "621792"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
