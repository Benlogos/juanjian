# -*- coding: utf-8 -*-
"""entity_resolution 单元覆盖补充（覆盖率尾数：备份/解析器/注册表分支）。"""
import os
import sys
import tempfile
import types
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import entity_resolution as E  # noqa: E402


class EntityResolutionUnitsTests(unittest.TestCase):
    def test_list_backups_empty_and_missing_dir(self):
        self.assertEqual(E.list_backups(""), [])
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(E.list_backups(os.path.join(tmp, "case.json")), [])

    def test_backup_existing_read_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "case.json")
            with open(src, "w", encoding="utf-8") as fh:
                fh.write("{}")
            with mock.patch("builtins.open", side_effect=OSError("read fail")):
                self.assertIsNone(E.backup_existing(src))

    def test_backup_existing_encrypt_failure_and_cleanup_plaintext(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "case.json")
            with open(src, "w", encoding="utf-8") as fh:
                fh.write('{"a": 1}')
            # 明文 + 保护开启但加密写失败：清理半成品并返回 None
            def write_then_fail(dst, _text, encrypt=True):
                with open(dst, "w", encoding="utf-8") as fh:
                    fh.write("partial")
                raise RuntimeError("dpapi fail")

            with mock.patch.object(E.secure_store, "is_encrypted_bytes", return_value=False), \
                    mock.patch.object(E.secure_store, "is_enabled", return_value=True), \
                    mock.patch.object(E.secure_store, "write_text",
                                      side_effect=write_then_fail), \
                    mock.patch.object(E.os, "remove", side_effect=OSError("busy")):
                self.assertIsNone(E.backup_existing(src))
            # 明文 + 保护关闭：原样复制，并清理超出保留数的旧备份（失败吞掉）
            folder = os.path.join(tmp, E.BACKUP_DIR_NAME)
            os.makedirs(folder, exist_ok=True)
            for i in range(E.BACKUP_KEEP + 3):
                old = os.path.join(folder, "case.2020010%d-000000.json" % (i % 10))
                with open(old, "w", encoding="utf-8") as fh:
                    fh.write("{}")
                os.utime(old, (1000 + i, 1000 + i))
            with mock.patch.object(E.secure_store, "is_encrypted_bytes", return_value=False), \
                    mock.patch.object(E.secure_store, "is_enabled", return_value=False), \
                    mock.patch.object(E.os, "remove", side_effect=OSError("busy")):
                dst = E.backup_existing(src)
            self.assertIsNotNone(dst)
            self.assertTrue(os.path.isfile(dst))

    def test_suffix_and_lev_distance_edges(self):
        self.assertEqual(E._org_suffix_of("某个没有后缀的名字"), "")
        self.assertFalse(E._lev_distance_le("甲", "甲乙丙丁", limit=2))

    def test_group_fixed_and_dsu_same_root(self):
        profile = E.VariantProfile(raw="张三", kind="person", first_order=(0, 0))
        profile.refs.append(("d", types.SimpleNamespace(fixed="某甲", raw="张三")))
        self.assertEqual(E.ResolvedGroup(profiles=[profile]).fixed, "某甲")
        dsu = E._DSU([("a", "甲"), ("b", "乙")])
        self.assertIsNone(dsu.union(("a", "甲"), ("a", "甲")))

    def test_resolver_duplicate_document_and_blank_entity(self):
        resolver = E.EntityResolver()
        resolver.add_document("d1", "张三", [types.SimpleNamespace(
            raw="张三", kind="person", fixed="", role="", source="", aliases=[])])
        with self.assertRaises(ValueError):
            resolver.add_document("d1", "", [])
        resolver.add_document("d2", "", [types.SimpleNamespace(
            raw="   ", kind="person", fixed="", role="", source="", aliases=[])])

    def test_conflict_identifier_mismatch(self):
        resolver = E.EntityResolver()
        a = E.VariantProfile(raw="张三", kind="person", first_order=(0, 0))
        b = E.VariantProfile(raw="张三丰", kind="person", first_order=(0, 1))
        a.identifiers = {"11010519491231002X"}
        b.identifiers = {"110105194912310037"}
        self.assertEqual(resolver._conflict(a, b), "证件标识冲突")

    def test_identifier_samples_skip_and_limit(self):
        resolver = E.EntityResolver()
        p = E.VariantProfile(raw="张三", kind="person", first_order=(0, 0))
        p.documents = {"d"}
        p.identifiers = {"11010519491231002X"}
        resolver.texts = {"d": "先写 110105194912310037 再写 11010519491231002X"}
        resolver.page_marks = {"d": []}
        samples = resolver._identifier_samples(p, limit=1)
        self.assertEqual(len(samples), 1)
        self.assertEqual(samples[0]["identifier"], "11010519491231002X")

    def test_confirmed_reviews_missing_profile_skipped(self):
        resolver = E.EntityResolver()
        got = resolver.confirmed_reviews([{"kind": "person", "left": "甲", "right": "乙",
                                           "decision": "merge"}])
        self.assertEqual(got, [])

    def test_resolve_cross_kind_separate_conflict_and_manual_errors(self):
        def _profile(raw, kind="person", order=(0, 0), identifiers=None):
            p = E.VariantProfile(raw=raw, kind=kind, first_order=order)
            if identifiers:
                p.identifiers = set(identifiers)
            return p

        # 577-581：同证件但手工分离 → 不合并；跨 kind；冲突
        r1 = E.EntityResolver()
        a = _profile("张三", identifiers={"ID1"})
        b = _profile("李四", order=(0, 1), identifiers={"ID1"})
        r1.profiles = {("person", "张三"): a, ("person", "李四"): b}
        r1.resolve(manual_separate_pairs=[["张三", "李四"]])
        # 跨 kind 显式又名 pair
        r2 = E.EntityResolver()
        pa = _profile("张三", "person")
        pb = _profile("张三", "org")
        r2.profiles = {("person", "张三"): pa, ("org", "张三"): pb}
        r2.explicit_pairs = {(("person", "张三"), ("org", "张三"))}
        r2.resolve()
        # 证件冲突的显式 pair → 不合并
        r3 = E.EntityResolver()
        ca = _profile("张三", identifiers={"ID1"})
        cb = _profile("张三丰", order=(0, 1), identifiers={"ID2"})
        r3.profiles = {("person", "张三"): ca, ("person", "张三丰"): cb}
        r3.explicit_pairs = {(("person", "张三"), ("person", "张三丰"))}
        groups, _review, _docs = r3.resolve()
        self.assertEqual(len(groups), 2)
        # 人工合并组含未抽取写法
        r4 = E.EntityResolver()
        r4.profiles = {("person", "张三"): _profile("张三")}
        with self.assertRaises(ValueError):
            r4.resolve(manual_merge_groups=[["张三", "不存在"]])
        # 人工合并组跨类别
        r5 = E.EntityResolver()
        r5.profiles = {("person", "张三"): _profile("张三", "person"),
                       ("org", "张三"): _profile("张三", "org")}
        with self.assertRaises(ValueError):
            r5.resolve(manual_merge_groups=[["张三"]])

    def test_build_doc_entities_no_refs_for_document(self):
        resolver = E.EntityResolver()
        resolver.documents = ["d"]
        resolver.texts = {"d": ""}
        p = E.VariantProfile(raw="张三", kind="person", first_order=(0, 0))
        p.documents.add("d")          # 声称出现在 d，但没有 refs
        out = resolver._build_doc_entities([E.ResolvedGroup(profiles=[p])])
        self.assertEqual(out, {"d": []})

    def test_registry_version_and_code_keys_and_fixed(self):
        with self.assertRaises(ValueError):
            E.CaseRegistry({"version": 999})
        labels = {}
        for kind in ("addr", "custom", "org", "judicial", "gov"):
            p = E.VariantProfile(raw="某" + kind, kind=kind, first_order=(0, 0))
            group = E.ResolvedGroup(profiles=[p])
            labels[kind] = E.CaseRegistry._code_key(group)
        self.assertEqual(labels, {"addr": "地址", "custom": "词条", "org": "公司",
                                  "judicial": "裁判机构", "gov": "机关"})
        reg = E.CaseRegistry()
        p2 = E.VariantProfile(raw="某人", kind="person", first_order=(0, 0))
        p2.refs.append(("d", types.SimpleNamespace(fixed="隐去符号", raw="某人")))
        self.assertEqual(reg._new_code(E.ResolvedGroup(profiles=[p2])), "")

    def test_registry_split_pair_branches_and_decision_errors(self):
        reg = E.CaseRegistry()
        # 当前没有对应主体 → 直接返回
        reg._split_pair({"left": "甲", "right": "乙", "kind": "person"})
        # 快照缺失 → NotImplementedError
        reg.data["subjects"]["S00001"] = {
            "kind": "person", "code": "被告人甲", "variants": ["甲", "乙"],
            "roles": [], "documents": [], "canonical": "", "created_order": 1,
            "retired_codes": []}
        with self.assertRaises(NotImplementedError):
            reg._split_pair({"left": "甲", "right": "乙", "kind": "person",
                             "before_subjects": []})
        # detach id 与当前相同 → 重新分配新 id
        reg.data["next_subject"] = 2
        item = {
            "left": "甲", "right": "乙", "kind": "person",
            "before_subjects": [
                {"id": "S00001", "data": {"code": "被告人甲", "variants": ["甲"]}},
                {"id": "S00001", "data": {"code": "被告人乙", "variants": ["乙"]}},
            ],
        }
        reg._split_pair(item)
        self.assertTrue(item.get("split_restored"))
        self.assertIn("S00002", reg.data["subjects"])
        # 未知决策 / 空原写法裁剪
        with self.assertRaises(ValueError):
            reg.set_review_decision("person", "甲", "乙", "bogus")
        with self.assertRaises(ValueError):
            reg.set_subject_trim("person", "", "甲")
        # 出现级主体仍被 override 引用 → 不删
        reg.create_occurrence_subject("person", "姓名", "d", "张三")
        reg.set_occurrence_override({"doc_id": "d", "start": 0, "end": 2, "raw": "张三",
                                     "target_subject_id": "S00003",
                                     "target_variant": "张三", "target_mode": "x"})
        reg.remove_occurrence_subject_if_unused("S00003")
        self.assertIn("S00003", reg.data["subjects"])


if __name__ == "__main__":
    unittest.main()
