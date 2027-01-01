# -*- coding: utf-8 -*-
"""MinerU 解析 JSON 契约 fixture（B3-8）。

钉住上游 `docvortex.middle` schema 2.0 在本项目三条消费路径上的假设：
  1. `ocr_layout.LayoutDocument`（校阅/速查坐标层）
  2. `quickfind.locate_hit`（命中 → 原页块级 bbox）
  3. `redact_scan._detect`（块文本含 HTML 表格 → 脱敏命中归块）

fixture 全部为合成占位内容（虚构人名/号码），不含真实卷宗。上游 schema 漂移时
本文件先红，再决定改适配层还是更新 fixture。
"""
from __future__ import annotations

import json
import os
import sys
import unittest
from types import SimpleNamespace

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from ocr_layout import LayoutDocument, bbox_to_pixels, normalize_text  # noqa: E402
import quickfind as qf  # noqa: E402
import redact_scan as rs  # noqa: E402

FIX_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "mineru")
FIXTURES = {
    "mineru_45_basic.json": {"version": "4.5.3", "tier": "basic", "pages": 2},
    "mineru_45_standard.json": {"version": "4.5.3", "tier": "standard", "pages": 2},
    "mineru_44_legacy.json": {"version": "4.4.4", "tier": "basic", "pages": 1},
}


def _load(name: str) -> dict:
    with open(os.path.join(FIX_DIR, name), encoding="utf-8") as fh:
        return json.load(fh)


def _layout(name: str) -> LayoutDocument:
    return LayoutDocument.from_dict(_load(name))


def _hit(kind: str, page: int, text: str, meta=None, page_end=None) -> qf.Hit:
    return qf.Hit(chunk_id="c1", doc_id="doc", seq=0, kind=kind, page=page,
                  page_end=page if page_end is None else page_end, section="",
                  doc_title="", text=text, context="", char_start=0, char_end=len(text),
                  meta=meta or {})


class SchemaContractTests(unittest.TestCase):
    """上游 schema 的硬契约：字段在、类型对，缺了就是漂移。"""

    def test_fixture_schema_shape(self):
        for name, expect in FIXTURES.items():
            data = _load(name)
            with self.subTest(fixture=name):
                self.assertEqual(data.get("schema"), "docvortex.middle")
                self.assertEqual(data.get("schema_version"), "2.0")
                prod = data["metadata"]["producer"]
                self.assertEqual(prod["name"], "mineru")
                self.assertEqual(prod["version"], expect["version"])
                self.assertEqual(data["metadata"]["document"]["page_count"], expect["pages"])
                ext = data["extensions"]
                self.assertEqual(ext["mineru"]["tier"], expect["tier"])
                self.assertIn("parse_mode", ext["mineru"])
                sizes = ext["docvortex_layout"]["pages"]
                self.assertEqual(len(sizes), expect["pages"])
                for item in sizes:
                    self.assertIsInstance(item["page_idx"], int)
                    self.assertGreater(float(item["width_pt"]), 0)
                    self.assertGreater(float(item["height_pt"]), 0)
                self.assertEqual(len(data["pages"]), expect["pages"])
                for pno, pg in enumerate(data["pages"]):
                    self.assertEqual(pg["page_idx"], pno)
                    for b in pg["blocks"]:
                        self.assertIsInstance(b["type"], str)
                        self.assertIsInstance(b["index"], int)
                        self.assertEqual(len(b["bbox"]), 4)
                        self.assertIsInstance(b["content"], list)
                        for c in b["content"]:
                            self.assertIsInstance(c.get("type"), str)
                            self.assertIn("content", c)

    def test_required_block_kinds_present(self):
        kinds45 = set()
        for pg in _load("mineru_45_basic.json")["pages"]:
            kinds45.update(b["type"] for b in pg["blocks"])
        self.assertTrue({"doc_title", "text", "table", "image"} <= kinds45)
        kinds_std = set()
        for pg in _load("mineru_45_standard.json")["pages"]:
            kinds_std.update(b["type"] for b in pg["blocks"])
        self.assertTrue({"header", "paragraph_title", "table", "page_number", "footer",
                         "page_footnote", "aside_text", "chart"} <= kinds_std)


class LayoutDocumentContractTests(unittest.TestCase):
    def test_parses_45_basic(self):
        lay = _layout("mineru_45_basic.json")
        self.assertEqual(lay.tier, "basic")
        self.assertEqual(sorted(lay.pages), [1, 2])
        p1, p2 = lay.page(1), lay.page(2)
        self.assertEqual((p1.width_pt, p1.height_pt), (595.0, 842.0))
        self.assertEqual((p2.width_pt, p2.height_pt), (842.0, 595.0))  # 横页
        self.assertEqual([b.kind for b in p1.blocks], ["doc_title", "text", "table", "image"])
        table = p1.blocks[2]
        self.assertEqual(table.bbox, (0.1, 0.32, 0.9, 0.56))
        # HTML 表格文本被原样保留在块文本里（下游用 normalize_text 比较）
        self.assertIn("林某甲", normalize_text(table.text))
        # 反转 bbox 被坐标层丢弃（文本仍在，只是不画框）
        self.assertEqual(p2.blocks[1].bbox, None)
        self.assertIn("本块", p2.blocks[1].text)
        self.assertNotEqual(p2.blocks[0].bbox, None)

    def test_parses_45_standard_and_44_legacy(self):
        std = _layout("mineru_45_standard.json")
        self.assertEqual(std.tier, "standard")
        kinds = [b.kind for b in std.page(1).blocks]
        self.assertIn("table", kinds)
        self.assertEqual(std.page(1).blocks[3].bbox, (0.1, 0.3, 0.9, 0.58))
        self.assertIn("旁注", std.page(2).blocks[1].text)
        leg = _layout("mineru_44_legacy.json")
        self.assertEqual([b.kind for b in leg.page(1).blocks], ["doc_title", "text", "image"])

    def test_align_matches_text_and_table_blocks(self):
        lay = _layout("mineru_45_basic.json")
        table_html = _load("mineru_45_basic.json")["pages"][0]["blocks"][2]["content"][0]["content"]
        doc = SimpleNamespace(pages={1: [
            {"id": "e0", "type": "title", "display": "合同履行情况说明", "raw": ""},
            {"id": "e1", "type": "para",
             "display": "甲方联系人：林某甲，身份证号 110101199001011234，联系电话 13800001234。", "raw": ""},
            {"id": "e2", "type": "table", "display": "", "raw": table_html},
            {"id": "e3", "type": "para", "display": "对不上任何块的一段话", "raw": ""},
        ]})
        matches = lay.align(doc)
        self.assertNotIn("e3", matches)
        self.assertEqual((matches["e0"].kind, matches["e0"].block_index), ("doc_title", 0))
        self.assertEqual((matches["e1"].kind, matches["e1"].block_index), ("text", 1))
        self.assertEqual((matches["e2"].kind, matches["e2"].block_index), ("table", 2))
        self.assertEqual(matches["e2"].bbox, (0.1, 0.32, 0.9, 0.56))
        self.assertEqual(matches["e1"].score, 1.0)

    def test_bbox_to_pixels_clamped(self):
        self.assertEqual(bbox_to_pixels((0.0, 0.0, 2.0, 2.0), 100, 200), (0, 0, 100, 200))


class QuickfindLocateContractTests(unittest.TestCase):
    def test_locate_text_window(self):
        lay = _layout("mineru_45_basic.json")
        hit = _hit("text", 1, "甲方联系人：林某甲，身份证号 110101199001011234，联系电话 13800001234。")
        res = qf.locate_hit(lay, hit, "林某甲")
        self.assertEqual(res["matched_by"], "window")
        self.assertEqual(res["page"], 1)
        self.assertEqual(res["boxes"][0]["bbox"], [0.1, 0.18, 0.9, 0.28])
        self.assertEqual(res["boxes"][0]["kind"], "text")

    def test_locate_table_row_maps_to_table_block(self):
        lay = _layout("mineru_45_basic.json")
        hit = _hit("table_row", 1, "林某甲 120000", meta={"table_id": "doc-1-m1"})
        res = qf.locate_hit(lay, hit, "林某甲")
        self.assertEqual(res["matched_by"], "table")
        self.assertEqual(res["boxes"][0]["kind"], "table")
        self.assertEqual(res["boxes"][0]["bbox"], [0.1, 0.32, 0.9, 0.56])

    def test_locate_no_guess_and_page_guard(self):
        lay = _layout("mineru_45_basic.json")
        miss = qf.locate_hit(lay, _hit("text", 1, "完全不存在的内容"), "不存在")
        self.assertEqual(miss["matched_by"], "none")
        self.assertEqual(miss["boxes"], [])
        # 命中首页不在 [page, page_end] 范围内 → 不框
        hit = _hit("text", 1, "合同履行情况说明", page_end=1)
        out = qf.locate_hit(lay, hit, "合同", page=2)
        self.assertEqual(out["boxes"], [])
        # 横页第 2 页：窗口对齐仍可用
        hit2 = _hit("text", 2, "问：付款期限如何约定？答：自验收之日起三十日内付清全款，逾期按日万分之五计息。")
        res2 = qf.locate_hit(lay, hit2, "三十日内付清")
        self.assertEqual(res2["matched_by"], "window")
        self.assertEqual(res2["boxes"][0]["bbox"], [0.05, 0.1, 0.95, 0.22])

    def test_locate_standard_footnote(self):
        lay = _layout("mineru_45_standard.json")
        hit = _hit("text", 1, "本页核对人：周某甲，电话 13900005678。")
        res = qf.locate_hit(lay, hit, "周某甲")
        self.assertEqual(res["matched_by"], "window")
        self.assertEqual(res["boxes"][0]["bbox"], [0.1, 0.62, 0.9, 0.66])


class RedactScanContractTests(unittest.TestCase):
    def test_detect_hits_text_and_html_table_blocks(self):
        layout = _layout("mineru_45_basic.json")
        res, hits = rs._detect(layout, {})
        self.assertTrue(res.spans)
        # 第 1 页文本块：姓名 / 证件号 / 手机号 都能归到 (1, 1)
        p1_text = hits.get((1, 1)) or []
        codes = {h[2] for h in p1_text}
        raws = {h[4] for h in p1_text}
        self.assertIn("林某甲", raws)
        self.assertIn("110101199001011234", raws)
        self.assertIn("13800001234", raws)
        self.assertTrue(codes)
        # HTML 表格块：块文本里的姓名被归到 (1, 2)
        p1_table = hits.get((1, 2)) or []
        self.assertIn("林某甲", {h[4] for h in p1_table})
        self.assertIn("周某甲", {h[4] for h in p1_table})
        # 图片块不参与
        self.assertNotIn((1, 3), hits)

    def test_detect_standard_footnote_and_44(self):
        _res, hits = rs._detect(_layout("mineru_45_standard.json"), {})
        self.assertIn("13900005678", {h[4] for h in (hits.get((1, 4)) or [])})
        _res2, hits2 = rs._detect(_layout("mineru_44_legacy.json"), {})
        self.assertIn("13800001234", {h[4] for h in (hits2.get((1, 1)) or [])})


if __name__ == "__main__":
    unittest.main()
