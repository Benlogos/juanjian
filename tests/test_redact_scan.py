# -*- coding: utf-8 -*-
"""扫描件坐标级打码（混合方案）合成回归：不加载真实 OCR 模型，注入行数据与假重识别。"""
import hashlib
import json
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PIL import Image
import pypdfium2 as pdfium
from ocr_layout import LayoutDocument
from redact_scan import (ScanLine, ScanOcrUnavailable, _anchor_column_strip, _char_x_range,
                         _direction_order, _find_occurrences, _find_piece_cover,
                         _locate_by_pieces, _locate_table_block, _page_initial_direction,
                         _rotated_bbox_to_page, has_layout_for, line_rects,
                         needs_parse_guide, ocr_available, redact_scan, scan_candidates,
                         scan_plan)

OPTS_ZS = {"mode": "manual", "manual": [{"term": "张三", "action": "mask"}]}
OPTS_LS = {"mode": "manual", "manual": [{"term": "李四", "action": "mask"}]}


def layout_dict(blocks):
    return {
        "metadata": {"file_suffix": "pdf"},
        "extensions": {"mineru": {"tier": "standard"},
                       "docvortex_layout": {"version": 1, "pages": [
                           {"page_idx": 0, "width_pt": 200, "height_pt": 100}]}},
        "is_full_document": True,
        "pages": [{"page_idx": 0, "blocks": blocks}],
    }


def make_env(tmp, blocks):
    """空白 200x100 一页 PDF + 对应 sha 的 MinerU 解析 JSON（归一化坐标按 200x100 页）。"""
    pdf = os.path.join(tmp, "scan.pdf")
    Image.new("RGB", (200, 100), "white").save(pdf, "PDF")
    with open(pdf, "rb") as handle:
        sha = hashlib.sha256(handle.read()).hexdigest()
    base = os.path.join(tmp, "home", "doclib", "parsed", sha[:2], sha, "standard")
    os.makedirs(base)
    path = os.path.join(base, "1-1_1000.json")
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(layout_dict(blocks), handle, ensure_ascii=False)
    return pdf, LayoutDocument.from_json(path)


TEXT_BLOCK = {"type": "text", "bbox": [0.1, 0.2, 0.9, 0.3],
              "content": [{"type": "text", "content": "原告张三，男，1980年生"}]}
TABLE_BLOCK = {"type": "table", "bbox": [0.1, 0.4, 0.9, 0.6],
               "content": [{"type": "table_body", "content":
                            "<table><tr><td>姓名</td><td>金额</td></tr>"
                            "<tr><td>李四</td><td>100元</td></tr></table>"}]}


class RedactScanTests(unittest.TestCase):
    def test_char_x_range_weights(self):
        x0, x1 = _char_x_range("ABC张三", 3, 4, 0.0, 3.65)
        self.assertAlmostEqual(x0, 1.65)
        self.assertAlmostEqual(x1, 2.65)
        a, b = _char_x_range("一二三四", 1, 3, 0.0, 400.0)
        self.assertAlmostEqual(a, 100.0)
        self.assertAlmostEqual(b, 300.0)

    def test_line_rects_whole_line_vs_partial(self):
        line = ScanLine(page=1, bbox=(0.1, 0.1, 0.9, 0.2), text="原告张三，男，1980年生")
        full = line_rects(line, [(0, 13, "C1", "姓名", "张三")], 400, 200)
        self.assertEqual(len(full), 1)
        self.assertEqual(tuple(round(v, 2) for v in full[0]), (38.0, 19.0, 362.0, 41.0))
        part = line_rects(line, [(2, 4, "C1", "姓名", "张三")], 400, 200)
        self.assertEqual(len(part), 1)
        self.assertAlmostEqual(part[0][0], 95.14, places=2)
        self.assertAlmostEqual(part[0][2], 156.29, places=2)
        two = line_rects(line, [(0, 2, "", "", "a"), (4, 6, "", "", "b")], 400, 200)
        self.assertEqual(len(two), 2)
        near = line_rects(line, [(0, 1, "", "", "a"), (1, 2, "", "", "b")], 400, 200)
        self.assertEqual(len(near), 1)

    def test_detect_uses_layout_blocks_not_ocr_lines(self):
        with tempfile.TemporaryDirectory() as tmp:
            pdf, layout = make_env(tmp, [TEXT_BLOCK, TABLE_BLOCK])
            cands = scan_candidates(pdf, OPTS_ZS, layout=layout)
            self.assertEqual([(c["raw"], c["count"]) for c in cands], [("张三", 1)])
            cands2 = scan_candidates(pdf, OPTS_LS, layout=layout)
            self.assertEqual([(c["raw"], c["count"]) for c in cands2], [("李四", 1)])

    def test_text_block_maps_hit_to_line_char_range(self):
        with tempfile.TemporaryDirectory() as tmp:
            pdf, layout = make_env(tmp, [TEXT_BLOCK])
            line_a = ScanLine(1, (0.1, 0.20, 0.6, 0.24), "原告张三，男，")
            line_b = ScanLine(1, (0.1, 0.25, 0.6, 0.29), "1980年生")
            _res, pages, _lines, meta = scan_plan(pdf, OPTS_ZS, layout=layout,
                                                  lines=[line_a, line_b], page_px={1: (400, 200)},
                                                  tile_retry=False)
            expected = line_rects(line_a, [(2, 4, "C", "姓名", "张三")], 400, 200)
            self.assertEqual(pages[0]["rects"], expected)
            self.assertEqual(meta["fallback_blocks"], [])
            self.assertEqual([n["raw"] for n in pages[0]["notes"]], ["张三"])

    def test_table_block_matches_hit_raw_to_line(self):
        with tempfile.TemporaryDirectory() as tmp:
            pdf, layout = make_env(tmp, [TABLE_BLOCK])
            line = ScanLine(1, (0.3, 0.45, 0.5, 0.50), "李四")
            _res, pages, _lines, meta = scan_plan(pdf, OPTS_LS, layout=layout, lines=[line],
                                                  page_px={1: (400, 200)}, tile_retry=False)
            expected = line_rects(line, [(0, 2, "C", "姓名", "李四")], 400, 200)
            self.assertEqual(pages[0]["rects"], expected)
            self.assertEqual(meta["fallback_blocks"], [])

    def test_unmatched_triggers_tile_retry(self):
        with tempfile.TemporaryDirectory() as tmp:
            pdf, layout = make_env(tmp, [TABLE_BLOCK])
            calls = []

            def fake_tile(page, bbox):
                calls.append((page, tuple(round(v, 2) for v in bbox)))
                return [ScanLine(1, (0.3, 0.45, 0.5, 0.50), "李四")]

            _res, pages, _lines, meta = scan_plan(
                pdf, OPTS_LS, layout=layout, lines=[], page_px={1: (400, 200)},
                tile_ocr=fake_tile, tile_retry=True)
            self.assertEqual(calls, [(1, (0.1, 0.4, 0.9, 0.6))])
            expected = line_rects(ScanLine(1, (0.3, 0.45, 0.5, 0.50), "李四"),
                                  [(0, 2, "C", "姓名", "李四")], 400, 200)
            self.assertEqual(pages[0]["rects"], expected)
            self.assertEqual(meta["fallback_blocks"], [])

    def test_still_unmatched_falls_back_to_whole_block_and_warns(self):
        with tempfile.TemporaryDirectory() as tmp:
            pdf, layout = make_env(tmp, [TABLE_BLOCK])
            out_pdf = os.path.join(tmp, "out.pdf")
            out = redact_scan(pdf, out_pdf=out_pdf, opts=OPTS_LS, scale=2.0, layout=layout,
                              lines=[], page_px={1: (400, 200)},
                              tile_ocr=lambda page, bbox: [], tile_retry=True)
            self.assertTrue(out["safe"], out["msg"])
            meta = out["meta"]
            self.assertEqual(meta["fallback_blocks"],
                             [{"page": 1, "block": 0, "kind": "table", "count": 1}])
            bbox = TABLE_BLOCK["bbox"]
            expected_rect = (bbox[0] * 400 - 2, bbox[1] * 200 - 2, bbox[2] * 400 + 2, bbox[3] * 200 + 2)
            self.assertEqual(out["pages"][0]["rects"], [expected_rect])
            with open(out["note"], encoding="utf-8") as handle:
                note = handle.read()
            self.assertIn("整块遮盖告警", note)
            self.assertIn("| 1 | 0 | table | 1 |", note)
            self.assertIn("全文 0 个可提取字符", note)

    def test_redact_scan_paints_black_at_target_and_keeps_other_white(self):
        with tempfile.TemporaryDirectory() as tmp:
            pdf, layout = make_env(tmp, [TEXT_BLOCK])
            line = ScanLine(1, (0.1, 0.20, 0.6, 0.24), "原告张三，男，")
            out_pdf = os.path.join(tmp, "out.pdf")
            out = redact_scan(pdf, out_pdf=out_pdf, opts=OPTS_ZS, scale=2.0, layout=layout,
                              lines=[line], page_px={1: (400, 200)}, tile_retry=False)
            self.assertTrue(out["safe"], out["msg"])
            with open(out["note"], encoding="utf-8") as handle:
                self.assertIn("扫描件 OCR 坐标打码", handle.read())
            doc = pdfium.PdfDocument(out_pdf)
            try:
                img = doc[0].render(scale=2.0).to_pil().convert("RGB")
                rect = out["pages"][0]["rects"][0]
                cx, cy = int((rect[0] + rect[2]) / 2), int((rect[1] + rect[3]) / 2)
                r, g, b = img.getpixel((cx, cy))
                self.assertTrue(r < 40 and g < 40 and b < 40, (r, g, b))
                r2, g2, b2 = img.getpixel((img.width - 10, img.height - 10))
                self.assertTrue(r2 > 200 and g2 > 200 and b2 > 200, (r2, g2, b2))
            finally:
                doc.close()

    def test_missing_layout_raises_scan_ocr_unavailable(self):
        with tempfile.TemporaryDirectory() as tmp:
            pdf = os.path.join(tmp, "scan.pdf")
            Image.new("RGB", (200, 100), "white").save(pdf, "PDF")
            with patch.dict(os.environ, {"MINERU_HOME": os.path.join(tmp, "nohome")}):
                with self.assertRaises(ScanOcrUnavailable):
                    scan_candidates(pdf, OPTS_ZS)

    def test_piece_cover_spans_wrapped_lines_with_watermark_noise(self):
        card = "6234567891029384"   # 16 位卡号：单元格里折成 11+5 两行，中间夹一条水印噪声
        lines = [ScanLine(1, (0.1, 0.10, 0.6, 0.14), "62345678910"),
                 ScanLine(1, (0.1, 0.20, 0.6, 0.24), "44000129"),
                 ScanLine(1, (0.1, 0.30, 0.3, 0.34), "29384")]
        cover = _find_piece_cover(card, lines, set())
        self.assertIsNotNone(cover)
        self.assertEqual({piece[2] for piece in cover}, {0, 2})
        self.assertEqual(cover[0][3:5], (0, 11))   # 第一行整行
        self.assertEqual(cover[1][3:5], (0, 5))    # 第二行整行

        class _Block:
            bbox = (0.05, 0.05, 0.95, 0.95)

        hits = [(0, len(card), "C1", "银行卡号", card)]
        per_line, strips, still = _locate_by_pieces(_Block(), hits, lines, 400, 200)
        self.assertEqual(still, [])
        self.assertEqual(strips, [])
        self.assertEqual(len(per_line), 2)

    def test_piece_cover_shortfall_falls_back_to_column_strip(self):
        card = "6234567891029384"
        lines = [ScanLine(1, (0.1, 0.10, 0.6, 0.14), "62345678910"),
                 ScanLine(1, (0.1, 0.30, 0.3, 0.34), "29384")]
        hits = [(0, len(card), "C1", "银行卡号", card),
                (0, len(card), "C1", "银行卡号", card)]  # 同一串出现两次，但只够一份片段

        class _Block:
            bbox = (0.05, 0.05, 0.95, 0.95)

        per_line, strips, still = _locate_by_pieces(_Block(), hits, lines, 400, 200)
        self.assertEqual(still, [])
        self.assertEqual(len(strips), 1)
        x0, y0, x1, y1 = strips[0]
        self.assertAlmostEqual(x0, 0.1 * 400 - 2)
        self.assertAlmostEqual(x1, 0.6 * 400 + 2)
        self.assertAlmostEqual(y0, 0.05 * 200 - 2)
        self.assertAlmostEqual(y1, 0.95 * 200 + 2)

    def test_piece_cover_unrelated_raw_stays_unmatched(self):
        lines = [ScanLine(1, (0.1, 0.1, 0.6, 0.14), "完全无关内容")]
        hit = (0, 3, "C1", "姓名", "张三丰")

        class _Block:
            bbox = (0.05, 0.05, 0.95, 0.95)

        per_line, strips, still = _locate_by_pieces(_Block(), [hit], lines, 400, 200)
        self.assertEqual(still, [hit])
        self.assertEqual(strips, [])
        self.assertFalse(per_line)

    def test_anchor_column_strip_clusters_repeated_unreadable_name(self):
        # 同一单位全称重复两行、整串拼不回，但每行都有一段 ≥4 字对得上，且锚点落在同一列
        raw = "例甲甲中国网络技术有限公司客户备付金"   # 18 字
        lines = [ScanLine(1, (0.50, 0.10, 0.60, 0.14), "例甲甲中x公司客户"),
                 ScanLine(1, (0.51, 0.30, 0.61, 0.34), "x甲甲中国网络技术"),
                 ScanLine(1, (0.20, 0.50, 0.30, 0.54), "完全无关的一行")]

        class _Block:
            bbox = (0.05, 0.05, 0.95, 0.95)

        hits = [(0, len(raw), "C1", "单位名称", raw)] * 2
        per_line, strips, still = _locate_by_pieces(_Block(), hits, lines, 400, 200)
        self.assertEqual(still, [])
        self.assertEqual(len(strips), 1)
        x0, y0, x1, y1 = strips[0]
        self.assertAlmostEqual(x0, 0.50 * 400 - 2)
        self.assertAlmostEqual(x1, 0.61 * 400 + 2)
        self.assertAlmostEqual(y0, 0.05 * 200 - 2)
        self.assertAlmostEqual(y1, 0.95 * 200 + 2)
        # 锚点分散在两列时不硬猜
        scattered = [ScanLine(1, (0.10, 0.10, 0.20, 0.14), "例甲甲中x公司客户"),
                     ScanLine(1, (0.70, 0.30, 0.80, 0.34), "x甲甲中国网络技术")]
        self.assertIsNone(_anchor_column_strip(raw, 1, scattered, _Block(), 400, 200))
        self.assertIsNone(_anchor_column_strip(raw, 2, scattered[:1], _Block(), 400, 200))

    def test_page_initial_direction_from_line_aspects(self):
        vert = [ScanLine(1, (0.10, 0.10, 0.12, 0.30), "竖排文字")]
        horiz = [ScanLine(1, (0.10, 0.10, 0.60, 0.13), "横排文字")]
        self.assertEqual(_page_initial_direction(vert, (1000, 1000)), "CW")
        self.assertEqual(_page_initial_direction(horiz, (1000, 1000)), "0")
        self.assertEqual(_page_initial_direction([], (1000, 1000)), "0")

    def test_second_reading_at_alt_scale_resolves_residual(self):
        import numpy as np
        import redact_scan as S
        calls = []

        class FakeCache:
            def __init__(self, *a, **k):
                pass

            def crop(self, page, bbox, hi_factor=None):
                calls.append(("crop", hi_factor))
                return np.ones((8, 8, 3), dtype="uint8")

            def close(self):
                pass

        def fake_tiles(engine, crop, rot, bbox, page, tile_px=960):
            calls.append(("ocr", rot))
            if sum(1 for c in calls if c[0] == "ocr") >= 4:
                return [ScanLine(1, (0.3, 0.45, 0.5, 0.50), "李四")]
            return []

        with tempfile.TemporaryDirectory() as tmp:
            pdf, layout = make_env(tmp, [TABLE_BLOCK])
            with patch.object(S, "_get_engine", return_value=object()), \
                    patch.object(S, "_PageCropCache", FakeCache), \
                    patch.object(S, "_lines_from_rotated_tiles", side_effect=fake_tiles):
                _res, pages, _lines, meta = scan_plan(
                    pdf, OPTS_LS, layout=layout, lines=[], page_px={1: (400, 200)},
                    tile_retry=True)
        self.assertEqual(meta["second_read_tried"], 1)
        self.assertEqual(meta["second_read_helped"], 1)
        self.assertEqual(meta["fallback_blocks"], [])
        self.assertTrue(pages[0]["rects"])
        self.assertTrue(any(c == ("crop", 2.6) for c in calls))

    def test_needs_parse_guide_for_unparsed_scan_only(self):
        import redact_scan as S
        with tempfile.TemporaryDirectory() as tmp:
            pdf = os.path.join(tmp, "scan.pdf")
            Image.new("RGB", (200, 100), "white").save(pdf, "PDF")
            with patch.dict(os.environ, {"MINERU_HOME": os.path.join(tmp, "nohome")}), \
                    patch.object(S, "ocr_available", return_value=(True, "PP-OCRv6 ONNX")), \
                    patch.object(S.R, "has_real_text_layer", return_value=False):
                self.assertFalse(has_layout_for(pdf))
                self.assertTrue(needs_parse_guide(pdf))
                # 有文字层的 PDF：不用解析也能直接走 redact_pdf
                with patch.object(S.R, "has_real_text_layer", return_value=True):
                    self.assertFalse(needs_parse_guide(pdf))
                # OCR 组件不可用：仍走原来的安装完整性提示，不弹解析引导
                with patch.object(S, "ocr_available", return_value=(False, "缺模型")):
                    self.assertFalse(needs_parse_guide(pdf))
            # 已有解析结果 → 不再拦
            pdf2, _layout = make_env(tmp, [TEXT_BLOCK])
            with patch.dict(os.environ, {"MINERU_HOME": os.path.join(tmp, "home")}), \
                    patch.object(S, "ocr_available", return_value=(True, "PP-OCRv6 ONNX")), \
                    patch.object(S.R, "has_real_text_layer", return_value=False):
                self.assertTrue(has_layout_for(pdf2))
                self.assertFalse(needs_parse_guide(pdf2))

    def test_ocr_available_returns_tuple(self):
        ok, why = ocr_available()
        self.assertIsInstance(ok, bool)
        self.assertIsInstance(why, str)

    def test_rotated_bbox_maps_back_to_page(self):
        bbox = (0.1, 0.2, 0.5, 0.8)
        # 恒等：旋转后坐标 = 块内相对坐标
        self.assertEqual(tuple(round(v, 4) for v in _rotated_bbox_to_page("0", bbox, 0.2, 0.3, 0.4, 0.5)),
                         (0.18, 0.38, 0.26, 0.5))
        # 顺时针 90°：u = v', v = 1 - u'
        x0, y0, x1, y1 = _rotated_bbox_to_page("CW", bbox, 0.2, 0.3, 0.4, 0.5)
        self.assertAlmostEqual(x0, 0.1 + 0.3 * 0.4)
        self.assertAlmostEqual(y0, 0.2 + 0.6 * 0.6)
        self.assertAlmostEqual(x1, 0.1 + 0.5 * 0.4)
        self.assertAlmostEqual(y1, 0.2 + 0.8 * 0.6)
        # 逆时针 90°：u = 1 - v'，v = u'
        x0, y0, x1, y1 = _rotated_bbox_to_page("CCW", bbox, 0.2, 0.3, 0.4, 0.5)
        self.assertAlmostEqual(x0, 0.1 + 0.5 * 0.4)
        self.assertAlmostEqual(y0, 0.2 + 0.2 * 0.6)
        self.assertAlmostEqual(x1, 0.1 + 0.7 * 0.4)
        self.assertAlmostEqual(y1, 0.2 + 0.4 * 0.6)

    def test_find_occurrences_exact_fuzzy_and_taken(self):
        taken = [False] * 20
        occ = _find_occurrences("张三百余张三", "张三", taken)
        self.assertEqual(occ, [(0, 2), (4, 6)])
        # 长串（卡号 19 位）允许少量误读
        taken = [False] * 30
        occ = _find_occurrences("前缀6234567891029384757后缀", "6234567891029384756", taken)
        self.assertEqual(len(occ), 1)
        self.assertEqual(occ[0], (2, 21))
        # 短串 3 字允许 1 字不符；2 字只认精确
        self.assertEqual(_find_occurrences("张三五", "张三丰", [False] * 3), [(0, 3)])
        self.assertEqual(_find_occurrences("张王五", "张三丰", [False] * 3), [])
        self.assertEqual(_find_occurrences("张四", "张三", [False] * 2), [])

    def test_find_occurrences_extended_long_digit_unique_window(self):
        card = "6234567891029384756"          # 19 位：15% 容错只允许 2 位误差
        bad3 = "6234567891029384000"          # 末 3 位读错
        bad4 = "6234567891029380000"          # 读错 4 位
        concat = "前缀" + bad3 + "后缀"
        occ = _find_occurrences(concat, card, [False] * len(concat))
        self.assertEqual(occ, [(2, 21)])
        # 4 位误差仍可（19 位上限 4）；16 位上限 3，4 位不认
        self.assertEqual(_find_occurrences("前" + bad4 + "后", card, [False] * 24), [(1, 20)])
        card16 = "6234567891029384"
        self.assertEqual(_find_occurrences("前" + card16[:12] + "9000" + "后", card16,
                                           [False] * 20), [(1, 17)])
        self.assertEqual(_find_occurrences("前" + card16[:12] + "0000" + "后", card16,
                                           [False] * 20), [])
        # 多簇候选且 expected==1 → 歧义不猜；expected==2 才都接
        two = bad3 + "xxxx" + bad3
        self.assertEqual(_find_occurrences(two, card, [False] * len(two), expected=1), [])
        self.assertEqual(len(_find_occurrences(two, card, [False] * len(two), expected=2)), 2)
        # 普通中文短串不享受长数字放宽
        self.assertEqual(_find_occurrences("张三王三五", "张三丰四", [False] * 6), [])

    def test_table_partial_occurrences_go_to_unmatched(self):
        card = "6234567891029384756"
        html = ("<table>" + "".join(
            "<tr><td>%s</td></tr>" % card for _ in range(3)) + "</table>")
        block = type("B", (), {"text": html, "kind": "table",
                               "bbox": (0.05, 0.05, 0.95, 0.95), "index": 0})()
        hits = [(0, len(card), "C1", "银行卡号", card)] * 3
        lines = [ScanLine(1, (0.1, 0.1, 0.6, 0.14), card),
                 ScanLine(1, (0.1, 0.2, 0.6, 0.24), card)]
        per_line, unmatched = _locate_table_block(block, hits, lines)
        self.assertEqual(len(per_line), 2)
        self.assertEqual(len(unmatched), 1)       # 第 3 处没读回来，必须进 unmatched

    def test_direction_order_prefers_page_votes(self):
        self.assertEqual(_direction_order({}), ["0", "CW", "CCW"])
        self.assertEqual(_direction_order({"CW": 2, "0": 1}), ["CW", "0", "CCW"])
        self.assertEqual(_direction_order({"0": 1, "CW": 1}), ["0", "CW", "CCW"])
        self.assertEqual(_direction_order({"CCW": 3}), ["CCW", "0", "CW"])

    def test_scan_plan_uses_page_direction_and_no_probe(self):
        import numpy as np
        import redact_scan as S
        blocks = [dict(TEXT_BLOCK), dict(TABLE_BLOCK, bbox=[0.1, 0.4, 0.9, 0.6])]
        opts = {"mode": "manual", "manual": [
            {"term": "张三", "action": "mask"}, {"term": "李四", "action": "mask"}]}
        calls = []

        def fake_tiles(engine, crop, rot, bbox, page, tile_px=960):
            calls.append((round(bbox[1], 2), rot))
            if rot != "CW":
                return []
            if bbox[1] < 0.3:     # 文本块
                return [ScanLine(1, (0.1, 0.20, 0.6, 0.24), "原告张三，男，1980年生")]
            return [ScanLine(1, (0.3, 0.45, 0.5, 0.50), "李四")]

        with tempfile.TemporaryDirectory() as tmp:
            pdf, layout = make_env(tmp, blocks)
            with patch.object(S, "_get_engine", return_value=object()), \
                    patch.object(S, "_PageCropCache", autospec=True) as cache_cls, \
                    patch.object(S, "_lines_from_rotated_tiles", side_effect=fake_tiles):
                cache_cls.return_value.crop.return_value = np.ones((8, 8, 3), dtype="uint8")
                _res, pages, _lines, meta = scan_plan(
                    pdf, opts, layout=layout, lines=[], page_px={1: (400, 200)},
                    tile_retry=True, tile_ocr=None)
        # 第一块：0° 失败 → CW 清空 → 该页投 CW 票；第二块直接先试 CW（不再探测 0/CCW）
        self.assertEqual(calls, [(0.2, "0"), (0.2, "CW"), (0.4, "CW")])
        self.assertEqual(meta["page_dirs"], {1: "CW"})
        self.assertEqual(meta["fallback_blocks"], [])
        self.assertEqual(len(pages[0]["rects"]), 2)

    def test_table_block_concat_matches_fragmented_card_number(self):
        card = "6234567891029384756"
        block = {"type": "table", "bbox": [0.1, 0.4, 0.9, 0.6],
                 "content": [{"type": "table_body", "content":
                              "<table><tr><td>卡号</td></tr><tr><td>%s</td></tr></table>" % card}]}
        opts = {"mode": "manual", "manual": [{"term": card, "action": "mask"}]}
        with tempfile.TemporaryDirectory() as tmp:
            pdf, layout = make_env(tmp, [block])
            # 卡号被 OCR 切成三段碎 token（不同行）
            lines = [ScanLine(1, (0.3, 0.42, 0.45, 0.46), "62345"),
                     ScanLine(1, (0.47, 0.42, 0.70, 0.46), "678910293"),
                     ScanLine(1, (0.72, 0.42, 0.88, 0.46), "84756")]
            _res, pages, _lines, meta = scan_plan(pdf, opts, layout=layout, lines=lines,
                                                  page_px={1: (400, 200)}, tile_retry=False)
            self.assertEqual(meta["fallback_blocks"], [])
            self.assertTrue(pages[0]["rects"])
            self.assertEqual(pages[0]["notes"][0]["raw"], card)


if __name__ == "__main__":
    unittest.main(verbosity=2)
