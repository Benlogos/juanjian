# -*- coding: utf-8 -*-
"""脱敏说明口径与导出闸门（B0-2/B0-3）：keep 豁免、残留分堆、条件口径、默认阻断与强制导出。"""
from __future__ import annotations

import copy
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import desens_verify
import desensitize_core as core
from ui_qt.entity_review import demo_documents
from review_controller import ReviewController
from review_export import (ExportBlockedError, UNVERIFIED_TAG, export_case)


def _blank_result(text="正文"):
    res = core.Result()
    res.mode = "redact"
    res.text = text
    res.stats = {}
    res.hits = []
    res.entities = []
    res.originals = []
    res.leaks = []
    res.residual_hard = []
    res.residual_off = []
    res.suspects = []
    res.kept = []
    res.checked = True
    res.leak_rate = 0.0
    return res


def _ready_controller():
    controller = ReviewController()
    controller.set_documents(demo_documents())
    while controller.candidates:
        candidate = controller.candidates[0]
        decision = "identity_same" if candidate["status"] == "split_review" else "separate"
        controller.decide(candidate, decision)
    return controller


def _controller_with_blocker(kind):
    controller = _ready_controller()
    original = controller.render

    def render(doc_id):
        res = copy.copy(original(doc_id))
        res.kept, res.suspects, res.leaks, res.residual_hard = [], [], [], []
        res.checked = True
        if kind == "kept":
            res.kept = ["保留单位"]
        elif kind == "suspects":
            res.suspects = [{"text": "疑似号码", "count": 1, "why": "测试"}]
        elif kind == "leaks":
            res.leaks = [("手机号", "13800138000")]
        elif kind == "residual_hard":
            res.residual_hard = [("手机号", "13900139000")]
        else:
            raise AssertionError(kind)
        return res

    controller.render = render
    return controller


class ResidualCheckTests(unittest.TestCase):
    def test_manual_keep_phone_not_hard_residual_and_not_leak(self):
        res = core.desensitize("联系电话 13800138000，另备用 13900139000。",
                               {"manual": [{"term": "13800138000", "action": "keep"}]})
        self.assertIn("13800138000", res.kept)
        self.assertNotIn(("手机号", "13800138000"), res.residual_hard)
        self.assertNotIn(("手机号", "13800138000"), res.residual_off)
        self.assertEqual(res.leaks, [])

    def test_unkept_phone_still_scanned_by_residual_check(self):
        res = core.desensitize("备用号码 13900139000。", {})
        self.assertEqual(res.leaks, [])
        self.assertEqual(res.residual_hard, [])

    def test_overlap_hit_stays_hard_and_is_not_subtracted(self):
        res = _blank_result("编号 KEEP-12345 留存")
        rule_soft = {"id": "t_soft", "name": "测试号", "level": "soft",
                     "pattern": r"KEEP-12345"}
        rule_keep = {"id": "t_keep", "name": "测试号", "level": "keep",
                     "pattern": r"KEEP-12345"}
        with patch.object(desens_verify, "RULES", [rule_soft, rule_keep]):
            core.verify_residual(res, {"level": "soft"})
        self.assertIn(("测试号", "KEEP-12345"), res.residual_hard)
        self.assertNotIn(("测试号", "KEEP-12345"), res.residual_off)


class ReportWordingTests(unittest.TestCase):
    def test_clean_result_claims_conditional_export_only(self):
        res = _blank_result()
        report = core.build_report(res)
        self.assertIn("本次自检通过", report)
        self.assertIn("可与脱敏稿一起对外提供", report)
        self.assertNotIn("不可随脱敏稿对外提供", report)
        self.assertFalse(core.has_report_blockers(res))

    def test_each_blocker_marks_report_not_exportable(self):
        cases = [
            ("kept", lambda r: setattr(r, "kept", ["某某保留公司"]), "点名保留 1 项"),
            ("suspects", lambda r: setattr(r, "suspects", [{"text": "13800138000", "count": 1, "why": "测试"}]),
             "疑似未脱敏 1 项"),
            ("leaks", lambda r: setattr(r, "leaks", [("手机号", "13800138000")]), "原值仍可检出 1 项"),
            ("residual_hard", lambda r: setattr(r, "residual_hard", [("手机号", "13900139000")]),
             "启用规则残留 1 处"),
            ("unchecked", lambda r: setattr(r, "checked", False), "未执行自检 1 项"),
        ]
        for name, mutate, expected in cases:
            with self.subTest(name=name):
                res = _blank_result()
                mutate(res)
                self.assertTrue(core.has_report_blockers(res))
                report = core.build_report(res)
                self.assertIn("不可随脱敏稿对外提供", report)
                self.assertIn(expected, report)
                self.assertNotIn("本次自检通过", report)

    def test_kept_and_suspects_sections_marked_with_original_text_warning(self):
        res = _blank_result()
        res.kept = ["某某保留公司"]
        res.suspects = [{"text": "13800138000", "count": 1, "why": "看起来像手机号"}]
        report = core.build_report(res)
        self.assertIn("含原文，仅限本机", report)
        self.assertIn("不可随脱敏稿外发", report)
        self.assertIn("某某保留公司", report)
        self.assertIn("13800138000", report)

    def test_manual_keep_report_blocked_and_residual_clean(self):
        res = core.desensitize("联系电话 13800138000。", {"manual": [{"term": "13800138000", "action": "keep"}]})
        self.assertIn("13800138000", res.kept)
        self.assertEqual(res.residual_hard, [])
        report = core.build_report(res)
        self.assertIn("不可随脱敏稿对外提供", report)
        self.assertIn("点名保留 1 项", report)
        self.assertIn("13800138000", report)


class ExportGateTests(unittest.TestCase):
    def test_clean_export_is_verified_without_tag(self):
        controller = _ready_controller()
        with tempfile.TemporaryDirectory(prefix="gate-clean-") as tmp:
            manifest = export_case(controller, tmp)
            self.assertEqual(manifest["status"], "verified")
            self.assertFalse(manifest["forced_unverified"])
            self.assertEqual(manifest["blockers"], {})
            for doc in manifest["documents"]:
                self.assertEqual(doc["status"], "verified")
                self.assertNotIn(UNVERIFIED_TAG, os.path.basename(doc["main"]))
                self.assertNotIn(UNVERIFIED_TAG, os.path.basename(doc["note"]))

    def test_each_blocker_blocks_by_default_and_force_marks_outputs(self):
        for kind, expected in (("kept", "点名保留"), ("suspects", "疑似未脱敏"),
                               ("leaks", "原值仍可检出"), ("residual_hard", "启用规则残留")):
            with self.subTest(kind=kind):
                controller = _controller_with_blocker(kind)
                with tempfile.TemporaryDirectory(prefix="gate-") as tmp:
                    outdir = os.path.join(tmp, "导出")
                    with self.assertRaises(ExportBlockedError) as ctx:
                        export_case(controller, outdir)
                    self.assertIn(expected, str(ctx.exception))
                    self.assertTrue(ctx.exception.details.get("blocked"))
                    self.assertFalse(os.path.isdir(outdir))   # 阻断时不写半截目录

                    forced_dir = os.path.join(tmp, "待复核导出")
                    manifest = export_case(controller, forced_dir, force_unverified=True)
                    self.assertEqual(manifest["status"], "forced_unverified")
                    self.assertTrue(manifest["forced_unverified"])
                    self.assertIn(UNVERIFIED_TAG, manifest["warning"])
                    self.assertGreater(sum(manifest["blockers"].values()), 0)
                    self.assertEqual(len(manifest["documents"]), 2)
                    for doc in manifest["documents"]:
                        self.assertEqual(doc["status"], "unverified_forced")
                        self.assertTrue(doc["forced_unverified"])
                        self.assertIn(UNVERIFIED_TAG, os.path.basename(doc["main"]))
                        self.assertIn(UNVERIFIED_TAG, os.path.basename(doc["note"]))
                        with open(doc["note"], encoding="utf-8") as handle:
                            self.assertIn("不可随脱敏稿对外提供", handle.read())
                    with open(os.path.join(forced_dir, "导出清单.json"), encoding="utf-8") as handle:
                        text = handle.read()
                    self.assertIn(UNVERIFIED_TAG, text)
                    self.assertIn("forced_unverified", text)

    def test_force_without_blockers_stays_clean_verified(self):
        controller = _ready_controller()
        with tempfile.TemporaryDirectory(prefix="gate-force-clean-") as tmp:
            manifest = export_case(controller, tmp, force_unverified=True)
            self.assertEqual(manifest["status"], "verified")
            self.assertFalse(manifest["forced_unverified"])
            for doc in manifest["documents"]:
                self.assertNotIn(UNVERIFIED_TAG, os.path.basename(doc["main"]))


class ScopeCoverageGateTests(unittest.TestCase):
    """第二轮审查 P1-1：模式/档位没覆盖到的敏感类型必须进阻断项，不能再写「可对外提供」。"""

    TEXT = ("被告人陈某甲，男，联系电话 13800138000，身份证号 11010519491231002X，"
            "邮箱 chenzm@example.com，车牌 粤A12345，案号（2024）粤01民终123号。"
            "陈某甲供述如上。")

    def test_partial_scope_sets_scope_blocker_and_drops_export_claim(self):
        cases = {
            "entity": {"mode": "entity"},
            "manual": {"mode": "manual", "manual": [{"term": "陈某甲", "action": "mask"}]},
            "hard": {"level": "hard"},
            "custom_rule_off": {"level": "soft", "enable": {"plate": False}},
        }
        for name, opts in cases.items():
            with self.subTest(name=name):
                res = core.desensitize(self.TEXT, opts)
                blockers = core.report_blockers(res)
                self.assertGreater(blockers.get("scope", 0), 0, blockers)
                self.assertTrue(core.has_report_blockers(res))
                self.assertTrue(core.scope_gaps(res))
                report = core.build_report(res)
                self.assertIn("不可直接对外提供", report)
                self.assertNotIn("可与脱敏稿一起对外提供", report)
                self.assertNotIn("本次自检通过（无点名保留", report)

    def test_full_scope_standard_keeps_positive_claim(self):
        res = core.desensitize(self.TEXT, {"level": "soft"})
        self.assertEqual(core.scope_gaps(res), [])
        self.assertNotIn("scope", core.report_blockers(res))
        self.assertFalse(core.has_report_blockers(res))
        report = core.build_report(res)
        self.assertIn("可与脱敏稿一起对外提供", report)

    def test_mark_result_is_blocked_by_default_and_forced_export_tagged(self):
        from case_adapter import CaseDocument
        controller = ReviewController()
        controller.set_documents([CaseDocument(
            "d1", "被告人陈某甲，联系电话 13800138000。",
            {"mode": "mark", "source": "卷宗.md"})])
        while controller.candidates:
            candidate = controller.candidates[0]
            decision = "identity_same" if candidate["status"] == "split_review" else "separate"
            controller.decide(candidate, decision)
        with tempfile.TemporaryDirectory(prefix="gate-mark-") as tmp:
            outdir = os.path.join(tmp, "导出")
            with self.assertRaises(ExportBlockedError) as ctx:
                export_case(controller, outdir)
            self.assertIn("范围未覆盖", str(ctx.exception))
            self.assertFalse(os.path.isdir(outdir))
            forced = os.path.join(tmp, "待复核导出")
            manifest = export_case(controller, forced, force_unverified=True)
            self.assertEqual(manifest["status"], "forced_unverified")
            self.assertTrue(manifest["forced_unverified"])
            for doc in manifest["documents"]:
                self.assertTrue(doc["forced_unverified"])
                self.assertIn(UNVERIFIED_TAG, os.path.basename(doc["main"]))
                self.assertIn(UNVERIFIED_TAG, os.path.basename(doc["note"]))
                self.assertTrue(any("仅标注" in gap for gap in doc["scope_gaps"]))
                with open(doc["note"], encoding="utf-8") as handle:
                    self.assertIn("仅标注", handle.read())

    def test_export_failure_midway_rolls_back_and_restores_previous_export(self):
        """P2：成组写入失败要回滚本次文件；已有旧导出时原样保留（旧稿+旧清单）。"""
        import review_export as RX
        controller = _ready_controller()
        real_atomic = RX._atomic

        def snapshot(folder):
            out = {}
            for name in sorted(os.listdir(folder)):
                with open(os.path.join(folder, name), encoding="utf-8") as handle:
                    out[name] = handle.read()
            return out

        with tempfile.TemporaryDirectory(prefix="gate-rollback-") as tmp:
            outdir = os.path.join(tmp, "导出")
            first = export_case(controller, outdir)
            self.assertEqual(first["status"], "verified")
            before = snapshot(outdir)

            def flaky_atomic(path, text):
                if os.path.basename(path) == "案件级敏感映射.md":
                    raise OSError("模拟：磁盘写满/被杀软拦截")
                return real_atomic(path, text)

            RX._atomic = flaky_atomic
            try:
                with self.assertRaises(OSError):
                    export_case(controller, outdir)
            finally:
                RX._atomic = real_atomic
            self.assertEqual(before, snapshot(outdir))

            # 空目录首跑失败：不留半截文件，也不留 exporting 占位清单
            fresh = os.path.join(tmp, "空导出")
            RX._atomic = flaky_atomic
            try:
                with self.assertRaises(OSError):
                    export_case(controller, fresh)
            finally:
                RX._atomic = real_atomic
            self.assertEqual(os.listdir(fresh), [])


def tearDownModule():
    """Tk 对象带循环引用：模块结束在主线程回收，避免后台线程 GC 触发 Tcl_AsyncDelete。"""
    import gc
    gc.collect()

if __name__ == "__main__":
    unittest.main(verbosity=2)
