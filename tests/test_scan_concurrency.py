# -*- coding: utf-8 -*-
"""B3-4 扫描多页并发：有界窗口、顺序确定性、单页异常回退串行、环境变量开关。"""
from __future__ import annotations

import os
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import redact_scan as S


class _FakeEngine:
    pass


def _make_pdf(path: str, n: int = 3) -> None:
    from PIL import Image
    imgs = [Image.new("RGB", (40, 60), (i * 30, 10, 10)) for i in range(n)]
    imgs[0].save(path, save_all=True, append_images=imgs[1:], resolution=72)


class ScanConcurrencyTests(unittest.TestCase):
    def setUp(self):
        S._LINE_CACHE.clear()
        S._PAGE_PX_CACHE.clear()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def _run(self, workers, fake_ocr):
        pdf = os.path.join(self.tmp.name, "p_%s.pdf" % workers)
        _make_pdf(pdf, 3)
        prog = []
        with patch.object(S, "_get_engine", return_value=_FakeEngine()), \
                patch.object(S, "_ocr_image", side_effect=fake_ocr):
            lines, px = S.recognize_pages(pdf, progress=lambda p, t: prog.append((p, t)),
                                          use_cache=False, workers=workers)
        return lines, px, prog

    def test_default_workers_env(self):
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("JUANJIAN_SCAN_WORKERS", None)
            self.assertGreaterEqual(S.scan_workers_default(), 1)
            os.environ["JUANJIAN_SCAN_WORKERS"] = "1"
            self.assertEqual(S.scan_workers_default(), 1)
            os.environ["JUANJIAN_SCAN_WORKERS"] = "99"
            self.assertEqual(S.scan_workers_default(), 8)
            os.environ["JUANJIAN_SCAN_WORKERS"] = "abc"
            self.assertEqual(S.scan_workers_default(), 3)
            os.environ.pop("JUANJIAN_SCAN_WORKERS", None)

    def test_parallel_order_deterministic_and_uses_threads(self):
        active = {"n": 0, "max": 0}
        lock = threading.Lock()
        seen_threads = set()

        def fake_ocr(engine, rgb):
            with lock:
                active["n"] += 1
                active["max"] = max(active["max"], active["n"])
                seen_threads.add(threading.get_ident())
            time.sleep(0.05)
            # 用首像素还原页号（_make_pdf 把 rgb 设为 (i*30, 10, 10)）
            page = int(rgb[0, 0, 0]) // 30
            with lock:
                active["n"] -= 1
            return [((0.1, 0.1, 0.9, 0.2), "page-%d" % page, 0.99)]

        seq_lines, _, seq_prog = self._run(1, fake_ocr)
        self.assertEqual(active["max"], 1)
        active["max"] = 0
        seen_threads.clear()
        par_lines, px, par_prog = self._run(3, fake_ocr)
        self.assertEqual([x.text for x in seq_lines], ["page-0", "page-1", "page-2"])
        self.assertEqual(par_lines, seq_lines)                  # 顺序/内容与串行一致
        self.assertEqual([x.page for x in par_lines], [1, 2, 3])
        self.assertEqual(seq_prog, [(1, 3), (2, 3), (3, 3)])
        self.assertEqual(par_prog, seq_prog)
        self.assertGreaterEqual(active["max"], 2, "应真的并发跑 OCR")
        self.assertEqual(px, {1: (80, 120), 2: (80, 120), 3: (80, 120)})

    def test_worker_exception_falls_back_to_main_thread(self):
        state = {"failed": 0}
        lock = threading.Lock()

        def fake_ocr(engine, rgb):
            with lock:
                state["failed"] += 1
                n = state["failed"]
            if n == 2:          # 某页在并发里抛错一次 → 主线程兜底重跑
                raise RuntimeError("dml transient")
            return [((0.1, 0.1, 0.5, 0.2), "ok", 0.9)]

        lines, _px, _prog = self._run(3, fake_ocr)
        # 3 页都有结果；异常那页被主线程重跑（总调用 4 次）
        self.assertEqual(len(lines), 3)
        self.assertEqual(state["failed"], 4)

    def test_cache_returns_same_without_ocr(self):
        pdf = os.path.join(self.tmp.name, "c.pdf")
        _make_pdf(pdf, 2)
        calls = {"n": 0}

        def fake_ocr(engine, rgb):
            calls["n"] += 1
            return [((0.1, 0.1, 0.5, 0.2), "x", 0.9)]

        with patch.object(S, "_get_engine", return_value=_FakeEngine()), \
                patch.object(S, "_ocr_image", side_effect=fake_ocr):
            l1, px1 = S.recognize_pages(pdf, use_cache=True, workers=2)
            l2, px2 = S.recognize_pages(pdf, use_cache=True, workers=2)
        self.assertEqual(l1, l2)
        self.assertEqual(px1, px2)
        self.assertEqual(calls["n"], 2)

    def test_cache_key_includes_scale_and_evicts_lru(self):
        """第二轮审查 P3-1：缓存键必须带 scale（否则换倍率拿回错像素尺寸）；有上限。"""
        pdf = os.path.join(self.tmp.name, "s.pdf")
        _make_pdf(pdf, 2)
        calls = {"n": 0}

        def fake_ocr(engine, rgb):
            calls["n"] += 1
            return [((0.1, 0.1, 0.5, 0.2), "x", 0.9)]

        with patch.object(S, "_get_engine", return_value=_FakeEngine()), \
                patch.object(S, "_ocr_image", side_effect=fake_ocr):
            _l2, px2 = S.recognize_pages(pdf, scale=2.0, use_cache=True, workers=2)
            _l3, px3 = S.recognize_pages(pdf, scale=3.0, use_cache=True, workers=2)
            # 3.0 倍率重新跑过 OCR，且像素尺寸确实是 3.0 的
            self.assertNotEqual(px2, px3)
            self.assertEqual(calls["n"], 4)          # 2 页 × 2 个倍率
            self.assertEqual(px2[1], (80, 120))
            self.assertEqual(px3[1], (120, 180))
            # 同倍率再取走缓存，不再调用 OCR
            _l3b, px3b = S.recognize_pages(pdf, scale=3.0, use_cache=True, workers=2)
            self.assertEqual(px3b, px3)
            self.assertEqual(calls["n"], 4)
            self.assertEqual(len(S._LINE_CACHE), 2)
            # LRU 上限：塞满后最多留 _CACHE_MAX 条
            for scale in (1.0, 1.5, 2.5, 4.0, 5.0, 6.0):
                S._cache_put((str(pdf), scale), [], {})
            self.assertLessEqual(len(S._LINE_CACHE), S._CACHE_MAX)
            self.assertEqual(len(S._PAGE_PX_CACHE), len(S._LINE_CACHE))


if __name__ == "__main__":
    unittest.main()
