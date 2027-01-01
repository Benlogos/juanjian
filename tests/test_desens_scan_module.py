# -*- coding: utf-8 -*-
"""P2 ② 模块拆分第十一刀（Batch 21）：desens_scan（扫描 / 清洗层）的模块边界、重导出契约与冒烟。

锁四件事：
1. 扫描 / 清洗层自有 85 个顶层名字（硬编码快照——回流 / 漏搬即失败）；
2. 这些名字经 `desens_extract` 显式重导出、`desensitize_core` 也仍暴露，且都是同一对象；
   与抽取编排层自有 18 个合计 103 个 = 拆分前 `desens_extract` 的顶层名字数；
3. `desens_scan` 只 import stdlib（`bisect` / `re`）+ `desens_rules` + `desens_vocab`，
   不 import `desens_verify` / `desens_extract` / `desensitize_core`（单向依赖无环）；
4. 扫描层入口冒烟（完整行为由全量测试 + `tests/test_desens_orchestration_characterization.py`
   / `test_extract_entities_characterization.py` 看护）。
"""
import ast
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import desens_extract
import desens_scan
import desensitize_core as core

_NAMES = (
    "Entity", "ORG_CIVIL", "_ADDR_ADMIN_TAIL", "_ADDR_HINT", "_ADDR_LOOKS", "_ADDR_RE",
    "_ADDR_WEAK_RE", "_ADMIN_HEAD", "_ADMIN_NEXT", "_ADMIN_RESIDUE", "_ADMIN_SPLIT",
    "_ADMIN_SUF", "_ADMIN_TAIL", "_ALIAS_COMMON_MIN", "_ANNOT_KEYS", "_ANNOT_TAIL",
    "_BIZ_SUFFIX", "_BRAND_OK", "_COUNTRY_HEAD", "_DEF_ALIAS_WORDS", "_EXPAND_STOP",
    "_FIELD_IN_NAME", "_FIELD_LABEL", "_FIELD_TAIL", "_FlatIndex", "_INSIDE_PAREN_CACHE",
    "_LABEL_PREFIX", "_NAME_PREFIX_BAN", "_NOT_PLACE", "_ORD_CHARS", "_ORG_CONT",
    "_ORG_GENERIC", "_ORG_GENERIC_SORTED", "_ORG_PRONOUN", "_ORG_SUFFIX", "_PAREN_PAIR",
    "_PLACE_PREFIX", "_RE_NEWLINE", "_RE_SUFFIX_LAWYER", "_RE_WM_LICENSE", "_ROLE_TAIL_CHARS",
    "_SIGN_FIELD_ROLE", "_SIGN_RE", "_SIGN_ROLE", "_STOP_TAIL", "_TOP_PREFIX",
    "_addr_core_aliases", "_admin_place_head", "_alias_ok", "_bare_place_before", "_clean_name",
    "_cut_field_tail", "_cut_org_head", "_cut_org_tail", "_expand_org_left", "_flatten",
    "_has_brand", "_inside_paren", "_inside_paren_map", "_is_biz_org", "_is_kept_org",
    "_is_org", "_left_ok", "_looks_like_addr", "_looks_like_name", "_org_left", "_pick_sign_name",
    "_prune_risky_alias", "_repair_split_org", "_role_spaced", "_skip_paren", "_snap_place",
    "_strip_country_head", "_strip_org", "_strip_person", "_take_admin", "_take_brand",
    "_take_brand_loose", "_trim_role_prefix", "scan_biz_orgs", "scan_civil_orgs",
    "scan_names_nc", "scan_orgs", "scan_suffix_names", "scan_wm_banner",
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


class DesensScanModuleTests(unittest.TestCase):
    def test_scan_module_top_level_names_snapshot(self):
        self.assertEqual(len(_NAMES), 85)
        self.assertEqual(len(set(_NAMES)), 85)
        self.assertEqual(_own_names(os.path.join(ROOT, "desens_scan.py")), sorted(_NAMES))

    def test_extract_and_core_reexport_scan_objects(self):
        for name in _NAMES:
            self.assertTrue(hasattr(desens_extract, name), name)
            self.assertIs(getattr(desens_extract, name), getattr(desens_scan, name), name)
            self.assertTrue(hasattr(core, name), name)
            self.assertIs(getattr(core, name), getattr(desens_scan, name), name)
        self.assertEqual(len(_NAMES) + 18, 103)

    def test_scan_module_imports_only_allowed(self):
        path = os.path.join(ROOT, "desens_scan.py")
        with open(path, encoding="utf-8") as fh:
            tree = ast.parse(fh.read(), filename=path)
        mods = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                mods.extend(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                mods.append(node.module)
        self.assertEqual(mods, ["bisect", "re", "desens_rules", "desens_vocab"])

    def test_scan_layer_smoke(self):
        self.assertEqual(desens_scan._clean_name("张三（男）"), "张三")
        self.assertEqual(desens_scan._strip_person("张三"), set())
        orgs = desens_scan.scan_orgs("本院认为，示例区人民政府应当履行职责。")
        self.assertIn("示例区人民政府", [o[0] for o in orgs])
        civil = desens_scan.scan_civil_orgs("原告为上海华信信息技术有限公司。")
        self.assertIn("上海华信信息技术有限公司", [o[0] for o in civil])


if __name__ == "__main__":
    unittest.main(verbosity=2)
