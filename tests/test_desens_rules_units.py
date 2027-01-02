# -*- coding: utf-8 -*-
"""规则层 `desens_rules.py` 的边界分支单测（覆盖率提升 / Batch 25）。

覆盖：档位标记（custom/manual/未知）、身份证/信用代码校验长度与非数字、15 位旧证
生日闸门、手机号归一化（0086/86 前缀）、markdown 管道表与 HTML 表格列扫描的
空行/竖排表单重置/串表闸门/超长值/短行/卡号兜底。
"""
from __future__ import annotations

import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import desens_rules as r


class DesensRulesUnitTests(unittest.TestCase):
    # ------------------------------------------------------------ 档位标记
    def test_output_tag_custom_manual_and_unknown(self):
        self.assertEqual(r.output_tag({"custom": True}), "自定义")
        self.assertEqual(r.output_tag({"mode": "manual"}), "自定义")
        self.assertEqual(r.output_tag({"mode": "redact", "level": "keep"}), "最严")
        self.assertEqual(r.output_tag(None), "标准")
        self.assertEqual(r.output_tag({"level": "未知档"}), "标准")
        # mark/entity 优先于 custom
        self.assertEqual(r.output_tag({"mode": "mark", "custom": True}), "标注")
        self.assertEqual(r.output_tag({"mode": "entity", "custom": True}), "仅主体")

    # ------------------------------------------------------------ 校验位
    def test_check_idcard_and_uscc_edges(self):
        # 长度不对
        self.assertFalse(r.check_idcard("123456"))
        self.assertFalse(r.check_uscc("123456"))
        # 前 17 位里出现非数字 → 吞掉 ValueError
        self.assertFalse(r.check_idcard("1101011990A1011234"))
        # 前 17 位里出现字母表外字符（Z / I / O）→ 吞掉 ValueError
        self.assertFalse(r.check_uscc("1101011990010112Z3"))
        self.assertFalse(r.check_uscc("1101011990010112I3"))
        # 合法校验位仍能通过（GB 11643 示例：11010519491231002X）
        self.assertTrue(r.check_idcard("11010519491231002X"))

    def test_valid_date_and_id15_gate(self):
        self.assertTrue(r._valid_date(2024, 2, 29))
        self.assertFalse(r._valid_date(2023, 2, 29))
        self.assertFalse(r._valid_date(2024, 13, 1))
        # 15 位旧证：长度 / 纯数字 / 首位非 0 / 生日合法
        self.assertFalse(r._check_id15("11010190010112"))
        self.assertFalse(r._check_id15("110101A00101123"))
        self.assertFalse(r._check_id15("010101900101123"))
        self.assertTrue(r._check_id15("110101900101123"))
        self.assertFalse(r._check_id15("110101900230123"))   # 2 月 30 日

    def test_norm_phone_strips_prefixes(self):
        self.assertEqual(r._norm_phone("+86 139 0000 0000"), "13900000000")
        self.assertEqual(r._norm_phone("0086-13900000000"), "13900000000")
        self.assertEqual(r._norm_phone("139-0000-0000"), "13900000000")
        # 13 位且以 86 开头才剥 86 前缀
        self.assertEqual(r._norm_phone("8613900000000"), "13900000000")
        self.assertEqual(r._norm_phone("86139000000"), "86139000000")

    # ------------------------------------------------------------ markdown 表
    def test_scan_md_tables_empty_row_and_no_header(self):
        md = (
            "|  |  |\n"                 # 全空行 → 跳过
            "| 1 | 2 | 3 |\n"           # 还没表头 → 跳过
            "| 序号 | 姓名 | 数值 |\n"   # 表头：命中"姓名"列
            "| 1 | 钱某某 | 100 |\n"
        )
        out = r.scan_md_tables(md)
        self.assertEqual([(k, v) for k, v, _p in out], [("name", "钱某某")])

    def test_scan_md_tables_header_reset_and_guards(self):
        # 两列竖排表单式表头（少于 3 格）→ 重置列映射，后续数据行不抽
        md_two = "| 序号 | 姓名 |\n| 1 | 钱某某 |\n"
        self.assertEqual(r.scan_md_tables(md_two), [])
        # 带冒号收尾的标签-值行 → 重置
        md_colon = "| 序号 | 姓名 | 金额 |\n| 1 | 钱某某 | 100 |\n| 2 | 金额： | 200 |\n"
        # 第三行也含"金额"不含列名，按列取第二列，不受冒号行影响（冒号只在含列表头时判）
        names = [(k, v) for k, v, _p in r.scan_md_tables(md_colon)]
        self.assertIn(("name", "钱某某"), names)
        # 列数差超过 1 → 判串表跳过
        md_wide = "| 序号 | 姓名 | 金额 |\n| 1 | 钱某某 | 100 | 200 | 300 |\n"
        self.assertEqual(r.scan_md_tables(md_wide), [])
        # 数据行比表头短，命中列号越界 → 跳过
        md_short = "| a | b | c | d | 姓名 |\n| 1 | 2 | 3 | 4 |\n"
        self.assertEqual(r.scan_md_tables(md_short), [])
        # 超长值（>60 字）跳过
        md_long = "| 序号 | 姓名 | 金额 |\n| 1 | " + "钱" * 61 + " | 100 |\n"
        self.assertEqual(r.scan_md_tables(md_long), [])

    def test_scan_md_tables_address_col_and_card_fallback(self):
        md_addr = "| 序号 | 通讯地址 | 金额 |\n| 1 | 示例市某路 1 号 | 100 |\n"
        out = [(k, v) for k, v, _p in r.scan_md_tables(md_addr)]
        self.assertEqual(out, [("addr", "示例市某路 1 号")])
        # 行内含 16~19 位卡号 → 2~3 字且姓开头的那一格兜底当户名
        md_card = (
            "| 序号 | 姓名 | 金额 |\n"
            "| 6228480000000000001 | 手续费 | 王某某 |\n"
        )
        names = [(k, v) for k, v, _p in r.scan_md_tables(md_card)]
        self.assertIn(("name", "王某某"), names)

    # ------------------------------------------------------------ HTML 表
    def test_scan_table_cols_structural_edges(self):
        # 单行表（<2 行）跳过；空行跳过
        one_row = "<table><tr><td>姓名</td><td>钱某某</td></tr></table>"
        self.assertEqual(r.scan_table_cols(one_row), [])
        empty_row = "<table><tr></tr><tr><td>姓名</td><td>钱某某</td></tr></table>"
        # 第二行只有 2 格（竖排/标签-值表单）→ 重置列映射，不抽
        self.assertEqual(r.scan_table_cols(empty_row), [])
        # 表头 3 格、数据行 6 格 → 判串表跳过
        mismatch = (
            "<table>"
            "<tr><td>序号</td><td>姓名</td><td>金额</td></tr>"
            "<tr><td>1</td><td>2</td><td>3</td><td>4</td><td>5</td><td>6</td></tr>"
            "</table>"
        )
        self.assertEqual(r.scan_table_cols(mismatch), [])
        # 命中列号在数据行越界（数据行少 1 格仍在容差内）→ 跳过
        col_oob = (
            "<table>"
            "<tr><td>序号</td><td>金额</td><td>姓名</td></tr>"
            "<tr><td>1</td><td>100</td></tr>"
            "</table>"
        )
        self.assertEqual(r.scan_table_cols(col_oob), [])

    def test_scan_table_cols_long_value_and_card_fallback(self):
        # 数据格超长（>60 字）跳过
        long_val = (
            "<table>"
            "<tr><td>序号</td><td>姓名</td><td>金额</td></tr>"
            "<tr><td>1</td><td>" + "长" * 61 + "</td><td>100</td></tr>"
            "</table>"
        )
        self.assertEqual(r.scan_table_cols(long_val), [])
        # 表头有效 + 行内有卡号 → 2~3 字姓开头格兜底成户名
        card = (
            "<table>"
            "<tr><td>序号</td><td>姓名</td><td>金额</td></tr>"
            "<tr><td>6228480000000000001</td><td>手续费</td><td>王某某</td></tr>"
            "</table>"
        )
        names = [(k, v) for k, v, _p in r.scan_table_cols(card)]
        self.assertIn(("name", "王某某"), names)


if __name__ == "__main__":
    unittest.main()
