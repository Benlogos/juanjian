# -*- coding: utf-8 -*-
"""desens_scan 单元覆盖补充（覆盖率尾数：清洗/别名/组织扫描边界分支）。"""
import os
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import desens_scan as S  # noqa: E402


class DesensScanEdgeUnitsTests(unittest.TestCase):
    def test_looks_like_name_role_and_skip_paren_alias(self):
        self.assertFalse(S._looks_like_name(next(iter(S._ROLE_SET))))
        self.assertEqual(S._skip_paren("前（下称乙）后", 6), 6)

    def test_snap_place_stop_tail_and_expand_branches(self):
        text = "。另查明系广州例一科技有限公司"
        self.assertEqual(S._snap_place(text, 1, len(text)), 5)
        self.assertEqual(S._expand_org_left("第六工程有限公司", 4), 0)
        self.assertEqual(S._expand_org_left("（甲科技有限公司", 4), 4)

    def test_civil_and_biz_orgs_skip_branches(self):
        self.assertEqual(S.scan_civil_orgs("医院"), [])
        with mock.patch.object(S, "_ORG_PRONOUN", ("广州例一科技有限公司",)):
            self.assertEqual(S.scan_civil_orgs("广州例一科技有限公司"), [])
        text = "福鼎市例辛茶叶店 福鼎市例辛茶叶店"
        self.assertEqual(len(S.scan_biz_orgs(text)), 1)
        with mock.patch.object(S, "_ORG_PRONOUN", ("福鼎市例辛茶叶店",)):
            self.assertEqual(S.scan_biz_orgs("福鼎市例辛茶叶店"), [])

    def test_admin_place_head_and_biz_org_continue(self):
        self.assertEqual(S._admin_place_head("的甲市某公司"), "")
        self.assertFalse(S._is_biz_org("甲专卖店"))

    def test_take_brand_and_loose_edge_branches(self):
        self.assertIsNone(S._take_brand("甲", 10, "甲"))       # 切片长度不足
        self.assertIsNone(S._take_brand("下称甲", 2, "下称甲"))  # 下称不是字号
        self.assertIsNone(S._take_brand_loose("甲", 10))
        self.assertEqual(S._take_brand_loose("国家", 2), (0, "国家"))
        self.assertIsNone(S._take_brand_loose("下称", 2))

    def test_org_left_top_prefix_breaks(self):
        text = "乙丙人民医院 乙丙 乙丙"
        self.assertEqual(S._org_left(text, 4, text), 2)      # saw_top 后遇到普通字号 → 停
        text2 = "国家医院"
        self.assertEqual(S._org_left(text2, 2, text2), 0)    # 命中 _TOP_PREFIX

    def test_scan_orgs_wraps_dedup_and_short_name(self):
        self.assertEqual(S.scan_orgs("仲裁院"), [])
        wrapped = S.scan_orgs("【例甲国际仲裁院】仲裁 例甲国际仲裁院",
                              judicial=True, gov=False)
        self.assertEqual(len(wrapped), 1)
        self.assertTrue(wrapped[0][2])                      # 首次出现即带括号写法
        twice = S.scan_orgs("例甲国际仲裁院 再次提交【例甲国际仲裁院】", judicial=True,
                            gov=False)
        self.assertEqual(len(twice), 1)
        self.assertTrue(twice[0][2])                        # 重复出现时补记带括号写法
        with mock.patch.object(S, "ORG_JUDICIAL", ("原审法院",)):
            self.assertEqual(S.scan_orgs("原审法院", judicial=True, gov=False), [])

        class _WeirdText(str):
            def __contains__(self, _item):
                return False              # 模拟边界切出原文里不存在的串

        with mock.patch.object(S, "_org_left", return_value=0):
            self.assertEqual(S.scan_orgs(_WeirdText("例甲国际仲裁院"), judicial=True,
                                         gov=False), [])

    def test_repair_split_org_branches(self):
        text = "被告：成都例十三科\n技有限公司"
        m = type("M", (), {"end": lambda self: len("被告：成都例十三科")})()
        merged = S._repair_split_org(text, m, "成都例十三科")
        self.assertEqual(merged, "成都例十三科技有限公司")
        text2 = "提交人：广州例一科技有限公司\n案号：（2025）粤0101民初12345号"
        m2 = type("M", (), {"end": lambda self: len("提交人：广州例一科技有限公司")})()
        self.assertEqual(S._repair_split_org(text2, m2, "广州例一科技有限公司"),
                         "广州例一科技有限公司")
        text3 = "被告：成都例十三科\n当庭提交"
        m3 = type("M", (), {"end": lambda self: len("被告：成都例十三科")})()
        self.assertEqual(S._repair_split_org(text3, m3, "成都例十三科"), "成都例十三科")

    def test_cut_org_head_short_rest(self):
        self.assertEqual(S._cut_org_head("至今甲乙丙"), "至今甲乙丙")

    def test_alias_ok_reject_branches(self):
        head = S._COUNTRY_HEAD[0]
        self.assertFalse(S._alias_ok("甲", "某甲"))
        self.assertFalse(S._alias_ok(head, head + "某科技有限公司"))
        self.assertFalse(S._alias_ok(head + "民", head + "民生科技有限公司"))
        self.assertFalse(S._alias_ok("广东", "广东某科技有限公司"))
        self.assertFalse(S._alias_ok("例甲", "例甲市某科技有限公司"))

    def test_strip_org_country_head_and_admin_residue(self):
        aliases = S._strip_org("中国民生科技有限公司")
        self.assertIn("民生科技", aliases)
        self.assertIn("民生科技有限公司", aliases)

    def test_addr_core_aliases_suffix_in_text(self):
        raw = "广东省广州市番禺区示例路三幢5号701"
        got = S._addr_core_aliases(raw, raw + "房")
        self.assertTrue(any(a.endswith("房") for a in got), got)

    def test_prune_risky_alias_branches(self):
        class _E:
            def __init__(self, raw, aliases):
                self.raw = raw
                self.aliases = set(aliases)

        # 未在正文出现 → cnt 空
        e1 = _E("某甲科技有限公司", ["支付"])
        S._prune_risky_alias("无关文本", [e1])
        self.assertIn("支付", e1.aliases)
        # 紧跟非汉字（标点）→ 保留
        e2 = _E("某乙科技有限公司", ["甲乙"])
        S._prune_risky_alias("甲乙!" * 30, [e2])
        self.assertIn("甲乙", e2.aliases)
        # 紧跟机构名续字 → 保留
        e3 = _E("某丙科技有限公司", ["甲乙"])
        S._prune_risky_alias("甲乙公司" * 30, [e3])
        self.assertIn("甲乙", e3.aliases)
        # 紧跟普通汉字且高频 → 剔除
        e4 = _E("某丁科技有限公司", ["甲乙"])
        S._prune_risky_alias("甲乙宝" * 30, [e4])
        self.assertNotIn("甲乙", e4.aliases)
        # 末尾命中导致后继字为空 → 保留
        e5 = _E("某戊科技有限公司", ["甲乙"])
        with mock.patch.object(S, "_ALIAS_COMMON_MIN", 1):
            S._prune_risky_alias("甲乙", [e5])
        self.assertIn("甲乙", e5.aliases)

    def test_scan_suffix_names_skip_branches(self):
        self.assertEqual(S.scan_suffix_names("张abc律师"), [])
        self.assertEqual(S.scan_suffix_names("甲乙律师"), [])
        with mock.patch.object(S, "_NOT_NAME", {"张三"}):
            self.assertEqual(S.scan_suffix_names("张三律师"), [])
        with mock.patch.object(S, "_looks_like_name", return_value=False):
            self.assertEqual(S.scan_suffix_names("张三律师"), [])

    def test_scan_wm_banner_skip_branches(self):
        digits = "12345678901234567"
        self.assertEqual(S.scan_wm_banner("甲乙" + digits), [])
        with mock.patch.object(S, "_NOT_NAME", {"张三"}):
            self.assertEqual(S.scan_wm_banner("张三" + digits), [])
        with mock.patch.object(S, "_looks_like_name", return_value=False):
            self.assertEqual(S.scan_wm_banner("张三" + digits), [])

    def test_scan_names_nc_tags_sign_fallback_and_parallel(self):
        text = "立卷人</td><td>刘某某"
        got = S.scan_names_nc(text)
        self.assertTrue(any(name == "刘某某" for _role, name, _pos in got), got)
        text2 = "立卷人刘某某 秦某某 现在"
        got2 = S.scan_names_nc(text2)
        names = [name for _r, name, _p in got2]
        self.assertIn("刘某某", names)
        self.assertIn("秦某某", names)

    def test_scan_names_nc_overflow_guard(self):
        class _Match:
            def __init__(self, i):
                self.i = i

            def group(self, _n=0):
                return "被告人"

            def start(self):
                return self.i

            def end(self):
                return self.i + 3

        class _Re:
            def finditer(self, _text):
                return [_Match(i) for i in range(0, 500 * 3, 3)]

        with mock.patch.object(S, "_RE_ROLE_NC", _Re()), \
                mock.patch.object(S, "_pick_name", return_value="张三"):
            out = S.scan_names_nc("被告人" * 500)
        self.assertEqual(len(out), 401)


if __name__ == "__main__":
    unittest.main()
