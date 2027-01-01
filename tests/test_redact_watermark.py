# -*- coding: utf-8 -*-
"""斜排水印打码：浅灰水印直接擦除（正文保持可读），擦不掉回退黑块。"""
from __future__ import annotations

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import numpy as np
import pypdfium2 as pdfium

import redact_pdf as R

TERM = "SECRETCODE123456789"
OPTS = {"mode": "manual", "manual": [{"term": TERM, "action": "mask"}]}


def _make_text_pdf(path, watermark_gray=0.70, watermark_lines=None,
                   body_uses_term=True):
    """最小文字层 PDF：5 行横排正文 + 斜排水印（Helvetica）。"""
    if watermark_lines is None:
        watermark_lines = [(60, 150), (300, 150), (60, 380), (300, 380)]
    body = ("Body text with %s here." % TERM if body_uses_term
            else "Body text without the secret word here.")
    content = ["BT /F1 14 Tf 0 g"]
    for y in (650, 580, 510, 440, 370):
        content.append("1 0 0 1 60 %d Tm (%s) Tj" % (y, body))
    content.append("ET")
    c, s = 0.8829, 0.4695
    for x, y in watermark_lines:
        content.append(
            "BT /F1 14 Tf %s g %s %s %s %s %d %d Tm (%s) Tj ET"
            % (watermark_gray, c, s, -s, c, x, y, TERM))
    stream = "\n".join(content).encode("latin-1")
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 600 800] "
        b"/Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>",
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n"
        + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offs = []
    for i, obj in enumerate(objs, 1):
        offs.append(len(out))
        out += ("%d 0 obj\n" % i).encode() + obj + b"\nendobj\n"
    xref = len(out)
    out += ("xref\n0 %d\n" % (len(objs) + 1)).encode()
    out += b"0000000000 65535 f \n"
    for off in offs:
        out += ("%010d 00000 n \n" % off).encode()
    out += ("trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n"
            % (len(objs) + 1, xref)).encode()
    with open(path, "wb") as fh:
        fh.write(out)


class RedactWatermarkTests(unittest.TestCase):
    def test_slanted_gray_watermark_is_erased_not_blacked(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "src.pdf")
            _make_text_pdf(src, watermark_gray=0.70)
            _res, pages = R.plan(src, OPTS, scale=2.0)
            page = pages[0]
            self.assertEqual(len(page.get("wm") or []), 4)
            # 正文 5 行照常出黑块，且没有横跨整页的水印巨块
            self.assertEqual(len(page["rects"]), 5)
            for rect in page["rects"]:
                self.assertLess(rect[2] - rect[0], 400)
                self.assertLess(rect[3] - rect[1], 60)
            out = os.path.join(tmp, "out.pdf")
            stats = {}
            R.render(src, pages, out, scale=2.0, stats=stats)
            self.assertEqual(stats["wm_erased"], 4)
            self.assertEqual(stats["wm_fallback"], 0)
            self.assertEqual(stats["drawn"], 5)
            self.assertGreater(stats["wm_removed_px"], 0)
            ok, msg = R.verify(out, expect_pages=1, planned_rects=5,
                               drawn_rects=stats["drawn"], planned_wm=4,
                               wm_handled=4)
            self.assertTrue(ok, msg)
            # 水印只出现在页面下半部（正文在 y<900px 区域），擦除后该区域应无灰字
            doc = pdfium.PdfDocument(out)
            try:
                img = doc[0].render(scale=2.0).to_pil().convert("RGB")
            finally:
                doc.close()
            arr = np.asarray(img)
            gray = arr[:, :, 0]
            self.assertGreater(int((gray[100:900] < 120).sum()), 1000)  # 正文还在
            self.assertEqual(int((gray[1050:1500] < 200).sum()), 0)     # 水印已擦净

    def test_dark_slanted_watermark_falls_back_to_black_blocks(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "src.pdf")
            _make_text_pdf(src, watermark_gray=0.0)
            _res, pages = R.plan(src, OPTS, scale=2.0)
            self.assertEqual(len(pages[0].get("wm") or []), 4)
            out = os.path.join(tmp, "out.pdf")
            stats = {}
            R.render(src, pages, out, scale=2.0, stats=stats)
            self.assertEqual(stats["wm_erased"], 0)
            self.assertEqual(stats["wm_fallback"], 4)
            self.assertEqual(stats["drawn"], 5)
            self.assertGreater(stats["wm_fallback_rects"], 0)
            ok, msg = R.verify(out, expect_pages=1, planned_rects=5,
                               drawn_rects=5, planned_wm=4, wm_handled=4)
            self.assertTrue(ok, msg)

    def test_single_slanted_hit_is_not_treated_as_watermark(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "src.pdf")
            _make_text_pdf(src, watermark_gray=0.70,
                           watermark_lines=[(60, 150)], body_uses_term=False)
            _res, pages = R.plan(src, OPTS, scale=2.0)
            # 只出现一次的斜排文字不享受「水印擦除」，仍按普通命中处理
            self.assertEqual(len(pages[0].get("wm") or []), 0)
            self.assertGreaterEqual(len(pages[0]["rects"]), 1)


    def test_watermark_gray_in_former_gap_is_erased_cleanly_or_falls_back(self):
        """第二轮审查 P1-2：灰阶 [115,120) 的斜排水印曾被当「已擦除」但字芯还在。"""
        for gray in (0.48, 0.46, 0.45):
            with self.subTest(gray=gray), tempfile.TemporaryDirectory() as tmp:
                src = os.path.join(tmp, "src.pdf")
                _make_text_pdf(src, watermark_gray=gray)
                _res, pages = R.plan(src, OPTS, scale=2.0)
                self.assertEqual(len(pages[0].get("wm") or []), 4)
                out = os.path.join(tmp, "out.pdf")
                stats = {}
                R.render(src, pages, out, scale=2.0, stats=stats)
                self.assertEqual(stats.get("wm_erased"), 4, stats)
                self.assertEqual(stats.get("wm_fallback"), 0, stats)
                ok, msg = R.verify(
                    out, expect_pages=1, planned_rects=5, drawn_rects=stats["drawn"],
                    planned_wm=4,
                    wm_handled=stats.get("wm_erased", 0) + stats.get("wm_fallback", 0),
                    wm_fallback=stats.get("wm_fallback"),
                    wm_fallback_rects=stats.get("wm_fallback_rects"))
                self.assertTrue(ok, msg)
                doc = pdfium.PdfDocument(out)
                try:
                    img = doc[0].render(scale=2.0).to_pil().convert("RGB")
                finally:
                    doc.close()
                arr = np.asarray(img)
                gray_img = arr[:, :, 0]
                # 水印区（图像下半部）擦完必须干净：不许还留灰色字芯
                self.assertEqual(int((gray_img[1050:1500] < 200).sum()), 0)

        # 再暗一点（0.44 → 112 灰）擦不动，必须原样回退黑块，不能假称已擦除
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "src.pdf")
            _make_text_pdf(src, watermark_gray=0.44)
            _res, pages = R.plan(src, OPTS, scale=2.0)
            out = os.path.join(tmp, "out.pdf")
            stats = {}
            R.render(src, pages, out, scale=2.0, stats=stats)
            self.assertEqual(stats.get("wm_erased"), 0, stats)
            self.assertEqual(stats.get("wm_fallback"), 4, stats)
            self.assertGreater(stats.get("wm_fallback_rects", 0), 0)

    def test_verify_fails_when_watermark_fallback_blocks_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "blank.pdf")
            _make_text_pdf(path, watermark_gray=0.70, watermark_lines=[(60, 150)],
                           body_uses_term=False)
            ok, msg = R.verify(path, wm_fallback=2, wm_fallback_rects=1)
            self.assertFalse(ok)
            self.assertIn("水印回退块", msg)


if __name__ == "__main__":
    unittest.main(verbosity=2)
