# -*- coding: utf-8 -*-
"""影像打码核心（redact_pdf.py）单元测试（覆盖率提升）：几何/文字层判定/清单/方案/渲染/自检/说明。

用假 pdfium 对象（`_FakeDoc`）驱动文字层与渲染分支；`_erase_watermark_layer` 用真 numpy + PIL 合成图。
合成文本与假号，不碰真实卷宗。
"""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import redact_pdf as R


class _FakeTextPage:
    def __init__(self, text="", boxes=None):
        self.text = text
        self.boxes = boxes or {}

    def count_chars(self):
        return len(self.text)

    def get_text_range(self, s, e):
        return self.text[s:e] if e > s else ""

    def get_charbox(self, i):
        if i in self.boxes:
            return self.boxes[i]
        return (i * 10.0, 50.0, i * 10.0 + 8.0, 60.0)


class _FakePage:
    def __init__(self, text="", boxes=None, w=200.0, h=100.0, objs=None, raise_objs=False):
        self.tp = _FakeTextPage(text, boxes)
        self.w = w
        self.h = h
        self.objs = objs or []
        self.raise_objs = raise_objs

    def get_textpage(self):
        return self.tp

    def get_width(self):
        return self.w

    def get_height(self):
        return self.h

    def get_objects(self):
        if self.raise_objs:
            raise RuntimeError("not supported")
        return list(self.objs)


class _FakeDoc:
    def __init__(self, pages):
        self.pages = list(pages)
        self.closed = False

    def __len__(self):
        return len(self.pages)

    def __getitem__(self, i):
        return self.pages[i]

    def close(self):
        self.closed = True


def _fake_pdfium(doc):
    return SimpleNamespace(PdfDocument=lambda src: doc)


class RedactGeomTests(unittest.TestCase):
    def test_page_offsets_and_stamp_layer(self):
        doc = _FakeDoc([_FakePage("abc"), _FakePage(""), _FakePage("de")])
        parts, offs, big = R._page_offsets(doc)
        self.assertEqual(parts, ["abc", "", "de"])
        self.assertEqual(offs, [0, 3, 3])
        self.assertEqual(big, "abcde")
        # 少于 3 段 / 去重后 >2 种 / 只有 1 种 → 水印层
        self.assertFalse(R._is_stamp_layer(["同一", "同一"]))
        self.assertFalse(R._is_stamp_layer(["甲", "乙", "丙"]))
        self.assertTrue(R._is_stamp_layer(["同一 水印", "同一水印", "同一水印"]))

    def test_has_image_variants(self):
        class _Obj:
            def __init__(self, t):
                self.type = t

        self.assertTrue(R._has_image(_FakeDoc([_FakePage(objs=[_Obj(3)])])))
        self.assertTrue(R._has_image(_FakeDoc([_FakePage(objs=[_Obj("FPDF_PAGEOBJ_IMAGE")])])))
        self.assertTrue(R._has_image(_FakeDoc([_FakePage(objs=[_Obj("IMAGE")])])))
        self.assertFalse(R._has_image(_FakeDoc([_FakePage(objs=[_Obj(1), _Obj(2)])])))
        self.assertFalse(R._has_image(_FakeDoc([_FakePage(raise_objs=True)])))
        self.assertFalse(R._has_image(_FakeDoc([])))

    def test_assert_real_text(self):
        # 普通文字层不拦
        R._assert_real_text(_FakeDoc([_FakePage("a"), _FakePage("b"), _FakePage("c")]),
                            ["a", "b", "c"])
        # 水印层但无图像对象 → 不拦
        wm_parts = ["水印一", "水印一", "水印一"]
        R._assert_real_text(_FakeDoc([_FakePage("") for _ in range(3)]), wm_parts)
        # 水印层 + 图像对象 → 抛 NoTextLayer（带样本串）
        class _Obj:
            type = 3

        doc = _FakeDoc([_FakePage(objs=[_Obj()]) for _ in range(3)])
        with self.assertRaises(R.NoTextLayer) as cm:
            R._assert_real_text(doc, wm_parts)
        self.assertIn("只有水印", str(cm.exception))
        self.assertIn("水印一", str(cm.exception))

    def test_glyph_boxes_and_slanted(self):
        tp = _FakeTextPage("abcd", {1: (0.0, 0.0, 0.0, 10.0), 2: (0.0, 0.0, 5.0, 0.0)})
        self.assertEqual(R._glyph_boxes(tp, 0, 4),
                         [(0.0, 50.0, 8.0, 60.0), (30.0, 50.0, 38.0, 60.0)])
        # _is_slanted_line
        self.assertFalse(R._is_slanted_line([(0, 0, 8, 10)]))
        self.assertFalse(R._is_slanted_line([(0, 0, 0, 10), (0, 0, 0, 10)]))  # dx<=0
        flat = [(i * 10.0, 10.0, i * 10.0 + 8.0, 20.0) for i in range(5)]
        self.assertFalse(R._is_slanted_line(flat))
        # 往左走（x 递减）不算斜排
        left = [(100 - i * 10.0, 10.0 + i * 2.0, 108 - i * 10.0, 20.0 + i * 2.0)
                for i in range(5)]
        self.assertFalse(R._is_slanted_line(left))
        # 稍微倾斜但斜率不足
        slight = [(i * 10.0, 10.0 + i * 0.1, i * 10.0 + 8.0, 20.0 + i * 0.1)
                  for i in range(5)]
        self.assertFalse(R._is_slanted_line(slight))
        slanted = [(i * 10.0, 10.0 + i * 4.0, i * 10.0 + 8.0, 20.0 + i * 4.0)
                   for i in range(5)]
        self.assertTrue(R._is_slanted_line(slanted))

    def test_char_boxes_rows_and_edges(self):
        boxes = {
            0: (10.0, 10.0, 20.0, 20.0),
            1: (20.0, 10.5, 30.0, 20.5),      # 同一行
            2: (0.0, 0.0, 0.0, 5.0),           # 零宽跳过
            3: (15.0, 30.0, 25.0, 40.0),       # 第二行
        }
        tp = _FakeTextPage("abcd", boxes)
        rows = R._char_boxes(tp, -1, 6, 100.0, 2.0)
        self.assertEqual(len(rows), 2)
        for (x0, y0, x1, y1) in rows:
            self.assertLessEqual(x0, x1)
            self.assertLessEqual(y0, y1)
        # 全部零宽 → []
        tp0 = _FakeTextPage("ab", {0: (0, 0, 0, 5), 1: (0, 0, 5, 0)})
        self.assertEqual(R._char_boxes(tp0, 0, 2, 100.0, 2.0), [])

    def test_touches_page(self):
        self.assertFalse(R._touches_page((0, 0, 0.5, 10), 100, 100))
        self.assertFalse(R._touches_page((200, 200, 300, 300), 100, 100))
        self.assertTrue(R._touches_page((-10, -10, 5, 5), 100, 100))
        self.assertTrue(R._touches_page((90, 90, 150, 150), 100, 100))


class RedactCandidatesPlanTests(unittest.TestCase):
    def test_has_real_text_layer(self):
        doc = _FakeDoc([_FakePage("")])
        with patch.object(R, "pdfium", _fake_pdfium(doc)):
            self.assertFalse(R.has_real_text_layer("a.pdf"))
            self.assertTrue(doc.closed)
        doc2 = _FakeDoc([_FakePage("正常文字层")])
        with patch.object(R, "pdfium", _fake_pdfium(doc2)):
            self.assertTrue(R.has_real_text_layer("a.pdf"))

        class _Img:
            type = 3

        doc3 = _FakeDoc([_FakePage("水印页", objs=[_Img()]) for _ in range(3)])
        with patch.object(R, "pdfium", _fake_pdfium(doc3)):
            self.assertFalse(R.has_real_text_layer("a.pdf"))

    def test_candidates_grouping_and_no_text(self):
        pages = [_FakePage("甲甲甲乙丙丁戊己庚辛")]
        doc = _FakeDoc(pages)
        res = SimpleNamespace(
            entities=[SimpleNamespace(raw="甲", kind="person"),
                      SimpleNamespace(raw="乙", kind="org")],
            spans=[(0, 1, "c1", "姓名", "甲"),
                   (1, 2, "c2", "姓名", "甲"),
                   (2, 3, "c3", "裁判机构", "乙"),
                   (3, 4, "c4", "单位名称", "丙"),
                   (4, 5, "", "自定义词条", "丁"),
                   (5, 6, "", "地址", "戊"),
                   (6, 7, "", "未知", "己")],
        )
        with patch.object(R, "pdfium", _fake_pdfium(doc)), \
                patch.object(R.D, "desensitize", return_value=res) as dsn:
            rows = R.candidates("x.pdf", {"mode": "manual", "manual": [{"term": "t"}]})
        bare = dsn.call_args[0][1]
        self.assertEqual(bare["manual"], [])
        self.assertNotIn("keep", bare)
        self.assertEqual(doc.closed, True)
        by_raw = {r["raw"]: r for r in rows}
        self.assertEqual(by_raw["甲"]["kind"], "person")
        self.assertEqual(by_raw["甲"]["count"], 2)
        self.assertEqual(by_raw["甲"]["label"], "姓名")
        self.assertEqual(by_raw["乙"]["kind"], "org")
        self.assertEqual(by_raw["丙"]["kind"], "org")
        self.assertEqual(by_raw["丙"]["label"], "单位名称")
        self.assertEqual(by_raw["丁"]["kind"], "custom")
        self.assertEqual(by_raw["戊"]["kind"], "addr")
        self.assertEqual(by_raw["己"]["kind"], "number")
        raws = [r["raw"] for r in rows]
        self.assertEqual(raws[0], "甲")          # 姓名组在最前
        self.assertEqual(raws[-1], "己")         # 未知组排最后
        # 无文字层 → NoTextLayer
        doc2 = _FakeDoc([_FakePage("   ")])
        with patch.object(R, "pdfium", _fake_pdfium(doc2)):
            with self.assertRaises(R.NoTextLayer):
                R.candidates("x.pdf")
        # 水印层 + 图像 → NoTextLayer
        class _Img:
            type = 3

        doc3 = _FakeDoc([_FakePage("水印", objs=[_Img()]) for _ in range(3)])
        with patch.object(R, "pdfium", _fake_pdfium(doc3)):
            with self.assertRaises(R.NoTextLayer):
                R.candidates("x.pdf")

    def test_plan_normal_watermark_and_empty_rects(self):
        # 第 1 页 10 字，第 2 页 4 字
        boxes_p1 = {i: (i * 10.0, 50.0, i * 10.0 + 8.0, 60.0) for i in range(10)}
        # 页 2 的 0..1 号字：斜排水印框（后续用于重复水印 span）；2 号零宽；3 号页外
        boxes_p2 = {0: (20.0, 10.0, 28.0, 20.0), 1: (30.0, 14.0, 38.0, 24.0),
                    2: (0.0, 0.0, 0.0, 5.0), 3: (500.0, 10.0, 508.0, 20.0)}
        doc = _FakeDoc([_FakePage("甲乙丙丁戊己庚辛壬癸", boxes_p1),
                        _FakePage("水印水印", boxes_p2, w=200.0, h=100.0)])
        res = SimpleNamespace(spans=[
            (0, 2, "c1", "姓名", "甲"),              # 页 1 普通 span
            (10, 12, "c2", "姓名", "水印"),          # 页 2 斜排水印（raw 重复）
            (11, 12, "c3", "姓名", "水印"),          # 同 raw 的第二次
            (12, 13, "c4", "姓名", "丙"),            # 零宽字符框 → 无线条
            (13, 14, "c5", "姓名", "丁"),            # 页外框 → 被裁空
        ], stats={})
        with patch.object(R, "pdfium", _fake_pdfium(doc)), \
                patch.object(R.D, "desensitize", return_value=res):
            out_res, pages = R.plan("x.pdf", {"mode": "redact"}, scale=2.0)
        self.assertIs(out_res, res)
        self.assertEqual(len(pages), 2)
        self.assertTrue(pages[0]["rects"])
        self.assertEqual(pages[0]["notes"][0]["code"], "c1")
        # 页 2：水印 span 进了 wm，notes 标 method=watermark；第二个同 raw 不重复记 note
        self.assertTrue(pages[1].get("wm"))
        wm_notes = [n for n in pages[1]["notes"] if n.get("method") == "watermark"]
        self.assertEqual(len(wm_notes), 1)
        self.assertIsInstance(pages[1]["wm"][0]["fallback"], list)
        self.assertIn("boxes", pages[1]["wm"][0])
        self.assertTrue(doc.closed)

    def test_plan_empty_and_watermark_error(self):
        doc = _FakeDoc([_FakePage("   ")])
        with patch.object(R, "pdfium", _fake_pdfium(doc)):
            with self.assertRaises(R.NoTextLayer):
                R.plan("x.pdf")
        class _Img:
            type = 3
        doc2 = _FakeDoc([_FakePage("水印页", objs=[_Img()]) for _ in range(3)])
        with patch.object(R, "pdfium", _fake_pdfium(doc2)):
            with self.assertRaises(R.NoTextLayer):
                R.plan("x.pdf")


class RedactWatermarkEraseTests(unittest.TestCase):
    def test_erase_branches(self):
        from PIL import Image
        import numpy as np
        # 1) 全黑图 → hi <= LO+8 直接回退
        black = Image.new("RGB", (30, 30), (0, 0, 0))
        entries = [{"boxes": [(5, 5, 15, 15)]}]
        img, failed, removed = R._erase_watermark_layer(black, entries)
        self.assertEqual(removed, 0)
        self.assertEqual(len(failed), 1)
        # 2) 白底 + 浅灰块 → 擦净
        arr = np.full((40, 60, 3), 255, dtype=np.uint8)
        arr[10:30, 10:30] = 200
        img2 = Image.fromarray(arr, mode="RGB")
        img_out, failed2, removed2 = R._erase_watermark_layer(
            img2, [{"boxes": [(5, 5, 35, 35)]}])
        self.assertEqual(failed2, [])
        self.assertGreater(removed2, 60)
        # 3) 小块（像素不足）→ failed
        img3 = Image.fromarray(arr.copy(), mode="RGB")
        _i, failed3, removed3 = R._erase_watermark_layer(img3, [{"boxes": [(10, 10, 12, 12)]}])
        self.assertEqual(removed3, 0)
        self.assertEqual(len(failed3), 1)
        # 4) 框内有彩色 stubborn 像素 → 复核不过 → failed
        arr4 = np.full((40, 60, 3), 255, dtype=np.uint8)
        arr4[10:30, 10:30] = 200
        arr4[12:18, 12:18] = (200, 100, 100)     # 非中性灰 → target 不含；gray=133 → stubborn
        img4 = Image.fromarray(arr4, mode="RGB")
        _i4, failed4, removed4 = R._erase_watermark_layer(
            img4, [{"boxes": [(5, 5, 35, 35)]}])
        self.assertEqual(len(failed4), 1)
        self.assertEqual(removed4, 0)
        # 5) 含深色正文（保护 near_dark），其余浅灰可擦 → 成功
        arr5 = np.full((40, 60, 3), 255, dtype=np.uint8)
        arr5[10:30, 10:30] = 200
        arr5[15:18, 15:40] = 5                   # 深色正文
        img5 = Image.fromarray(arr5, mode="RGB")
        _i5, failed5, removed5 = R._erase_watermark_layer(
            img5, [{"boxes": [(5, 5, 35, 35)]}])
        self.assertEqual(failed5, [])
        self.assertGreater(removed5, 0)
        # 6) 无可擦目标（整块都是深色/过暗）→ target.any() False
        arr6 = np.full((40, 60, 3), 255, dtype=np.uint8)
        arr6[10:30, 10:30] = 20
        img6 = Image.fromarray(arr6, mode="RGB")
        _i6, failed6, removed6 = R._erase_watermark_layer(
            img6, [{"boxes": [(5, 5, 35, 35)]}])
        self.assertEqual(removed6, 0)
        # 7) 无 dark 像素分支：纯浅灰图（无深色），bg 靠 percentile；hi<=...可能直接回退或未命中
        arr7 = np.full((40, 60, 3), 255, dtype=np.uint8)
        arr7[10:30, 10:30] = 200
        img7 = Image.fromarray(arr7, mode="RGB")
        # 一条 entry 的 boxes 为空 → cnt 0 → failed
        _i7, failed7, removed7 = R._erase_watermark_layer(img7, [{"boxes": []}])
        self.assertEqual(len(failed7), 1)
        self.assertEqual(removed7, 0)


class RedactVerifyNoteTests(unittest.TestCase):
    def _doc_with_chars(self, counts):
        return _FakeDoc([_FakePage("x" * n) for n in counts])

    def test_verify_variants(self):
        # box 且仍有字
        doc = self._doc_with_chars([2])
        with patch.object(R, "pdfium", _fake_pdfium(doc)):
            ok, msg = R.verify("o.pdf", style="box")
        self.assertFalse(ok)
        self.assertIn("红框核验版", msg)
        self.assertIn("2", msg)
        # box 且 0 字
        doc0 = self._doc_with_chars([0])
        with patch.object(R, "pdfium", _fake_pdfium(doc0)):
            ok, msg = R.verify("o.pdf", style="box")
        self.assertFalse(ok)
        self.assertIn("红框核验版", msg)
        # 页数不一致
        doc = self._doc_with_chars([0])
        with patch.object(R, "pdfium", _fake_pdfium(doc)):
            ok, msg = R.verify("o.pdf", expect_pages=2)
            self.assertFalse(ok)
            self.assertIn("页数不一致", msg)
            # 块数落全校验
            ok, msg = R.verify("o.pdf", expect_pages=1, planned_rects=3, drawn_rects=2)
            self.assertFalse(ok)
            self.assertIn("遮挡块未落全", msg)
            # 水印擦除未全部完成
            ok, msg = R.verify("o.pdf", expect_pages=1, planned_wm=2, wm_handled=1)
            self.assertFalse(ok)
            self.assertIn("水印擦除未全部完成", msg)
            # 水印回退块未落全
            ok, msg = R.verify("o.pdf", expect_pages=1, wm_fallback=2, wm_fallback_rects=1)
            self.assertFalse(ok)
            self.assertIn("水印回退块未落全", msg)
            # 四项全过 → 通过
            ok, msg = R.verify("o.pdf", expect_pages=1, planned_rects=2, drawn_rects=2,
                               planned_wm=1, wm_handled=1, wm_fallback=1, wm_fallback_rects=1)
            self.assertTrue(ok)
            self.assertIn("文字层已清空", msg)
        # 仍有字 → 不安全
        doc = self._doc_with_chars([3])
        with patch.object(R, "pdfium", _fake_pdfium(doc)):
            ok, msg = R.verify("o.pdf")
        self.assertFalse(ok)
        self.assertIn("仍可提取 3 个字符", msg)

    def test_unique_path(self):
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "a.pdf")
            self.assertEqual(R._unique_path(p), p)
            open(p, "wb").close()
            self.assertEqual(R._unique_path(p), os.path.join(td, "a(2).pdf"))
            open(os.path.join(td, "a(2).pdf"), "wb").close()
            self.assertEqual(R._unique_path(p), os.path.join(td, "a(3).pdf"))

    def test_build_note_variants(self):
        res = SimpleNamespace(spans=[(0, 1, "c", "姓名", "甲")], stats={"姓名": 2, "地址": 1})
        pages = [{"index": 0, "rects": [(0, 0, 1, 1)],
                  "notes": [{"label": "姓名", "code": "c1", "raw": "甲|乙"},
                            {"label": "姓名", "code": "c1", "raw": "甲|乙"},
                            {"label": "姓名", "code": "", "raw": "丙",
                             "method": "watermark"}],
                  "wm": [{"boxes": []}]}]
        note = R.build_note("a.pdf", "b.pdf", res, pages, True, "通过啦",
                            stats={"wm_erased": 1, "wm_fallback": 0})
        self.assertIn("水印处理", note)
        self.assertIn("擦净 1 处 / 回退黑块 0 处", note)
        self.assertIn("水印擦除）", note)
        self.assertIn("甲\\|乙", note)
        self.assertIn("✅ **通过**", note)
        self.assertIn("| 姓名 | 2 |", note)
        # 水印但 stats 无 wm_erased；未通过；res.stats 空
        res2 = SimpleNamespace(spans=[], stats={})
        pages2 = [{"index": 0, "rects": [], "notes": [], "wm": [{"boxes": []}]}]
        note2 = R.build_note("a.pdf", "b.pdf", res2, pages2, False, "没过", stats={})
        self.assertIn("水印擦除 | 1 处", note2)
        self.assertIn("未通过", note2)
        self.assertIn("本文未命中任何规则", note2)
        self.assertIn("标「水印擦除」的斜排浅灰水印", note2)


class _FakeBmp:
    def __init__(self, img, fail_close=False):
        self.img = img
        self.fail_close = fail_close
        self.closed = False

    def to_pil(self):
        return self.img

    def close(self):
        self.closed = True
        if self.fail_close:
            raise RuntimeError("bmp close boom")


class _FakeImage:
    """假 PIL 位图：记录 save/close，可配置 close 抛错。"""

    def __init__(self, size=(20, 10), fail_close=False):
        self.size = size
        self.fail_close = fail_close
        self.closed = False
        self.saved = []
        self.rects = []

    def convert(self, mode):
        return self

    def close(self):
        self.closed = True
        if self.fail_close:
            raise RuntimeError("img close boom")

    def save(self, path, fmt, **kw):
        self.saved.append((path, fmt, kw))
        with open(path, "wb") as fh:
            fh.write(b"%PDF-fake")

    # ImageDraw.Draw 用的最小接口
    def _record(self, box, **kw):
        self.rects.append((tuple(box), dict(kw)))

    def rectangle(self, box, **kw):
        self._record(box, **kw)


class _FakeDraw:
    def __init__(self, img):
        self.img = img

    def rectangle(self, box, **kw):
        self.img.rectangle(box, **kw)


class _FakeOutDoc:
    def __init__(self, fail_close=False, fail_save=False):
        self.imported = []
        self.saved = []
        self.closed = False
        self.fail_close = fail_close
        self.fail_save = fail_save

    def import_pages(self, part):
        self.imported.append(part)

    def save(self, path):
        if self.fail_save:
            raise OSError("save boom")
        self.saved.append(path)
        with open(path, "wb") as fh:
            fh.write(b"%PDF-out")

    def close(self):
        self.closed = True
        if self.fail_close:
            raise RuntimeError("out close boom")


class _FakePart:
    def __init__(self):
        self.closed = False

    def close(self):
        self.closed = True


class RedactRenderTests(unittest.TestCase):
    def test_render_full_paths(self):
        # 构造：1 页，普通 rect + 裁边 rect + 水印 entry（擦除成功 + 回退块）
        td = tempfile.mkdtemp(prefix="redact_render_")
        src = os.path.join(td, "src.pdf")
        open(src, "wb").close()
        out_pdf = os.path.join(td, "sub", "out.pdf")
        img = _FakeImage(size=(20, 10), fail_close=True)
        bmp = _FakeBmp(img, fail_close=True)

        class _Page:
            def render(self, scale):
                return bmp

        class _SrcDoc:
            closed = False

            def __len__(self):
                return 1

            def __getitem__(self, i):
                return _Page()

            def close(self):
                self.closed = True

        src_doc = _SrcDoc()
        out_doc = _FakeOutDoc(fail_close=True)
        parts = []

        class PdfDocument:
            def __new__(cls, path):
                if path == src:
                    return src_doc
                part = _FakePart()
                parts.append((path, part))
                return part

            @staticmethod
            def new():
                return out_doc

        fake = SimpleNamespace(PdfDocument=PdfDocument)
        plan_pages = [{
            "index": 0,
            "rects": [(1, 1, 5, 5), (-10, -10, 0, 0), (2, 2, 2, 8), (0, 0, 100, 100)],
            "notes": [],
            "wm": [{"boxes": [(1, 1, 4, 4)], "fallback": [(0, 0, 0.2, 0.2),
                                                          (5, 5, 10, 10)]}],
        }]
        stats = {}
        erased = {"failed": [{"boxes": [(1, 1, 4, 4)], "fallback": [(0, 0, 5, 5)]}]}
        with patch.object(R, "pdfium", fake), \
                patch.object(R, "_drawer", _FakeDraw), \
                patch.object(R, "_erase_watermark_layer",
                             return_value=(img, erased["failed"], 5)):
            R.render(src, plan_pages, out_pdf, scale=2.0, style="black", stats=stats)
        self.assertTrue(src_doc.closed)
        self.assertTrue(out_doc.closed)
        self.assertTrue(parts[0][1].closed)
        self.assertTrue(os.path.isfile(out_pdf))
        # 统计：1 个水印 entry 失败 → wm_erased 0, wm_fallback 1, wm_fallback_rects 1
        self.assertEqual(stats["wm_erased"], 0)
        self.assertEqual(stats["wm_fallback"], 1)
        self.assertEqual(stats["wm_fallback_rects"], 1)
        self.assertEqual(stats["drawn"], 2)      # 2 个有效普通块（裁边不计）
        self.assertEqual(stats["clipped"], 2)
        self.assertGreater(stats["wm_removed_px"], 0)
        # box 风格 + 水印框
        part_again = []
        out_doc2 = _FakeOutDoc()

        class PdfDocument2:
            def __new__(cls, path):
                if path == src:
                    return _SrcDoc()
                part = _FakePart()
                part_again.append(part)
                return part

            @staticmethod
            def new():
                return out_doc2

        stats2 = {}
        plan2 = [{"index": 0,
                  "rects": [(1, 1, 5, 5)],
                  "notes": [],
                  "wm": [{"boxes": [(1, 1, 4, 4)],
                          "fallback": [(2, 2, 6, 6)]}]}]
        with patch.object(R, "pdfium", SimpleNamespace(PdfDocument=PdfDocument2)), \
                patch.object(R, "_drawer", _FakeDraw), \
                patch.object(R, "_erase_watermark_layer",
                             side_effect=AssertionError("box 模式不应擦水印")):
            R.render(src, plan2, out_pdf, scale=2.0, style="box", stats=stats2)
        self.assertTrue(stats2["drawn"] == 2)     # 普通块 + 水印 fallback 框
        self.assertEqual(stats2["wm_erased"], 0)
        self.assertEqual(stats2["wm_fallback_rects"], 0)
        # 空 pages → ValueError
        with patch.object(R, "pdfium", SimpleNamespace(PdfDocument=lambda p: _SrcDoc())):
            with self.assertRaises(ValueError):
                R.render(src, [], out_pdf)

    def test_render_bmp_and_img_close_failures_are_swallowed(self):
        td = tempfile.mkdtemp(prefix="redact_render_")
        src = os.path.join(td, "src.pdf")
        open(src, "wb").close()
        out_pdf = os.path.join(td, "out.pdf")
        img = _FakeImage(fail_close=True)
        bmp = _FakeBmp(img, fail_close=True)

        class _Page:
            def render(self, scale):
                return bmp

        class _SrcDoc:
            def __len__(self):
                return 1

            def __getitem__(self, i):
                return _Page()

            def close(self):
                pass

        out_doc = _FakeOutDoc()

        class PdfDocument:
            def __new__(cls, path):
                if path == src:
                    return _SrcDoc()
                return _FakePart()

            @staticmethod
            def new():
                return out_doc

        pages = [{"index": 0, "rects": [], "notes": []}]
        with patch.object(R, "pdfium", SimpleNamespace(PdfDocument=PdfDocument)), \
                patch.object(R, "_drawer", _FakeDraw):
            R.render(src, pages, out_pdf)
        self.assertTrue(img.closed)
        self.assertTrue(out_pdf and os.path.isfile(out_pdf))


class RedactEntryTests(unittest.TestCase):
    def test_redact_pdf_orchestration(self):
        with tempfile.TemporaryDirectory() as td:
            src = os.path.join(td, "卷.pdf")
            open(src, "wb").close()
            fake_res = SimpleNamespace(spans=[(0, 1, "c", "姓名", "甲")], stats={})
            plan_pages = [{"index": 0, "rects": [(0, 0, 1, 1)],
                           "notes": [{"label": "姓名", "code": "c", "raw": "甲"}]}]

            def fake_render(src_, pages_, out_pdf_, scale=2.0, style="black", stats=None):
                if stats is not None:
                    stats.update({"drawn": 1, "clipped": 0, "pages": 1})
                return out_pdf_

            seen_verify = {}

            def fake_verify(out_pdf, **kw):
                seen_verify.update(kw)
                return True, "通过"

            with patch.object(R, "plan", return_value=(fake_res, plan_pages)), \
                    patch.object(R, "render", side_effect=fake_render), \
                    patch.object(R, "verify", side_effect=fake_verify), \
                    patch("mineru_core.output_dir_for", return_value=td):
                out = R.redact_pdf(src, opts={"mode": "redact"})
            self.assertTrue(out["safe"])
            self.assertTrue(out["pdf"].endswith("_打码.pdf"))
            self.assertTrue(os.path.isfile(out["note"]))
            self.assertTrue(out["note"].endswith("_说明.md"))
            self.assertEqual(seen_verify["wm_handled"], 0)
            # 再跑一次 → 同名加序号（先占住 _标注.pdf）
            open(os.path.join(td, "卷_标注.pdf"), "wb").close()
            with patch.object(R, "plan", return_value=(fake_res, plan_pages)), \
                    patch.object(R, "render", side_effect=fake_render), \
                    patch.object(R, "verify", side_effect=fake_verify), \
                    patch("mineru_core.output_dir_for", return_value=td):
                out2 = R.redact_pdf(src, style="box", note_path=os.path.join(td, "n.md"))
            self.assertTrue(out2["pdf"].endswith("_标注(2).pdf"))
            self.assertEqual(out2["note"], os.path.join(td, "n.md"))
            # output_dir_for 抛错 → 用 _OUT_DIR 兜底
            fallback_dir = os.path.join(td, "fallback")
            with patch.object(R, "plan", return_value=(fake_res, plan_pages)), \
                    patch.object(R, "render", side_effect=fake_render), \
                    patch.object(R, "verify", side_effect=fake_verify), \
                    patch("mineru_core.output_dir_for", side_effect=RuntimeError("boom")), \
                    patch.object(R, "_OUT_DIR", fallback_dir):
                out3 = R.redact_pdf(src)
            self.assertTrue(out3["pdf"].startswith(fallback_dir))
            self.assertTrue(os.path.isdir(fallback_dir))
            # 水印路径：wm_handled 取 erased+fallback
            def fake_render_wm(src_, pages_, out_pdf_, scale=2.0, style="black", stats=None):
                stats.update({"drawn": 0, "wm_erased": 1, "wm_fallback": 1,
                              "wm_fallback_rects": 1})
                return out_pdf_

            seen_verify2 = {}

            def fake_verify2(out_pdf, **kw):
                seen_verify2.update(kw)
                return True, "ok"

            pages_wm = [{"index": 0, "rects": [], "notes": [],
                         "wm": [{"boxes": [], "fallback": []}]}]
            with patch.object(R, "plan", return_value=(fake_res, pages_wm)), \
                    patch.object(R, "render", side_effect=fake_render_wm), \
                    patch.object(R, "verify", side_effect=fake_verify2), \
                    patch("mineru_core.output_dir_for", return_value=td):
                R.redact_pdf(src)
            self.assertEqual(seen_verify2["planned_wm"], 1)
            self.assertEqual(seen_verify2["wm_handled"], 2)
            self.assertEqual(seen_verify2["wm_fallback"], 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
