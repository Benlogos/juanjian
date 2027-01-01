# -*- coding: utf-8 -*-
"""扫描/影像打码安全护栏（B1-1）：页覆盖、verify 口径、box 不安全、残差、流式渲染。"""
from __future__ import annotations

import hashlib
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PIL import Image
import pypdfium2 as pdfium

import redact_pdf as R
from ocr_layout import LayoutBlock, LayoutDocument, PageLayout
from redact_scan import (ScanLine, ScanOcrUnavailable, redact_scan, scan_candidates,
                         scan_plan)

OPTS_ZS = {"mode": "manual", "manual": [{"term": "张三", "action": "mask"}]}
TEXT_BLOCK = {"type": "text", "bbox": [0.1, 0.2, 0.9, 0.3],
              "content": [{"type": "text", "content": "原告张三，男"}]}


def _make_pdf(path, n_pages=1, size=(200, 100)):
    imgs = [Image.new("RGB", size, "white") for _ in range(n_pages)]
    imgs[0].save(path, "PDF", save_all=True, append_images=imgs[1:], resolution=72.0)


def _layout_dict(blocks_pages):
    """blocks_pages: [(page_idx, blocks), ...]"""
    pages = [{"page_idx": idx, "blocks": blocks} for idx, blocks in blocks_pages]
    return {
        "extensions": {"mineru": {"tier": "standard"},
                       "docvortex_layout": {"version": 1, "pages": [
                           {"page_idx": idx, "width_pt": 200, "height_pt": 100}
                           for idx, _b in blocks_pages]}},
        "is_full_document": True,
        "pages": pages,
    }


def _write_layout(tmp, pdf, blocks_pages):
    with open(pdf, "rb") as handle:
        sha = hashlib.sha256(handle.read()).hexdigest()
    base = os.path.join(tmp, "home", "doclib", "parsed", sha[:2], sha, "standard")
    os.makedirs(base, exist_ok=True)
    path = os.path.join(base, "all.json")
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(_layout_dict(blocks_pages), handle, ensure_ascii=False)
    return LayoutDocument.from_json(path)


class RedactGuardTests(unittest.TestCase):
    def test_box_mode_is_never_safe(self):
        with tempfile.TemporaryDirectory() as tmp:
            pdf = os.path.join(tmp, "scan.pdf")
            _make_pdf(pdf, 1)
            layout = _write_layout(tmp, pdf, [(0, [TEXT_BLOCK])])
            line = ScanLine(1, (0.1, 0.20, 0.6, 0.24), "原告张三，男")
            out_pdf = os.path.join(tmp, "box.pdf")
            out = redact_scan(pdf, out_pdf=out_pdf, opts=OPTS_ZS, scale=2.0, layout=layout,
                              lines=[line], page_px={1: (400, 200)}, tile_retry=False,
                              style="box")
            self.assertFalse(out["safe"])
            self.assertIn("红框核验版", out["msg"])
            self.assertIn("不得外发", out["msg"])
            with open(out["note"], encoding="utf-8") as handle:
                note = handle.read()
            self.assertIn("未通过", note)
            self.assertIn("不得外发", note)
            ok, msg = R.verify(out_pdf, style="box", expect_pages=1,
                               planned_rects=len(out["pages"][0]["rects"]),
                               drawn_rects=len(out["pages"][0]["rects"]))
            self.assertFalse(ok)
            self.assertIn("红框核验版", msg)

    def test_missing_layout_page_gets_full_blackout_and_warning(self):
        with tempfile.TemporaryDirectory() as tmp:
            pdf = os.path.join(tmp, "two.pdf")
            _make_pdf(pdf, 2)
            layout = _write_layout(tmp, pdf, [(0, [TEXT_BLOCK])])   # 只解析了第 1 页
            line = ScanLine(1, (0.1, 0.20, 0.6, 0.24), "原告张三，男")
            out_pdf = os.path.join(tmp, "out.pdf")
            out = redact_scan(pdf, out_pdf=out_pdf, opts=OPTS_ZS, scale=2.0, layout=layout,
                              lines=[line], page_px={1: (400, 200), 2: (400, 200)},
                              tile_retry=False)
            self.assertTrue(out["safe"], out["msg"])
            self.assertEqual(out["pages"][1]["rects"], [(0.0, 0.0, 400.0, 200.0)])
            gaps = out["meta"]["coverage_gaps"]
            self.assertEqual(len(gaps), 1)
            self.assertEqual(gaps[0]["page"], 2)
            self.assertEqual(gaps[0]["reason"], "missing_layout")
            self.assertTrue(gaps[0]["blackout"])
            with open(out["note"], encoding="utf-8") as handle:
                note = handle.read()
            self.assertIn("整块遮盖告警", note)
            self.assertIn("缺少解析页", note)
            self.assertIn("整页已按", note)
            # 产物确实是 2 页，且页数/块数校验通过
            ok, _msg = R.verify(out_pdf, expect_pages=2, planned_rects=2, drawn_rects=2)
            self.assertTrue(ok)

    def test_partial_layout_blackouts_every_page_and_warns(self):
        """第二轮审查 P1-3：抽页解析 page_idx 从 0 重排，不能当 1..k 页套到原 PDF 上。"""
        with tempfile.TemporaryDirectory() as tmp:
            pdf = os.path.join(tmp, "three.pdf")
            _make_pdf(pdf, 3)
            data = _layout_dict([(0, [TEXT_BLOCK]), (1, [TEXT_BLOCK])])
            data["is_full_document"] = False
            layout = LayoutDocument.from_dict(data)
            self.assertFalse(layout.is_full_document)
            lines = [
                ScanLine(1, (0.1, 0.20, 0.6, 0.24), "无关的一行"),
                ScanLine(2, (0.1, 0.20, 0.6, 0.24), "原告张三，男"),
                ScanLine(3, (0.1, 0.20, 0.6, 0.24), "其他内容"),
            ]
            out_pdf = os.path.join(tmp, "out.pdf")
            out = redact_scan(pdf, out_pdf=out_pdf, opts=OPTS_ZS, scale=2.0, layout=layout,
                              lines=lines,
                              page_px={1: (400, 200), 2: (400, 200), 3: (400, 200)},
                              tile_retry=False)
            self.assertTrue(out["safe"], out["msg"])
            # 每一页都整页涂黑（宁可全涂，也不把第 2 页的块涂到第 1 页上）
            for page in out["pages"]:
                self.assertEqual(page["rects"], [(0.0, 0.0, 400.0, 200.0)])
            gaps = out["meta"]["coverage_gaps"]
            self.assertEqual([g["page"] for g in gaps], [1, 2, 3])
            self.assertTrue(all(g["reason"] == "partial_layout" and g["blackout"]
                                for g in gaps))
            with open(out["note"], encoding="utf-8") as handle:
                note = handle.read()
            self.assertIn("不是整本", note)

    def test_partial_layout_candidates_rejected_with_clear_message(self):
        with tempfile.TemporaryDirectory() as tmp:
            pdf = os.path.join(tmp, "three.pdf")
            _make_pdf(pdf, 2)
            data = _layout_dict([(0, [TEXT_BLOCK])])
            data["is_full_document"] = False
            layout = LayoutDocument.from_dict(data)
            with self.assertRaises(ScanOcrUnavailable) as ctx:
                scan_candidates(pdf, OPTS_ZS, layout=layout)
            self.assertIn("不是整本", str(ctx.exception))

    def test_page_without_usable_blocks_is_gap(self):
        with tempfile.TemporaryDirectory() as tmp:
            pdf = os.path.join(tmp, "scan.pdf")
            _make_pdf(pdf, 1)
            layout = _write_layout(tmp, pdf, [(0, [])])
            _res, pages, _lines, meta = scan_plan(pdf, OPTS_ZS, layout=layout, lines=[],
                                                  page_px={1: (400, 200)}, tile_retry=False)
            self.assertEqual(pages[0]["rects"], [(0.0, 0.0, 400.0, 200.0)])
            self.assertEqual(meta["coverage_gaps"][0]["reason"], "no_usable_blocks")
            self.assertTrue(meta["coverage_gaps"][0]["blackout"])

    def test_clipped_empty_rect_counts_residual_and_falls_back_to_block(self):
        with tempfile.TemporaryDirectory() as tmp:
            pdf = os.path.join(tmp, "scan.pdf")
            _make_pdf(pdf, 1)
            # 块框伸出页面右侧（0.9→1.5），行框落在页外 → line_rects 出的框被裁空
            block = LayoutBlock(index=0, kind="text", bbox=(0.9, 0.2, 1.5, 0.3),
                                text="原告张三，男")
            layout = LayoutDocument({1: PageLayout(1, 200, 100, [block])})
            bad_line = ScanLine(1, (1.2, 0.20, 1.3, 0.30), "原告张三，男")
            out_pdf = os.path.join(tmp, "out.pdf")
            out = redact_scan(pdf, out_pdf=out_pdf, opts=OPTS_ZS, scale=2.0, layout=layout,
                              lines=[bad_line], page_px={1: (400, 200)}, tile_retry=False)
            self.assertTrue(out["safe"], out["msg"])
            self.assertGreaterEqual(out["meta"]["clipped_rects"], 1)
            self.assertEqual(len(out["meta"]["fallback_blocks"]), 1)
            rect = out["pages"][0]["rects"][0]
            self.assertAlmostEqual(rect[0], 0.9 * 400 - 2)
            self.assertAlmostEqual(rect[2], 400.0)      # 块框右缘被裁到页内
            with open(out["note"], encoding="utf-8") as handle:
                note = handle.read()
            self.assertIn("残差", note)
            self.assertIn("整块遮盖告警", note)

    def test_verify_checks_page_count_and_drawn_rects(self):
        with tempfile.TemporaryDirectory() as tmp:
            pdf = os.path.join(tmp, "scan.pdf")
            _make_pdf(pdf, 1)
            out_pdf = os.path.join(tmp, "out.pdf")
            stats = {}
            R.render(pdf, [{"index": 0, "rects": [(10, 10, 50, 50)], "notes": []}],
                     out_pdf, scale=2.0, stats=stats)
            self.assertEqual(stats, {"drawn": 1, "clipped": 0, "pages": 1})
            ok, msg = R.verify(out_pdf, expect_pages=1, planned_rects=1, drawn_rects=1)
            self.assertTrue(ok, msg)
            ok, msg = R.verify(out_pdf, expect_pages=2, planned_rects=1, drawn_rects=1)
            self.assertFalse(ok)
            self.assertIn("页数不一致", msg)
            ok, msg = R.verify(out_pdf, expect_pages=1, planned_rects=2, drawn_rects=1)
            self.assertFalse(ok)
            self.assertEqual(msg, "遮挡块未落全：计划 2 块，实际绘制 1 块，"
                                  "有命中未被遮挡，如未人工核对请勿外发")
            self.assertNotIn("⚠", msg)

    def test_render_clips_out_of_page_rect_and_reports_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            pdf = os.path.join(tmp, "scan.pdf")
            _make_pdf(pdf, 1)
            out_pdf = os.path.join(tmp, "out.pdf")
            stats = {}
            R.render(pdf, [{"index": 0, "rects": [(10, 10, 50, 50), (500, 500, 520, 520)],
                            "notes": []}], out_pdf, scale=2.0, stats=stats)
            self.assertEqual(stats["drawn"], 1)
            self.assertEqual(stats["clipped"], 1)
            ok, msg = R.verify(out_pdf, expect_pages=1, planned_rects=2,
                               drawn_rects=stats["drawn"])
            self.assertFalse(ok)
            self.assertIn("未落全", msg)

    def test_streaming_render_multipage(self):
        with tempfile.TemporaryDirectory() as tmp:
            pdf = os.path.join(tmp, "three.pdf")
            _make_pdf(pdf, 3)
            out_pdf = os.path.join(tmp, "out.pdf")
            pages = [{"index": i, "rects": [(10 + i * 5, 10, 40, 40)], "notes": []}
                     for i in range(3)]
            stats = {}
            R.render(pdf, pages, out_pdf, scale=2.0, stats=stats)
            self.assertEqual(stats["drawn"], 3)
            doc = pdfium.PdfDocument(out_pdf)
            try:
                self.assertEqual(len(doc), 3)
            finally:
                doc.close()
            ok, msg = R.verify(out_pdf, expect_pages=3, planned_rects=3, drawn_rects=3)
            self.assertTrue(ok, msg)


if __name__ == "__main__":
    unittest.main(verbosity=2)
