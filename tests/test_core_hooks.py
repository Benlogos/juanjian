# -*- coding: utf-8 -*-
"""P2.1 原生脱敏扩展点：extract / assign / resolve 注入，不再靠 monkey-patch。"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import case_adapter
import desensitize_core as core


class NativeHookTests(unittest.TestCase):
    def test_default_path_equals_explicit_module_functions(self):
        text = "张三的电话是13912345678，住址：北京市朝阳区某某路1号。"
        a = core.desensitize(text, {"source": "a.md"})
        b = core.desensitize(
            text, {"source": "a.md"},
            extract=core.extract_entities,
            assign=core.assign_codes,
            resolve=core._resolve_spans,
        )
        self.assertEqual(a.text, b.text)
        self.assertEqual(a.stats, b.stats)

    def test_extract_and_assign_hooks_are_used(self):
        calls = []

        def extract(text, **kwargs):
            calls.append(("extract", kwargs.get("mask_gov")))
            return [core.Entity("张三", role="原告", kind="person")]

        def assign(entities):
            calls.append(("assign", len(entities)))
            for ent in entities:
                ent.alias = "自定义甲"
            return entities

        res = core.desensitize(
            "张三提交了材料，张三又补充了一份。",
            {"mode": "redact"},
            extract=extract, assign=assign,
        )
        self.assertEqual(calls, [("extract", False), ("assign", 1)])
        self.assertNotIn("张三", res.text)
        self.assertEqual(res.text.count("【自定义甲】"), 2)

    def test_resolve_hook_can_override_span(self):
        seen = []

        def extract(text, **kwargs):
            return [core.Entity("张三", role="原告", kind="person")]

        def assign(entities):
            for ent in entities:
                ent.alias = "姓名01"
            return entities

        def resolve(spans):
            out = core._resolve_spans(spans)
            seen.extend(out)
            for span in out:
                if not span.get("rule"):
                    span["code"] = "姓名09"
            return out

        res = core.desensitize("张三到庭。", {"mode": "redact"},
                               extract=extract, assign=assign, resolve=resolve)
        self.assertTrue(seen)
        self.assertIn("【姓名09】", res.text)
        self.assertNotIn("张三", res.text)

    def test_manual_mode_still_uses_assign_hook(self):
        called = []

        def assign(entities):
            called.append(len(entities))
            return entities

        core.desensitize("自定义词在这里。", {"mode": "manual",
                                              "manual": [{"term": "自定义词", "action": "mask"}]},
                         assign=assign)
        self.assertEqual(called, [1])

    def test_case_adapter_no_longer_patches_module_functions(self):
        self.assertFalse(hasattr(case_adapter, "patch"))
        self.assertFalse(hasattr(case_adapter, "_ORIGINAL_EXTRACT"))
        self.assertFalse(hasattr(case_adapter, "_ORIGINAL_RESOLVE"))
        with open(case_adapter.__file__, "r", encoding="utf-8") as fh:
            src = fh.read()
        self.assertNotIn("unittest.mock", src)


if __name__ == "__main__":
    unittest.main()
