# -*- coding: utf-8 -*-
"""redact_scan 单元测试补充（覆盖率尾数：OCR 引擎/瓦片/缓存/定位分支）。

合成 PDF + 注入假引擎/假瓦片，不加载真实 OCR 模型，不触碰真实卷宗。
"""
import hashlib
import json
import os
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

import redact_scan as S  # noqa: E402
from ocr_layout import LayoutBlock, LayoutDocument, PageLayout  # noqa: E402

OPTS_ZS = {"mode": "manual", "manual": [{"term": "张三", "action": "mask"}]}
OPTS_LS = {"mode": "manual", "manual": [{"term": "李四", "action": "mask"}]}


def _pdf(tmp, name="scan.pdf", pages=1):
    path = os.path.join(tmp, name)
    imgs = [Image.new("RGB", (200, 100), "white") for _ in range(pages)]
    imgs[0].save(path, "PDF", save_all=True, append_images=imgs[1:], resolution=72.0)
    return path


def _doc(pages, is_full=True):
    layout = {pno: PageLayout(pno, 200, 100, blocks) for pno, blocks in pages.items()}
    return LayoutDocument(layout, is_full_document=is_full)


def _text(index, text, bbox=(0.1, 0.2, 0.9, 0.3)):
    return LayoutBlock(index=index, kind="text", bbox=bbox, text=text)


def _table(index, html, bbox=(0.1, 0.4, 0.9, 0.6)):
    return LayoutBlock(index=index, kind="table", bbox=bbox, text=html)


def _make_env(tmp, blocks):
    """空白 1 页 PDF + sha 对应的 MinerU 解析 JSON（MINERU_HOME 下）；返回 (pdf, layout)。"""
    pdf = _pdf(tmp)
    with open(pdf, "rb") as handle:
        sha = hashlib.sha256(handle.read()).hexdigest()
    base = os.path.join(tmp, "home", "doclib", "parsed", sha[:2], sha, "standard")
    os.makedirs(base)
    path = os.path.join(base, "1-1_1000.json")
    data = {
        "metadata": {"file_suffix": "pdf"},
        "extensions": {"mineru": {"tier": "standard"},
                       "docvortex_layout": {"version": 1, "pages": [
                           {"page_idx": 0, "width_pt": 200, "height_pt": 100}]}},
        "is_full_document": True,
        "pages": [{"page_idx": 0, "blocks": blocks}],
    }
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(data, handle, ensure_ascii=False)
    return pdf, LayoutDocument.from_json(path)


class _FakeEngine:
    def __init__(self, result):
        self.result = result
        self.calls = []

    def ocr(self, bgr, det=True, rec=True):
        self.calls.append((bgr.shape, det, rec))
        return self.result


def _fake_ocr_modules(engine_cls):
    m = types.ModuleType("mineru")
    m.__path__ = []
    mm = types.ModuleType("mineru.model")
    mm.__path__ = []
    mo = types.ModuleType("mineru.model.ocr")
    mo.__path__ = []
    mp = types.ModuleType("mineru.model.ocr.pp_ocr_v6_onnx")
    mp.PPOCRv6ONNX = engine_cls
    mr = types.ModuleType("mineru.model.ocr.resources")
    mr.PPOCRV6_DICT_PATH = "fake.dict"
    m.model, mm.ocr = mm, mo
    mo.pp_ocr_v6_onnx, mo.resources = mp, mr
    return {"mineru": m, "mineru.model": mm, "mineru.model.ocr": mo,
            "mineru.model.ocr.pp_ocr_v6_onnx": mp, "mineru.model.ocr.resources": mr}


class OcrEngineTests(unittest.TestCase):
    def test_ocr_available_reports_missing_models(self):
        with patch.object(S, "_model_paths", return_value=("/x/det.onnx", "/x/rec.onnx")):
            ok, why = S.ocr_available()
        self.assertFalse(ok)
        self.assertIn("缺少 OCR 模型文件", why)

    def test_get_engine_builds_once_and_caches(self):
        created = []

        class _Eng:
            def __init__(self, **kwargs):
                created.append(kwargs)

        old = S._ENGINE
        S._ENGINE = None
        try:
            with patch.dict(sys.modules, _fake_ocr_modules(_Eng)), \
                    patch.object(S, "ocr_available", return_value=(True, "x")), \
                    patch.object(S, "_model_paths", return_value=("det.onnx", "rec.onnx")):
                first = S._get_engine()
                second = S._get_engine()
        finally:
            S._ENGINE = old
        self.assertIs(first, second)
        self.assertEqual(len(created), 1)
        self.assertEqual(created[0], {"det_model_path": "det.onnx", "rec_model_path": "rec.onnx",
                                      "dict_path": "fake.dict", "device": None})

    def test_get_engine_raises_when_unavailable(self):
        old = S._ENGINE
        S._ENGINE = None
        try:
            with patch.object(S, "ocr_available", return_value=(False, "缺模型")):
                with self.assertRaises(S.ScanOcrUnavailable):
                    S._get_engine()
        finally:
            S._ENGINE = old

    def test_ocr_image_normalizes_boxes_and_skips_blank(self):
        box = ((20, 10), (60, 10), (60, 30), (20, 30))
        engine = _FakeEngine([[
            (box, ("张三", 0.9)),
            (box, None),
            (box, ("   ", 0.5)),
            (box, ("李四", 0.7, "extra")),
        ]])
        rgb = np.zeros((100, 200, 3), dtype=np.uint8)
        rows = S._ocr_image(engine, rgb)
        self.assertEqual(rows[0][0], (0.1, 0.1, 0.3, 0.3))
        self.assertEqual(rows[0][1], "张三")
        self.assertAlmostEqual(rows[0][2], 0.9)
        self.assertEqual(rows[1][1], "李四")
        self.assertEqual(rows[1][2], 0.7)
        self.assertEqual(engine.calls[0][0], (100, 200, 3))
        # 空返回 / None 都安全
        self.assertEqual(S._ocr_image(_FakeEngine([]), rgb), [])
        self.assertEqual(S._ocr_image(_FakeEngine(None), rgb), [])

    def test_recognize_pages_missing_file_and_empty_result(self):
        with self.assertRaises(S.ScanNoText):
            S.recognize_pages("/nonexistent/definitely_missing.pdf")
        with tempfile.TemporaryDirectory() as tmp:
            pdf = _pdf(tmp)
            with patch.object(S, "_get_engine", return_value=_FakeEngine([])):
                with self.assertRaises(S.ScanNoText):
                    S.recognize_pages(pdf, scale=1.0, use_cache=False, workers=1)


class LocatePrimitiveTests(unittest.TestCase):
    def test_norm_helpers_skip_whitespace_and_structure(self):
        self.assertEqual(S._norm_map("张 三|四"), ("张三四", [0, 2, 4]))
        self.assertEqual(S._raw_to_norm("张 三|四"), [0, 1, 1, 2, 2, 3])
        self.assertEqual(S._char_weight(" "), 0.35)
        self.assertEqual(S._char_weight("ｱ"), 0.55)
        self.assertEqual(S._char_weight("A"), 0.55)
        self.assertEqual(S._char_weight("张"), 1.0)

    def test_line_rects_empty_text_or_no_covered(self):
        line = S.ScanLine(1, (0.1, 0.1, 0.9, 0.2), "")
        self.assertEqual(S.line_rects(line, [(0, 1, "C", "姓名", "张")], 400, 200), [])
        line2 = S.ScanLine(1, (0.1, 0.1, 0.9, 0.2), "原告张三")
        self.assertEqual(S.line_rects(line2, [], 400, 200), [])
        self.assertEqual(S.line_rects(line2, [(5, 5, "C", "姓名", "张")], 400, 200), [])

    def test_locate_text_block_edge_cases(self):
        block = types.SimpleNamespace(text="张三", kind="text", bbox=(0.1, 0.1, 0.9, 0.3))
        hit = (0, 2, "C", "姓名", "张三")
        # 行全是空白/结构符：归一为空 → 全部进 unmatched
        per_line, unmatched = S._locate_text_block(
            block, [hit], [S.ScanLine(1, (0.1, 0.2, 0.5, 0.24), " --- ")])
        self.assertFalse(per_line)
        self.assertEqual(unmatched, [hit])
        # 块文本只有结构符 → norm 为空 → 早退
        block2 = types.SimpleNamespace(text="---", kind="text", bbox=(0.1, 0.1, 0.9, 0.3))
        per_line, unmatched = S._locate_text_block(
            block2, [hit], [S.ScanLine(1, (0.1, 0.2, 0.5, 0.24), "张三")])
        self.assertFalse(per_line)
        self.assertEqual(unmatched, [hit])
        # 零长度命中区间 a>=b → unmatched
        per_line, unmatched = S._locate_text_block(
            block, [(0, 0, "C", "姓名", "张三")], [S.ScanLine(1, (0.1, 0.2, 0.5, 0.24), "张三")])
        self.assertFalse(per_line)
        self.assertEqual(len(unmatched), 1)

    def test_locate_text_block_multiple_equal_blocks_and_partial_match(self):
        block = types.SimpleNamespace(text="张三李四", kind="text", bbox=(0.1, 0.1, 0.9, 0.3))
        line = S.ScanLine(1, (0.1, 0.2, 0.9, 0.24), "张三X李四")
        per_line, unmatched = S._locate_text_block(block, [(0, 2, "C", "姓名", "张三")], [line])
        self.assertEqual(unmatched, [])
        self.assertEqual(len(per_line[line]), 1)
        # 只对上一部分：matched*2 < (b-a) → 进 unmatched，但行内区间仍在
        block3 = types.SimpleNamespace(text="张三丰", kind="text", bbox=(0.1, 0.1, 0.9, 0.3))
        line3 = S.ScanLine(1, (0.1, 0.2, 0.5, 0.24), "张")
        per_line, unmatched = S._locate_text_block(block3, [(0, 3, "C", "姓名", "张三丰")], [line3])
        self.assertEqual(len(unmatched), 1)
        self.assertIn(line3, per_line)

    def test_direct_matches_empty_lines_and_empty_raw(self):
        hit = (0, 2, "C", "姓名", "张三")
        self.assertEqual(S._locate_by_direct_matches([hit], []), ({}, [hit]))
        # 行只有结构符 → concat 为空 → 全部 unmatched
        blank = S.ScanLine(1, (0.1, 0.1, 0.5, 0.14), " || ")
        self.assertEqual(S._locate_by_direct_matches([hit], [blank]), ({}, [hit]))
        # 原文归一为空 → 走 rn 空分支进 unmatched
        hit_blank = (0, 3, "C", "姓名", "---")
        per_line, unmatched = S._locate_by_direct_matches(
            [hit_blank], [S.ScanLine(1, (0.1, 0.1, 0.5, 0.14), "张三")])
        self.assertFalse(per_line)
        self.assertEqual(unmatched, [hit_blank])

    def test_locate_block_merges_direct_match_fallback(self):
        block = types.SimpleNamespace(text="张三丰", kind="text", bbox=(0.1, 0.1, 0.9, 0.3))
        line = S.ScanLine(1, (0.1, 0.2, 0.6, 0.24), "张三丰")
        hit = (0, 3, "C", "姓名", "张三丰")
        from collections import defaultdict
        per_line_expected = defaultdict(list)
        per_line_expected[line] = [hit]
        with patch.object(S, "_locate_text_block", return_value=(defaultdict(list), [hit])), \
                patch.object(S, "_locate_by_direct_matches", return_value=(per_line_expected, [])):
            per_line, unmatched = S._locate_block(block, [hit], [line])
        self.assertEqual(per_line[line], [hit])
        self.assertEqual(unmatched, [])

    def test_find_occurrences_length_and_taken_shortcuts(self):
        self.assertEqual(S._find_occurrences("abc", "", [False] * 3), [])
        self.assertEqual(S._find_occurrences("ab", "abcd", [False] * 2), [])
        # 短串：精确命中位置被 taken 占住 → 短串容错循环跳过（601）
        self.assertEqual(S._find_occurrences("张三丰", "张三丰", [True, False, False]), [])

    def test_find_occurrences_extended_branches(self):
        rn = "6234567890123456789"      # 19 位
        # 长数字二次容错：窗口被 taken 占住跳过（564）；无数字窗口跳过（567）
        mutated = rn[:5] + "000" + rn[8:]   # 3 位误读（首轮 15% 只允许 2 位）
        concat = "x" + mutated
        taken = [False] * len(concat)
        taken[0] = True
        self.assertEqual(S._find_occurrences(concat, rn, taken), [(1, 20)])
        self.assertEqual(S._find_occurrences("abcdefghijklmnopqrst", rn, [False] * 20), [])

    def test_find_occurrences_extended_overlap_and_ambiguity(self):
        # 周期 5 的 20 位串：i=0 与 i=5 两个重叠窗口各 4 位误差 → 第二个被重叠跳过（583）
        rn = "12345123451234512345"
        base = rn + rn[:5]
        chars = list(base)
        for idx in (0, 1, 2, 3, 20, 21, 22, 23):
            chars[idx] = "9" if chars[idx] != "9" else "8"
        concat = "".join(chars)
        occ = S._find_occurrences(concat, rn, [False] * len(concat))
        self.assertEqual(occ, [(0, 20)])
        # 周期 2 的 20 位串：两个相距 2 的候选并列最优 → 邻近不唯一，全不认（586/590）
        rn2 = "12121212121212121212"
        chars2 = list(rn2 + "12")
        for idx in (4, 5, 6, 7):
            chars2[idx] = "9"
        concat2 = "".join(chars2)
        self.assertEqual(S._find_occurrences(concat2, rn2, [False] * len(concat2)), [])

    def test_find_piece_cover_skips_short_lines(self):
        card = "6234567891029384"
        lines = [S.ScanLine(1, (0.1, 0.10, 0.6, 0.14), "  "),
                 S.ScanLine(1, (0.1, 0.20, 0.6, 0.24), "62345678910"),
                 S.ScanLine(1, (0.1, 0.30, 0.3, 0.34), "29384")]
        cover = S._find_piece_cover(card, lines, set())
        self.assertIsNotNone(cover)
        self.assertEqual({piece[2] for piece in cover}, {1, 2})

    def test_anchor_column_strip_rejects_wide_span(self):
        raw = "例甲甲公司"
        lines = [S.ScanLine(1, (0.05, 0.10, 0.65, 0.14), "例甲甲公司"),
                 S.ScanLine(1, (0.25, 0.30, 0.55, 0.34), "例甲甲公司")]

        class _Block:
            bbox = (0.05, 0.05, 0.95, 0.95)

        self.assertIsNone(S._anchor_column_strip(raw, 2, lines, _Block(), 400, 200))

    def test_locate_by_pieces_empty_raw_goes_unmatched(self):
        hit = (0, 3, "C", "姓名", "---")

        class _Block:
            bbox = (0.05, 0.05, 0.95, 0.95)

        per_line, strips, still = S._locate_by_pieces(
            _Block(), [hit], [S.ScanLine(1, (0.1, 0.1, 0.5, 0.14), "张三")], 400, 200)
        self.assertFalse(per_line)
        self.assertEqual(strips, [])
        self.assertEqual(still, [hit])


class RotateTileCropTests(unittest.TestCase):
    def test_rotate_rgb_directions(self):
        rgb = np.arange(12, dtype=np.uint8).reshape(3, 4, 1)
        self.assertEqual(S._rotate_rgb(rgb, "0").shape, (3, 4, 1))
        self.assertEqual(S._rotate_rgb(rgb, "CW").shape, (4, 3, 1))
        self.assertEqual(S._rotate_rgb(rgb, "CCW").shape, (4, 3, 1))
        self.assertEqual(S._rotate_rgb(rgb, "180").shape, (3, 4, 1))
        self.assertEqual(int(S._rotate_rgb(rgb, "CW")[0, 0, 0]), int(rgb[2, 0, 0]))
        self.assertEqual(int(S._rotate_rgb(rgb, "CCW")[0, 0, 0]), int(rgb[0, 3, 0]))

    def test_rotated_bbox_180(self):
        bbox = (0.1, 0.2, 0.5, 0.8)
        x0, y0, x1, y1 = S._rotated_bbox_to_page("180", bbox, 0.2, 0.3, 0.4, 0.5)
        self.assertAlmostEqual(x0, 0.1 + (1 - 0.4) * 0.4)
        self.assertAlmostEqual(y0, 0.2 + (1 - 0.5) * 0.6)
        self.assertAlmostEqual(x1, 0.1 + (1 - 0.2) * 0.4)
        self.assertAlmostEqual(y1, 0.2 + (1 - 0.3) * 0.6)

    def test_ocr_rgb_tiles_skips_blank_and_splits(self):
        self.assertEqual(S._ocr_rgb_tiles(None, np.zeros((0, 0, 3), dtype=np.uint8)), [])
        white = np.full((8, 8, 3), 255, dtype=np.uint8)
        with patch.object(S, "_ocr_image", return_value=[((0.1, 0.2, 0.3, 0.4), "文", 0.9)]):
            self.assertEqual(S._ocr_rgb_tiles(None, white, tile_px=6, overlap=2), [])
            dark = np.zeros((10, 10, 3), dtype=np.uint8)
            rows = S._ocr_rgb_tiles(None, dark, tile_px=6, overlap=2)
        self.assertEqual(len(rows), 4)
        for u0, v0, u1, v1, text, _score in rows:
            self.assertEqual(text, "文")
            self.assertTrue(0.0 <= u0 < u1 <= 1.0)
            self.assertTrue(0.0 <= v0 < v1 <= 1.0)

    def test_render_block_crop_returns_region(self):
        with tempfile.TemporaryDirectory() as tmp:
            pdf = _pdf(tmp)
            rgb = S._render_block_crop(pdf, 1, (0.1, 0.2, 0.5, 0.6), scale=1.0, hi_factor=1.0)
        self.assertEqual(rgb.ndim, 3)
        self.assertGreater(rgb.shape[0], 0)
        self.assertGreater(rgb.shape[1], 0)

    def test_page_crop_cache_lru_and_close(self):
        with tempfile.TemporaryDirectory() as tmp:
            pdf = _pdf(tmp, pages=2)
            cache = S._PageCropCache(pdf, scale=1.0, hi_factor=1.0, max_entries=1)
            first = cache.crop(1, (0.1, 0.1, 0.5, 0.5))
            again = cache.crop(1, (0.1, 0.1, 0.5, 0.5))
            second = cache.crop(2, (0.1, 0.1, 0.5, 0.5))
            self.assertGreater(first.size, 0)
            self.assertGreater(again.size, 0)
            self.assertGreater(second.size, 0)
            self.assertEqual(len(cache._order), 1)
            cache.close()
            cache.close()   # 幂等：_doc 已为 None
            # close 时文档对象异常 → 兜底吞掉并置 None
            cache2 = S._PageCropCache(pdf)
            cache2._doc = object()
            cache2._imgs[(1, 2.0)] = np.zeros((1, 1, 3))
            cache2._order.append((1, 2.0))
            cache2.close()
            self.assertIsNone(cache2._doc)
            self.assertEqual(cache2._imgs, {})

    def test_page_initial_direction_zero_area_lines(self):
        line = S.ScanLine(1, (0.1, 0.1, 0.1, 0.3), "竖排")
        self.assertEqual(S._page_initial_direction([line], (100, 100)), "0")

    def test_rotation_probe_order_sorts_by_ocr_chars(self):
        with patch.object(S, "_ocr_image", return_value=[]):
            out = S._rotation_probe_order(object(), np.zeros((4, 4, 3), dtype=np.uint8))
        self.assertEqual(sorted(out), ["0", "CCW", "CW"])
        calls = []

        def fake_ocr(engine, arr):
            calls.append(arr.shape)
            return [((0, 0, 1, 1), "长文本" if len(calls) == 2 else "x", 0.9)]

        with patch.object(S, "_ocr_image", side_effect=fake_ocr):
            order = S._rotation_probe_order(object(), np.zeros((4, 4, 3), dtype=np.uint8))
        self.assertEqual(order[0], "CW")    # 第二次调用（CW）字符最多
        self.assertEqual(len(calls), 3)

    def test_lines_from_rotated_tiles_filters_by_block_bbox(self):
        rows = [(0.1, 0.2, 0.2, 0.4, "块内行", 0.9),
                (1.2, 1.2, 1.3, 1.3, "块外行", 0.9)]
        crop = np.zeros((4, 4, 3), dtype=np.uint8)
        with patch.object(S, "_ocr_rgb_tiles", return_value=rows):
            out = S._lines_from_rotated_tiles(object(), crop, "0",
                                              (0.05, 0.1, 0.5, 0.5), 1)
        self.assertEqual([ln.text for ln in out], ["块内行"])
        self.assertEqual(out[0].page, 1)


class PlanAndEntryTests(unittest.TestCase):
    def test_cache_put_drops_stray_page_px_entries(self):
        S._LINE_CACHE.clear()
        S._PAGE_PX_CACHE.clear()
        try:
            S._PAGE_PX_CACHE[("stray", 1.0)] = {}
            S._cache_put(("k", 2.0), [], {})
            self.assertNotIn(("stray", 1.0), S._PAGE_PX_CACHE)
            self.assertIn(("k", 2.0), S._LINE_CACHE)
        finally:
            S._LINE_CACHE.clear()
            S._PAGE_PX_CACHE.clear()

    def test_detect_skips_empty_and_inverted_spans(self):
        layout = _doc({1: [_text(0, "原告张三")]})
        fake_res = types.SimpleNamespace(spans=[(0, 0, "C", "姓名", "张三")], entities=[])
        with patch.object(S.D, "desensitize", return_value=fake_res):
            res, hits = S._detect(layout, {})
        self.assertIs(res, fake_res)
        self.assertEqual(dict(hits), {})

    def test_require_layout_loads_from_disk_and_not_found_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            pdf, _layout = _make_env(tmp, [{
                "type": "text", "bbox": [0.1, 0.2, 0.9, 0.3],
                "content": [{"type": "text", "content": "原告张三"}]}])
            with patch.dict(os.environ, {"MINERU_HOME": os.path.join(tmp, "home")}):
                cands = S.scan_candidates(pdf, OPTS_ZS)
            self.assertEqual([c["raw"] for c in cands], ["张三"])
            with patch.dict(os.environ, {"MINERU_HOME": os.path.join(tmp, "nohome")}):
                with self.assertRaises(S.ScanOcrUnavailable):
                    S.scan_candidates(pdf, OPTS_ZS)

    def test_has_layout_for_and_needs_guide_error_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            pdf = _pdf(tmp)
            with patch.object(S.LayoutDocument, "load_for_pdf",
                              side_effect=RuntimeError("boom")):
                self.assertFalse(S.has_layout_for(pdf))
            with patch.object(S, "ocr_available", return_value=(True, "x")), \
                    patch.object(S, "has_layout_for", return_value=False), \
                    patch.object(S.R, "has_real_text_layer", side_effect=RuntimeError("boom")):
                self.assertFalse(S.needs_parse_guide(pdf))

    def test_fill_page_px_fills_missing_sizes(self):
        with tempfile.TemporaryDirectory() as tmp:
            pdf = _pdf(tmp)
            total, page_px = S._fill_page_px(pdf, 1.0, None)
        self.assertEqual(total, 1)
        self.assertEqual(page_px[1], (200, 100))

    def test_plan_block_blackout_missing_block_index(self):
        with tempfile.TemporaryDirectory() as tmp:
            pdf = _pdf(tmp)
            layout = _doc({1: [_text(0, "原告张三")]})
            hits = {(1, 99): [(0, 2, "C", "姓名", "张三")]}
            fake_res = types.SimpleNamespace(spans=[], entities=[])
            with patch.object(S, "_detect", return_value=(fake_res, hits)):
                _res, pages, _lines, meta = S.scan_plan(
                    pdf, OPTS_ZS, layout=layout, lines=[], page_px={1: (400, 200)},
                    tile_retry=False)
        self.assertIn((0.0, 0.0, 400.0, 200.0), pages[0]["rects"])
        self.assertEqual(meta["fallback_blocks"][0]["kind"], "unknown")

    def test_plan_block_empty_hits_and_zero_page_size(self):
        with tempfile.TemporaryDirectory() as tmp:
            pdf = _pdf(tmp)
            layout = _doc({1: [_text(0, "原告张三")]})
            fake_res = types.SimpleNamespace(spans=[], entities=[])
            with patch.object(S, "_detect", return_value=(fake_res, {(1, 0): []})):
                _res, _pages, _lines, meta = S.scan_plan(
                    pdf, OPTS_ZS, layout=layout, lines=[], page_px={1: (400, 200)},
                    tile_retry=False)
            self.assertEqual(meta["hit_blocks"], 0)
            self.assertEqual(meta["fallback_blocks"], [])
            hits = {(1, 0): [(0, 2, "C", "姓名", "张三")]}
            with patch.object(S, "_detect", return_value=(fake_res, hits)):
                _res, pages, _lines, meta2 = S.scan_plan(
                    pdf, OPTS_ZS, layout=layout, lines=[], page_px={1: (0, 0)},
                    tile_retry=False)
        self.assertEqual(pages[0]["rects"], [])
        self.assertEqual(meta2["hit_blocks"], 0)
        self.assertEqual(meta2["fallback_blocks"][0]["kind"], "text")

    def test_retry_unmatched_empty_crop_size(self):
        class _ZeroCropCache:
            def __init__(self, *a, **k):
                pass

            def crop(self, page, bbox, hi_factor=None):
                return np.zeros((0, 0, 3), dtype=np.uint8)

            def close(self):
                pass

        with tempfile.TemporaryDirectory() as tmp:
            pdf = _pdf(tmp)
            html = "<table><tr><td>李四</td></tr></table>"
            layout = _doc({1: [_table(0, html)]})
            with patch.object(S, "_get_engine", return_value=object()), \
                    patch.object(S, "_PageCropCache", _ZeroCropCache):
                _res, _pages, _lines, meta = S.scan_plan(
                    pdf, OPTS_LS, layout=layout, lines=[], page_px={1: (400, 200)},
                    tile_retry=True)
        self.assertEqual(meta["second_read_tried"], 0)
        self.assertEqual(meta["fallback_blocks"][0]["kind"], "table")

    def test_retry_unmatched_piece_cover_and_second_read(self):
        card = "6234567891029384"
        html = "<table><tr><td>%s</td></tr></table>" % card
        opts = {"mode": "manual", "manual": [{"term": card, "action": "mask"}]}
        noisy = [S.ScanLine(1, (0.30, 0.42, 0.45, 0.46), "62345678910AA"),
                 S.ScanLine(1, (0.47, 0.42, 0.70, 0.46), "XX29384")]
        calls = []

        def tiles(engine, crop, rot, bbox, page, tile_px=960):
            calls.append((rot, getattr(crop, "hi", None)))
            return noisy if getattr(crop, "hi", 2.0) >= 2.6 else []

        class _FakeCache:
            def __init__(self, src, scale=2.0, hi_factor=2.0):
                self.scale = scale
                self.hi_factor = hi_factor

            def crop(self, page, bbox, hi_factor=None):
                hi = self.hi_factor if hi_factor is None else hi_factor
                return types.SimpleNamespace(size=4, hi=hi)

            def close(self):
                pass

        with tempfile.TemporaryDirectory() as tmp:
            pdf = _pdf(tmp)
            layout = _doc({1: [_table(0, html)]})
            with patch.object(S, "_get_engine", return_value=object()), \
                    patch.object(S, "_PageCropCache", _FakeCache), \
                    patch.object(S, "_lines_from_rotated_tiles", side_effect=tiles):
                _res, pages, _lines, meta = S.scan_plan(
                    pdf, opts, layout=layout, lines=[], page_px={1: (400, 200)},
                    tile_retry=True)
        self.assertEqual(meta["second_read_tried"], 1)
        self.assertEqual(meta["second_read_helped"], 1)
        self.assertEqual(meta["fallback_blocks"], [])
        self.assertTrue(pages[0]["rects"])
        self.assertTrue(any(hi == 2.6 for _rot, hi in calls))

    def test_retry_unmatched_piece_cover_in_direction_tiles(self):
        card = "6234567891029384"
        html = "<table><tr><td>%s</td></tr></table>" % card
        opts = {"mode": "manual", "manual": [{"term": card, "action": "mask"}]}
        noisy = [S.ScanLine(1, (0.30, 0.42, 0.45, 0.46), "62345678910AA"),
                 S.ScanLine(1, (0.47, 0.42, 0.70, 0.46), "XX29384")]

        class _FakeCache:
            def __init__(self, *a, **k):
                pass

            def crop(self, page, bbox, hi_factor=None):
                return types.SimpleNamespace(size=4)

            def close(self):
                pass

        with tempfile.TemporaryDirectory() as tmp:
            pdf = _pdf(tmp)
            layout = _doc({1: [_table(0, html)]})
            with patch.object(S, "_get_engine", return_value=object()), \
                    patch.object(S, "_PageCropCache", _FakeCache), \
                    patch.object(S, "_lines_from_rotated_tiles", return_value=noisy):
                _res, pages, _lines, meta = S.scan_plan(
                    pdf, opts, layout=layout, lines=[], page_px={1: (400, 200)},
                    tile_retry=True)
        self.assertEqual(meta["fallback_blocks"], [])
        self.assertEqual(meta["second_read_tried"], 0)
        self.assertEqual(meta["second_read_helped"], 0)
        self.assertTrue(pages[0]["rects"])

    def test_second_read_with_no_alt_lines(self):
        with tempfile.TemporaryDirectory() as tmp:
            pdf = _pdf(tmp)
            layout = _doc({1: [_table(0, "<table><tr><td>李四</td></tr></table>")]})

            class _FakeCache:
                def __init__(self, *a, **k):
                    pass

                def crop(self, page, bbox, hi_factor=None):
                    return types.SimpleNamespace(size=4)

                def close(self):
                    pass

            with patch.object(S, "_get_engine", return_value=object()), \
                    patch.object(S, "_PageCropCache", _FakeCache), \
                    patch.object(S, "_lines_from_rotated_tiles", return_value=[]):
                _res, _pages, _lines, meta = S.scan_plan(
                    pdf, OPTS_LS, layout=layout, lines=[], page_px={1: (400, 200)},
                    tile_retry=True)
        self.assertEqual(meta["second_read_tried"], 1)
        self.assertEqual(meta["second_read_helped"], 0)
        self.assertEqual(meta["fallback_blocks"][0]["kind"], "table")

    def test_scan_plan_calls_recognize_pages_when_lines_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            pdf = _pdf(tmp)
            layout = _doc({1: [_text(0, "原告张三")]})
            line = S.ScanLine(1, (0.1, 0.20, 0.6, 0.24), "原告张三")
            with patch.object(S, "recognize_pages",
                              return_value=([line], {1: (400, 200)})) as mocked:
                _res, pages, lines, _meta = S.scan_plan(
                    pdf, OPTS_ZS, layout=layout, lines=None, tile_retry=False)
        mocked.assert_called_once()
        self.assertEqual(len(lines), 1)
        self.assertTrue(pages[0]["rects"])

    def test_redact_scan_default_out_path_and_import_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            pdf = _pdf(tmp)
            layout = _doc({1: [_text(0, "原告张三")]})
            line = S.ScanLine(1, (0.1, 0.20, 0.6, 0.24), "原告张三")
            out_dir = os.path.join(tmp, "auto_out")
            os.makedirs(out_dir)
            with patch("mineru_core.output_dir_for", return_value=out_dir):
                out = S.redact_scan(pdf, opts=OPTS_ZS, layout=layout, lines=[line],
                                    page_px={1: (400, 200)}, style="box", tile_retry=False)
            self.assertEqual(os.path.dirname(out["pdf"]), out_dir)
            self.assertTrue(out["pdf"].endswith("_标注.pdf"))
            # mineru_core 导入失败 → 落到 <模块目录>/output 兜底
            fallback_file = os.path.join(tmp, "redact_scan_fallback.py")
            with patch.object(S, "__file__", fallback_file), \
                    patch.dict(sys.modules, {"mineru_core": None}):
                out2 = S.redact_scan(pdf, opts=OPTS_ZS, layout=layout, lines=[line],
                                     page_px={1: (400, 200)}, tile_retry=False)
            self.assertEqual(os.path.dirname(out2["pdf"]), os.path.join(tmp, "output"))
            self.assertTrue(os.path.isfile(out2["pdf"]))


if __name__ == "__main__":
    unittest.main()
