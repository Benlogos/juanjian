# -*- coding: utf-8 -*-
"""P0 批量导出合成测试。"""
from __future__ import annotations

import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from review_export import export_case
from review_controller import ReviewController
from ui_qt.entity_review import demo_documents

TMP_ROOT = os.environ.get("WB_TMP") or tempfile.gettempdir()
os.makedirs(TMP_ROOT, exist_ok=True)


class P0ExportTests(unittest.TestCase):
    def test_01_pending_candidates_block_formal_export(self):
        controller = ReviewController()
        controller.set_documents(demo_documents())
        with tempfile.TemporaryDirectory(prefix="p0-export-", dir=TMP_ROOT) as tmp:
            with self.assertRaises(ValueError):
                export_case(controller, tmp)

    def test_02_multi_document_export_writes_verified_files_and_sensitive_map(self):
        controller = ReviewController()
        controller.set_documents(demo_documents())
        while controller.candidates:
            candidate = controller.candidates[0]
            decision = "identity_same" if candidate["status"] == "split_review" else "separate"
            controller.decide(candidate, decision)
        with tempfile.TemporaryDirectory(prefix="p0-export-", dir=TMP_ROOT) as tmp:
            manifest = export_case(controller, tmp)
            self.assertEqual(len(manifest["documents"]), 2)
            self.assertEqual(manifest["errors"], [])
            self.assertTrue(os.path.isfile(manifest["sensitive_mapping"]))
            self.assertTrue(os.path.isfile(os.path.join(tmp, "导出清单.json")))
            for document in manifest["documents"]:
                self.assertTrue(os.path.isfile(document["main"]))
                self.assertTrue(os.path.isfile(document["note"]))
                self.assertEqual(document["residual_hard"], 0)
            with open(manifest["sensitive_mapping"], encoding="utf-8") as handle:
                sensitive = handle.read()
            self.assertIn("组级复核决定", sensitive)
            self.assertIn("出现级覆盖", sensitive)


if __name__ == "__main__":
    unittest.main(verbosity=2)
