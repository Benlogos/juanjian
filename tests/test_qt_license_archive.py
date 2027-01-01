# -*- coding: utf-8 -*-
"""Qt 6.12.1 第三方归属归档与清单文档对账（防止口径再次漂移）。"""
from __future__ import annotations

import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIC = os.path.join(ROOT, "licenses")
TP = os.path.join(LIC, "qt-6.12.1-thirdparty")
DOC = os.path.join(LIC, "Qt-6.12.1-ThirdPartyNotices.md")


class QtThirdPartyArchiveTests(unittest.TestCase):
    def setUp(self):
        with open(DOC, encoding="utf-8") as fh:
            self.doc = fh.read()

    def test_all_doc_links_exist_and_spdx_component_files_are_listed(self):
        links = set(re.findall(r"\]\((qt-6\.12\.1-thirdparty/[^)]+)\)", self.doc))
        self.assertGreater(len(links), 80)
        missing = sorted(rel for rel in links if not os.path.isfile(os.path.join(LIC, rel)))
        self.assertEqual(missing, [], "Qt 许可清单里的链接指向不存在的归档文件")
        for sub in ("SPDX", "components"):
            folder = os.path.join(TP, sub)
            disk = {"qt-6.12.1-thirdparty/%s/%s" % (sub, n) for n in os.listdir(folder)
                    if os.path.isfile(os.path.join(folder, n))}
            self.assertEqual(disk - links, set(), "%s 下有归档文件未在清单中列出" % sub)

    def test_counts_in_doc_match_archive_on_disk(self):
        expect = {}
        for key, pat in (
            ("SPDX", r"`SPDX/`[^\n]*?\*\*(\d+) 份\*\*"),
            ("components", r"`components/`[^\n]*?\*\*(\d+) 份\*\*"),
            ("attribution", r"`attribution/`[^\n]*?\*\*(\d+) 份\*\*"),
        ):
            m = re.search(pat, self.doc)
            self.assertIsNotNone(m, "清单头部缺少 %s 计数口径" % key)
            expect[key] = int(m.group(1))
            actual = len([n for n in os.listdir(os.path.join(TP, key))
                          if os.path.isfile(os.path.join(TP, key, n))])
            self.assertEqual(expect[key], actual, "%s 文档计数与实物不符" % key)

    def test_extra_module_rows_numbers_are_sequential(self):
        nums = [int(n) for n in re.findall(r"^\|\s*(\d+)\s*\|", self.doc, re.M)]
        self.assertEqual(nums, list(range(1, len(nums) + 1)),
                         "条目编号应从 1 连续编号到 106（无缺号/重号）")
        self.assertGreaterEqual(len(nums), 106)
        for module in ("qtdeclarative__src__3rdparty__masm",
                       "qtdeclarative__src__3rdparty__yoga",
                       "qttools__src__qdoc__catch",
                       "qtlottie__tests__baseline__data"):
            self.assertTrue(any(module in rel for rel in
                                os.listdir(os.path.join(TP, "attribution"))), module)


if __name__ == "__main__":
    unittest.main()
