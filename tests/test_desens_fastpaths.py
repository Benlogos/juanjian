# -*- coding: utf-8 -*-
"""脱敏核心热路径优化的回归：括号表 / 扁平位置映射 / 容忍空白正则缓存。

这三个优化只是在等价实现之间换算法（为了预览重算提速），所以用「参考实现
逐位对比」来锁住语义，而不是只测几个样例。
"""
import os
import random
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import desensitize_core as D


def _ref_inside(text, pos):
    """原版 `_inside_paren`：从 pos 往左扫到行首/未闭合左括号。"""
    if pos <= 0 or pos > len(text):
        return False
    depth = 0
    j = pos - 1
    while j >= 0:
        c = text[j]
        if c in (")", "）"):
            depth += 1
        elif c in ("(", "（"):
            depth -= 1
            if depth < 0:
                return True
        elif c == "\n":
            return False
        j -= 1
    return False


class DesensFastPathTests(unittest.TestCase):
    def test_inside_paren_matches_reference_on_random_strings(self):
        random.seed(7)
        alphabet = list("ab()（）\n 中文")
        old_cache = D._INSIDE_PAREN_CACHE[:]
        try:
            for _ in range(60):
                s = "".join(random.choice(alphabet) for _ in range(random.randint(0, 48)))
                for pos in range(0, len(s) + 2):
                    self.assertEqual(D._inside_paren(s, pos), _ref_inside(s, pos),
                                     (s, pos))
        finally:
            D._INSIDE_PAREN_CACHE[:] = old_cache

    def test_inside_paren_examples(self):
        self.assertTrue(D._inside_paren("（下称例三集团）欠款", 4))
        self.assertFalse(D._inside_paren("（下称例三集团）欠款", 9))
        self.assertFalse(D._inside_paren("a(\nb)", 3))          # 跨行不算
        self.assertTrue(D._inside_paren("a\n(b)c", 4))
        self.assertFalse(D._inside_paren("", 0))
        self.assertFalse(D._inside_paren("abc", 4))             # 越界

    def test_flatten_index_matches_reference(self):
        random.seed(11)
        for _ in range(80):
            s = "".join(random.choice(list("ab\r\n中文 ")) for _ in range(random.randint(0, 36)))
            flat_ref, idx_ref = [], []
            for i, ch in enumerate(s):
                if ch in "\r\n":
                    continue
                flat_ref.append(ch)
                idx_ref.append(i)
            flat, idx = D._flatten(s)
            self.assertEqual(flat, "".join(flat_ref))
            self.assertEqual(len(idx), len(idx_ref))
            for i, want in enumerate(idx_ref):
                self.assertEqual(idx[i], want, (s, i))
            with self.assertRaises(IndexError):
                idx[len(idx_ref)]

    def test_flatten_no_newline_fastpath(self):
        s = "原告广州例一科技有限公司"
        flat, idx = D._flatten(s)
        self.assertEqual(flat, s)
        self.assertEqual([idx[i] for i in range(len(s))], list(range(len(s))))

    def test_tolerant_re_is_cached_and_equivalent(self):
        D._tolerant_re.cache_clear()
        a = D._tolerant_re("广州例一科技有限公司")
        b = D._tolerant_re("广州例一科技有限公司")
        c = D._tolerant_re("另一家公司")
        self.assertIs(a, b)
        self.assertIsNot(a, c)
        self.assertIsNone(D._tolerant_re(""))
        # 容忍空白语义与独立构造的正则一致
        text = "原告广州例一\n科技有限公司诉被告"
        gap = r"[^\S\r\n]{0,1}(?:\r?\n[^\S\r\n]{0,1})?"
        ref = re.compile(gap.join(re.escape(ch) for ch in "广州例一科技有限公司"))
        self.assertEqual(a.findall(text), ref.findall(text))
        self.assertTrue(a.search(text))

    def test_desensitize_repeatable(self):
        txt = "原告：张三，身份证号 440106199001011237。被告：广州例一科技有限公司。"
        opts = {"mode": "redact", "level": "soft", "manual": [], "enable": {}}
        r1 = D.desensitize(txt, opts)
        r2 = D.desensitize(txt, opts)
        self.assertEqual(r1.text, r2.text)
        self.assertIn("【", r1.text)


if __name__ == "__main__":
    unittest.main()
