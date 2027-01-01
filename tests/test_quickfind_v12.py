# -*- coding: utf-8 -*-
"""卷宗速查 v1.2（B3-3）：页码范围语法、近似错字提示、F3 查找下一个、带框截图复制。"""
from __future__ import annotations

import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import quickfind as qf


class PageRangeSyntaxTests(unittest.TestCase):
    def test_extract_page_range(self):
        self.assertEqual(qf.extract_page_range("付款期限 p:3"), ("付款期限", 3, 3))
        self.assertEqual(qf.extract_page_range("付款期限 p:3-5"), ("付款期限", 3, 5))
        self.assertEqual(qf.extract_page_range("p:2-4 合同"), ("合同", 2, 4))
        self.assertEqual(qf.extract_page_range("合同 页：5-3"), ("合同", 3, 5))
        self.assertEqual(qf.extract_page_range("page 7 笔录"), ("笔录", 7, 7))
        self.assertEqual(qf.extract_page_range("p:2 付款 p:6-8"), ("付款", 2, 8))
        self.assertEqual(qf.extract_page_range("普通查询"), ("普通查询", None, None))
        self.assertEqual(qf.extract_page_range("p:3"), ("", 3, 3))
        # 数字在词中间不误伤
        self.assertEqual(qf.extract_page_range("app:3x"), ("app:3x", None, None))


if __name__ == "__main__":
    unittest.main()
