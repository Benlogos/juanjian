# -*- coding: utf-8 -*-
"""review_controller 单元测试补充（覆盖率尾数：录制器/备用分支/出现级改派/异常路径）。"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from case_adapter import CaseDocument  # noqa: E402
from review_controller import ReviewController  # noqa: E402


def review_documents():
    text = (
        "<!-- page 1 of 2 -->\n被告人：张某甲，男。\n"
        "<!-- page 2 of 2 -->\n被讯问人：张某乙，男。\n"
        "张某甲供述后，张某乙补充。"
    )
    return [CaseDocument("卷一", text, {"level": "soft"})]


class _Recorder:
    def __init__(self):
        self.events = []
        self.prepared = 0

    def record(self, event, **data):
        self.events.append((event, data))

    def record_prepared(self, controller, reason):
        self.prepared += 1

    def prepared_summary(self, controller):
        return {"summary": True}


class ReviewControllerUnitTests(unittest.TestCase):
    def test_empty_controller_paths(self):
        c = ReviewController()
        self.assertEqual(c.candidates, [])
        self.assertEqual(c.confirmed_candidates, [])
        self.assertEqual(c.all_candidates, [])
        c.prepare()                       # 无文档 → prepared=None
        self.assertIsNone(c.prepared)
        self.assertEqual(c.code_for("卷一", "张某甲"), "")
        self.assertIsNone(c.subject_trim("org", "某公司"))
        self.assertEqual(c.name_suggestions({"left": "张某甲", "right": "张某乙"}), [])
        self.assertIsNone(c._group_for_variant("张某甲"))
        with self.assertRaises(ValueError):
            c.render("卷一")

    def test_stats_documents_from_paths_and_guess_subject_keep(self):
        c = ReviewController()
        self.assertEqual(c.stats()["pending"], 0)
        with tempfile.TemporaryDirectory() as tmp:
            a = os.path.join(tmp, "卷一.txt")
            b = os.path.join(tmp, "卷一.md")
            for path, text in ((a, "原告张某甲"), (b, "被告张某乙")):
                with open(path, "w", encoding="utf-8") as handle:
                    handle.write(text)
            docs = ReviewController.documents_from_paths([a, b])
        self.assertEqual([d.doc_id for d in docs], ["卷一", "卷一_2"])
        self.assertEqual(ReviewController.guess_subject_keep(""), "")
        self.assertEqual(ReviewController.guess_subject_keep("某某科技有限公司"), "某某科技有限公司")
        self.assertEqual(ReviewController.guess_subject_keep("前往某某科技有限公司", "org"),
                         "某某科技有限公司")

    def test_decide_rejects_stale_candidate(self):
        c = ReviewController()
        c.set_documents(review_documents())
        stale = dict(c.candidates[0], left="过期名称")
        with self.assertRaises(ValueError):
            c.decide(stale, "separate")

    def test_save_load_restore_and_recorder_events(self):
        rec = _Recorder()
        c = ReviewController(recorder=rec)
        c.set_documents(review_documents())
        self.assertGreaterEqual(rec.prepared, 1)
        self.assertIn("documents_loaded", [e for e, _ in rec.events])
        c.decide(c.candidates[0], "separate")
        events = [e for e, _ in rec.events]
        self.assertIn("group_decision", events)
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "case.json")
            c.save_registry(path)
            self.assertIn("registry_saved", [e for e, _ in rec.events])
            backup = os.path.join(tmp, "backup.json")
            shutil.copyfile(path, backup)
            c2 = ReviewController(recorder=rec)
            c2.set_documents(review_documents())
            c2.load_registry(path)
            self.assertIn("registry_loaded", [e for e, _ in rec.events])
            # 备份路径不存在 → ValueError
            with self.assertRaises(ValueError):
                c2.restore_registry(os.path.join(tmp, "missing.json"))
            # 合法备份 → 恢复并记事件；保存路径仍指回原映射
            c2.restore_registry(backup)
            self.assertIn("registry_restored", [e for e, _ in rec.events])
            self.assertTrue(c2.dirty)
            c2.restore_registry(backup, target_path=os.path.join(tmp, "other.json"))
            self.assertEqual(c2.registry_path, os.path.join(tmp, "other.json"))

    def test_set_subject_trims_without_documents_saves_registry(self):
        rec = _Recorder()
        c = ReviewController(recorder=rec)
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "case.json")
            c.save_registry(path)
            changed = c.set_subject_trims([("org", "前往某某科技有限公司", "某某科技有限公司")])
            self.assertEqual(len(changed), 1)
            self.assertFalse(c.dirty)
            self.assertTrue(os.path.isfile(path))
            self.assertIn("subject_trims_set", [e for e, _ in rec.events])
            c.prepared = object()     # 仅用于放行 subject_trim 的 prepared 判空
            self.assertIsNotNone(c.subject_trim("org", "前往某某科技有限公司"))

    def test_name_suggestions_skips_non_person_excluded_and_low_score(self):
        c = ReviewController()
        groups = [
            types.SimpleNamespace(kind="org", profiles=[]),
            types.SimpleNamespace(kind="person", profiles=[
                types.SimpleNamespace(raw="张某甲", occurrence_count=3),
                types.SimpleNamespace(raw="王五", occurrence_count=1),
                types.SimpleNamespace(raw="张某乙", occurrence_count=2),
                types.SimpleNamespace(raw="张某某", occurrence_count=1),
            ]),
        ]
        c.prepared = types.SimpleNamespace(groups=groups)
        got = c.name_suggestions({"left": "张某甲", "right": "张某乙"}, limit=5)
        self.assertNotIn("张某甲", got)
        self.assertNotIn("张某乙", got)
        self.assertNotIn("王五", got)
        self.assertIn("张某某", got)      # 首字相同 + 相似度过线

    def test_group_for_variant_returns_none_when_unmatched(self):
        c = ReviewController()
        c.prepared = types.SimpleNamespace(groups=[
            types.SimpleNamespace(variants={"甲"}, forms={"甲"}, review_canonical="甲"),
        ])
        self.assertIsNone(c._group_for_variant("乙"))

    def test_occurrence_override_flow_and_recorder(self):
        rec = _Recorder()
        c = ReviewController(recorder=rec)
        c.set_documents(review_documents())
        sample = c.candidates[0]["left_samples"][0]
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "case.json")
            c.save_registry(path)        # registry_path 有值 → 改派时自动保存
            # 目标名称未成组 → ValueError
            with self.assertRaises(ValueError):
                c.set_occurrence_override(sample, "不存在的名称")
            # 原文位置变化 → ValueError
            bad_sample = dict(sample, start=sample["start"] + 1)
            with self.assertRaises(ValueError):
                c.set_occurrence_override(bad_sample, "张某乙")
            c.set_occurrence_override(sample, "张某乙")
            self.assertIn("occurrence_override_set", [e for e, _ in rec.events])
            self.assertFalse(c.dirty)
            state = c.occurrence_state(sample)
            self.assertEqual(state["override"]["target_variant"], "张某乙")
            self.assertEqual(state["target_code"], "被讯问人甲")
            self.assertEqual(state["override"]["target_mode"], "cross_group_subject")
            # 同组改名：target_subject_id 为空时按 target_variant 找组
            record = {"doc_id": sample["doc_id"], "start": sample["start"],
                      "end": sample["end"], "raw": sample["raw"], "kind": "person",
                      "target_variant": "张某甲", "target_subject_id": "",
                      "target_mode": "same_group_name"}
            c.engine.registry.set_occurrence_override(record)
            state2 = c.occurrence_state(sample)
            self.assertEqual(state2["target_code"], "被告人甲")

    def test_independent_occurrence_create_list_assign_and_clear(self):
        rec = _Recorder()
        c = ReviewController(recorder=rec)
        c.set_documents(review_documents())
        sample = c.candidates[0]["left_samples"][0]
        with tempfile.TemporaryDirectory() as tmp:
            c.save_registry(os.path.join(tmp, "case.json"))
            subject = c.create_independent_occurrence(sample)
            self.assertIn("occurrence_override_set", [e for e, _ in rec.events])
            options = c.occurrence_subject_options(sample)
            self.assertEqual(len(options), 1)
            subject_id = options[0]["subject_id"]
            with self.assertRaises(ValueError):
                c.assign_occurrence_subject(sample, "不存在的主体")
            c.assign_occurrence_subject(sample, subject_id)
            state = c.occurrence_state(sample)
            self.assertEqual(state["override"]["target_mode"], "existing_independent_subject")
            self.assertEqual(state["target_code"], subject["code"])
            c.clear_occurrence_override(sample)
            self.assertIn("occurrence_override_cleared", [e for e, _ in rec.events])
            self.assertIsNone(c.occurrence_state(sample)["override"])

    def test_render_records_success_and_failure(self):
        rec = _Recorder()
        c = ReviewController(recorder=rec)
        c.set_documents(review_documents())
        doc = c.documents[0]
        result = c.render(doc.doc_id)
        self.assertIsNotNone(result)
        self.assertIn("preview_started", [e for e, _ in rec.events])
        self.assertIn("preview_finished", [e for e, _ in rec.events])
        with patch.object(c.engine, "render", side_effect=RuntimeError("boom")):
            with self.assertRaises(RuntimeError):
                c.render(doc.doc_id)
        self.assertIn("preview_error", [e for e, _ in rec.events])
        with patch.object(c.engine, "render", return_value=types.SimpleNamespace(
                entities=[], stats={}, leaks=[], residual_hard=[])):
            out = c.render(doc.doc_id)
        self.assertEqual(out.entities, [])


if __name__ == "__main__":
    unittest.main()
