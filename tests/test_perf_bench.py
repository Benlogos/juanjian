# -*- coding: utf-8 -*-
"""性能基准工具（tools/perf_bench.py）：合成数据 / 合成 PDF / 统计 / 对比 / 小规模可跑。"""
from __future__ import annotations

import contextlib
import io
import json
import os
import random
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from tools import perf_bench as pb


class PerfBenchTests(unittest.TestCase):
    def test_synth_pii_valid_and_deterministic(self):
        import desens_rules as rules

        for i in range(1, 12):
            self.assertTrue(rules.check_idcard(pb._pii_id(i)))
            self.assertTrue(rules.check_uscc(pb._pii_uscc(i)))
        self.assertEqual(pb._pii_id(7), pb._pii_id(7))
        self.assertEqual(len(pb._pii_card(5)), 16)
        self.assertTrue(pb._pii_card(5).isdigit())
        self.assertIn("@", pb._pii_email(5))
        self.assertTrue(pb._pii_case(5).endswith(chr(0x53F7)))
        self.assertTrue(pb._pii_phone(5).isdigit())
        self.assertEqual(len(pb._pii_phone(5)), 11)

    def test_make_case_markdown_deterministic_and_chunkable(self):
        import quickfind as qf

        md_a = pb.make_case_markdown(random.Random(11), pages=3, paras_per_page=2, doc_index=0)
        md_b = pb.make_case_markdown(random.Random(11), pages=3, paras_per_page=2, doc_index=0)
        self.assertEqual(md_a, md_b)
        self.assertEqual(qf.count_pages(md_a), 3)
        self.assertIn("<!-- page 1 of 3 -->", md_a)
        self.assertIn("<!-- page 3 of 3 -->", md_a)
        self.assertIn("原告：", md_a)
        self.assertIn("| 序号 |", md_a)
        chunks = qf.chunk_document(md_a, "docx")
        self.assertTrue(chunks)
        kinds = {c.kind for c in chunks}
        self.assertIn("table_row", kinds)

    def test_build_minimal_pdf_pages_readable(self):
        data = pb.build_minimal_pdf(["Page one text", "Page two text"])
        self.assertTrue(data.startswith(b"%PDF-1.4"))
        self.assertIn(b"/Count 2", data)
        self.assertTrue(data.rstrip().endswith(b"%%EOF"))
        try:
            import pypdfium2 as pdfium
        except ImportError:
            self.skipTest("未安装 pypdfium2")
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "sample.pdf")
            with open(path, "wb") as fh:
                fh.write(data)
            doc = pdfium.PdfDocument(path)
            try:
                self.assertEqual(len(doc), 2)
                text = doc[0].get_textpage().get_text_range()
                self.assertIn("Page one", text)
            finally:
                doc.close()

    def test_summarize_ms(self):
        stats = pb.summarize_ms([1.0, 2.0, 3.0, 4.0, 100.0])
        self.assertEqual(stats["count"], 5)
        self.assertEqual(stats["median_ms"], 3.0)
        self.assertEqual(stats["p95_ms"], 100.0)
        self.assertEqual(stats["min_ms"], 1.0)
        empty = pb.summarize_ms([])
        self.assertEqual(empty["count"], 0)
        self.assertEqual(empty["p95_ms"], 0.0)

    def test_compare_reports_direction_and_text(self):
        base = {"results": {
            "desens": {"chars_per_s": 100.0, "median_ms": 10.0, "docs": 2},
            "parse": {"skipped": True, "reason": "x"},
        }}
        cur = {"results": {
            "desens": {"chars_per_s": 120.0, "median_ms": 8.0, "docs": 2},
            "parse": {"skipped": True, "reason": "x"},
        }}
        rows = pb.compare_reports(base, cur)
        by = {r["metric"]: r for r in rows}
        self.assertTrue(by["desens.chars_per_s"]["improved"])
        self.assertTrue(by["desens.median_ms"]["improved"])
        self.assertEqual(by["desens.chars_per_s"]["delta_pct"], 20.0)
        text = pb.format_compare(rows)
        self.assertIn("desens.chars_per_s", text)
        self.assertEqual(pb.format_compare([]), "（没有可对比的指标）")

    def test_quickfind_and_desens_small_scale(self):
        scale = {
            "docs": 2, "pages": 2, "paras_per_page": 2, "queries_repeat": 1,
            "desens_pages": 3, "desens_paras": 2, "desens_repeat": 1,
        }
        q = pb.bench_quickfind(scale)
        self.assertGreater(q["index"]["chunks"], 0)
        self.assertGreater(q["index"]["chars"], 0)
        self.assertGreater(q["index"]["db_bytes"], 0)
        self.assertGreater(q["search"]["calls"], 0)
        self.assertGreater(q["search"]["avg_hits"], 0)
        self.assertGreater(q["search"]["qps"], 0)

        d = pb.bench_desens(scale)
        self.assertGreater(d["chars_per_s"], 0)
        self.assertGreaterEqual(d["entities_per_doc"], 1)
        self.assertGreaterEqual(d["hits_per_doc"], 1)
        self.assertEqual(d["leaks_per_doc"], 0)
        self.assertGreaterEqual(d["run_file_outputs"], 1)
        self.assertGreater(d["chars_per_doc"], 500)

    def test_format_text_handles_skipped_and_meta(self):
        report = {
            "meta": {"app_version": "vX", "git_commit": "abc", "scale": "quick",
                     "python": "3.11", "cpu_count": 4, "platform": "test"},
            "results": {
                "startup": {"skipped": True, "reason": "无 Qt"},
                "parse": {"skipped": True, "reason": "引擎未运行"},
                "memory": {"skipped": True, "reason": "失败"},
            },
            "total_ms": 12.3,
        }
        text = pb.format_text(report)
        self.assertIn("卷见性能基准", text)
        self.assertIn("无 Qt", text)
        self.assertIn("引擎未运行", text)

    def test_cli_quick_only_desens_json_and_compare(self):
        with tempfile.TemporaryDirectory() as tmp:
            saved = os.path.join(tmp, "perf.json")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = pb.main(["--quick", "--only", "desens", "--json", "--save", saved])
            self.assertEqual(rc, 0)
            with open(saved, encoding="utf-8") as fh:
                data = json.load(fh)
            self.assertEqual(data["meta"]["scale"], "quick")
            self.assertIn("desens", data["results"])
            self.assertEqual(json.loads(buf.getvalue())["meta"]["tool"], "perf_bench")

            buf2 = io.StringIO()
            with contextlib.redirect_stdout(buf2):
                rc2 = pb.main(["--quick", "--only", "desens", "--compare", saved])
            self.assertEqual(rc2, 0)
            self.assertIn("与基线对比", buf2.getvalue())

    def test_cli_invalid_only_returns_2(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            rc = pb.main(["--quick", "--only", "nope"])
        self.assertEqual(rc, 2)
        self.assertIn("未知基准项", err.getvalue())
        with self.assertRaises(ValueError):
            pb.run_all("unknown-scale")


if __name__ == "__main__":
    unittest.main()
