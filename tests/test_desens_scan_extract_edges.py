# -*- coding: utf-8 -*-
"""脱敏扫描/清洗层（desens_scan.py）与抽取编排层（desens_extract.py）边缘分支单测（覆盖率提升）。

覆盖：辅助判定函数的边界输入、机构/地址/姓名扫描的边角写法、抽取通道的开关矩阵与别名处理。
全部合成文本，不依赖真实卷宗。
"""
from __future__ import annotations

import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import desens_extract as E
import desens_scan as S
import desensitize_core as D


class ScanHelperEdgeTests(unittest.TestCase):
    def test_pick_sign_name_edges(self):
        self.assertEqual(S._pick_sign_name("张三丰"), "张三丰")
        self.assertEqual(S._pick_sign_name("张三"), "张三")
        self.assertEqual(S._pick_sign_name("张"), "")
        self.assertEqual(S._pick_sign_name("张三丰丰"), "")
        self.assertEqual(S._pick_sign_name("被告人"), "")
        self.assertEqual(S._pick_sign_name("现在开"), "")
        self.assertEqual(S._pick_sign_name("大富"), "大富")
        self.assertEqual(S._pick_sign_name("现在"), "")

    def test_looks_like_name_edges(self):
        self.assertFalse(S._looks_like_name(""))
        self.assertFalse(S._looks_like_name("张"))
        self.assertFalse(S._looks_like_name("现在开庭"))
        self.assertFalse(S._looks_like_name("张职务"))
        self.assertFalse(S._looks_like_name("张" * 7))
        self.assertFalse(S._looks_like_name("阿卜杜拉·买买提艾力江长名"))
        self.assertTrue(S._looks_like_name("阿卜杜拉·买买提"))
        self.assertTrue(S._looks_like_name("张三"))

    def test_flat_index_and_paren_helpers(self):
        flat, idx = S._flatten("甲\n乙\r\n丙")
        self.assertEqual(flat, "甲乙丙")
        self.assertEqual(idx[-1], 5)
        self.assertEqual(idx[0], 0)
        # _skip_paren 各种形态
        self.assertEqual(S._skip_paren("abc", 0), 0)
        self.assertEqual(S._skip_paren("abc", 2), 2)
        self.assertEqual(S._skip_paren("甲((乙))丙", 6), 1)
        self.assertEqual(S._skip_paren("甲(\n乙)丙", 5), 5)
        self.assertEqual(S._skip_paren(")abc", 1), 1)
        self.assertEqual(S._skip_paren("甲（以下简称乙）丙", 7), 7)
        self.assertEqual(S._skip_paren("甲(广州)科技", 5), 1)
        # _inside_paren 缓存与边界
        self.assertFalse(S._inside_paren("(示例)", 0))
        self.assertFalse(S._inside_paren("x", 5))
        self.assertTrue(S._inside_paren("(示例)", 3))
        self.assertTrue(S._inside_paren("(示例)", 2))   # 命中缓存

    def test_snap_place_and_left_ok_and_trim(self):
        self.assertEqual(S._snap_place("甲科技有限公司", 0, 5), 0)
        self.assertEqual(S._snap_place("甲科技有限公司", 1, 5), 1)
        text = "X甲广州科技有限公司"
        self.assertEqual(S._snap_place(text, 1, len(text)), 2)
        text = "X(广州)科技有限公司"
        self.assertEqual(S._snap_place(text, 1, len(text)), 1)
        text = "X被告人某某广州科技有限公司"
        self.assertEqual(S._snap_place(text, 1, len(text)), 1)
        text = "X李某甲广州科技有限公司"
        self.assertEqual(S._snap_place(text, 1, len(text)), 4)
        text = "X系广州科技有限公司"
        self.assertEqual(S._snap_place(text, 1, len(text)), 2)
        self.assertTrue(S._left_ok("x", 0))
        self.assertTrue(S._left_ok("abc", 1))
        self.assertTrue(S._left_ok("的某甲", 1))
        self.assertTrue(S._left_ok("人某甲", 1))
        self.assertFalse(S._left_ok("某某甲", 1))
        self.assertEqual(S._trim_role_prefix("原告某某甲科技有限公司"), "某某甲科技有限公司")
        self.assertIsInstance(S._has_brand("广州华信科技有限公司"), bool)
        self.assertIsInstance(S._has_brand("广州建设工程有限公司"), bool)
        self.assertEqual(S._admin_place_head("河源市例五房地产有限公司"), "河源")
        self.assertEqual(S._admin_place_head(""), "")
        self.assertEqual(S._admin_place_head("某某"), "")
        self.assertEqual(S._strip_country_head("中国民生银行"), "民生银行")
        self.assertEqual(S._strip_country_head("北京银行"), "北京银行")

    def test_entity_repr_and_cut_helpers(self):
        ent = S.Entity("张三", role="原告", kind="person", page=2)
        self.assertIn("张三", repr(ent))
        self.assertEqual(S._cut_field_tail("张三工作单位"), "张三")
        self.assertEqual(S._cut_field_tail("张三职务地址电话"), "张三")
        self.assertEqual(S._cut_field_tail(""), "")
        self.assertEqual(S._clean_name(" 张三（男） "), "张三")
        self.assertEqual(S._clean_name("某公司（以下简称某司）"), "某公司")
        self.assertTrue(S._clean_name("某公司（这是一段很长很长的说明文字）").endswith("）"))

    def test_org_predicates_and_cuts(self):
        self.assertTrue(S._is_biz_org("福鼎市示例茶叶店"))
        self.assertTrue(S._is_biz_org("广州酒店"))
        self.assertFalse(S._is_biz_org("该店"))
        self.assertFalse(S._is_biz_org("工厂"))
        self.assertFalse(S._is_biz_org("连锁店"))
        self.assertTrue(S._is_org("广州华信科技有限公司"))
        self.assertTrue(S._is_kept_org("中国工商银行"))
        self.assertTrue(S._is_kept_org("天河区人民法院"))
        self.assertFalse(S._is_kept_org("天河区人民法院", mask_judicial=True))
        self.assertTrue(S._is_kept_org("示例区人民政府"))
        self.assertFalse(S._is_kept_org("示例区人民政府", mask_gov=True))
        self.assertFalse(S._is_kept_org("广州华信科技有限公司"))
        self.assertEqual(S._cut_org_tail("广州华信科技有限公司法定代表人"), "广州华信科技有限公司")
        self.assertEqual(S._cut_org_head("至今福鼎市示例茶业有限公司"), "福鼎市示例茶业有限公司")
        self.assertIsInstance(S._strip_org("广州华信科技有限公司"), set)
        self.assertIsInstance(S._strip_org("广东（广州）华信科技有限公司"), set)
        self.assertIsInstance(S._addr_core_aliases("广州市天河区示例路101号"), set)

    def test_scan_corpus_smoke(self):
        texts = [
            "原告广州华信科技有限公司与被告深圳市海纳贸易有限公司（以下简称海纳公司）签订合同。",
            "另查明华信科技（广州）有限公司与华信科技有限公司系关联公司。",
            "本院认为，示例区人民政府应当依法履行职责；中华人民共和国最高人民法院作出裁定。",
            "经营者：福鼎市示例茶叶店；地址：广州市天河区示例路101号。",
            "被告人张三，男，成年。其父张某某、母李某某。",
            "辩护人王五，系广东某某律师事务所律师。",
            "文件尾部签名：审判长　赵六\n审判员　钱七\n二〇二四年一月一日",
            "水印：某某院_某某某+执业证号 某某院_某某某+执业证号",
            "（2024）示例刑初1号\n<!-- page 1 of 1 -->",
            "广州华信科技有限公司\n\n广州华信科技有限公司（普通合伙）",
        ]
        for t in texts:
            self.assertIsInstance(S.scan_civil_orgs(t), list)
            self.assertIsInstance(S.scan_biz_orgs(t), list)
            self.assertIsInstance(S.scan_orgs(t), list)
            self.assertIsInstance(S.scan_orgs(t, judicial=False, gov=False), list)
            self.assertIsInstance(S.scan_suffix_names(t), list)
            self.assertIsInstance(S.scan_wm_banner(t), list)
            self.assertIsInstance(S.scan_names_nc(t), list)
            bag = E._EntityBag(keep=[], fixed_of={})
            for raw in ("广州华信科技有限公司", "华信科技有限公司", "广州华信科技有限公司"):
                bag.add(raw, "", "org", 1, "anchor")
            self.assertIsInstance(S._prune_risky_alias(t, bag.order), object)
            self.assertIsInstance(S._prune_risky_alias(t, []), object)


class ExtractEdgeTests(unittest.TestCase):
    def test_manual_mode_entities(self):
        text = "甲方：某某\n科技公司；乙方：另一家公司。"
        manual = [
            {"term": "某某", "action": "mask"},
            {"term": "另一家", "action": "as", "repl": "某方"},
            {"term": "不存在", "action": "mask"},
            {"term": "", "action": "mask"},
            {"term": "某某", "action": "mask"},
        ]
        ents = E._entities_from_manual(text, manual)
        self.assertEqual([e.raw for e in ents], ["某某", "另一家"])
        self.assertEqual(ents[1].fixed, "某方")
        # 换行切断也能命中（容忍空白）
        ents2 = E._entities_from_manual("某某\n科技", [{"term": "某某科技", "action": "mask"}])
        self.assertEqual([e.raw for e in ents2], ["某某科技"])

    def test_coord_names_branches(self):
        # 两端重复出现的一对 → 都收
        text = "张三、李四 张三、李四 张三、李四"
        got = E._coord_names(text, set())
        self.assertEqual(set(got), {"张三", "李四"})
        # 一端已知 → 扩散
        text2 = "张三、王五 王五说 王五又说"
        got2 = E._coord_names(text2, {"张三"})
        self.assertIn("王五", got2)
        # 左组多啃一个字：三字截断
        text3 = "面板高某、陈某某 面板高某、陈某某 高某、陈某某"
        got3 = E._coord_names(text3, set())
        self.assertIn("高某", got3)
        # 普通词对（非姓氏开头）不收
        self.assertEqual(E._coord_names("债务、债权 债务、债权", set()), {})
        # 单次出现且不常见 → 不收；出现≥3 次单边 → 收自己
        text4 = "冯某某、杨某某，离开。冯某某 冯某某 冯某某"
        got4 = E._coord_names(text4, set())
        self.assertIn("冯某某", got4)
        self.assertIn("杨某某", got4)
        # 相同左右 / 太短 / 不像名字
        self.assertEqual(E._coord_names("张三、张三 张三、张三", set()), {})
        self.assertEqual(E._coord_names("张三、现在开 张三、现在开", set()), {})

    def test_cut_addr_branches(self):
        self.assertEqual(E._cut_addr("<td>   </td>"), "")
        self.assertEqual(E._cut_addr("<td>广州市天河区示例路101号"), "广州市天河区示例路101号")
        self.assertEqual(E._cut_addr("广州市天河区<残缺"), "")
        self.assertEqual(E._cut_addr("50000000000"), "")
        self.assertEqual(E._cut_addr("地址广州市天河区示例路101号"), "广州市天河区示例路101号")
        self.assertEqual(E._cut_addr("址:广州市天河区示例路101号"), "广州市天河区示例路101号")
        self.assertEqual(E._cut_addr("·为位于广州市天河区示例路101号"), "广州市天河区示例路101号")
        self.assertEqual(E._cut_addr("广州市天河区示例路101号法定代表人：张三"), "广州市天河区示例路101号")
        self.assertEqual(E._cut_addr("广州市天河区示例路101号(部位:0室)"),
                         "广州市天河区示例路101号(部位:0室)")
        self.assertEqual(E._cut_addr("广州市天河区示例路101号邮箱：a"), "广州市天河区示例路101号")
        self.assertEqual(E._cut_addr("广州市天河区示例路101号20240001"), "广州市天河区示例路101号")
        self.assertEqual(E._cut_addr("广州市天河区示例路101房问:"), "广州市天河区示例路101房")
        self.assertEqual(E._cut_addr(""), "")
        self.assertEqual(E._cut_addr("广州市天河区示例路101号答"), "广州市天河区示例路101号")

    def test_entity_bag_edges(self):
        bag = E._EntityBag(keep=["保留公司"], fixed_of={"固定名": "某名"}, mask_judicial=True)
        self.assertIsNone(bag.add("短", "", "person", 1, "anchor"))
        self.assertIsNone(bag.add("保留公司", "", "org", 1, "anchor"))
        self.assertIsNone(bag.add("张三123", "", "person", 1, "anchor"))
        self.assertIsNone(bag.add("签名", "", "person", 1, "anchor"))
        plain_bag = E._EntityBag(keep=[], fixed_of={})
        self.assertIsNone(plain_bag.add("天河区人民法院", "", "org", 1, "anchor"))
        self.assertIsNotNone(bag.add("天河区人民法院", "", "org", 1, "anchor"))
        self.assertIsNone(bag.add("", "", "org", 1, "anchor"))
        e1 = bag.add("广州华信科技有限公司", "原告", "org", 1, "anchor")
        self.assertIsNotNone(e1)
        # 同实体再来 → 合并补 role/fixed
        e2 = bag.add("广州华信科技有限公司", "", "org", 1, "anchor")
        self.assertIs(e1, e2)
        # 残本并入本尊（后缀方向 / 前缀方向）
        e3 = bag.add("华信科技有限公司", "", "org", 1, "anchor")
        self.assertIs(e3, e1)
        e4 = bag.add("广州华信科技有限公司广州", "", "org", 1, "anchor")
        self.assertIsNotNone(e4)
        fixed_bag = E._EntityBag(keep=[], fixed_of={"固定名": "某名"})
        ef = fixed_bag.add("固定名", "", "person", 1, "anchor")
        self.assertEqual(ef.fixed, "某名")
        ef2 = fixed_bag.add("固定名", "", "person", 1, "anchor")
        self.assertIs(ef, ef2)
        # 先把实体建好，后面 fixed_of 再补到已有实体上
        bag2 = E._EntityBag(keep=[], fixed_of={"李四": "某甲"})
        bag2.add("李四", "", "person", 1, "anchor")
        self.assertEqual(bag2.found["李四"].fixed, "某甲")

    def test_extract_entities_option_matrix(self):
        text = (
            "原告：广州华信科技有限公司，法定代表人：张三，男，汉族。\n"
            "被告：深圳市海纳贸易有限公司，委托诉讼代理人：李四。\n"
            "审判长　王五\n\n"
            "住广州市天河区示例路101号。\n"
            "户籍地址：广州市天河区示例路101号\n"
            "另见某合作方（自定义词）与目标词条。\n"
            "张三、赵六共同实施；张三、赵六再次出现。\n"
            "备注：广州华信科技有限公司（普通合伙）与某某（简称某方）。\n"
        )
        for mask_j in (False, True):
            for mask_g in (False, True):
                ents = E.extract_entities(
                    text, extra_terms=["目标词条", "不存在的词"], keep=["保留词"],
                    mask_judicial=mask_j, mask_gov=mask_g)
                self.assertIsInstance(ents, list)
        # manual 形态：as / hide / mask / keep
        ents = E.extract_entities(
            text, manual=[{"term": "张三", "action": "as", "repl": "某甲"},
                          {"term": "李四", "action": "hide"},
                          {"term": "王五", "action": "keep"},
                          {"term": "目标词条", "action": "mask"}])
        raws = {e.raw: e for e in ents}
        self.assertIn("张三", raws)
        self.assertEqual(raws["张三"].fixed, "某甲")
        self.assertNotIn("王五", raws)
        # 模型候选：person / addr / 过滤项
        mc = [{"raw": "张三", "kind": "person"}, {"raw": "李四", "kind": "addr"},
              {"raw": "", "kind": "person"}, {"raw": "不在文本里", "kind": "person"},
              {"raw": "王五", "kind": "other"}]
        ents2 = E.extract_entities("张三与李四和赵六。", model_candidates=mc)
        self.assertTrue(any(e.raw == "张三" for e in ents2))
        # 非法 manual 项 / 未知动作 走 _norm_manual 过滤
        ents3 = E.extract_entities("张三。", manual=[{"term": "张三", "action": "bogus"},
                                                     {"term": "张三", "action": "mask"}])
        self.assertTrue(any(e.raw == "张三" for e in ents3))

    def test_assign_codes_and_def_aliases(self):
        ents = E.extract_entities(
            "原告：广州华信科技有限公司（以下简称华信公司）与被告：张三。")
        E.assign_codes(ents)
        self.assertTrue(all(e.alias for e in ents))
        text = (
            "原告广州华信科技有限公司（以下简称华信公司）与被告深圳市海纳贸易有限公司。\n"
            "华信公司与海纳公司签订合同。\n"
            "广州华信科技有限公司与广州华信科技有限公司（简称华信科技）均认可。\n"
        )
        ents2 = E.extract_entities(text)
        E.assign_codes(ents2)
        E.collect_def_aliases(text, ents2)
        aliases = set()
        for e in ents2:
            aliases |= set(e.aliases)
        self.assertTrue(aliases)
        # 别名太短 / 与全称重名 / 找不到归属
        text3 = "甲方（简称甲）与乙方（简称甲乙丙丁）；广州华信科技有限公司（简称）"
        ents3 = E.extract_entities(text3)
        E.assign_codes(ents3)
        E.collect_def_aliases(text3, ents3)
        E.collect_def_aliases("无实体文本", [])

    def test_public_desensitize_smoke(self):
        res = D.desensitize(
            "原告：张三，男。被告：李四，男。联系邮箱：test@example.com。", {})
        self.assertTrue(res.checked)
        self.assertNotIn("张三", res.text)


if __name__ == "__main__":
    unittest.main(verbosity=2)
