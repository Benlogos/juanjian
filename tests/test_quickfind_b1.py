# -*- coding: utf-8 -*-
"""速查 B1-3：排序下推/原样优先、表格定位校验、doc_id 净化。"""
from __future__ import annotations

import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import quickfind as qf
from ocr_layout import LayoutBlock, LayoutDocument, PageLayout
from quickfind import Hit, PageImageCache, locate_hit


def _build_db(tmp, md_text, doc_id="d1"):
    db = os.path.join(tmp, "idx", "索引.sqlite")
    qf.init_index(db)
    qf.index_document(db, md_text=md_text, doc_id=doc_id, title="测试卷")
    return db


class QuickFindSearchTests(unittest.TestCase):
    def test_page_sort_not_lost_by_bm25_pre_truncation(self):
        # 第 1 页是低 BM25 的长段；后面 90 个短段都命中且 BM25 更高。
        # 旧实现只在 BM25 预取的前 N 条里按页排序，第 1 页会被挤掉。
        parts = ["<!-- page 1 of 9 -->", "### 节0\n目标" + "填充内容" * 600,
                 "<!-- page 2 of 9 -->"]
        parts += ["### 节%d\n目标%d号段落。" % (i, i) for i in range(1, 91)]
        md = "\n\n".join(parts) + "\n"
        with tempfile.TemporaryDirectory() as tmp:
            con = qf.open_index(_build_db(tmp, md))
            try:
                res = qf.search(con, "目标", sort="page", limit=5)
                self.assertGreaterEqual(res.total, 90)
                self.assertEqual(len(res.hits), 5)
                self.assertEqual(res.hits[0].page, 1)
                self.assertEqual([h.page for h in res.hits], sorted(h.page for h in res.hits))
            finally:
                con.close()

    def test_relevance_exact_phrase_first_even_when_bm25_is_low(self):
        # 第 1 页长段含原样「合同 金额」(去空白后原样包含)，但 BM25 极低；
        # 后面 90 个短段只含分词命中、不含原样短语且 BM25 更高。
        parts = ["<!-- page 1 of 9 -->", "### 节0\n合同 金额 " + "填充内容" * 600,
                 "<!-- page 2 of 9 -->"]
        parts += ["### 节%d\n合同甲金额%d。" % (i, i) for i in range(1, 91)]
        md = "\n\n".join(parts) + "\n"
        with tempfile.TemporaryDirectory() as tmp:
            con = qf.open_index(_build_db(tmp, md))
            try:
                res = qf.search(con, "合同 金额", limit=5)
                self.assertGreaterEqual(res.total, 90)
                self.assertTrue(res.hits[0].text.startswith("合同 金额"),
                                res.hits[0].text[:40])
                self.assertEqual(res.hits[0].page, 1)
                self.assertEqual(len(res.hits), 5)
            finally:
                con.close()


class LocateTableGuardTests(unittest.TestCase):
    def _layout(self):
        blocks = [
            LayoutBlock(index=0, kind="table", bbox=(0.05, 0.05, 0.45, 0.30),
                        text="<table><tr><td>甲</td><td>100</td></tr></table>"),
            LayoutBlock(index=1, kind="table", bbox=(0.50, 0.05, 0.95, 0.30),
                        text="<table><tr><td>乙</td><td>200</td></tr></table>"),
        ]
        return LayoutDocument({1: PageLayout(1, 595, 842, blocks)})

    def test_wrong_table_index_is_corrected_by_row_text(self):
        layout = self._layout()
        hit = Hit(chunk_id="d#1", doc_id="d", seq=1, kind="table_row", page=1,
                  page_end=1, section="", doc_title="", text="乙 200",
                  context="", char_start=0, char_end=4, score=0.0,
                  meta={"table_id": "p0001-m01", "row": 1, "rows": 1},
                  doc_name="", rel_path="a.pdf")
        loc = locate_hit(layout, hit, "200")
        self.assertEqual(loc["matched_by"], "table")
        self.assertEqual(loc["boxes"][0]["block_index"], 1)
        self.assertEqual(loc["boxes"][0]["bbox"], [0.50, 0.05, 0.95, 0.30])

    def test_unrelated_row_does_not_guess_a_table(self):
        layout = self._layout()
        hit = Hit(chunk_id="d#1", doc_id="d", seq=1, kind="table_row", page=1,
                  page_end=1, section="", doc_title="", text="丙 999 完全无关",
                  context="", char_start=0, char_end=8, score=0.0,
                  meta={"table_id": "p0001-m01", "row": 1, "rows": 1},
                  doc_name="", rel_path="a.pdf")
        loc = locate_hit(layout, hit, "999")
        self.assertEqual(loc["matched_by"], "none")
        self.assertEqual(loc["boxes"], [])


class PageCachePathTests(unittest.TestCase):
    def test_path_for_sanitizes_doc_id(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache = PageImageCache(tmp)
            base = os.path.abspath(tmp)
            safe = cache.path_for("abc123", 2)
            self.assertEqual(os.path.dirname(safe), os.path.join(base, "abc123"))
            bad = "..\\..\\outside\\x"
            path = cache.path_for(bad, 2)
            self.assertEqual(os.path.commonpath([base, os.path.abspath(path)]), base)
            self.assertTrue(os.path.basename(os.path.dirname(path)).startswith("doc-"))
            dotdot = cache.path_for("..", 1)
            self.assertEqual(os.path.commonpath([base, os.path.abspath(dotdot)]), base)


if __name__ == "__main__":
    unittest.main(verbosity=2)
