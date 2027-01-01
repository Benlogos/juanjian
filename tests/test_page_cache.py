# -*- coding: utf-8 -*-
"""页面缓存定位与过期清理（page_cache.py）。"""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import page_cache


def _touch(path: str, size: int, mtime: float) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(b"x" * size)
    os.utime(path, (mtime, mtime))


class PageCacheTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = self.tmp.name

    def test_find_layouts_and_dedupe(self):
        a = os.path.join(self.root, "校阅", "文书一", "页面缓存")
        b = os.path.join(self.root, "校阅", "文书二", "页面缓存")
        c = os.path.join(self.root, "案件甲", "校阅", "文书三", "页面缓存")
        other = os.path.join(self.root, "校阅", "文书四", "别的目录")
        for d in (a, b, c, other):
            os.makedirs(d, exist_ok=True)
        dirs = page_cache.find_cache_dirs([self.root, a, os.path.join(self.root, "校阅")])
        self.assertEqual(sorted(os.path.normcase(d) for d in dirs),
                         sorted(os.path.normcase(d) for d in (a, b, c)))
        # 直接给「校阅」或「页面缓存」目录也认
        only = page_cache.find_cache_dirs([os.path.join(self.root, "校阅")])
        self.assertEqual(len(only), 2)
        only2 = page_cache.find_cache_dirs([a])
        self.assertEqual([os.path.normcase(x) for x in only2], [os.path.normcase(a)])
        self.assertEqual(page_cache.find_cache_dirs([os.path.join(self.root, "不存在")]), [])

    def test_stats_and_clean_by_age(self):
        d = os.path.join(self.root, "校阅", "文书一", "页面缓存")
        now = 1_800_000_000.0
        old, new = now - 10 * 86400, now - 1 * 86400
        _touch(os.path.join(d, "page_0001.png"), 100, old)
        _touch(os.path.join(d, "page_0002.png"), 200, new)
        _touch(os.path.join(d, "page_0003.tmp"), 50, old)
        _touch(os.path.join(d, "笔记.txt"), 30, old)        # 非缓存后缀：不动
        dirs = page_cache.find_cache_dirs([self.root])
        st = page_cache.cache_stats(dirs)
        self.assertEqual(st, {"dirs": 1, "files": 3, "bytes": 350})
        res = page_cache.clean(dirs, days=7, now=now)
        self.assertEqual(res, {"removed": 2, "freed": 150, "kept": 1, "dirs": 1})
        left = sorted(os.listdir(d))
        self.assertEqual(left, ["page_0002.png", "笔记.txt"])
        res2 = page_cache.clean(dirs, delete_all=True, now=now)
        self.assertEqual(res2["removed"], 1)
        self.assertEqual(sorted(os.listdir(d)), ["笔记.txt"])
        self.assertEqual(page_cache.clean(dirs)["removed"], 0)

    def test_quickfind_cache_layout(self):
        # 速查：<案卷>/速查/页面缓存/<doc_id>/page_0012@2.0.png；也认 <根>/<案件>/速查/...
        d1 = os.path.join(self.root, "速查", "页面缓存", "docA")
        d2 = os.path.join(self.root, "案件乙", "速查", "页面缓存", "docB")
        empty = os.path.join(self.root, "速查", "页面缓存")
        for d in (d1, d2, empty):
            os.makedirs(d, exist_ok=True)
        now = 1_800_000_000.0
        _touch(os.path.join(d1, "page_0012@2.0.png"), 120, now - 9 * 86400)
        _touch(os.path.join(d2, "page_0001@2.0.png"), 80, now - 9 * 86400)
        dirs = page_cache.find_cache_dirs([self.root])
        self.assertEqual(sorted(os.path.normcase(x) for x in dirs),
                         sorted(os.path.normcase(x) for x in (d1, d2)))
        # 直接给「速查」或其「页面缓存」也认
        self.assertEqual(len(page_cache.find_cache_dirs([os.path.join(self.root, "速查")])), 1)
        self.assertEqual(len(page_cache.find_cache_dirs([empty])), 1)
        # 统计与清理
        self.assertEqual(page_cache.cache_stats(dirs), {"dirs": 2, "files": 2, "bytes": 200})
        res = page_cache.clean(dirs, days=7, now=now)
        self.assertEqual((res["removed"], res["freed"], res["kept"]), (2, 200, 0))

    def test_human_size(self):
        self.assertEqual(page_cache.human_size(0), "0 B")
        self.assertEqual(page_cache.human_size(512), "512 B")
        self.assertEqual(page_cache.human_size(2048), "2.0 KB")
        self.assertEqual(page_cache.human_size(5 * 1024 * 1024), "5.0 MB")


if __name__ == "__main__":
    unittest.main()
