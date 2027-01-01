# -*- coding: utf-8 -*-
"""卷宗速查引擎（quickfind.py，M1 索引检索 + M2 取稿定位渲染）合成回归测试。

只放合成稿，不含真实卷宗；可直接 `python -m unittest tests.test_quickfind`。
"""
import contextlib
import hashlib
import io
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import time
import unittest
from dataclasses import replace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import quickfind as qf
from ocr_layout import LayoutDocument

DOC1 = """<!-- page 1 of 3 -->
# 讯问笔录（卷一）

问：你那天几点到的茶楼？
答：下午两点左右，张某某在三楼包厢里等我。

<!-- page 2 of 3 -->
## 第二节

茶楼位于街口，二楼是厨房，三楼有雅间。

## 走廊

张某某于当日下午在三楼走廊徘徊，随后进入包厢。

<!-- page 3 of 3 -->
| 时间 | 金额 | 备注 |
| --- | --- | --- |
| 2026-01-02 | 680元 | 三楼包厢消费 |
| 2026-01-03 | 320元 | 茶叶一盒 |
"""

DOC2 = """<!-- page 1 of 2 -->
# 讯问笔录（卷二）

问：你当时手里拿着什么？

<!-- page 2 of 2 -->
答：一根木棍，从后门出去的。

登记银行卡号 6222021234567890123，开户行例甲支行。
"""

DOC3 = """<!-- page 1 of 1 -->
# 流水摘录

## 记录一
张三 680元 转账给茶楼。

## 记录二
张三当日消费 680 元，没有其他记录。
"""

DOC4 = """<!-- page 1 of 2 -->
# 补充说明

## 经过
第一段文字讲的是茶楼的情况，内容较长一些以便合并测试。

第二段文字继续说明包厢的位置和走廊的方向。

<!-- page 2 of 2 -->
第三段文字提到木棍的来源与去向，供核对使用。
"""

HTML_TABLE_MD = (
    "<!-- page 1 of 1 -->\n"
    "<table><tr><td>姓名</td><td>金额</td></tr>"
    "<tr><td>李四</td><td>200元</td></tr></table>\n"
)


class QuickFindTestBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="qf_test_")
        self.root = os.path.join(self.tmp, "案卷")
        self.drafts = os.path.join(self.tmp, "稿")
        os.makedirs(self.root)
        os.makedirs(self.drafts)
        self.db = os.path.join(self.root, "速查", "索引.sqlite")
        self.md = {}
        for name, text in (("doc1", DOC1), ("doc2", DOC2), ("doc3", DOC3), ("doc4", DOC4)):
            path = os.path.join(self.drafts, name + ".md")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(text)
            self.md[name] = path
        self.pdf = {}
        for i, name in enumerate(("卷一.pdf", "卷二.pdf", "流水.pdf", "补充.pdf"), 1):
            path = os.path.join(self.root, name)
            with open(path, "wb") as handle:
                handle.write(("%%PDF-1.4 fake volume %d\n" % i).encode("utf-8"))
            self.pdf[name] = path

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def build_all(self):
        """四卷入库：doc1~doc4 各自带原 PDF（记 sha，供过期检查）。"""
        out = {}
        for key, pdf_name, source in (("doc1", "卷一.pdf", "ocr"), ("doc2", "卷二.pdf", "ocr"),
                                      ("doc3", "流水.pdf", "parsed"), ("doc4", "补充.pdf", "ocr")):
            out[key] = qf.index_document(self.db, self.md[key], pdf_path=self.pdf[pdf_name],
                                         source=source)
        return out


class ChunkingTests(QuickFindTestBase):
    def test_doc1_structure(self):
        chunks = qf.chunk_document(DOC1, "d1")
        self.assertEqual([c.kind for c in chunks], ["qa", "para", "para", "table_row", "table_row"])
        self.assertEqual([c.page for c in chunks], [1, 2, 2, 3, 3])
        self.assertEqual([c.seq for c in chunks], [1, 2, 3, 4, 5])
        self.assertEqual(len({c.chunk_id for c in chunks}), 5)
        # 问答成对；章节路径与文书名
        qa = chunks[0]
        self.assertIn("问：你那天几点到的茶楼？", qa.text)
        self.assertIn("答：下午两点左右，张某某在三楼包厢里等我。", qa.text)
        self.assertEqual(qa.doc_title, "讯问笔录（卷一）")
        self.assertEqual(qa.section, "讯问笔录（卷一）")
        self.assertIn("第二节", chunks[1].section)
        self.assertIn("走廊", chunks[2].section)
        # 管表：表头写进每个行块
        row = chunks[3]
        self.assertEqual(row.text, "时间：2026-01-02；金额：680元；备注：三楼包厢消费")
        self.assertEqual(row.meta.get("table_kind"), "md")
        self.assertEqual(row.meta.get("row"), 1)
        self.assertIn("表格第1/2行", row.context)
        self.assertEqual(chunks[4].text, "时间：2026-01-03；金额：320元；备注：茶叶一盒")
        # 偏移都在原文范围内
        for c in chunks:
            self.assertTrue(0 <= c.char_start <= c.char_end <= len(DOC1), c.chunk_id)

    def test_cross_page_qa_and_guess_title(self):
        chunks = qf.chunk_document(DOC2, "d2")
        qa = chunks[0]
        self.assertEqual(qa.kind, "qa")
        self.assertEqual((qa.page, qa.page_end), (1, 2))
        self.assertIn("答：一根木棍，从后门出去的。", qa.text)
        self.assertEqual(qa.meta.get("answer_page"), 2)
        self.assertEqual(chunks[1].kind, "para")
        self.assertIn("6222021234567890123", chunks[1].text)
        self.assertEqual(qf.guess_title(DOC2), "讯问笔录（卷二）")
        self.assertEqual(qf.guess_title("正文开头没有标题。\n# 后到的标题"), "")
        self.assertEqual(qf.count_pages(DOC1), 3)
        self.assertEqual(qf.count_pages("没有页标记的稿"), 1)

    def test_html_table_rows(self):
        chunks = qf.chunk_document(HTML_TABLE_MD, "t1")
        self.assertEqual(len(chunks), 1)
        self.assertEqual(chunks[0].kind, "table_row")
        self.assertEqual(chunks[0].text, "姓名：李四；金额：200元")
        self.assertEqual(chunks[0].meta.get("table_kind"), "html")
        self.assertEqual(chunks[0].page, 1)

    def test_tokenizer_uni_bi(self):
        self.assertEqual(qf.index_tokens("卡号6222"), "卡 号 卡号 6 2 2 2 62 22 22")
        self.assertEqual(qf.query_tokens("三楼包厢"), ["三楼", "楼包", "包厢"])
        self.assertEqual(qf.query_tokens("棍"), ["棍"])
        self.assertEqual(qf.normalize_query(" ６８０元 "), "680元")


class IndexTests(QuickFindTestBase):
    def test_build_multi_doc_and_skip(self):
        stats = self.build_all()
        self.assertEqual(stats["doc1"]["chunks"], 5)
        self.assertEqual(stats["doc1"]["by_kind"], {"qa": 1, "para": 2, "table_row": 2})
        self.assertEqual(stats["doc2"]["chunks"], 2)
        self.assertEqual(stats["doc1"]["title"], "讯问笔录（卷一）")
        self.assertEqual(stats["doc2"]["pages"], 2)
        info = qf.index_info(self.db)
        self.assertEqual(info["meta"]["schema_version"], qf.SCHEMA_VERSION)
        self.assertEqual(info["meta"]["tokenizer"], "uni-bi-v2")
        self.assertEqual(len(info["docs"]), 4)
        self.assertEqual(info["chunks"], 11)
        self.assertEqual(info["fts_rows"], info["chunks"])
        self.assertEqual({d["title"] for d in info["docs"]},
                         {"讯问笔录（卷一）", "讯问笔录（卷二）", "流水摘录", "补充说明"})
        # 重复入库（不带 force）→ 跳过，计数不变
        again = qf.index_document(self.db, self.md["doc1"], pdf_path=self.pdf["卷一.pdf"])
        self.assertTrue(again["skipped"])
        self.assertEqual(qf.index_info(self.db)["chunks"], 11)
        # doc_id 缺省由 PDF 字节 sha 前 16 位得来
        self.assertEqual(stats["doc1"]["doc_id"], qf.sha256_file(self.pdf["卷一.pdf"])[:16])

    def test_rebuild_force_replaces_and_remove(self):
        built = qf.index_document(self.db, self.md["doc2"], pdf_path=self.pdf["卷二.pdf"])
        doc_id = built["doc_id"]
        con = qf.open_index(self.db)
        try:
            self.assertTrue(qf.search(con, "木棍").hits)
            self.assertFalse(qf.search(con, "铁棍").hits)
            # 同一卷重建：旧块与倒排必须消失，不能重复
            v2 = DOC2.replace("木棍", "铁棍")
            with open(self.md["doc2"], "w", encoding="utf-8") as handle:
                handle.write(v2)
            rebuilt = qf.index_document(self.db, self.md["doc2"], pdf_path=self.pdf["卷二.pdf"],
                                        doc_id=doc_id, force=True)
            self.assertTrue(rebuilt["replaced"])
            self.assertEqual(rebuilt["doc_id"], doc_id)
            self.assertFalse(qf.search(con, "木棍").hits)
            self.assertTrue(qf.search(con, "铁棍").hits)
            info = qf.index_info(self.db)
            self.assertEqual(info["chunks"], info["fts_rows"])
            self.assertEqual(info["chunks"], rebuilt["chunks"])
            self.assertEqual(len(info["docs"]), 1)
            # 删卷
            self.assertTrue(qf.remove_doc(con, doc_id))
            self.assertFalse(qf.search(con, "铁棍").hits)
            info = qf.index_info(self.db)
            self.assertEqual((info["chunks"], info["fts_rows"], len(info["docs"])), (0, 0, 0))
            self.assertFalse(qf.remove_doc(con, doc_id))
        finally:
            con.close()

    def test_schema_version_mismatch_raises(self):
        os.makedirs(os.path.dirname(self.db), exist_ok=True)
        con = sqlite3.connect(self.db)
        con.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT)")
        con.execute("INSERT INTO meta(key, value) VALUES ('schema_version', 'qf-0')")
        con.commit()
        con.close()
        with self.assertRaises(ValueError):
            qf.index_document(self.db, self.md["doc1"])

    def test_doc_status_ok_changed_missing(self):
        stats = self.build_all()
        con = qf.open_index(self.db)
        try:
            st = {d["doc_id"]: d for d in qf.doc_status(con, self.root)}
            self.assertEqual(len(st), 4)
            self.assertTrue(all(d["status"] == "ok" for d in st.values()), st)
            self.assertEqual(st[stats["doc1"]["doc_id"]]["pdf_path"], os.path.abspath(self.pdf["卷一.pdf"]))
            # 改 PDF 字节 → changed
            with open(self.pdf["卷一.pdf"], "ab") as handle:
                handle.write(b"tampered")
            # 删 PDF → missing
            os.remove(self.pdf["卷二.pdf"])
            st = {d["doc_id"]: d for d in qf.doc_status(con, self.root)}
            self.assertEqual(st[stats["doc1"]["doc_id"]]["status"], "changed")
            self.assertEqual(st[stats["doc2"]["doc_id"]]["status"], "missing")
            self.assertEqual(st[stats["doc3"]["doc_id"]]["status"], "ok")
            self.assertEqual(st[stats["doc4"]["doc_id"]]["status"], "ok")
        finally:
            con.close()


class SearchTests(QuickFindTestBase):
    def setUp(self):
        super().setUp()
        self.stats = self.build_all()
        self.con = qf.open_index(self.db)

    def tearDown(self):
        self.con.close()
        super().tearDown()

    def test_exact_substring_first(self):
        res = qf.search(self.con, "张三 680元")
        self.assertEqual(res.mode, "and")
        self.assertGreaterEqual(len(res.hits), 2)
        self.assertEqual(res.hits[0].chunk_id, self.stats["doc3"]["doc_id"] + "#00001")
        self.assertIn("转账给茶楼", res.hits[0].text)
        # 第二条是「张三当日消费 680 元」：全部二元组都在，但不是原样包含
        self.assertEqual(res.hits[1].chunk_id, self.stats["doc3"]["doc_id"] + "#00002")
        self.assertGreaterEqual(res.total, 2)
        self.assertEqual(res.hits[0].matched, "fts")

    def test_or_fallback(self):
        self.assertFalse(qf.search(self.con, "茶楼木棍", fallback_or=False).hits)
        res = qf.search(self.con, "茶楼木棍")
        self.assertEqual(res.mode, "or")
        self.assertTrue(res.hits)
        texts = [h.text for h in res.hits]
        self.assertTrue(any("木棍" in t for t in texts))
        self.assertTrue(any("茶楼" in t for t in texts))

    def test_card_number_mid_and_full(self):
        for q in ("12345678", "6222", "开户行例甲", "6222021234567890123"):
            res = qf.search(self.con, q)
            self.assertEqual(res.mode, "and", q)
            self.assertTrue(any("6222021234567890123" in h.text or "开户行例甲" in h.text for h in res.hits), q)

    def test_single_char_and_fullwidth_query(self):
        res = qf.search(self.con, "棍")
        self.assertTrue(res.hits)
        self.assertTrue(all("棍" in h.text for h in res.hits))
        self.assertEqual(res.mode, "and")
        # 全角数字经 NFKC 后能命中
        res = qf.search(self.con, "６８０")
        self.assertTrue(res.hits)
        self.assertTrue(all("680" in h.text for h in res.hits))

    def test_whitespace_normalized_exact(self):
        res = qf.search(self.con, " 三楼 包厢 ")
        self.assertTrue(res.hits)
        self.assertIn("三楼包厢", res.hits[0].text)
        self.assertEqual(res.query, "三楼 包厢")

    def test_high_frequency_deterministic(self):
        doc1 = self.stats["doc1"]["doc_id"]
        first = [h.chunk_id for h in qf.search(self.con, "时间").hits]
        second = [h.chunk_id for h in qf.search(self.con, "时间").hits]
        self.assertEqual(first, second)
        self.assertEqual(first, [doc1 + "#00004", doc1 + "#00005"])
        self.assertTrue(all("时间" in h.text for h in qf.search(self.con, "时间").hits))

    def test_filters_kinds_docs_pages(self):
        # 类型过滤
        res = qf.search(self.con, "答", kinds=["qa"])
        self.assertTrue(res.hits)
        self.assertTrue(all(h.kind == "qa" for h in res.hits))
        self.assertGreaterEqual(len(res.hits), 2)
        res = qf.search(self.con, "包厢", kinds=["table_row"])
        self.assertEqual([h.kind for h in res.hits], ["table_row"])
        # 卷过滤
        doc3 = self.stats["doc3"]["doc_id"]
        res = qf.search(self.con, "茶楼", doc_ids=[doc3])
        self.assertTrue(res.hits)
        self.assertTrue(all(h.doc_id == doc3 for h in res.hits))
        self.assertEqual(res.hits[0].doc_name, "流水摘录")
        self.assertEqual(res.hits[0].rel_path, "流水.pdf")
        # 页码范围（含跨页问答的区间重叠）
        res = qf.search(self.con, "包厢", page_min=3, page_max=3)
        self.assertTrue(res.hits)
        self.assertTrue(all(h.page_end >= 3 and h.page <= 3 for h in res.hits))
        res = qf.search(self.con, "包厢", page_min=1, page_max=1)
        self.assertTrue(res.hits)
        self.assertTrue(all(h.page == 1 for h in res.hits))  # 卷一第 1 页问答
        res = qf.search(self.con, "二楼", page_min=2, page_max=2)
        self.assertEqual(len(res.hits), 1)
        self.assertIn("二楼是厨房", res.hits[0].text)
        self.assertFalse(qf.search(self.con, "时间", page_min=1, page_max=1).hits)

    def test_sort_by_page_and_limit(self):
        res = qf.search(self.con, "茶楼", sort="page", limit=50)
        keys = [(h.rel_path, h.page, h.seq) for h in res.hits]
        self.assertEqual(keys, sorted(keys))
        res = qf.search(self.con, "茶楼", limit=2)
        self.assertEqual(len(res.hits), 2)
        self.assertGreater(res.total, 2)

    def test_missing_query_or_unknown_tokens(self):
        self.assertEqual(qf.search(self.con, "").mode, "empty")
        self.assertEqual(qf.search(self.con, "  ，。 ").mode, "empty")
        self.assertEqual(qf.search(self.con, "龘靐齉爩").mode, "empty")

    def test_expand_context_blocks(self):
        doc4 = self.stats["doc4"]["doc_id"]
        hit = qf.get_chunk(self.con, doc4 + "#00001")
        self.assertIsNotNone(hit)
        exp = qf.expand_context(self.con, hit.chunk_id, budget=1200)
        self.assertEqual(exp["count"], 2)
        self.assertEqual([b["is_hit"] for b in exp["blocks"]], [True, False])
        self.assertEqual((exp["page_start"], exp["page_end"]), (1, 2))
        self.assertIn("第一段文字", exp["text"])
        self.assertIn("第三段文字", exp["text"])
        self.assertFalse(exp["truncated"])
        # 预算不够就不扩
        self.assertEqual(qf.expand_context(self.con, hit.chunk_id, budget=10)["count"], 1)
        # 跨节不扩：卷一的问答块独自一节
        qa_id = self.stats["doc1"]["doc_id"] + "#00001"
        exp1 = qf.expand_context(self.con, qa_id)
        self.assertEqual(exp1["count"], 1)
        self.assertEqual(exp1["chunk_ids"], [qa_id])
        with self.assertRaises(KeyError):
            qf.expand_context(self.con, "no-such-chunk")


class LibraryTests(QuickFindTestBase):
    def test_library_paths_default_and_readonly_fallback(self):
        paths = qf.library_paths(self.root)
        self.assertFalse(paths["fallback"])
        self.assertEqual(paths["index_path"], os.path.join(self.root, "速查", "索引.sqlite"))
        self.assertEqual(paths["page_cache_dir"], os.path.join(self.root, "速查", "页面缓存"))
        self.assertEqual(paths["text_dir"], os.path.join(self.root, "速查", "文本"))
        self.assertFalse(paths["exists"])
        with mock.patch.object(qf, "_dir_writable", return_value=False):
            cache = os.path.join(self.tmp, "本机缓存")
            ro = qf.library_paths(self.root, cache_root=cache)
            self.assertTrue(ro["fallback"])
            self.assertTrue(ro["index_path"].startswith(cache))
            self.assertTrue(ro["index_path"].endswith("索引.sqlite"))
            self.assertEqual(ro["index_path"], qf.library_paths(self.root, cache_root=cache)["index_path"])

    def test_readonly_fallback_cache_is_cleaned_and_purged(self):
        """第二轮审查 P2-2：只读卷宗回退缓存（home/cache/quickfind/<hash>）要被清到。"""
        import page_cache
        from tools import secure_migrate
        cache = os.path.join(self.tmp, "本机缓存")
        with mock.patch.object(qf, "_dir_writable", return_value=False), \
                mock.patch.dict(os.environ, {"QUICKFIND_CACHE": cache}):
            ro = qf.library_paths(self.root)
            self.assertTrue(ro["fallback"])
            pdir = os.path.join(ro["page_cache_dir"], "doc1")
            os.makedirs(pdir, exist_ok=True)
            png = os.path.join(pdir, "page_0001@2.0.png")
            with open(png, "wb") as fh:
                fh.write(b"\x89PNG old")
            with open(ro["index_path"], "wb") as fh:
                fh.write(b"sqlite")
            dirs = page_cache.find_cache_dirs([self.root])
            self.assertIn(os.path.normcase(os.path.abspath(pdir)),
                          [os.path.normcase(os.path.abspath(d)) for d in dirs])
            res = page_cache.clean(dirs, delete_all=True)
            self.assertFalse(os.path.exists(png), res)
            out = secure_migrate.purge_quickfind([self.root])
            self.assertGreaterEqual(out["dirs"], 1, out)
            self.assertFalse(os.path.exists(ro["index_path"]), "回退索引应被清理")
            self.assertFalse(os.path.exists(ro["page_cache_dir"]), "回退页面缓存应被清理")

    def test_scan_pdfs_skips_product_dirs(self):
        os.makedirs(os.path.join(self.root, "子目录"), exist_ok=True)
        for rel in (os.path.join("子目录", "补充卷.pdf"), os.path.join("速查", "x.pdf"),
                    os.path.join("校阅", "y.pdf"), os.path.join("复核", "z.pdf"),
                    os.path.join("output", "o.pdf")):
            full = os.path.join(self.root, rel)
            os.makedirs(os.path.dirname(full), exist_ok=True)
            with open(full, "wb") as handle:
                handle.write(b"%PDF-1.4\n")
        with open(os.path.join(self.root, "readme.txt"), "w", encoding="utf-8") as handle:
            handle.write("x")
        found = [os.path.relpath(p, self.root) for p in qf.scan_pdfs(self.root)]
        self.assertEqual(found, ["卷一.pdf", "卷二.pdf", "流水.pdf", "补充.pdf",
                                 os.path.join("子目录", "补充卷.pdf")])
        flat = [os.path.basename(p) for p in qf.scan_pdfs(self.root, recursive=False)]
        self.assertEqual(flat, ["卷一.pdf", "卷二.pdf", "流水.pdf", "补充.pdf"])


class CliTests(QuickFindTestBase):
    def test_cli_build_info_search(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = qf.main(["build", self.db, self.md["doc1"], self.md["doc2"],
                            self.md["doc3"], self.md["doc4"]])
        self.assertEqual(code, 0)
        self.assertIn("《讯问笔录（卷一）》 5 块", buf.getvalue())

        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.assertEqual(qf.main(["info", self.db]), 0)
        self.assertIn("卷 4 份", buf.getvalue())

        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.assertEqual(qf.main(["search", self.db, "三楼包厢", "--json", "-k", "5"]), 0)
        payload = json.loads(buf.getvalue())
        self.assertEqual(payload["mode"], "and")
        self.assertTrue(payload["hits"])
        self.assertIn("三楼包厢", payload["hits"][0]["text"])
        self.assertTrue(payload["hits"][0]["doc_name"])

        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.assertEqual(qf.main(["search", self.db, "不存在的词龘靐齉爩"]), 1)
        self.assertIn("未命中", buf.getvalue())

        # PDF 入库走 ingest_pdf（这里用替身，不碰真的 MinerU 引擎）
        with mock.patch.object(qf, "ingest_pdf", return_value={
                "status": "ready", "skipped": False, "doc_id": "x", "title": "卷一试",
                "chunks": 5, "pages": 3, "source": "corrected"}) as fake:
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                code = qf.main(["build", self.db, self.pdf["卷一.pdf"], "--root", self.root])
        self.assertEqual(code, 0)
        self.assertIn("稿源 校正稿", buf.getvalue())
        self.assertEqual(fake.call_args.args[0], self.pdf["卷一.pdf"])
        self.assertEqual(fake.call_args.args[1], os.path.abspath(self.root))
        with mock.patch.object(qf, "ingest_pdf", return_value={"status": "failed", "error": "解析失败"}):
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                code = qf.main(["build", self.db, self.pdf["卷一.pdf"], "--root", self.root])
        self.assertEqual(code, 2)
        self.assertIn("入库失败", err.getvalue())


def _make_layout(pages):
    """pages: {页号: [(kind, bbox, text), ...]} → LayoutDocument（合成坐标层）。"""
    doc = {
        "extensions": {"mineru": {"tier": "basic"},
                       "docvortex_layout": {"version": 1, "pages": [
                           {"page_idx": p - 1, "width_pt": 595, "height_pt": 842}
                           for p in sorted(pages)]}},
        "is_full_document": True,
        "pages": [{"page_idx": p - 1, "blocks": [
            {"type": kind, "bbox": list(bbox),
             "content": ([{"type": "image", "content": ""}] if kind == "image"
                         else [{"type": "text" if kind != "table" else "table_body", "content": text}])}
            for kind, bbox, text in blocks]} for p, blocks in sorted(pages.items())],
    }
    return LayoutDocument.from_dict(doc)


def layout_doc1():
    return _make_layout({
        1: [("text", (0.10, 0.20, 0.90, 0.34),
             "问：你那天几点到的茶楼？\n答：下午两点左右，张某某在三楼包厢里等我。"),
            ("image", (0.10, 0.40, 0.90, 0.50), "")],
        2: [("text", (0.10, 0.25, 0.90, 0.32), "茶楼位于街口，二楼是厨房，三楼有雅间。"),
            ("text", (0.10, 0.40, 0.90, 0.47), "张某某于当日下午在三楼走廊徘徊，随后进入包厢。")],
        3: [("table", (0.08, 0.15, 0.92, 0.45),
             "<table><tr><td>时间</td><td>金额</td><td>备注</td></tr>"
             "<tr><td>2026-01-02</td><td>680元</td><td>三楼包厢消费</td></tr>"
             "<tr><td>2026-01-03</td><td>320元</td><td>茶叶一盒</td></tr></table>")],
    })


def layout_doc2():
    return _make_layout({
        1: [("text", (0.10, 0.20, 0.90, 0.28), "问：你当时手里拿着什么？")],
        2: [("text", (0.10, 0.20, 0.90, 0.30), "答：一根木棍，从后门出去的。"),
            ("text", (0.10, 0.45, 0.90, 0.52), "登记银行卡号 6222021234567890123，开户行例甲支行。")],
    })


def layout_doc4():
    return _make_layout({
        1: [("text", (0.10, 0.20, 0.90, 0.30), "第一段文字讲的是茶楼的情况，内容较长一些以便合并测试。"),
            ("text", (0.10, 0.35, 0.90, 0.45), "第二段文字继续说明包厢的位置和走廊的方向。")],
        2: [("text", (0.10, 0.20, 0.90, 0.30), "第三段文字提到木棍的来源与去向，供核对使用。")],
    })


class IngestTests(QuickFindTestBase):
    def _put(self, path, text, mtime=None):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        if mtime is not None:
            os.utime(path, (mtime, mtime))

    def _parser(self, md_text):
        calls = []

        def parse(pdf, out_md, tier="basic", log=None, progress=None, cancel=None):
            calls.append({"pdf": pdf, "out": out_md, "tier": tier})
            os.makedirs(os.path.dirname(out_md), exist_ok=True)
            with open(out_md, "w", encoding="utf-8") as handle:
                handle.write(md_text)
            return True, "解析完成"

        return parse, calls

    @staticmethod
    def _boom(*args, **kwargs):
        raise AssertionError("不应触发 OCR")

    def _con(self):
        return qf.open_index(os.path.join(self.root, "速查", "索引.sqlite"))

    def test_corrected_preferred_over_parsed_and_ocr(self):
        pdf = self.pdf["卷一.pdf"]
        self._put(os.path.join(self.root, "output", "卷一.md"), DOC1.replace("三楼包厢", "旧稿内容甲"))
        corr = os.path.join(self.root, "output", "校阅", "卷一", "导出", "OCR校正稿.md")
        self._put(corr, DOC1)
        res = qf.ingest_pdf(pdf, self.root, parse_fn=self._boom)
        self.assertEqual((res["status"], res["skipped"], res["source"]), ("ready", False, "corrected"))
        self.assertEqual(os.path.normcase(res["md_path"]), os.path.normcase(corr))
        con = self._con()
        try:
            self.assertTrue(qf.search(con, "三楼包厢").hits)
            self.assertFalse(qf.search(con, "旧稿内容甲").hits)
            doc = qf.get_doc(con, res["doc_id"])
            self.assertEqual((doc["md_source"], doc["rel_path"]), ("corrected", "卷一.pdf"))
        finally:
            con.close()

    def test_parsed_md_used_and_out_dir(self):
        pdf = self.pdf["卷二.pdf"]
        self._put(os.path.join(self.root, "output", "卷二.md"), DOC2)
        found = qf.resolve_source_md(pdf, root_dir=self.root)
        self.assertEqual(found["source"], "parsed")
        res = qf.ingest_pdf(pdf, self.root, parse_fn=self._boom)
        self.assertEqual((res["status"], res["source"]), ("ready", "parsed"))
        # 固定输出目录（不在 PDF 同目录）也能按 out_dir 找到
        ext = os.path.join(self.tmp, "固定输出")
        self._put(os.path.join(ext, "流水.md"), DOC3)
        found = qf.resolve_source_md(self.pdf["流水.pdf"], root_dir=self.root, out_dir=ext)
        self.assertEqual(found["source"], "parsed")
        self.assertEqual(os.path.normcase(found["md_path"]),
                         os.path.normcase(os.path.join(ext, "流水.md")))

    def test_cached_md_reports_cache_phase_before_indexing(self):
        pdf = self.pdf["卷二.pdf"]
        self._put(os.path.join(self.root, "output", "卷二.md"), DOC2)
        phases = []
        res = qf.ingest_pdf(pdf, self.root, parse_fn=self._boom,
                            progress=lambda info: phases.append(info.get("phase")))
        self.assertEqual((res["status"], res["source"]), ("ready", "parsed"))
        self.assertEqual(phases, ["读取缓存稿", "建立索引"])

    def test_stale_md_rejected_then_ocr(self):
        pdf = self.pdf["流水.pdf"]
        md = os.path.join(self.root, "output", "流水.md")
        self._put(md, DOC3, mtime=time.time() - 3600)  # 稿比原 PDF 旧一小时
        self.assertIsNone(qf.resolve_source_md(pdf, root_dir=self.root))
        parse, calls = self._parser(DOC3)
        res = qf.ingest_pdf(pdf, self.root, parse_fn=parse)
        self.assertEqual((res["status"], res["source"]), ("ready", "ocr"))
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["pdf"], pdf)
        out_md = os.path.join(self.root, "速查", "文本", "流水_%s.md" % res["doc_id"][:8])
        self.assertEqual(os.path.normcase(calls[0]["out"]), os.path.normcase(out_md))
        self.assertTrue(os.path.isfile(out_md))
        con = self._con()
        try:
            self.assertTrue(qf.search(con, "茶楼").hits)
        finally:
            con.close()

    def test_ocr_path_and_second_ingest_skips(self):
        pdf = self.pdf["补充.pdf"]
        parse, calls = self._parser(DOC4)
        res1 = qf.ingest_pdf(pdf, self.root, parse_fn=parse)
        self.assertEqual((res1["status"], res1["source"], res1["chunks"], len(calls)),
                         ("ready", "ocr", 2, 1))
        res2 = qf.ingest_pdf(pdf, self.root, parse_fn=self._boom)
        self.assertTrue(res2["skipped"])
        self.assertEqual((res2["doc_id"], res2["chunks"], res2["source"]),
                         (res1["doc_id"], 2, "ocr"))
        self.assertEqual(len(qf.index_info(os.path.join(self.root, "速查", "索引.sqlite"))["docs"]), 1)

    def test_parse_failure_returns_failed_and_writes_nothing(self):
        res = qf.ingest_pdf(self.pdf["卷一.pdf"], self.root,
                            parse_fn=lambda *a, **k: (False, "引擎启动失败"))
        self.assertEqual(res["status"], "failed")
        self.assertIn("引擎启动失败", res["error"])
        self.assertFalse(os.path.isfile(os.path.join(self.root, "速查", "索引.sqlite")))

    def test_changed_pdf_replaces_old_doc_and_hint(self):
        pdf = self.pdf["卷一.pdf"]
        parse, _calls = self._parser(DOC1)
        res1 = qf.ingest_pdf(pdf, self.root, parse_fn=parse)
        with open(pdf, "ab") as handle:
            handle.write(b"v2")
        con = self._con()
        try:
            st = {d["doc_id"]: d for d in qf.doc_status(con, self.root)}
            self.assertEqual(st[res1["doc_id"]]["status"], "changed")
        finally:
            con.close()
        v2_md = DOC1.replace("张某某在三楼包厢里等我", "李某某在三楼包厢里等我")
        parse2, _calls2 = self._parser(v2_md)
        res2 = qf.ingest_pdf(pdf, self.root, parse_fn=parse2)
        self.assertNotEqual(res2["doc_id"], res1["doc_id"])
        info = qf.index_info(os.path.join(self.root, "速查", "索引.sqlite"))
        self.assertEqual([d["doc_id"] for d in info["docs"]], [res2["doc_id"]])
        con = self._con()
        try:
            res_new = qf.search(con, "李某某在三楼包厢里等我")
            self.assertEqual(res_new.mode, "and")
            self.assertIn("李某某", res_new.hits[0].text)
            self.assertNotIn("张某某", res_new.hits[0].text)
            self.assertIsNone(qf.get_chunk(con, res1["doc_id"] + "#00001"))  # 旧块已换掉
            st = qf.doc_status(con, self.root)
            self.assertEqual((st[0]["status"], st[0]["hint"]), ("ok", ""))
        finally:
            con.close()
        # 之后又导出了更新的校正稿 → hint 提示可重建；force 重建改用校正稿
        corr = os.path.join(self.root, "校阅", "卷一", "导出", "OCR校正稿.md")
        self._put(corr, v2_md, mtime=time.time() + 5)
        con = self._con()
        try:
            self.assertEqual(qf.doc_status(con, self.root)[0]["hint"], "有校正稿，可重建")
        finally:
            con.close()
        res3 = qf.ingest_pdf(pdf, self.root, parse_fn=self._boom, force=True)
        self.assertEqual((res3["source"], res3["doc_id"]), ("corrected", res2["doc_id"]))

    def test_subdir_rel_path(self):
        sub = os.path.join(self.root, "子目录")
        os.makedirs(sub, exist_ok=True)
        pdf = os.path.join(sub, "补充卷.pdf")
        with open(pdf, "wb") as handle:
            handle.write(b"%PDF-1.4 sub volume\n")
        parse, _calls = self._parser(DOC4)
        res = qf.ingest_pdf(pdf, self.root, parse_fn=parse)
        self.assertEqual(res["rel_path"], os.path.join("子目录", "补充卷.pdf"))
        con = self._con()
        try:
            st = qf.doc_status(con, self.root)
            self.assertEqual((st[0]["status"], st[0]["pdf_path"]), ("ok", pdf))
        finally:
            con.close()

    def test_cancel_after_parse_skips_indexing(self):
        """解析中途取消（关窗/切库）：即使 OCR 已返回成功，也不得再建索引。"""
        import threading
        pdf = self.pdf["流水.pdf"]
        cancelled = threading.Event()

        def parse(pdf_path, out_md, tier="basic", log=None, progress=None, cancel=None):
            os.makedirs(os.path.dirname(out_md), exist_ok=True)
            with open(out_md, "w", encoding="utf-8") as handle:
                handle.write(DOC3)
            cancelled.set()
            return True, "解析完成"

        res = qf.ingest_pdf(pdf, self.root, parse_fn=parse, cancel=cancelled)
        self.assertEqual(res["status"], "failed")
        self.assertIn("已取消", res["error"])
        index = qf.library_paths(self.root)["index_path"]
        self.assertFalse(os.path.exists(index), "取消后不应建立索引库")

    def test_index_lock_serializes_index_writes(self):
        """传入 index_lock 时，建立索引阶段持有该锁（与界面保存校正稿串行）。"""
        import threading
        pdf = self.pdf["流水.pdf"]
        lock = threading.Lock()

        def parse(pdf_path, out_md, tier="basic", log=None, progress=None, cancel=None):
            os.makedirs(os.path.dirname(out_md), exist_ok=True)
            with open(out_md, "w", encoding="utf-8") as handle:
                handle.write(DOC3)
            return True, "解析完成"

        orig = qf.index_document
        saw_locked = []

        def wrapped(*args, **kwargs):
            saw_locked.append(lock.locked())
            return orig(*args, **kwargs)

        with mock.patch.object(qf, "index_document", side_effect=wrapped):
            res = qf.ingest_pdf(pdf, self.root, parse_fn=parse, index_lock=lock)
        self.assertEqual(res["status"], "ready")
        self.assertEqual(saw_locked, [True])
        self.assertFalse(lock.locked())


class LocateTests(QuickFindTestBase):
    def setUp(self):
        super().setUp()
        self.stats = self.build_all()
        self.con = qf.open_index(self.db)
        self.l1, self.l2, self.l4 = layout_doc1(), layout_doc2(), layout_doc4()

    def tearDown(self):
        self.con.close()
        super().tearDown()

    def test_window_match_in_qa_block(self):
        hit = next(h for h in qf.search(self.con, "三楼包厢").hits if h.kind == "qa")
        loc = qf.locate_hit(self.l1, hit, "三楼包厢")
        self.assertEqual((loc["page"], loc["matched_by"]), (1, "window"))
        self.assertEqual(len(loc["boxes"]), 1)
        self.assertEqual(loc["boxes"][0]["bbox"], [0.10, 0.20, 0.90, 0.34])
        self.assertEqual((loc["boxes"][0]["block_index"], loc["boxes"][0]["kind"]), (0, "text"))

    def test_no_query_chunk_in_block(self):
        hit = qf.get_chunk(self.con, self.stats["doc1"]["doc_id"] + "#00002")
        loc = qf.locate_hit(self.l1, hit)
        self.assertEqual(loc["matched_by"], "chunk")
        self.assertEqual(loc["boxes"][0]["bbox"], [0.10, 0.25, 0.90, 0.32])
        # 查询词不在块里：退回整块定位
        loc2 = qf.locate_hit(self.l1, hit, "不存在的查询词")
        self.assertEqual(loc2["matched_by"], "chunk")

    def test_table_row_boxes_whole_table(self):
        hit = qf.search(self.con, "茶叶一盒").hits[0]
        self.assertEqual(hit.kind, "table_row")
        loc = qf.locate_hit(self.l1, hit, "茶叶一盒")
        self.assertEqual((loc["page"], loc["matched_by"]), (3, "table"))
        self.assertEqual(loc["boxes"][0]["bbox"], [0.08, 0.15, 0.92, 0.45])
        self.assertEqual(loc["boxes"][0]["kind"], "table")

    def test_table_row_without_meta_does_not_guess(self):
        hit = replace(qf.search(self.con, "茶叶一盒").hits[0], meta={})
        loc = qf.locate_hit(self.l1, hit, "茶叶一盒")
        self.assertEqual((loc["matched_by"], loc["boxes"]), ("none", []))

    def test_cross_page_qa(self):
        doc2 = self.stats["doc2"]["doc_id"]
        hit = next(h for h in qf.search(self.con, "木棍").hits if h.doc_id == doc2 and h.kind == "qa")
        self.assertEqual((hit.page, hit.page_end), (1, 2))
        # 第 1 页（只有「问」）：无词窗口 → 反向包含到「问」块
        loc1 = qf.locate_hit(self.l2, hit, "木棍")
        self.assertEqual((loc1["page"], loc1["matched_by"]), (1, "block"))
        self.assertEqual(loc1["boxes"][0]["bbox"], [0.10, 0.20, 0.90, 0.28])
        # 翻到第 2 页（「答」）：命中词在「答」块里
        loc2 = qf.locate_hit(self.l2, hit, "木棍", page=2)
        self.assertEqual((loc2["page"], loc2["matched_by"]), (2, "window"))
        self.assertEqual(loc2["boxes"][0]["bbox"], [0.10, 0.20, 0.90, 0.30])

    def test_card_number_block(self):
        hit = qf.search(self.con, "12345678").hits[0]
        loc = qf.locate_hit(self.l2, hit, "12345678")
        self.assertEqual(loc["matched_by"], "window")
        self.assertEqual(loc["boxes"][0]["bbox"], [0.10, 0.45, 0.90, 0.52])

    def test_merged_paragraph_chunk(self):
        hit = qf.get_chunk(self.con, self.stats["doc4"]["doc_id"] + "#00001")
        # 不带查询词：两块都在命中块里 → 按块序各给一个框
        loc = qf.locate_hit(self.l4, hit, max_boxes=3)
        self.assertEqual(loc["matched_by"], "block")
        self.assertEqual([b["bbox"] for b in loc["boxes"]],
                         [[0.10, 0.20, 0.90, 0.30], [0.10, 0.35, 0.90, 0.45]])
        # 带查询词（在第二段里）：只框包含查询词的那一块
        loc2 = qf.locate_hit(self.l4, hit, "包厢的位置")
        self.assertEqual(loc2["matched_by"], "window")
        self.assertEqual([b["bbox"] for b in loc2["boxes"]], [[0.10, 0.35, 0.90, 0.45]])

    def test_edges_no_layout_out_of_range(self):
        hit = qf.search(self.con, "三楼包厢").hits[0]
        self.assertEqual(qf.locate_hit(None, hit, "三楼包厢")["matched_by"], "none")
        self.assertEqual(qf.locate_hit(self.l1, hit, "三楼包厢", page=2)["matched_by"], "none")
        self.assertEqual(qf.locate_hit(self.l1, None, "x")["matched_by"], "none")

    def test_punctuation_variants_still_window_match(self):
        # 真实卷常见：md 里是「问：…？」全角标点，版面块里是「问: …?」半角/加空格
        layout = _make_layout({
            1: [("text", (0.10, 0.20, 0.90, 0.34),
                 "问: 你当天几点到的茶楼?  答: 下午两点左右, 张某某在三楼包厢里等我.")],
        })
        hit = next(h for h in qf.search(self.con, "三楼包厢").hits if h.kind == "qa")
        loc = qf.locate_hit(layout, hit, "三楼包厢")
        self.assertEqual((loc["matched_by"], loc["boxes"][0]["bbox"]),
                         ("window", [0.10, 0.20, 0.90, 0.34]))
        # 查询词不连续（「茶楼 几点」）不会靠窗口乱框（最多退回整块/模糊对齐）
        loc2 = qf.locate_hit(layout, hit, "茶楼 几点")
        self.assertNotEqual(loc2["matched_by"], "window")

    def test_fuzzy_align_when_one_char_differs(self):
        # 命中块：「C00004600033这样就能算出这客户合计欠费金额。」（OCR 稿把页眉编码并进了正文、少一个「个」）
        # 版面块：「这样就能算出这个客户合计欠费金额。」
        layout = _make_layout({
            1: [("header", (0.80, 0.04, 0.95, 0.10), "000004600033"),
                ("text", (0.17, 0.12, 0.58, 0.15), "这样就能算出这个客户合计欠费金额。"),
                ("text", (0.17, 0.16, 0.54, 0.19), "问:这个欠费表是谁要求制作的？")],
        })
        hit = qf.Hit(chunk_id="d#00001", doc_id="d", seq=1, kind="para", page=1, page_end=1,
                     section="", doc_title="", text="C00004600033这样就能算出这客户合计欠费金额。",
                     context="", char_start=0, char_end=1)
        loc = qf.locate_hit(layout, hit, "算出这客户合计欠费金额")
        self.assertEqual(loc["matched_by"], "fuzzy")
        self.assertEqual(loc["boxes"][0]["bbox"], [0.17, 0.12, 0.58, 0.15])
        # 毫不相干的块不框（门槛：≥80% 字符能对上）
        foo = replace(hit, text="这是一段和本页任何版面块都不相干的全新文字内容。")
        self.assertEqual(qf.locate_hit(layout, foo, "毫不相干的全新内容")["matched_by"], "none")


class PageImageCacheTests(QuickFindTestBase):
    def test_render_cache_buckets_and_errors(self):
        try:
            from PIL import Image
            import pypdfium2  # noqa: F401
        except Exception:
            self.skipTest("缺 PIL/pypdfium2，跳过页面渲染测试")
        pdf = os.path.join(self.root, "扫描卷.pdf")
        Image.new("RGB", (600, 800), "white").save(pdf, "PDF")  # 单页合成 PDF
        cache = qf.PageImageCache(os.path.join(self.root, "速查", "页面缓存"))
        try:
            self.assertEqual((qf.snap_scale(2.1), qf.snap_scale(1.0), qf.snap_scale(9)), (2.0, 1.4,2.8))
            p = cache.render(pdf, "d1", 1, scale=2.0)
            self.assertTrue(os.path.isfile(p))
            self.assertEqual(os.path.basename(p), "page_0001@2.0.png")
            self.assertIn(os.path.join("页面缓存", "d1"), p)
            self.assertTrue(cache.has("d1", 1, 2.0))
            self.assertFalse(cache.has("d1", 1, 2.8))
            self.assertFalse(os.path.exists(p + ".tmp"))
            with Image.open(p) as im:
                width_lo = im.width
            self.assertGreaterEqual(width_lo, 600)
            mtime = os.path.getmtime(p)
            self.assertEqual(cache.render(pdf, "d1", 1, scale=1.9), p)  # 吸附到 2.0 档
            self.assertEqual(os.path.getmtime(p), mtime)
            p_hi = cache.render(pdf, "d1", 1, scale=2.8)
            self.assertTrue(p_hi.endswith("page_0001@2.8.png"))
            with Image.open(p_hi) as im2:
                self.assertGreater(im2.width, width_lo)
            with self.assertRaises(IndexError):
                cache.render(pdf, "d1", 2, scale=2.0)
            with self.assertRaises(ValueError):
                cache.render(pdf, "d1", 0, scale=2.0)
        finally:
            cache.close()


class PreviewEditTests(unittest.TestCase):
    """速查预览里删改块文本 → 写回带页标记 Markdown 源稿。"""

    def _chunk_with(self, md, needle):
        chunks = qf.chunk_document(md, "doc1")
        return next(c for c in chunks if needle in c.text)

    def test_delete_line_keeps_other_lines_markup_and_blank_lines(self):
        md = ("<!-- page 1 of 1 -->\n# 标题\n\n"
              "第一段**重点**\n错误行\n第二段内容\n")
        c = self._chunk_with(md, "错误行")
        self.assertEqual(c.kind, "para")
        new_text = "\n".join(x for x in c.text.split("\n") if x != "错误行")
        out = qf.apply_preview_edits(md, [{
            "kind": c.kind, "char_start": c.char_start, "char_end": c.char_end,
            "old_text": c.text, "new_text": new_text}])
        self.assertNotIn("错误行", out)
        self.assertIn("第一段**重点**", out)      # 未改动行原样保留（含 Markdown 标记）
        self.assertIn("第二段内容", out)
        self.assertIn("# 标题", out)
        self.assertIn("<!-- page 1 of 1 -->", out)

    def test_replace_line_and_delete_whole_block(self):
        md = ("<!-- page 1 of 1 -->\n# 标题\n\n"
              "第一段旧词\n第二段保留\n\n## 下节\n\n第三段保留块\n")
        c = self._chunk_with(md, "第一段旧词")
        lines = c.text.split("\n")
        new_text = "\n".join("第一段新词" if x == "第一段旧词" else x for x in lines)
        out = qf.apply_preview_edits(md, [{
            "kind": c.kind, "char_start": c.char_start, "char_end": c.char_end,
            "old_text": c.text, "new_text": new_text}])
        self.assertIn("第一段新词", out)
        self.assertIn("第二段保留", out)
        # 把整块删空 → 对应原文行消失，其它块仍在
        c2 = self._chunk_with(out, "第一段新词")
        out2 = qf.apply_preview_edits(out, [{
            "kind": c2.kind, "char_start": c2.char_start, "char_end": c2.char_end,
            "old_text": c2.text, "new_text": ""}])
        self.assertNotIn("第一段新词", out2)
        self.assertNotIn("第二段保留", out2)
        self.assertIn("第三段保留块", out2)

    def test_rejects_table_row_and_stale_range(self):
        md = "<!-- page 1 of 1 -->\n| 姓名 | 金额 |\n| --- | --- |\n| 甲 | 100元 |\n"
        c = self._chunk_with(md, "100元")
        self.assertEqual(c.kind, "table_row")
        with self.assertRaises(qf.MdEditError):
            qf.apply_preview_edits(md, [{
                "kind": c.kind, "char_start": c.char_start, "char_end": c.char_end,
                "old_text": c.text, "new_text": "改动"}])
        c2 = self._chunk_with(DOC1, "三楼走廊")
        with self.assertRaises(qf.MdEditError):
            qf.apply_preview_edits("short", [{
                "kind": "para", "char_start": 0, "char_end": 999,
                "old_text": c2.text, "new_text": "x"}])

    def test_corrected_md_path_conventions(self):
        with tempfile.TemporaryDirectory() as tmp:
            pdf = os.path.join(tmp, "卷一.pdf")
            out_md = os.path.join(tmp, "output", "卷一.md")
            self.assertEqual(
                qf.corrected_md_path(pdf, out_md, "parsed"),
                os.path.join(tmp, "output", "校阅", "卷一", "导出", "OCR校正稿.md"))
            corr = os.path.join(tmp, "output", "校阅", "卷一", "导出", "OCR校正稿.md")
            self.assertEqual(qf.corrected_md_path(pdf, corr, "corrected"), corr)
            # 库内文本目录的现场 OCR 稿 → 落到原 PDF 旁的校阅目录
            lib_md = os.path.join(tmp, "速查", "文本", "卷一_abcd.md")
            self.assertEqual(
                qf.corrected_md_path(pdf, lib_md, "ocr"),
                os.path.join(tmp, "校阅", "卷一", "导出", "OCR校正稿.md"))


class ShaCacheTests(QuickFindTestBase):
    def test_sha256_file_memoized_by_stat_and_invalidated_on_change(self):
        path = self.pdf["卷一.pdf"]
        first = qf.sha256_file(path)
        self.assertEqual(len(first), 64)
        # 文件没动 → 命中缓存（不再打开文件也能拿到同一个值）
        with mock.patch("builtins.open", side_effect=AssertionError("应命中缓存")):
            self.assertEqual(qf.sha256_file(path), first)
        # 内容/大小变了 → 必须重算，不能拿旧值
        with open(path, "ab") as handle:
            handle.write(b"tampered")
        second = qf.sha256_file(path)
        self.assertNotEqual(second, first)
        with open(path, "rb") as handle:
            self.assertEqual(second, hashlib.sha256(handle.read()).hexdigest())


if __name__ == "__main__":
    unittest.main()
