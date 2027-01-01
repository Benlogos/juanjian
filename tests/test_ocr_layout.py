# -*- coding: utf-8 -*-
"""OCR 坐标层合成回归。"""
import hashlib
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from ocr_layout import (LayoutDocument, bbox_to_pixels, find_parse_json,
                        normalize_text)
from ocr_reader import ReadableDocument

SAMPLE_MD = (
    "<!-- page 1 of 1 -->\n"
    "第一段正文张三。\n"
    "\n"
    "| 姓名 | 金额 |\n| --- | --- |\n| 张三 | 100元 |\n"
    "\n"
    "<table><tr><td>备注</td></tr><tr><td>李四</td></tr></table>\n"
    "\n"
    "无关文字段落。\n"
)


def sample_layout():
    return {
        "metadata": {"file_suffix": "pdf"},
        "extensions": {
            "mineru": {"tier": "standard"},
            "docvortex_layout": {"version": 1, "pages": [
                {"page_idx": 0, "width_pt": 595, "height_pt": 842}]},
        },
        "is_full_document": True,
        "pages": [{"page_idx": 0, "blocks": [
            {"type": "text", "bbox": [0.1, 0.1, 0.9, 0.2],
             "content": [{"type": "text", "content": "第一段正文张三。"}]},
            {"type": "table", "bbox": [0.1, 0.3, 0.9, 0.55],
             "content": [{"type": "table_body", "content":
                          "<table><tr><td>姓名</td><td>金额</td></tr>"
                          "<tr><td>张三</td><td>100元</td></tr></table>"}]},
            {"type": "table", "bbox": [0.1, 0.6, 0.9, 0.7],
             "content": [{"type": "table_body", "content":
                          "<table><tr><td>备注</td></tr><tr><td>李四</td></tr></table>"}]},
            {"type": "image", "bbox": [0.1, 0.8, 0.3, 0.9],
             "content": [{"type": "image_body", "content": ""}]},
        ]}],
    }


class OcrLayoutTests(unittest.TestCase):
    def test_normalize_unifies_markdown_pipe_and_html_table(self):
        self.assertEqual(normalize_text("<table><tr><td>张三</td><td>100元</td></tr></table>"), "张三100元")
        self.assertEqual(normalize_text("| 张三 | 100元 |"), "张三100元")
        self.assertEqual(normalize_text("## 标题 **加粗**"), "标题加粗")

    def test_bbox_to_pixels_and_clamp(self):
        self.assertEqual(bbox_to_pixels((0.1, 0.1, 0.9, 0.2), 100, 200), (10, 20, 90, 40))
        self.assertEqual(bbox_to_pixels((-0.1, 0.0, 1.2, 1.0), 100, 100), (0, 0, 100, 100))
        self.assertEqual(bbox_to_pixels((0.1, 0.1, 0.2, 0.2), 100, 100, pad=3), (7, 7, 23, 23))

    def test_align_paragraph_pipe_rows_and_html_table(self):
        doc = ReadableDocument(SAMPLE_MD)
        layout = LayoutDocument.from_dict(sample_layout())
        matches = layout.align(doc)
        self.assertEqual(matches["p0001-x0001"].bbox, (0.1, 0.1, 0.9, 0.2))
        self.assertEqual(matches["p0001-x0001"].score, 1.0)
        # 管道表两行落在同一表格块上
        self.assertEqual(matches["p0001-x0002"].bbox, (0.1, 0.3, 0.9, 0.55))
        self.assertEqual(matches["p0001-x0004"].bbox, (0.1, 0.3, 0.9, 0.55))
        # HTML 表格与第二个表格块完全一致
        self.assertEqual(matches["p0001-t01"].score, 1.0)
        self.assertEqual(matches["p0001-t01"].bbox, (0.1, 0.6, 0.9, 0.7))
        # 空行（---）与无关段落不硬配
        self.assertNotIn("p0001-x0003", matches)
        self.assertNotIn("p0001-x0005", matches)

    def test_skips_image_blocks_and_invalid_bbox(self):
        data = sample_layout()
        data["pages"][0]["blocks"].append(
            {"type": "text", "bbox": [0.5, 0.5, 0.4, 0.6],
             "content": [{"type": "text", "content": "无关文字段落。"}]})
        layout = LayoutDocument.from_dict(data)
        doc = ReadableDocument(SAMPLE_MD)
        matches = layout.align(doc)
        # bbox 无效（x1<x0）的块不参与匹配，段落应保持未命中
        self.assertNotIn("p0001-x0005", matches)

    def test_find_parse_json_prefers_full_and_latest(self):
        with tempfile.TemporaryDirectory() as tmp:
            pdf = os.path.join(tmp, "fake.pdf")
            payload = b"%PDF-1.4 fake"
            with open(pdf, "wb") as handle:
                handle.write(payload)
            sha = hashlib.sha256(payload).hexdigest()
            base = os.path.join(tmp, "home", "doclib", "parsed", sha[:2], sha, "standard")
            os.makedirs(base)
            for name, full in (("1-10_999.json", False), ("1-1_100.json", True), ("1-1_200.json", True)):
                with open(os.path.join(base, name), "w", encoding="utf-8") as handle:
                    json.dump({"is_full_document": full, "pages": []}, handle)
            found = find_parse_json(pdf, home_dir=os.path.join(tmp, "home"))
            self.assertEqual(os.path.basename(found), "1-1_200.json")
            self.assertIsNone(find_parse_json(os.path.join(tmp, "missing.pdf"),
                                              home_dir=os.path.join(tmp, "home")))

    def test_find_parse_json_ignores_partial_only_and_partial_aligns_nothing(self):
        """第二轮审查 P1-3：抽页解析（is_full_document=False）不能被当成整本结果。"""
        with tempfile.TemporaryDirectory() as tmp:
            pdf = os.path.join(tmp, "fake.pdf")
            payload = b"%PDF-1.4 partial"
            with open(pdf, "wb") as handle:
                handle.write(payload)
            sha = hashlib.sha256(payload).hexdigest()
            base = os.path.join(tmp, "home", "doclib", "parsed", sha[:2], sha, "standard")
            os.makedirs(base)
            partial_path = os.path.join(base, "2-3_100.json")
            with open(partial_path, "w", encoding="utf-8") as handle:
                json.dump({"is_full_document": False, "pages": []}, handle)
            self.assertIsNone(find_parse_json(pdf, home_dir=os.path.join(tmp, "home")))
            partial = LayoutDocument.from_dict({"is_full_document": False,
                                                "pages": sample_layout()["pages"]})
            self.assertFalse(partial.is_full_document)
            self.assertEqual(partial.align(ReadableDocument(SAMPLE_MD)), {})

if __name__ == "__main__":
    unittest.main(verbosity=2)
