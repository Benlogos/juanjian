# -*- coding: utf-8 -*-
"""OCR 校阅核心（根 ocr_review.py）单元测试（覆盖率提升）：解析 / 异常规则 / 校阅记录 / 导出 / 原页渲染器。

全部合成文本；`pypdfium2` 用假模块注入，不碰真 PDF。
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import fsutil
import ocr_review as R
import secure_store

DOC = (
    "封面标题\n"
    "<!-- page 1 of 2 -->\n"
    "第一页第一行\n"
    "\n"
    "第一页第二行\n"
    "<!-- page 2 of 2 -->\n"
    "第二页唯一行\n"
)


class OcrDocumentTests(unittest.TestCase):
    def test_parse_pages_blocks_prefix_and_corrections(self):
        doc = R.OcrDocument(DOC)
        self.assertEqual(doc.prefix, "封面标题\n")
        self.assertEqual([p.number for p in doc.pages], [1, 2])
        self.assertEqual(doc.pages[0].marker, "<!-- page 1 of 2 -->")
        blocks = doc.pages[0].blocks
        self.assertEqual([b.block_id for b in blocks], ["p0001-b0000", "p0001-b0001"])
        self.assertEqual([b.line_index for b in blocks], [1, 3])
        self.assertEqual(doc.pages[1].blocks[0].text, "第二页唯一行")
        self.assertEqual(doc.page(2).number, 2)
        self.assertEqual(set(doc.block_map), {"p0001-b0000", "p0001-b0001", "p0002-b0000"})
        # 无修订 → 拼回原文
        self.assertEqual(doc.corrected_text({}), DOC)
        fixed = doc.corrected_text({"p0001-b0001": {"status": "corrected", "corrected": "改过"},
                                    "p0002-b0000": {"status": "accepted"}})
        self.assertIn("改过", fixed)
        self.assertNotIn("第一页第二行", fixed)
        self.assertIn("第二页唯一行", fixed)

    def test_parse_errors_and_empty_page_and_missing_page(self):
        with self.assertRaises(ValueError):
            R.OcrDocument("没有页标记的稿子")
        doc = R.OcrDocument("x<!-- page 1 of 1 -->\n\n   \n")
        blocks = doc.pages[0].blocks
        self.assertEqual(len(blocks), 1)
        self.assertEqual((blocks[0].block_id, blocks[0].text), ("p0001-b0000", ""))
        with self.assertRaises(StopIteration):
            doc.page(9)


class OcrAnomalyTests(unittest.TestCase):
    def test_rule_detection_and_sorting(self):
        raw = (
            "<!-- page 1 of 3 -->\n"
            "短\n"
            "<!-- page 2 of 3 -->\n"
            + ("甲" * 100) + "\n"
            + "<!-- page 3 of 3 -->\n"
            + ("乙" * 800) + "\n"
            + "含�字符\n"
            + "某勿有限公司\n"
            + "标点...和____\n"
            + ("长" * 501) + "\n"
            + "<table><tr></table>\n"
        )
        doc = R.OcrDocument(raw)
        items = R.OcrAnomalyDetector().detect(doc)
        rules_by_block = {it["block_id"]: it["rules"] for it in items}
        self.assertIn("page_low_text", rules_by_block["p0001-b0000"])
        page2_block = [b for b in rules_by_block if b.startswith("p0002")]
        self.assertEqual(page2_block, [])
        self.assertIn("page_dense", rules_by_block["p0003-b0000"])
        all_rules = {r for rules in rules_by_block.values() for r in rules}
        for expected in ("replacement_char", "damaged_org_suffix", "abnormal_punctuation",
                         "long_block", "html_structure"):
            self.assertIn(expected, all_rules)
        # 严重度取最高、规则去重、排序按 (page, block_id)
        keys = [(it["page"], it["block_id"]) for it in items]
        self.assertEqual(keys, sorted(keys))
        for it in items:
            self.assertEqual(len(it["rules"]), len(set(it["rules"])))
            self.assertEqual(len(it["reasons"]), len(it["rules"]))
        html_item = [it for it in items if "html_structure" in it["rules"]][0]
        self.assertEqual(html_item["severity"], "high")
        # 同一块触发多条规则：high 覆盖 medium，规则与原因各记一条
        single = R.OcrDocument("<!-- page 1 of 1 -->\n含�...\n")
        merged = R.OcrAnomalyDetector().detect(single)
        self.assertEqual(len(merged), 1)
        block_item = merged[0]
        self.assertIn("replacement_char", block_item["rules"])
        self.assertIn("abnormal_punctuation", block_item["rules"])
        self.assertIn("page_low_text", block_item["rules"])
        self.assertEqual(block_item["severity"], "high")
        self.assertEqual(len(block_item["rules"]), len(block_item["reasons"]))
        # 无页文档（直接构造空 pages）
        empty = R.OcrDocument("<!-- page 1 of 1 -->\nok\n")
        empty.pages = []
        self.assertEqual(R.OcrAnomalyDetector().detect(empty), [])


class OcrControllerTests(unittest.TestCase):
    def _doc(self):
        return R.OcrDocument(DOC)

    def test_decide_clear_and_record_events(self):
        with tempfile.TemporaryDirectory() as td:
            store = os.path.join(td, "ocr_store.json")
            ctl = R.OcrReviewController(self._doc(), store)
            self.assertTrue(ctl.events_path.endswith("events.jsonl"))
            d1 = ctl.decide("p0001-b0000", "corrected", "第一页第一行（改）", "备注")
            self.assertEqual(d1["status"], "corrected")
            self.assertEqual(d1["corrected"], "第一页第一行（改）")
            # 与原文相同 → 视为 accepted
            d2 = ctl.decide("p0001-b0001", "corrected", "第一页第二行")
            self.assertEqual(d2["status"], "accepted")
            self.assertEqual(d2["corrected"], "第一页第二行")
            d3 = ctl.decide("p0002-b0000", "illegible")
            self.assertEqual(d3["status"], "illegible")
            with self.assertRaises(ValueError):
                ctl.decide("p0001-b0000", "bogus")
            with self.assertRaises(KeyError):
                ctl.decide("nope", "accepted")
            # 重新载入同一份记录
            ctl2 = R.OcrReviewController(self._doc(), store)
            self.assertEqual(set(ctl2.decisions), {"p0001-b0000", "p0001-b0001", "p0002-b0000"})
            ctl.clear("p0002-b0000")
            self.assertNotIn("p0002-b0000", ctl.decisions)
            ctl2b = R.OcrReviewController(self._doc(), store)
            self.assertNotIn("p0002-b0000", ctl2b.decisions)
            # 事件日志已落盘
            self.assertTrue(os.path.isfile(ctl.events_path))
            text = secure_store.read_text(ctl.events_path)
            self.assertIn("block_decision", text)
            self.assertIn("block_decision_cleared", text)
            # 写事件失败不影响 decide
            with patch.object(secure_store, "append_text", side_effect=OSError("disk")):
                self.assertEqual(ctl.decide("p0001-b0000", "accepted")["status"], "accepted")

    def test_load_validation_errors(self):
        with tempfile.TemporaryDirectory() as td:
            store = os.path.join(td, "s.json")
            # 哈希不一致
            secure_store.write_text(store, json.dumps({
                "source_sha256": "other", "decisions": {}}))
            with self.assertRaises(ValueError) as cm:
                R.OcrReviewController(self._doc(), store)
            self.assertIn("哈希不一致", str(cm.exception))
            # 块已失效（原文字段不符）
            doc = self._doc()
            secure_store.write_text(store, json.dumps({
                "source_sha256": doc.sha256,
                "decisions": {"p0001-b0000": {"original": "不是原文", "status": "accepted"}}}))
            with self.assertRaises(ValueError) as cm2:
                R.OcrReviewController(doc, store)
            self.assertIn("块已失效", str(cm2.exception))
            # 块不存在
            secure_store.write_text(store, json.dumps({
                "source_sha256": doc.sha256,
                "decisions": {"p9999-b0000": {"original": "x", "status": "accepted"}}}))
            with self.assertRaises(ValueError):
                R.OcrReviewController(doc, store)
            # decisions 缺失 → 空
            secure_store.write_text(store, json.dumps({"source_sha256": doc.sha256}))
            ctl = R.OcrReviewController(doc, store)
            self.assertEqual(ctl.decisions, {})
            # 无 store_path：不读不写、无事件文件
            ctl0 = R.OcrReviewController(doc)
            self.assertEqual(ctl0.events_path, "")
            ctl0.save()
            ctl0.decide("p0001-b0000", "accepted")
            self.assertEqual(ctl0.decisions["p0001-b0000"]["status"], "accepted")

    def test_review_items_stats_and_export(self):
        raw = ("<!-- page 1 of 2 -->\n短\n<!-- page 2 of 2 -->\n"
               "正常的一行文本内容，足够二十个字以上就不再触发低文本量告警。\n")
        doc = R.OcrDocument(raw)
        with tempfile.TemporaryDirectory() as td:
            ctl = R.OcrReviewController(doc, os.path.join(td, "s.json"))
            self.assertGreaterEqual(len(ctl.anomalies), 1)
            # 人工新增一个非异常块
            ctl.decide("p0002-b0000", "accepted")
            ctl.decide("p0001-b0000", "corrected", "修正后的长句子")
            items = ctl.review_items()
            self.assertEqual(len(items), 2)
            # 已校阅的排后面，其余按 (page, block_id)
            self.assertEqual([it["status"] for it in items], ["corrected", "accepted"])
            manual = [it for it in items if it["block_id"] == "p0002-b0000"][0]
            self.assertEqual(manual["rules"], ["manual"])
            self.assertEqual(manual["status"], "accepted")
            st = ctl.stats()
            self.assertEqual(st["pages"], 2)
            self.assertEqual(st["decisions"], 2)
            self.assertEqual(st["accepted"], 1)
            self.assertEqual(st["corrected"], 1)
            self.assertEqual(st["illegible"], 0)
            self.assertGreater(st["mean_corrected_block_change_ratio"], 0)
            self.assertGreater(st["anomaly_review_coverage"], 0)
            # 无决策时统计默认值
            ctl_empty = R.OcrReviewController(R.OcrDocument("<!-- page 1 of 1 -->\n只有一行\n"))
            st0 = ctl_empty.stats()
            self.assertEqual(st0["decisions"], 0)
            self.assertEqual(st0["mean_corrected_block_change_ratio"], 0.0)
            # 导出
            outdir = os.path.join(td, "导出")
            res = ctl.export(outdir)
            self.assertTrue(os.path.isfile(res["main"]))
            self.assertTrue(os.path.isfile(res["record"]))
            self.assertTrue(os.path.isfile(res["report"]))
            with open(res["main"], encoding="utf-8") as fh:
                main_text = fh.read()
            self.assertIn("修正后的长句子", main_text)
            report = secure_store.read_json(res["report"])
            self.assertEqual(report["source_sha256"], doc.sha256)
            self.assertEqual(report["output_sha256"], R._sha(main_text))
            record = secure_store.read_json(res["record"])
            self.assertIn("p0001-b0000", record["decisions"])
            self.assertIn("exported", secure_store.read_text(ctl.events_path))


class _FakeImage:
    def __init__(self, fail=False, write_tmp=False):
        self.fail = fail
        self.write_tmp = write_tmp
        self.saved = None

    def save(self, path, fmt):
        self.saved = (path, fmt)
        if self.fail and not self.write_tmp:
            raise RuntimeError("save failed")
        with open(path, "wb") as fh:
            fh.write(b"half" if self.fail else b"pngbytes")
        if self.fail:
            raise RuntimeError("save failed")


class _FakePdfium:
    def __init__(self, image):
        self.image = image
        self.calls = []
        self.closed = False
        outer = self

        class PdfDocument:
            def __init__(self, pdf_path):
                outer.pdf_path = pdf_path

            def __getitem__(self, index):
                outer.calls.append(index)

                class _Page:
                    def render(self, scale=1.4):
                        class _Rendered:
                            def to_pil(self_inner):
                                return outer.image

                        return _Rendered()

                return _Page()

            def close(self):
                outer.closed = True

        self.PdfDocument = PdfDocument


class PdfPageRendererTests(unittest.TestCase):
    def test_cache_hit_and_render_and_close(self):
        with tempfile.TemporaryDirectory() as td:
            cache = os.path.join(td, "cache")
            pdf = os.path.join(td, "a.pdf")
            open(pdf, "wb").close()
            img = _FakeImage()
            fake_pdfium = _FakePdfium(img)
            r = R.PdfPageRenderer(pdf, cache)
            # 预置有效缓存 → 直接命中，不 import pypdfium2
            path = os.path.join(cache, "page_0001.png")
            with open(path, "wb") as fh:
                fh.write(b"png")
            self.assertEqual(r.render(1), path)
            self.assertIsNone(r.doc)
            # 缓存为空文件 → 渲染（注入假 pypdfium2）
            path2 = os.path.join(cache, "page_0002.png")
            with open(path2, "wb") as fh:
                pass
            fake_mod = types.ModuleType("pypdfium2")
            fake_mod.PdfDocument = fake_pdfium.PdfDocument
            with patch.dict(sys.modules, {"pypdfium2": fake_mod}):
                got = r.render(2, scale=2.0)
            self.assertEqual(got, path2)
            self.assertEqual(fake_pdfium.calls, [1])
            self.assertTrue(os.path.isfile(path2))
            self.assertTrue(os.path.getsize(path2) > 0)
            # 已缓存 → 再取不再渲染
            with patch.dict(sys.modules, {"pypdfium2": fake_mod}):
                self.assertEqual(r.render(2), path2)
            self.assertEqual(fake_pdfium.calls, [1])
            # 锁内二次检查命中（外层检查说没有、进了锁发现已有）
            real_isfile = os.path.isfile
            state = {"first": True}

            def flaky_isfile(p):
                if state["first"]:
                    state["first"] = False
                    return False
                return real_isfile(p)

            with patch.object(R.os.path, "isfile", side_effect=flaky_isfile):
                self.assertEqual(r.render(2), path2)
            # close 正常关闭
            r.close()
            self.assertTrue(fake_pdfium.closed)
            self.assertIsNone(r.doc)
            r.close()          # doc 已 None → 无操作
            # close 时 doc.close 抛错被吞
            class _BadDoc:
                def close(self):
                    raise RuntimeError("busy")

            r.doc = _BadDoc()
            r.close()
            self.assertIsNone(r.doc)

    def test_render_failure_cleans_tmp_and_clean_error_swallowed(self):
        with tempfile.TemporaryDirectory() as td:
            cache = os.path.join(td, "cache")
            pdf = os.path.join(td, "a.pdf")
            open(pdf, "wb").close()
            img = _FakeImage(fail=True, write_tmp=True)
            fake_pdfium = _FakePdfium(img)
            fake_mod = types.ModuleType("pypdfium2")
            fake_mod.PdfDocument = fake_pdfium.PdfDocument
            r = R.PdfPageRenderer(pdf, cache)
            with patch.dict(sys.modules, {"pypdfium2": fake_mod}), \
                    patch.object(fsutil, "unique_tmp_path",
                                 side_effect=lambda p: p + ".tmp"):
                with self.assertRaises(RuntimeError):
                    r.render(3)
            leftovers = [n for n in os.listdir(cache) if n.endswith(".tmp")]
            self.assertEqual(leftovers, [])
            # page_cache.clean 抛错被吞
            bad_pc = types.ModuleType("page_cache")
            bad_pc.DEFAULT_DAYS = 7

            def _boom(*a, **k):
                raise RuntimeError("x")

            bad_pc.clean = _boom
            with patch.dict(sys.modules, {"page_cache": bad_pc}):
                r2 = R.PdfPageRenderer(pdf, os.path.join(td, "cache2"))
            self.assertTrue(os.path.isdir(os.path.join(td, "cache2")))
            self.assertIsNotNone(r2)

    def test_render_failure_cleanup_oserror_is_swallowed(self):
        with tempfile.TemporaryDirectory() as td:
            cache = os.path.join(td, "cache")
            pdf = os.path.join(td, "a.pdf")
            open(pdf, "wb").close()
            img = _FakeImage(fail=True, write_tmp=True)
            fake_pdfium = _FakePdfium(img)
            fake_mod = types.ModuleType("pypdfium2")
            fake_mod.PdfDocument = fake_pdfium.PdfDocument
            r = R.PdfPageRenderer(pdf, cache)
            with patch.dict(sys.modules, {"pypdfium2": fake_mod}), \
                    patch.object(fsutil, "unique_tmp_path", side_effect=lambda p: p + ".tmp"), \
                    patch.object(R.os, "remove", side_effect=OSError("locked")):
                with self.assertRaises(RuntimeError):
                    r.render(4)


if __name__ == "__main__":
    unittest.main(verbosity=2)
