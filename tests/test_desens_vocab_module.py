# -*- coding: utf-8 -*-
"""P2 ② 模块拆分第四刀：desens_vocab（共享词表 / 姓名判定）的模块边界、重导出契约与冒烟。

锁三件事：
1. core 仍暴露全部 17 个原名字，且与 desens_vocab 里的是同一对象（既有调用方无感）；
2. desens_vocab 不反向依赖 desensitize_core（只 import stdlib + desens_rules），依赖方向单向；
3. 词表 / 姓名判定的关键行为不变（完整行为由全量测试 +
   `tests/test_desens_orchestration_characterization.py` 的快照看护）。
"""
import ast
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import desens_vocab
import desensitize_core as core

_NAMES = (
    "KEEP_BANKS", "ORG_GOV", "ORG_JUDICIAL", "SURNAMES2", "_ADMIN_LOOK",
    "_HEAD_BAN", "_JUNK_LABELS", "_NAME_TAIL_BAN", "_NOT_NAME", "_RE_PLACE",
    "_RE_ROLE_NC", "_ROLE_NC", "_ROLE_SET", "_SURNAMES2_BY_FIRST", "_SUS_CTX",
    "_is_junk_name", "_pick_name",
)


class DesensVocabModuleTests(unittest.TestCase):
    def test_core_reexports_vocab_objects(self):
        for name in _NAMES:
            self.assertTrue(hasattr(desens_vocab, name), name)
            self.assertIs(getattr(core, name), getattr(desens_vocab, name), name)

    def test_vocab_module_imports_only_stdlib_and_rules(self):
        path = os.path.join(ROOT, "desens_vocab.py")
        with open(path, encoding="utf-8") as fh:
            tree = ast.parse(fh.read(), filename=path)
        mods = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                mods.extend(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                mods.append(node.module)
        self.assertEqual(mods, ["re", "desens_rules"])

    def test_vocab_helpers_smoke(self):
        self.assertEqual(core.SURNAMES2[0], "欧阳")
        self.assertIn("万元", core._NOT_NAME)
        self.assertEqual(core._ROLE_SET, set(core.ROLE_WORDS))
        self.assertTrue(core._is_junk_name("甲方"))
        self.assertFalse(core._is_junk_name("张三"))
        self.assertEqual(core._pick_name("张三，", "张三，张三"), "张三")
        self.assertEqual(core._pick_name("被告人", "被告人"), "")
        self.assertIsNotNone(core._RE_ROLE_NC.search("被告人张三"))
        self.assertIsNotNone(core._ADMIN_LOOK.match("白沙黎族自治县"))
        self.assertIn("区", core._HEAD_BAN)


if __name__ == "__main__":
    unittest.main(verbosity=2)
