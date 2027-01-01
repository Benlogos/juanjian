# -*- coding: utf-8 -*-
"""真实评测驱动的补强：OCR 变体候选规则与机构全称抽取修复（全合成名称）。"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import desensitize_core as core
from entity_resolution import EntityResolver, VariantProfile


def prof(raw, kind="person"):
    return VariantProfile(raw=raw, kind=kind, first_order=(0, 0))


class CandidateRuleTests(unittest.TestCase):
    def test_person_variant_candidates(self):
        sim = EntityResolver._similarity
        self.assertIn("包含", sim(prof("林某丙"), prof("某丙")))
        self.assertTrue(sim(prof("陈某"), prof("陈某性")))
        self.assertIn("包含", sim(prof("周某丙"), prof("周某丙周某丙")))
        self.assertIn("尊称", sim(prof("石总"), prof("石某甲")))
        # 不相关/跨类别不生成候选
        self.assertEqual(sim(prof("林某丙"), prof("陈某")), "")
        self.assertEqual(sim(prof("林某丙"), prof("林某丙", "org")), "")

    def test_org_variant_candidates(self):
        sim = EntityResolver._similarity
        self.assertIn("机构名包含候选",
                      sim(prof("甲州市例六建设有限公司", "org"), prof("例六建设有限公司", "org")))
        self.assertIn("机构名仅一字之差",
                      sim(prof("东源例七建筑工程有限公司", "org"),
                          prof("东源例七建筑工卷有限公司", "org")))
        self.assertIn("高度相似",
                      sim(prof("河源市例己实业有限公司", "org"),
                          prof("河源例己实业有限司", "org")))
        # 纯泛称不能和所有公司配成候选
        self.assertEqual(sim(prof("有限公司", "org"), prof("某某建设有限公司", "org")), "")

    def test_org_same_suffix_fuzzy_candidate_requires_shared_document(self):
        sim = EntityResolver._similarity
        a = prof("例九商贸总商会", "org")
        b = prof("例九商贸联合总商会", "org")
        # 7 vs 9 字同后缀 商会，编辑距 2、相似度 0.875（旧规则 0.88/长度≥8 抓不到）
        self.assertEqual(sim(a, b), "")
        a.documents.add("卷一")
        self.assertEqual(sim(a, b), "")   # 只在同一文书共现时出候选
        b.documents.add("卷一")
        self.assertIn("同后缀高相似", sim(a, b))
        # 后缀不同 / 短名过短不触发
        c = prof("例九商贸总商会", "org")
        c.documents.add("卷一")
        d = prof("例九商贸联合总公司", "org")
        d.documents.add("卷一")
        self.assertEqual(sim(c, d), "")
        self.assertEqual(sim(prof("小商会", "org"), prof("小商会分号", "org")), "")

    def test_org_ocr_residual_containment_candidate(self):
        sim = EntityResolver._similarity
        short = prof("例九发展银股份有限公司", "org")       # 缺「行」，后缀变公司
        long_ = prof("北方例九发展银行股份有限公司城南分行", "org")
        self.assertEqual(sim(short, long_), "")
        short.documents.add("卷二")
        long_.documents.add("卷二")
        self.assertIn("OCR 残本包含", sim(short, long_))
        # 不同文书共现约束生效
        short.documents.clear()
        short.documents.add("卷二")
        long_.documents.clear()
        long_.documents.add("卷三")
        self.assertEqual(sim(short, long_), "")
        # 只覆盖一部分（<95%）不触发
        x = prof("星河发展银股份有限公司", "org")
        y = prof("北方例九发展银行股份有限公司城南分行", "org")
        x.documents.add("卷二")
        y.documents.add("卷二")
        self.assertEqual(sim(x, y), "")

    def test_new_org_candidates_stay_review_only_end_to_end(self):
        from case_adapter import CaseDocument, CaseEngine
        text = ("甲方：例九商贸联合总商会；乙方：例九商贸总商会。\n"
                "开户行：北方例九发展银行股份有限公司广州分行；户名：例九发展银股份有限公司。\n")
        prepared = CaseEngine(None).prepare([CaseDocument("卷三", text, {"level": "soft"})])
        codes = {e.raw: e.alias for e in prepared.doc_entities.get("卷三", [])}
        self.assertNotEqual(codes.get("例九商贸联合总商会"), codes.get("例九商贸总商会"))
        self.assertNotEqual(codes.get("北方例九发展银行股份有限公司广州分行"),
                            codes.get("例九发展银股份有限公司"))
        reasons = {(c["left"], c["right"]): c.get("reason", "") for c in prepared.review_candidates
                   if c.get("kind") == "org"}
        joined = " / ".join(reasons.values())
        self.assertIn("同后缀高相似", joined)
        for c in prepared.review_candidates:
            if c.get("kind") == "org":
                self.assertEqual(c.get("status"), "review")

    def test_org_candidates_are_review_only(self):
        from case_adapter import CaseDocument, CaseEngine
        docs = [CaseDocument("卷一", "原告：东源例七建筑工程有限公司。\n被告：东源例七建筑工卷有限公司。",
                             {"level": "soft"})]
        prepared = CaseEngine(None).prepare(docs)
        codes = {}
        for ent in prepared.doc_entities.get("卷一", []):
            codes[ent.raw] = ent.alias
        self.assertIn("东源例七建筑工程有限公司", codes)
        self.assertIn("东源例七建筑工卷有限公司", codes)
        self.assertNotEqual(codes["东源例七建筑工程有限公司"], codes["东源例七建筑工卷有限公司"],
                            "相似候选不能自动合并")
        org_cands = [c for c in prepared.review_candidates
                     if c.get("kind") == "org"
                     and {c["left"], c["right"]} == {"东源例七建筑工程有限公司", "东源例七建筑工卷有限公司"}]
        self.assertTrue(org_cands, "相似机构应进入复核候选")
        self.assertEqual(org_cands[0]["status"], "review")


class OrgExtractFixTests(unittest.TestCase):
    def _orgs(self, text):
        return [e for e in core.extract_entities(text, manual=[]) if e.kind == "org"]

    def test_province_prefix_kept_in_full_bank_name(self):
        ents = self._orgs("户名:广东例庚农村商业银行股份有限公司 账号:123")
        self.assertEqual([e.raw for e in ents], ["广东例庚农村商业银行股份有限公司"])

    def test_parenthesized_place_and_company_suffix(self):
        ents = self._orgs("收款人全称:例九（河源）税务师事务所有限公司")
        self.assertEqual([e.raw for e in ents], ["例九（河源）税务师事务所有限公司"])

    def test_ocr_shortened_limited_company_suffix(self):
        ents = self._orgs("乙方（受让方）:河源例己实业有限司")
        self.assertEqual([e.raw for e in ents], ["河源例己实业有限司"])

    def test_partnership_tail_attached_as_alias(self):
        ents = self._orgs("收款人全称:广东例十一税务师事务所（普通合伙）")
        self.assertEqual(len(ents), 1)
        self.assertEqual(ents[0].raw, "广东例十一税务师事务所")
        self.assertIn("广东例十一税务师事务所（普通合伙）", ents[0].aliases)


if __name__ == "__main__":
    unittest.main()
