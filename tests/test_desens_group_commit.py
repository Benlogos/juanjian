# -*- coding: utf-8 -*-
"""脱敏产物成组提交 / 重跑唯一名（第二轮审查 P2 剩余项）。"""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import desensitize_core as core
import fsutil


class DesensGroupCommitTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        self.md = os.path.join(self.root, "案件材料.md")
        self._write("原告张三，被告李四，合同金额 680 元。")

    def tearDown(self):
        self.tmp.cleanup()

    def _write(self, text):
        with open(self.md, "w", encoding="utf-8") as fh:
            fh.write(text)

    def _opts(self):
        return {"mode": "redact", "level": "soft", "gen_map": True}

    def test_first_run_writes_group_atomically_and_rerun_same_is_idempotent(self):
        out1 = core.run_file(self.md, self._opts())
        for key in ("main", "note", "map"):
            self.assertTrue(os.path.isfile(out1[key]), key)
        self.assertEqual(len({out1["main"], out1["note"], out1["map"]}), 3)
        out2 = core.run_file(self.md, self._opts())
        self.assertEqual((out2["main"], out2["note"], out2["map"]),
                         (out1["main"], out1["note"], out1["map"]),
                         "内容相同的重跑应幂等覆盖同一组文件名")
        leftovers = [n for n in os.listdir(self.root) if n.endswith(".tmp")]
        self.assertEqual(leftovers, [])

    def test_rerun_with_different_content_uses_unique_group_names(self):
        out1 = core.run_file(self.md, self._opts())
        with open(out1["main"], encoding="utf-8") as fh:
            old_main = fh.read()
        with open(out1["map"], encoding="utf-8") as fh:
            old_map = fh.read()
        self._write("原告王五，被告赵六，合同金额 980 元。")
        out2 = core.run_file(self.md, self._opts())
        self.assertNotEqual(out2["main"], out1["main"])
        self.assertEqual(len({out2["main"], out2["note"], out2["map"]}), 3)
        suffixes = {os.path.basename(out2[k]) for k in ("main", "note", "map")}
        self.assertTrue(all("-2" in name for name in suffixes), suffixes)
        # 旧成品原样保留，新成品是新内容
        with open(out1["main"], encoding="utf-8") as fh:
            self.assertEqual(fh.read(), old_main)
        with open(out1["map"], encoding="utf-8") as fh:
            self.assertEqual(fh.read(), old_map)
        with open(out2["main"], encoding="utf-8") as fh:
            self.assertIn("王五", fh.read())
        self.assertTrue(os.path.isfile(out1["note"]))
        self.assertTrue(os.path.isfile(out2["note"]))

    def test_group_commit_failure_leaves_no_partial_outputs(self):
        calls = {"n": 0}
        real_replace = fsutil.replace_with_retry

        def flaky(src, dst):
            calls["n"] += 1
            if calls["n"] == 2:
                raise OSError("磁盘已满（测试注入）")
            return real_replace(src, dst)

        with mock.patch.object(fsutil, "replace_with_retry", side_effect=flaky):
            with self.assertRaises(OSError):
                core.run_file(self.md, self._opts())
        names = os.listdir(self.root)
        self.assertEqual(names, ["案件材料.md"], "失败后不应留下半截成品或临时文件")
        # 故障解除后可正常产出
        out = core.run_file(self.md, self._opts())
        for key in ("main", "note", "map"):
            self.assertTrue(os.path.isfile(out[key]), key)


if __name__ == "__main__":
    unittest.main()
