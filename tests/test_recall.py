# -*- coding: utf-8 -*-
"""P0 召回增强合成测试。"""
from __future__ import annotations

import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from case_adapter import CaseDocument, CaseEngine, core
from review_recall import apply_high_recall, scan_recall


TEXT = (
    "答:父亲:张某庚76岁母亲:王某丙75岁儿子:张某辛9岁小学三年级。"
    "公司文员李某丙负责货柜安排。财务主管赵某。\n"
    "我公司对外称广州例八贸易有限公司，又叫“例八冻肉店”，也叫例八公司。"
    "广州市例十六贸易发展有公司、广州市例十五进出口勿有限公司。"
)


class P0RecallTests(unittest.TestCase):
    def test_01_structured_recall_rules_find_expected_categories(self):
        candidates = scan_recall(TEXT)
        rules = {item["rule"] for item in candidates}
        self.assertIn("family_relation", rules)
        self.assertIn("job_name_action", rules)
        self.assertIn("job_name_loose", rules)
        self.assertIn("declared_org_alias", rules)
        self.assertIn("damaged_org_suffix", rules)
        raw = {item["raw"] for item in candidates}
        for name in ("张某庚", "王某丙", "张某辛", "李某丙", "例八冻肉店",
                     "广州市例十六贸易发展有公司", "广州市例十五进出口勿有限公司"):
            self.assertIn(name, raw)

    def test_02_high_recall_applies_but_loose_job_name_stays_review_only(self):
        original = core.extract_entities(TEXT, manual=[])
        enhanced, applied = apply_high_recall(TEXT, original)
        forms = {e.raw for e in enhanced} | {a for e in enhanced for a in e.aliases}
        for name in ("张某庚", "王某丙", "张某辛", "李某丙", "例八冻肉店",
                     "例八公司", "广州市例十六贸易发展有公司", "广州市例十五进出口勿有限公司"):
            self.assertIn(name, forms)
        self.assertFalse(any(e.raw == "赵某" and e.source == "recall_v2" for e in enhanced))

    def test_03_adapter_recall_v2_masks_previously_uncovered_synthetic_values(self):
        engine = CaseEngine()
        prepared = engine.prepare([
            CaseDocument("合成", TEXT, {"level": "standard", "recall_v2": True})
        ])
        result = engine.render(prepared, "合成")
        for name in ("张某庚", "王某丙", "张某辛", "李某丙", "例八冻肉店",
                     "广州市例十六贸易发展有公司", "广州市例十五进出口勿有限公司"):
            self.assertNotIn(name, result.text)
        self.assertIn("赵某", result.text)

    def test_04_family_relation_with_age_allows_rare_surname(self):
        text = "答:母亲:简某某75岁。"
        candidates = scan_recall(text)
        self.assertTrue(any(x["raw"] == "简某某" and x["rule"] == "family_relation"
                            for x in candidates))
        engine = CaseEngine()
        prepared = engine.prepare([
            CaseDocument("合成", text, {"level": "standard", "recall_v2": True})
        ])
        self.assertNotIn("简某某", engine.render(prepared, "合成").text)

    def test_05_boss_job_title_with_punctuation_is_high_confidence(self):
        text = "我去找老板司机周某乙，见面后他交给我一部手机。"
        candidates = scan_recall(text)
        self.assertTrue(any(x["raw"] == "周某乙" and x["rule"] == "boss_job_name"
                            and x["confidence"] == "high" for x in candidates))
        engine = CaseEngine()
        prepared = engine.prepare([
            CaseDocument("合成", text, {"level": "standard", "recall_v2": True})
        ])
        self.assertNotIn("周某乙", engine.render(prepared, "合成").text)


if __name__ == "__main__":
    unittest.main(verbosity=2)
