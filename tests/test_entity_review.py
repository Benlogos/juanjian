# -*- coding: utf-8 -*-
"""P0 复核控制器测试，不依赖图形界面。"""
from __future__ import annotations

import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from case_adapter import CaseDocument
from review_controller import ReviewController

TEST_ID = "11010519491231002X"
OTHER_ID = "110105194912310037"


def review_documents():
    text = (
        "<!-- page 1 of 2 -->\n被告人：张某甲，男。\n"
        "<!-- page 2 of 2 -->\n被讯问人：张某乙，男。\n"
        "张某甲供述后，张某乙补充。"
    )
    return [CaseDocument("卷一", text, {"level": "soft"})]


def codes(controller):
    doc = controller.documents[0]
    result = controller.render(doc.doc_id)
    return {raw: code for _s, _e, code, label, raw in result.spans
            if label == "姓名"}


class P0ReviewControllerTests(unittest.TestCase):
    def test_01_candidate_contains_page_role_source_and_context(self):
        controller = ReviewController()
        controller.set_documents(review_documents())
        candidate = controller.candidates[0]
        self.assertEqual(candidate["left_samples"][0]["page"], 1)
        self.assertEqual(candidate["right_samples"][0]["page"], 2)
        self.assertEqual(candidate["left_samples"][0]["role"], "被告人")
        self.assertEqual(candidate["right_samples"][0]["role"], "被讯问人")
        self.assertTrue(candidate["left_samples"][0]["source"])
        self.assertIn("张某甲", candidate["left_samples"][0]["context"])
        self.assertIn("张某乙", candidate["right_samples"][0]["context"])

    def test_02_separate_decision_is_persistent_in_recalculation(self):
        controller = ReviewController()
        controller.set_documents(review_documents())
        candidate = controller.candidates[0]
        cache_size = len(controller.engine._extraction_cache)
        controller.decide(candidate, "separate")
        self.assertEqual(controller.candidates, [])
        self.assertEqual(controller.decision_count, 1)
        self.assertEqual(len(controller.engine._extraction_cache), cache_size)
        current = codes(controller)
        self.assertNotEqual(current["张某甲"], current["张某乙"])

    def test_03_merge_decision_survives_save_and_reload(self):
        tmp_root = os.environ.get("WB_TMP") or tempfile.gettempdir()
        os.makedirs(tmp_root, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="p0-review-", dir=tmp_root) as tmp:
            path = os.path.join(tmp, "case.json")
            first = ReviewController()
            first.set_documents(review_documents())
            first.decide(first.candidates[0], "merge")
            self.assertTrue(first.dirty)
            first.save_registry(path)
            self.assertFalse(first.dirty)
            second = ReviewController()
            second.set_documents(review_documents())
            second.load_registry(path)
            self.assertEqual(second.candidates, [])
            current = codes(second)
            self.assertEqual(current["张某甲"], current["张某乙"])

    def test_04_blocked_pair_still_allows_explicit_human_merge(self):
        doc = CaseDocument(
            "卷一",
            "被告人：李某甲。\n证人：李某乙。\n李某甲与李某乙分别陈述。",
            {"level": "soft"},
        )
        controller = ReviewController()
        controller.set_documents([doc])
        self.assertEqual(controller.candidates[0]["status"], "blocked")
        controller.decide(controller.candidates[0], "merge")
        current = codes(controller)
        self.assertEqual(current["李某甲"], current["李某乙"])

    def test_05_same_name_split_is_explicitly_not_implemented(self):
        docs = [
            CaseDocument("卷一", "被告人：张某甲，身份证号：%s。" % TEST_ID,
                         {"level": "soft"}),
            CaseDocument("卷二", "证人：张某甲，身份证号：%s。" % OTHER_ID,
                         {"level": "soft"}),
        ]
        controller = ReviewController()
        controller.set_documents(docs)
        candidate = next(x for x in controller.candidates
                         if x["status"] == "split_review")
        with self.assertRaises(NotImplementedError):
            controller.decide(candidate, "separate")

    def test_06_loading_registry_does_not_rewrite_file(self):
        tmp_root = os.environ.get("WB_TMP") or tempfile.gettempdir()
        os.makedirs(tmp_root, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="p0-review-", dir=tmp_root) as tmp:
            path = os.path.join(tmp, "case.json")
            first = ReviewController()
            first.set_documents(review_documents())
            first.decide(first.candidates[0], "separate")
            first.save_registry(path)
            with open(path, "rb") as handle:
                before = handle.read()
            second = ReviewController()
            second.set_documents(review_documents())
            second.load_registry(path)
            with open(path, "rb") as handle:
                after = handle.read()
            self.assertEqual(before, after)

    def test_07_candidate_code_preview_uses_current_decision(self):
        controller = ReviewController()
        controller.set_documents(review_documents())
        candidate = controller.candidates[0]
        before = controller.candidate_codes(candidate)
        self.assertNotEqual(before[0], before[1])
        controller.decide(candidate, "merge")
        left = controller.code_for("卷一", "张某甲")
        right = controller.code_for("卷一", "张某乙")
        self.assertEqual(left, right)

    def test_08_confirmed_item_can_change_canonical_variant(self):
        controller = ReviewController()
        controller.set_documents(review_documents())
        controller.decide(controller.candidates[0], "merge", canonical="张某甲")
        confirmed = controller.confirmed_candidates[0]
        self.assertEqual(confirmed["status"], "confirmed")
        self.assertEqual(confirmed["confirmation"], "复核为张某甲")
        controller.decide(confirmed, "merge", canonical="张某乙")
        confirmed = controller.confirmed_candidates[0]
        self.assertEqual(confirmed["canonical"], "张某乙")
        entity = controller.prepared.entity_for("卷一", "张某甲")
        self.assertEqual(entity.p0_canonical, "张某乙")

    def test_09_confirmed_merge_can_split_back_to_original_codes(self):
        controller = ReviewController()
        controller.set_documents(review_documents())
        original = codes(controller)
        controller.decide(controller.candidates[0], "merge", canonical="张某甲")
        merged = codes(controller)
        self.assertEqual(merged["张某甲"], merged["张某乙"])
        controller.decide(controller.confirmed_candidates[0], "separate")
        restored = codes(controller)
        self.assertEqual(restored["张某甲"], original["张某甲"])
        self.assertEqual(restored["张某乙"], original["张某乙"])
        confirmed = controller.confirmed_candidates[0]
        self.assertEqual(confirmed["decision"], "separate")
        self.assertEqual(confirmed["confirmation"], "保留冲突")

    def test_10_separate_item_can_be_merged_again_with_other_canonical(self):
        controller = ReviewController()
        controller.set_documents(review_documents())
        controller.decide(controller.candidates[0], "separate")
        controller.decide(controller.confirmed_candidates[0], "merge", canonical="张某乙")
        current = codes(controller)
        self.assertEqual(current["张某甲"], current["张某乙"])
        self.assertEqual(controller.confirmed_candidates[0]["canonical"], "张某乙")

    def test_11_canonical_edit_and_split_both_survive_reload(self):
        tmp_root = os.environ.get("WB_TMP") or tempfile.gettempdir()
        os.makedirs(tmp_root, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="p0-review-", dir=tmp_root) as tmp:
            path = os.path.join(tmp, "case.json")
            controller = ReviewController()
            controller.set_documents(review_documents())
            original = codes(controller)
            controller.decide(controller.candidates[0], "merge", canonical="张某乙")
            controller.save_registry(path)
            loaded = ReviewController()
            loaded.set_documents(review_documents())
            loaded.load_registry(path)
            self.assertEqual(loaded.confirmed_candidates[0]["canonical"], "张某乙")
            loaded.decide(loaded.confirmed_candidates[0], "separate")
            loaded.save_registry(path)
            reloaded = ReviewController()
            reloaded.set_documents(review_documents())
            reloaded.load_registry(path)
            restored = codes(reloaded)
            self.assertEqual(restored["张某甲"], original["张某甲"])
            self.assertEqual(restored["张某乙"], original["张某乙"])

    def test_12_custom_name_c_links_third_extracted_variant(self):
        doc = CaseDocument(
            "卷一", "被告人：张某甲。\n被讯问人：张某乙。\n证人：张某丙。",
            {"level": "soft"},
        )
        controller = ReviewController()
        controller.set_documents([doc])
        candidate = next(x for x in controller.candidates
                         if {x["left"], x["right"]} == {"张某甲", "张某乙"})
        self.assertIn("张某丙", controller.name_suggestions(candidate))
        controller.decide(candidate, "merge", canonical="张某丙")
        current = codes(controller)
        self.assertEqual(current["张某甲"], current["张某乙"])
        self.assertEqual(current["张某甲"], current["张某丙"])
        self.assertEqual(controller.confirmed_candidates[0]["canonical"], "张某丙")

    def test_13_unextracted_custom_name_is_masked_in_every_document(self):
        docs = [
            CaseDocument("卷一", "被告人：张某甲。\n被讯问人：张某乙。", {"level": "soft"}),
            CaseDocument("卷二", "张某丙曾到场。", {"level": "soft"}),
        ]
        controller = ReviewController()
        controller.set_documents(docs)
        candidate = next(x for x in controller.candidates
                         if {x["left"], x["right"]} == {"张某甲", "张某乙"})
        controller.decide(candidate, "merge", canonical="张某丙")
        result = controller.render("卷二")
        self.assertNotIn("张某丙", result.text)
        self.assertIn("【被告人甲】", result.text)

    def test_14_two_pairs_transitively_join_through_custom_name_c(self):
        text = (
            "被告人：张某甲。\n被讯问人：张某乙。\n证人：张某丙。\n"
            "记录人：张某丁。\n讯问人：张某戊。"
        )
        controller = ReviewController()
        controller.set_documents([CaseDocument("卷一", text, {"level": "soft"})])

        def decide_pair(left, right):
            candidate = next(x for x in controller.candidates
                             if {x["left"], x["right"]} == {left, right})
            controller.decide(candidate, "merge", canonical="张某丙")

        decide_pair("张某甲", "张某乙")
        decide_pair("张某丁", "张某戊")
        current = codes(controller)
        self.assertEqual(len({current[name] for name in
                              ("张某甲", "张某乙", "张某丙", "张某丁", "张某戊")}), 1)
        tmp_root = os.environ.get("WB_TMP") or tempfile.gettempdir()
        os.makedirs(tmp_root, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="p0-review-", dir=tmp_root) as tmp:
            path = os.path.join(tmp, "case.json")
            controller.save_registry(path)
            loaded = ReviewController()
            loaded.set_documents([CaseDocument("卷一", text, {"level": "soft"})])
            loaded.load_registry(path)
            reloaded = codes(loaded)
            self.assertEqual(len({reloaded[name] for name in
                                  ("张某甲", "张某乙", "张某丙", "张某丁", "张某戊")}), 1)

    @staticmethod
    def occurrence_case():
        text = (
            "被告人：张某甲。\n被讯问人：张某乙。\n证人：张某丙。\n"
            "张某甲供述，张某丙作证。"
        )
        controller = ReviewController()
        controller.set_documents([CaseDocument("卷一", text, {"level": "soft"})])
        candidate = next(x for x in controller.candidates
                         if {x["left"], x["right"]} == {"张某甲", "张某乙"})
        controller.decide(candidate, "merge", canonical="张某乙")
        confirmed = controller.confirmed_candidates[0]
        samples = confirmed["left_samples"] + confirmed["right_samples"]
        sample = next(s for s in samples if s["start"] > text.index("证人"))
        return controller, text, sample

    def test_15_single_occurrence_moves_to_c_without_changing_other_occurrences(self):
        controller, text, sample = self.occurrence_case()
        group_code = controller.code_for("卷一", "张某甲")
        target_code = controller.code_for("卷一", "张某丙")
        controller.set_occurrence_override(sample, "张某丙")
        result = controller.render("卷一")
        moved = next(s for s in result.spans if s[0] == sample["start"])
        first_pos = text.index("张某甲")
        unchanged = next(s for s in result.spans if s[0] == first_pos)
        self.assertEqual(moved[2], target_code)
        self.assertEqual(unchanged[2], group_code)
        self.assertNotEqual(target_code, group_code)

    def test_16_occurrence_override_can_clear_and_survives_reload(self):
        controller, text, sample = self.occurrence_case()
        target_code = controller.code_for("卷一", "张某丙")
        controller.set_occurrence_override(sample, "张某丙")
        tmp_root = os.environ.get("WB_TMP") or tempfile.gettempdir()
        os.makedirs(tmp_root, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="p0-review-", dir=tmp_root) as tmp:
            path = os.path.join(tmp, "case.json")
            controller.save_registry(path)
            loaded = ReviewController()
            loaded.set_documents([CaseDocument("卷一", text, {"level": "soft"})])
            loaded.load_registry(path)
            result = loaded.render("卷一")
            moved = next(s for s in result.spans if s[0] == sample["start"])
            self.assertEqual(moved[2], target_code)
            loaded.clear_occurrence_override(sample)
            restored = loaded.render("卷一")
            original = next(s for s in restored.spans if s[0] == sample["start"])
            self.assertEqual(original[2], loaded.code_for("卷一", "张某甲"))

    def test_17_occurrence_target_in_same_group_records_name_confirmation(self):
        controller, _text, sample = self.occurrence_case()
        before = controller.code_for("卷一", "张某甲")
        controller.set_occurrence_override(sample, "张某乙")
        state = controller.occurrence_state(sample)
        self.assertEqual(state["override"]["target_mode"], "same_group_name")
        result = controller.render("卷一")
        moved = next(s for s in result.spans if s[0] == sample["start"])
        self.assertEqual(moved[2], before)

    def test_18_identifier_review_can_confirm_same_person(self):
        docs = [
            CaseDocument("卷一", "被告人：张某甲，身份证号：%s。" % TEST_ID, {"level": "soft"}),
            CaseDocument("卷二", "证人：张某甲，身份证号：%s。" % OTHER_ID, {"level": "soft"}),
        ]
        controller = ReviewController()
        controller.set_documents(docs)
        candidate = next(x for x in controller.candidates if x["status"] == "split_review")
        self.assertTrue(candidate["identifier_evidence"])
        controller.decide(candidate, "identity_same")
        self.assertFalse(any(x["status"] == "split_review" for x in controller.candidates))
        confirmed = next(x for x in controller.confirmed_candidates
                         if x["decision"] == "identity_same")
        self.assertEqual(confirmed["confirmation"], "证件已核对·同一主体")

    def test_19_same_name_occurrence_can_create_and_reuse_independent_subject(self):
        docs = [
            CaseDocument("卷一", "被告人：张某甲，身份证号：%s。\n张某甲供述。" % TEST_ID,
                         {"level": "soft"}),
            CaseDocument("卷二", "证人：张某甲，身份证号：%s。" % OTHER_ID, {"level": "soft"}),
        ]
        controller = ReviewController()
        controller.set_documents(docs)
        candidate = next(x for x in controller.candidates if x["status"] == "split_review")
        sample = candidate["left_samples"][0]
        original_code = controller.code_for(sample["doc_id"], "张某甲")
        subject = controller.create_independent_occurrence(sample)
        result = controller.render(sample["doc_id"])
        moved = next(s for s in result.spans if s[0] == sample["start"])
        self.assertEqual(moved[2], subject["code"])
        self.assertNotEqual(subject["code"], original_code)
        controller.prepare()
        self.assertIn(subject["code"], [s["code"] for s in controller.occurrence_subject_options(sample)])
        controller.clear_occurrence_override(sample)
        restored = controller.render(sample["doc_id"])
        original = next(s for s in restored.spans if s[0] == sample["start"])
        self.assertEqual(original[2], original_code)

    def test_19b_same_strong_identifier_auto_merges_variants(self):
        docs = [
            CaseDocument("卷一", "原告：张某甲，身份证号：%s。" % TEST_ID, {"level": "soft"}),
            CaseDocument("卷二", "被告：张某乙，身份证号：%s。" % TEST_ID, {"level": "soft"}),
        ]
        controller = ReviewController()
        controller.set_documents(docs)
        self.assertFalse(any({x["left"], x["right"]} == {"张某甲", "张某乙"}
                             for x in controller.candidates))
        self.assertEqual(controller.code_for("卷一", "张某甲"),
                         controller.code_for("卷二", "张某乙"))


class TrimSubjectPrefixTests(unittest.TestCase):
    def test_20_trim_prefix_only_replaces_real_subject_and_keeps_prefix(self):
        text = "甲某与乙某入住例九商务酒店311房，甲某与乙某入住例九酒店211房。"
        controller = ReviewController()
        controller.set_documents([CaseDocument("卷", text, {"level": "soft", "recall_v2": True})])
        before = controller.render("卷")
        self.assertIn("甲某与【公司", before.text)     # 裁剪前整段被替换
        self.assertNotIn("乙某入住【公司", before.text)
        self.assertEqual(ReviewController.guess_subject_keep(
            "乙某入住例九酒店", "org"), "例九酒店")
        self.assertEqual(ReviewController.guess_subject_keep(
            "乙某入住例九商务酒店", "org"), "例九商务酒店")
        self.assertEqual(ReviewController.guess_subject_keep(
            "某时到达某镇例九商务酒店", "org"), "某镇例九商务酒店")

        controller.set_subject_trims([("org", "入住例九酒店", "例九酒店")])
        rec = controller.subject_trim("org", "入住例九酒店")
        self.assertEqual(rec["keep"], "例九酒店")
        self.assertEqual(rec["removed_prefix"], "入住")
        after = controller.render("卷")
        self.assertIn("甲某与乙某入住【公司乙】211房", after.text)
        self.assertNotIn("甲某与乙某【公司乙】211房", after.text)
        span = next(s for s in after.spans if s[4] == "例九酒店")
        self.assertEqual(span[4], "例九酒店")

    def test_22_merge_canonical_allows_brackets_letters_digits(self):
        """维护者反馈：带全角括号的机构名「北京例癸（广州）律师事务所」当主写法时必须能合并。"""
        from entity_resolution import CaseRegistry, is_valid_canonical
        self.assertTrue(is_valid_canonical("北京例癸（广州）律师事务所"))
        self.assertTrue(is_valid_canonical("北京例癸(广州)律师事务所"))
        self.assertTrue(is_valid_canonical("3M 中国有限公司"))
        self.assertFalse(is_valid_canonical("北"))
        self.assertFalse(is_valid_canonical("北京\n示例"))
        self.assertFalse(is_valid_canonical("x" * 41))
        reg = CaseRegistry()
        canonical = "北京例癸（广州）律师事务所"
        reg.set_review_decision("org", "某甲" + canonical, canonical, "merge",
                                canonical=canonical)
        item = next(x for x in reg.data["review_decisions"] if x["decision"] == "merge")
        self.assertEqual(item["canonical"], canonical)
        # 新的允许范围之外仍要拦（控制字符/过短）
        with self.assertRaises(ValueError):
            reg.set_review_decision("org", "a", "b", "merge", canonical="北")

    def test_21_trim_both_variants_then_merge_uses_same_code_and_keeps_prefixes(self):
        text = "甲方：例九商贸联合总商会；乙方：例九商贸总商会。"
        controller = ReviewController()
        controller.set_documents([CaseDocument("卷三", text, {"level": "soft"})])
        cand = next(c for c in controller.candidates if c["kind"] == "org")
        controller.set_subject_trims([
            ("org", cand["left"], "商贸联合总商会"),
            ("org", cand["right"], "商贸总商会"),
        ])
        cand2 = next(c for c in controller.candidates
                     if c["kind"] == "org" and c["left"] == cand["left"]
                     and c["right"] == cand["right"])
        controller.decide(cand2, "merge", canonical="商贸联合总商会")
        result = controller.render("卷三")
        self.assertEqual(result.text, "甲方：例九【公司甲】；乙方：例九【公司甲】。")
        codes = {s[2] for s in result.spans}
        self.assertEqual(len(codes), 1)
        self.assertEqual({s[4] for s in result.spans},
                         {"商贸联合总商会", "商贸总商会"})
        confirmed = next(c for c in controller.confirmed_candidates
                         if c["kind"] == "org" and c["canonical"] == "商贸联合总商会")
        self.assertEqual(confirmed["canonical"], "商贸联合总商会")

    def test_22_trim_validation_persist_reload_and_clear(self):
        text = "甲方：例九商贸联合总商会；乙方：例九商贸总商会。"
        docs = [CaseDocument("卷三", text, {"level": "soft"})]
        controller = ReviewController()
        controller.set_documents(docs)
        with self.assertRaises(ValueError):
            controller.set_subject_trims([("org", "例九商贸联合总商会", "不存在")])
        with self.assertRaises(ValueError):
            controller.set_subject_trims([("org", "例九商贸联合总商会", "星")])
        controller.set_subject_trims([("org", "例九商贸联合总商会", "商贸联合总商会")])
        tmp_root = os.environ.get("WB_TMP") or tempfile.gettempdir()
        os.makedirs(tmp_root, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="p0-review-", dir=tmp_root) as tmp:
            path = os.path.join(tmp, "case.json")
            controller.save_registry(path)
            loaded = ReviewController()
            loaded.set_documents(docs)
            loaded.load_registry(path)
            self.assertEqual(loaded.subject_trim("org", "例九商贸联合总商会")["keep"],
                             "商贸联合总商会")
            self.assertIn("例九【公司", loaded.render("卷三").text)
            # keep == raw 表示取消裁剪
            loaded.set_subject_trims([("org", "例九商贸联合总商会", "例九商贸联合总商会")])
            self.assertIsNone(loaded.subject_trim("org", "例九商贸联合总商会"))
            self.assertNotIn("例九【公司", loaded.render("卷三").text)


if __name__ == "__main__":
    unittest.main(verbosity=2)
