# -*- coding: utf-8 -*-
"""P2.6 多案件身份级评测：指标口径与内置合成基线。"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))
import eval_identity as ev


class IdentityEvalTests(unittest.TestCase):
    def test_builtin_cases_return_all_metrics_in_range(self):
        summary = ev.evaluate_cases(ev.builtin_cases())
        self.assertGreaterEqual(summary["cases"], 4)
        for key in ("split_rate", "false_merge_rate", "cross_file_consistency",
                    "incremental_stability", "decision_stability", "coverage"):
            self.assertIn(key, summary)
            self.assertGreaterEqual(summary[key], 0.0)
            self.assertLessEqual(summary[key], 1.0)
        self.assertEqual(len(summary["per_case"]), summary["cases"])

    def test_split_case_detects_same_person_two_codes(self):
        case = ev.builtin_cases()[2]
        self.assertIn("异写", case["name"])
        row = ev.evaluate_case(case)
        self.assertEqual(row["subjects_evaluated"], 1)
        self.assertEqual(row["split_subjects"], ["P1"])
        self.assertGreater(row["split_rate"], 0.0)
        self.assertEqual(row["false_merge_rate"], 0.0)

    def test_similar_names_stay_separate(self):
        case = ev.builtin_cases()[0]
        row = ev.evaluate_case(case)
        self.assertEqual(row["false_merge_rate"], 0.0)
        self.assertEqual(row["split_rate"], 0.0)
        self.assertEqual(row["cross_file_consistency"], 1.0)

    def test_alias_case_auto_merges_across_docs(self):
        case = ev.builtin_cases()[1]
        row = ev.evaluate_case(case)
        self.assertEqual(row["split_rate"], 0.0)
        self.assertEqual(row["cross_file_consistency"], 1.0)

    def test_path_docs_supported_for_local_label_sets(self):
        import tempfile
        base = ev.builtin_cases()[0]
        with tempfile.TemporaryDirectory() as td:
            docs = []
            for i, d in enumerate(base["docs"]):
                path = os.path.join(td, "doc%d.md" % i)
                with open(path, "w", encoding="utf-8") as fh:
                    fh.write(d["text"])
                docs.append({"id": d["id"], "path": path})
            by_path = ev.evaluate_case({"name": "path", "docs": docs, "truth": base["truth"]})
        by_text = ev.evaluate_case(base)
        for key in ("subjects_evaluated", "split_rate", "false_merge_rate",
                    "cross_file_consistency", "coverage", "incremental_stability",
                    "decision_stability"):
            self.assertEqual(by_path[key], by_text[key], key)

    def test_single_doc_case_does_not_dilute_cross_file_metric(self):
        multi = ev.builtin_cases()[0]
        single = {
            "name": "single",
            "docs": [{"id": "d1", "text": multi["docs"][0]["text"]}],
            "truth": multi["truth"],
        }
        summary = ev.evaluate_cases([multi, single])
        row_multi = summary["per_case"][0]
        row_single = summary["per_case"][1]
        self.assertEqual(row_single["multi_doc_subjects"], 0)
        # 汇总只按有跨文件样本的案件加权，不被单卷案的 0 拉低
        self.assertEqual(summary["cross_file_consistency"], row_multi["cross_file_consistency"])
        self.assertEqual(summary["split_rate"],
                         round((row_multi["split_count"] + row_single["split_count"])
                               / (row_multi["subjects_evaluated"] + row_single["subjects_evaluated"]), 4))

    def test_decision_simulation_keeps_unrelated_subjects_stable(self):
        case = ev.builtin_cases()[0]
        row = ev.evaluate_case(case)
        self.assertGreaterEqual(row["decisions_simulated"], 1)
        self.assertEqual(row["decision_stability"], 1.0)
        self.assertGreater(row["decision_pairs"], 0)


if __name__ == "__main__":
    unittest.main()
