# -*- coding: utf-8 -*-
"""P1.4/P1.5 回归：HTML 表格结构校验、质量线索。"""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from ocr_reader import (ReadableDocument, ReadableReviewController, parse_tables,
                        quality_hints_for_page, summarize_quality_hints)


class TableStructureTests(unittest.TestCase):
    def test_nested_table_and_span_metadata_not_guessed(self):
        body = (
            "<!-- page 1 of 1 -->\n"
            "<table><tr><th colspan=\"2\">合并表头</th></tr>"
            "<tr><td rowspan=\"2\">甲</td><td>乙<table><tr><td>内层</td></tr></table></td></tr></table>\n"
            "尾段文字\n"
        )
        parsed = parse_tables(body)
        self.assertEqual(len(parsed), 1)
        table = parsed[0]
        self.assertTrue(table["damaged"] is False)
        self.assertTrue(table["complex"] is True)
        self.assertTrue(table["nested"] is True)
        self.assertEqual(table["rows"], 2)
        self.assertEqual(len(table["cells"]), 3)
        header, first, second = table["cells"]
        self.assertEqual(header["colspan"], 2)
        self.assertEqual(first["rowspan"], 2)
        self.assertIn("<table>", second["raw"])        # 嵌套整段留在外层单元格 raw 里
        for cell in table["cells"]:
            self.assertEqual(body[cell["start"]:cell["end"]], cell["raw"])

        doc = ReadableDocument(body)
        elements = doc.pages[1]
        table_el = next(e for e in elements if e["type"] == "table")
        self.assertTrue(table_el.get("complex"))
        self.assertTrue(table_el.get("nested"))
        self.assertFalse(table_el.get("damaged"))
        self.assertEqual(len(table_el["cells"]), 3)
        # 没有把合并格文字复制到被合并的空白列，也没有把内层表格拆成额外行
        self.assertTrue(all(c["table_id"] == table_el["id"] for c in table_el["cells"]))
        self.assertIn("尾段文字", [e["display"] for e in elements if e["type"] == "paragraph"])
        # 复杂结构给低优先级线索，挂到首个单元格上（不猜字）
        anomalies = {a["element_id"]: a for a in doc.anomalies()}
        first_cell = table_el["cells"][0]["id"]
        self.assertIn(first_cell, anomalies)
        self.assertIn("复杂表格结构", anomalies[first_cell]["reasons"][0])
        self.assertEqual(anomalies[first_cell]["severity"], "low")

    def test_damaged_unclosed_table_flagged_and_no_cell_table_kept_as_text(self):
        broken = "<!-- page 1 of 1 -->\n<table><tr><td>破损甲<td>破损乙\n"
        doc = ReadableDocument(broken)
        table = next(e for e in doc.pages[1] if e["type"] == "table")
        self.assertTrue(table.get("damaged"))
        self.assertEqual(len(table["cells"]), 2)
        self.assertEqual([c["display"] for c in table["cells"]], ["破损甲", "破损乙"])
        anomalies = {a["element_id"]: a for a in doc.anomalies()}
        first_cell = table["cells"][0]["id"]
        self.assertIn(first_cell, anomalies)
        self.assertEqual(anomalies[first_cell]["severity"], "high")
        self.assertIn("结构异常", anomalies[first_cell]["reasons"][0])
        # 完全解析不出单元格的“表”不能吞掉原文，交回段落保留
        no_cells = "<!-- page 1 of 1 -->\n<table>这里只有一段话\n"
        doc2 = ReadableDocument(no_cells)
        self.assertFalse(any(e["type"] == "table" for e in doc2.pages[1]))
        paras = [e["display"] for e in doc2.pages[1] if e["type"] == "paragraph"]
        self.assertTrue(any("这里只有一段话" in p for p in paras))

    def test_cell_edit_still_replaces_raw_in_nested_table(self):
        body = ("<!-- page 1 of 1 -->\n<table><tr><td>张三</td>"
                "<td>备注<table><tr><td>内层</td></tr></table></td></tr></table>\n")
        doc = ReadableDocument(body)
        table = next(e for e in doc.pages[1] if e["type"] == "table")
        cell = next(c for c in table["cells"] if c["display"] == "张三")
        with tempfile.TemporaryDirectory() as tmp:
            ctrl = ReadableReviewController(doc, os.path.join(tmp, "store.json"))
            ctrl.decide(cell["id"], "corrected", "李四")
            corrected = doc.corrected_text(ctrl.decisions)
        self.assertIn("<td>李四</td>", corrected)
        self.assertIn("<table><tr><td>内层</td></tr></table>", corrected)


class QualityHintTests(unittest.TestCase):
    def test_quality_hints_flags_and_summary(self):
        elements = [
            {"id": "ok", "display": "原告张三"},
            {"id": "low", "display": "李四"},
            {"id": "mm", "display": "王五"},
            {"id": "miss", "display": "赵六"},
        ]
        lines = [
            {"text": "原告张三", "score": 0.96},
            {"text": "李四", "score": 0.55},      # 低置信
            {"text": "王某", "score": 0.95},      # 高置信 + 与“王五”不一致
        ]
        hints = quality_hints_for_page(elements, lines)
        self.assertNotIn("ok", hints)
        self.assertIn("low_ocr_score", hints["low"]["flags"])
        self.assertEqual(hints["low"]["level"], "low")
        self.assertIn("dual_mismatch", hints["mm"]["flags"])
        self.assertEqual(hints["mm"]["level"], "high")
        self.assertIn("ocr_missing", hints["miss"]["flags"])
        sm = summarize_quality_hints(hints)
        self.assertEqual(sm["total"], 3)
        self.assertEqual((sm["high"], sm["low"]), (1, 2))
        self.assertEqual((sm["low_score"], sm["dual_mismatch"], sm["ocr_missing"]), (1, 1, 1))
        self.assertEqual(quality_hints_for_page(elements, []), {})


if __name__ == "__main__":
    unittest.main()
